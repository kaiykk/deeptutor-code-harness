"""Offline-only regression tests. No cloud client, external checkout or locked dataset."""

from contextlib import closing
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import numpy as np
import pytest

from code_harness.batch.budget import RepoBudgetExceeded
from code_harness.batch.ledger import Ledger
from code_harness.embeddings import HashEmbedder
from code_harness.executor import ExecutionResult, RawCitation
from code_harness.graph import build_index
from code_harness.contracts import Usage
from eval_suite import billing, wiring
from eval_suite.indexing import MODEL
from eval_suite.scoring.judges import JointVerdict, Sampling, single_call_judge


def fake_provider(calls, model=MODEL):
    def create(**args):
        calls.append(args)
        result = NS(
            model=model,
            created=int(datetime(2026, 12, 14, 12, tzinfo=timezone.utc).timestamp()),
            usage=NS(
                prompt_tokens=1000,
                completion_tokens=120,
                prompt_cache_hit_tokens=400,
                prompt_cache_miss_tokens=600,
            ),
        )
        return [NS(usage=None), result] if args.get("stream") else result

    return NS(chat=NS(completions=NS(create=create)))


def test_micro_reopens_sqlite_without_dispatch(tmp_path):
    calls = []
    proof = billing.micro_breaker(tmp_path, fake_provider(calls))
    assert proof["stop_reason"] == "BUDGET_EXCEEDED" and proof["cap"] == 0.0001
    assert not calls and not proof["used"] and not proof["charges"] and not proof["dispatched"]
    with pytest.raises(ValueError):
        billing.micro_breaker(tmp_path, fake_provider(calls))


@pytest.mark.parametrize("cap", [-1, 0, 0.500001, 5, float("nan")])
def test_cap(tmp_path, cap):
    with pytest.raises(ValueError):
        billing.start_ledger(tmp_path / "ledger.sqlite", cap)


@pytest.mark.parametrize("served", [MODEL, "DeepSeek-V4.1-Flash-1214"])
def test_two_roles_one_ledger_and_one_request_per_slot(tmp_path, served):
    calls = []
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, 0.5)
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], fake_provider(calls, served))
        for role in ("answer", "judge"):
            meter.arm(role, role)
            meter.create(**Sampling(model=MODEL).options(), stream=role == "answer", tools=["tool"])
            assert meter.record["model"] == served
            assert meter.record["cost_usd"] == pytest.approx(0.0001632)
            with pytest.raises(RuntimeError, match="no live slot"):
                meter.create()
        assert ledger.summary().budget_used_usd == pytest.approx(0.0003264)
        assert len(calls) == 2
        assert all(
            x["tool_choice"] == "none"
            and x["extra_body"]["thinking"]["type"] == "disabled"
            and x["temperature"] == 0
            and x["top_p"] == 1
            for x in calls
        )


def test_shared_reservation_blocks_judge(tmp_path):
    calls = []
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, billing.RESERVE)
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], fake_provider(calls))
        for role in ("answer", "judge"):
            meter.arm(role, role)
            if role == "answer":
                meter.create(**Sampling(model=MODEL).options())
            else:
                with pytest.raises(RepoBudgetExceeded):
                    meter.create(**Sampling(model=MODEL).options())
        assert len(calls) == 1 and ledger.summary().budget_used_usd > 0


def test_unknown_tier_leaves_pending_reservation(tmp_path):
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, 0.5)
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], fake_provider([], "unknown"))
        meter.arm("test", "answer")
        with pytest.raises(RuntimeError, match="not settled"):
            meter.create(**Sampling(model=MODEL).options())
        assert (
            ledger.db.execute("select stop_reason from run").fetchone()[0] == "RECONCILE_UNSETTLED"
        )
        assert ledger.db.execute("select actual from charges").fetchone()[0] is None


def test_single_verdict_both_libraries(tmp_path, monkeypatch):
    pytest.importorskip("ragas")
    pytest.importorskip("deepeval")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    calls = []

    def call(prompt, schema):
        calls.append(schema)
        return schema(
            covered=[True, False],
            task="find",
            outcome="found",
            completion=0.8,
            reason="partial",
            statements=[
                dict(statement="One", reason="yes", verdict=1),
                dict(statement="Two", reason="no", verdict=0),
            ],
        )

    call.sampling = Sampling(model=MODEL)
    judge = single_call_judge(call)
    result = judge(
        NS(query="Find", required_key_points=["One", "Two"]),
        NS(text="One. Two.", contexts=["One"], tools=[]),
    )
    assert result.key_point_coverage == result.ragas_faithfulness == 0.5
    assert result.diagnostics["task_completion"] == 0.8 and calls == [JointVerdict]


