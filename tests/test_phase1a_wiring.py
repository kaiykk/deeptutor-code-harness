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


def test_two_roles_one_ledger_and_one_request_per_slot(tmp_path):
    calls = []
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, 0.5)
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], fake_provider(calls))
        for role in ("answer", "judge"):
            meter.arm(role, role)
            meter.create(**Sampling(model=MODEL).options(), stream=role == "answer", tools=["tool"])
            assert meter.record["model"] == MODEL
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
        assert ledger.db.execute("select stop_reason from run").fetchone()[0] == "RECONCILE_UNSETTLED"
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
            root, "org/repo", "1" * 40, tmp_path / folder, embedder=HashEmbedder(), length_key=length_key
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
                Usage(step="test", prompt_tokens=1, completion_tokens=2, cost_usd=0.0, latency_ms=1.0)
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
    assert [q.id for q in wiring.canary_items()] == ["df-c1-001", "df-c2-001", "df-c3-001", "df-c4-001"]
    assert wiring.BASELINES == ("B0", "B1", "B2")
    monkeypatch.setattr("sys.argv", ["wiring", "--canary", "--max-cost-usd", "5"])
    with pytest.raises(SystemExit):
        wiring.main()
    with pytest.raises(ValueError):
        wiring.runner.evaluate(None, [], "B3", None, phase="canary", repeats=1)


def test_forecast_includes_an_extra_blind_anchor():
    from eval_suite.canary_summary import forecast

    rows = [
        dict(baseline=b, category=c, cost_usd=1.0, wall_s=5.0, peak_no_cache_usd=2.0)
        for b in wiring.BASELINES
        for c in ("C1", "C2", "C3", "C4")
    ]
    estimate = forecast(rows, 10)
    assert estimate["answers"] == estimate["costs_usd"]["total"] == 675
    assert estimate["judges"] == 540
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

    if not os.environ.get("BGE_M3_DIR"):
        pytest.skip("requires the staged M3 directory")
    (tmp_path / "double.py").write_text("def double(x): return x * 2\n")
    (tmp_path / "square.ts").write_text("export const square = (n: number) => n * n;\n")
    calls = []

    def create(**options):
        calls.append(True)
        return reply(**options)

    provider = NS(base_url=billing.ENDPOINT, chat=NS(completions=NS(create=create)))
    sampling = Sampling(model=MODEL)
    for turn in (1, 2):
        with native_b0(
            tmp_path,
            ["double.py", "square.ts"],
            sampling,
            provider,
            Path(os.environ["BGE_M3_DIR"]),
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