def test_b1_exact_without_expansion_b2_abstention_and_sorting(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_text("def locator(): return 2\n\ndef z(): return 1\n")

    def build(folder, length_key=None):
        return build_index(
            root,
            "org/repo",
            "1" * 40,
            tmp_path / folder,
            embedder=HashEmbedder(),
            length_key=length_key,
        )

    idx = build("sorted", len)
    assert np.array_equal(idx.vectors, build("native").vectors)
    calls = []

    def execute(prompt, evidence, **kwargs):
        calls.append(evidence)
        return ExecutionResult(
            answer="Two",
            citations=[RawCitation(file_path="a.py", start_line=1, end_line=1, symbol="locator")],
            usage=[
                Usage(
                    step="test", prompt_tokens=1, completion_tokens=2, cost_usd=0.0, latency_ms=1.0
                )
            ],
        )

    def query(baseline, text):
        req = wiring.runner.Request("org/repo", "1" * 40, text, Sampling(), wiring.HarnessPolicy())
        return wiring.graph_answer(idx, root, NS(execute=execute), baseline, req)

    b1 = query("B1", "locator")
    assert calls[0][0].symbol == "locator" and not b1.graph.nodes and not b1.tools
    assert not b1.abstained and not b1.escalated and b1.route_type == "FAST_SINGLE_HOP"
    assert query("B2", "locator").claims[0].start_line == 1
    assert query("B2", "nonexistent").abstained and len(calls) == 3


def test_canary_scope_and_no_implicit_full_mode(monkeypatch):
    assert [q.id for q in wiring.canary_items()] == [
        "df-c1-001",
        "df-c2-001",
        "df-c3-001",
        "df-c4-001",
    ]
    assert wiring.BASELINES == ("B0", "B1", "B2")
    monkeypatch.setattr("sys.argv", ["wiring", "--canary", "--max-cost-usd", "5"])
    with pytest.raises(SystemExit):
        wiring.main()
    with pytest.raises(ValueError):
        wiring.runner.evaluate(None, [], "B3", None, phase="canary", repeats=1)


def test_forecast_includes_an_extra_blind_anchor():
    from eval_suite.canary_summary import forecast

    rows = [
        dict(
            baseline=b,
            category=c,
            cost_usd=1.0,
            bills={"answer": {"cost_usd": 1.0}},
            wall_s=5.0,
            peak_no_cache_usd=2.0,
        )
        for b in wiring.BASELINES
        for c in ("C1", "C2", "C3", "C4")
    ]
    estimate = forecast(rows, 10)
    assert estimate["answers"] == estimate["costs_usd"]["total"] == 675
    assert estimate["judges"] == 540
    assert estimate["costs_by_role_usd"]["answer"]["total"] == 675
    assert estimate["costs_by_role_usd"]["judge"]["total"] == 0
    assert estimate["costs_usd"]["single_repeat_trials_total"] == 495
    assert estimate["peak_no_cache_usd"]["total"] == 1350
    assert estimate["seconds"]["with_index_s"] == 3395


def test_paid_checkpoint_replays_without_redispatch(tmp_path):
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, 0.5)
    calls = []
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], fake_provider(calls))

        def judge():
            meter.create(**Sampling(model=MODEL).options())
            return wiring.Judgment(key_point_coverage=0.7, ragas_faithfulness=0.8)

        def run():
            return wiring.invoke(meter, "judge", judge, key="test", folder=tmp_path)

        assert run() == run() and len(calls) == 1
        (tmp_path / "test-judge.json").unlink()
        with pytest.raises(RuntimeError, match="incomplete paid checkpoint"):
            run()
        assert len(calls) == 1


def test_unexpected_private_input_fails_before_dispatch(tmp_path):
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, 0.5)
    calls = []
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], fake_provider(calls))
        meter.arm("private", "answer")
        with pytest.raises(ValueError, match="private material"):
            meter.create(
                **Sampling(model=MODEL).options(), messages=[{"content": "/" + "home/" + "private"}]
            )
        assert not calls and ledger.summary().budget_used_usd == 0


def test_native_reopen_uses_same_signature_and_one_call(tmp_path):
    import os
    from pathlib import Path
    from eval_suite.b0_deeptutor import native_b0
    from eval_suite.tests.native_probe import reply

    if not os.environ.get("LOCAL_EMBEDDING_DIR"):
        pytest.skip("requires the staged multilingual directory")
    (tmp_path / "double.py").write_text("def double(x): return x * 2\n")
    (tmp_path / "square.ts").write_text("export const square = (n: number) => n * n;\n")
    calls = []

    def create(**options):
        calls.append(True)
        result = reply(**options)
        if len(calls) == 2:
            # A provider may encode a tool request in visible text even with
            # tool_choice=none. Native parsing must not trigger a second turn.
            part = (
                result[0].choices[0].delta
                if isinstance(result, list)
                else result.choices[0].message
            )
            part.content += (
                '\n<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="rag">'
                '<｜｜DSML｜｜ parameter name="query" string="true">double</｜｜DSML｜｜ parameter>'
                "</｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>"
            )
        return result

    provider = NS(base_url=billing.ENDPOINT, chat=NS(completions=NS(create=create)))
    sampling = Sampling(model=MODEL)
    for turn in (1, 2):
        with native_b0(
            tmp_path,
            ["double.py", "square.ts"],
            sampling,
            provider,
            Path(os.environ["LOCAL_EMBEDDING_DIR"]),
            lambda _: 0.0,
            home=tmp_path / "native",
            timeout=90,
        ) as kb:
            result = kb(
                wiring.runner.Request(
                    "test/probe",
                    "1" * 40,
                    "What does double(x) return?",
                    sampling,
                    wiring.HarnessPolicy(),
                )
            )
            assert kb.audit["retrieval_calls"] == 1 and result.contexts
            assert len(calls) == turn and result.text.startswith("Double")
            assert kb.audit["blocked_tool_calls"] == turn - 1
            assert "DSML" not in result.text and not result.tools


def test_paid_parse_failure_preserves_only_public_output(tmp_path):
    import json

    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, 0.5)
    calls = []
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], fake_provider(calls))

        def broken():
            receipt = meter.create(**Sampling(model=MODEL).options())
            receipt.choices = [
                NS(
                    message=NS(content="unparseable", reasoning_content="private"),
                    finish_reason="stop",
                )
            ]
            raise ValueError("schema mismatch")

        def run():
            return wiring.invoke(meter, "judge", broken, key="test", folder=tmp_path)

        with pytest.raises(ValueError, match="schema mismatch"):
            run()
        record = json.loads((tmp_path / "test-judge-unparsed.json").read_text())
        assert record["content"] == "unparseable" and "private" not in str(record)
        with pytest.raises(RuntimeError, match="incomplete paid checkpoint"):
            run()
        assert len(calls) == 1


def test_judge_per_question_counts_c4_without_a_paid_call():
    from eval_suite.canary_summary import FIELDS, totals

    stats = totals([{key: 4 for key in FIELDS} for _ in range(3)], questions=4)
    assert stats["calls"] == 3
    assert stats["per_call"]["prompt_tokens"] == 4
    assert stats["per_question"]["prompt_tokens"] == 3


def test_b1_merge_inline_citations_after_replay(monkeypatch):
    raw = wiring.runner.Answer(
        text="See a.py:L1-L2#foo, b.py:L3#bar and missing.py:L4.",
        claims=(wiring.Evidence(file_path="a.py", start_line=1, end_line=2, symbol="foo"),),
        abstained=False,
        route_type="FAST_SINGLE_HOP",
        usage=[],
    )
    monkeypatch.setattr(wiring, "invoke", lambda *_: raw)
    scored = wiring.answer_for_scoring(None, "B1", None, None)
    assert [c.symbol for c in scored.claims] == ["foo", "bar"]
    assert scored.malformed_citations == 1 and scored.text == raw.text
    assert len(raw.claims) == 1 and raw.malformed_citations == 0
    for b in ("B0", "B2", "B3"):
        assert wiring.answer_for_scoring(None, b, None, None) is raw


def test_redacted_summary_requires_all_cells_and_contiguous_turns(tmp_path, monkeypatch):
    from decimal import Decimal
    import json

    from eval_suite.canary_summary import summarize

    monkeypatch.setattr("eval_suite.canary_summary.legacy_spend", lambda: Decimal("0.014511936"))

    calls = []
    provider = fake_provider(calls)
    billing.micro_breaker(tmp_path, provider)
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, billing.CANARY_CAP)
    wiring.save(tmp_path / "filter.json", {})
    wiring.save(tmp_path / "b0-audit.json", dict(ingestion_s=5, skipped=["private-example"]))
    wiring.save(tmp_path / "graph_stats.json", dict(indexing_s=4))
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], provider, canary=True)
        with pytest.raises(ValueError, match="incomplete"):
            summarize(tmp_path)
        for b in wiring.BASELINES:
            for i, q in enumerate(wiring.IDS, start=1):
                key = f"{b}-{q}"
                wiring.save(
                    tmp_path / f"{key}-metrics.json",
                    dict(
                        sample_id=q,
                        category=f"C{i}",
                        baseline=b,
                        citations=0,
                        latency_ms=5.0,
                        abstained=False,
                        sample_score=0.0,
                    ),
                )
                for role in ("answer", "judge") if i < 4 else ("answer",):
                    op = f"{key}-{role}"
                    rounds = 3 if b == "B0" and role == "answer" and i == 1 else 1
                    meter.arm(op, role, native_rounds=rounds)
                    for turn in range(rounds):
                        if turn:
                            meter.after_retrieval()
                        meter.create(**Sampling(model=MODEL).options())
                    wiring.save(tmp_path / f"{op}-timing.json", {"wall_ms": 5.0})
                    wiring.save(
                        tmp_path / f"{op}.json",
                        dict(text="private-example", tools=[], claims=[], diagnostics={}),
                    )
        summary = summarize(tmp_path)
        assert len(calls) == 23 and len(summary["rows"]) == 12
        assert summary["response_models"] == [MODEL] and "private-example" not in json.dumps(
            summary
        )
        assert summary["billing"]["judge"]["calls"] == 9
        assert summary["b0"]["skipped"] == 1
        assert summary["rows"][0]["answer_calls"] == 3
        assert summary["billing"]["answer"]["calls"] == 14
        assert summary["forecast"]["generation_calls"]["total"] == 723
        assert summary["remaining_usd"] == pytest.approx(5 - 0.014511936 - 23 * 0.0001632)
        with ledger.transaction() as db:
            db.execute("UPDATE charges SET operation='orphan' WHERE operation LIKE '%-round-2'")
        with pytest.raises(ValueError, match="incomplete"):
            summarize(tmp_path)
        ledger.stop("RECONCILE_UNSETTLED")
        with pytest.raises(ValueError, match="budget mismatch"):
            summarize(tmp_path)


def test_canary_rejects_oversize_before_reservation(tmp_path):
    calls = []
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, billing.CANARY_CAP)
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(
            ledger, wiring.PINS["dev"]["repo_id"], fake_provider(calls), canary=True
        )
        meter.arm("oversize", "answer")
        with pytest.raises(ValueError, match="too large"):
            meter.create(**Sampling(model=MODEL).options(), messages=[{"content": "问" * 50000}])
        assert not calls and not ledger.db.execute("SELECT * FROM charges").fetchall()
        assert billing.CANARY_RESERVE < billing.CANARY_CAP < billing.RESERVE


def test_cache_rejects_wrong_model_shape_and_bypasses_queries(tmp_path, monkeypatch):
    from eval_suite.indexing import CachedMiniLM

    encoder = CachedMiniLM(tmp_path)
    calls = []

    def encode(texts):
        calls.append(texts)
        return np.ones((len(texts), encoder.dim), dtype=np.float32)

    monkeypatch.setattr(encoder, "_encode", encode)
    with closing(encoder.db):
        assert encoder.embed(["x", "x"]).shape == (2, 384)
        assert encoder.embed(["x"]).shape == (1, 384) and calls == [["x"]]
        encoder.db.execute("UPDATE vectors SET v=zeroblob(4096)")
        with pytest.raises(ValueError, match="cached"):
            encoder.embed(["x"])
        encoder.indexing = False
        assert encoder.embed(["x"]).shape == (1, 384) and calls == [["x"], ["x"]]


def test_blocked_turn_remains_fatal_except_for_canary_diagnostics(tmp_path, monkeypatch):
    import json
    from eval_suite.b0_deeptutor import IncompleteNativeTurn, NativeB0

    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, billing.CANARY_CAP)
    sampling = Sampling(model=MODEL)
    kb = NativeB0(tmp_path, "", sampling, lambda u: 0.0, 10, "", max_rounds=3)
    calls = []
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(
            ledger, wiring.PINS["dev"]["repo_id"], fake_provider(calls), canary=True
        )

        def blocked(*args, **kwargs):
            response = meter.create(**sampling.options())
            kb.meter.append(response.usage)
            kb.costs.append(meter.cost(response.usage))
            return dict(
                events=json.dumps(dict(type="result", metadata=dict(response="Still searching"))),
                hits=[],
                blocked_tool_calls=2,
            )

        monkeypatch.setattr(kb, "_invoke", blocked)
        with pytest.raises(IncompleteNativeTurn):
            wiring.invoke(meter, "answer", kb, NS(sampling=sampling, prompt="test"))
        result = wiring.invoke(
            meter, "answer", kb, NS(sampling=sampling, prompt="test"), key="B0", folder=tmp_path
        )
        assert result.text == "Still searching" and not result.abstained
        assert json.loads((tmp_path / "B0-answer-timing.json").read_text())["blocked"] == 2
        assert len(calls) == 2
