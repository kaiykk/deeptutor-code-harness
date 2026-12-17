"""Offline-only regression tests. No cloud client, external checkout or locked dataset."""

from contextlib import closing, nullcontext
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import pickle
from types import SimpleNamespace as NS
from unittest.mock import Mock

import numpy as np
import pytest

from code_harness.batch.budget import GlobalBudgetExceeded, RepoBudgetExceeded
from code_harness.batch.ledger import Ledger
from code_harness.embeddings import HashEmbedder
from code_harness.executor import ExecutionResult, RawCitation
from code_harness.graph import build_index
from code_harness.contracts import Usage
from eval_suite import billing, wiring
from eval_suite._native import local_search
from eval_suite.b0_deeptutor import NativeB0, native_b0
from eval_suite.evolution.proposer import HarnessPolicy
from eval_suite.indexing import MODEL, CachedMiniLM
from eval_suite.scoring.judges import JointVerdict, Sampling, single_call_judge
from eval_suite.tests.native_probe import reply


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


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(wiring, "ROOT", tmp_path)
    monkeypatch.setattr(wiring, "FULL", tmp_path / ".cache/stage3b")
    monkeypatch.setattr(wiring, "client", lambda: pytest.fail("unexpected provider"))
    monkeypatch.setattr(wiring.runner, "run_suite", Mock())

    def run(*args):
        monkeypatch.setattr("sys.argv", ["wiring", *args])
        mask = os.umask(0o077)
        try:
            wiring.main()
        finally:
            os.umask(mask)

    return run


def test_micro_reopens_sqlite_without_dispatch(cli):
    cli("--micro")
    proof = json.loads((wiring.FULL / "micro.json").read_text())
    assert proof["stop_reason"] == "BUDGET_EXCEEDED" and proof["cap"] == 0.0001
    assert proof["reserve"] == billing.RESERVE
    assert not proof["used"] and not proof["charges"] and not proof["dispatched"]
    assert not (wiring.FULL / "ledger.sqlite").exists()
    wiring.runner.run_suite.assert_not_called()
    with pytest.raises(ValueError, match="ledger exists"):
        cli("--micro")


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--stage3b-approved",),
        ("--max-cost-usd", "1"),
        ("--micro", "--max-cost-usd", "1"),
        ("--micro", "--stage3b-approved"),
        ("--stage3b", "--max-cost-usd", "1"),
        ("--stage3b-approved", "--max-cost-usd", "nan"),
        ("--stage3b-approved", "--max-cost-usd", "0"),
        ("--stage3b-approved", "--max-cost-usd", "5.01"),
    ],
)
def test_cli_requires_explicit_mode_and_budget(cli, args):
    with pytest.raises(SystemExit) as error:
        cli(*args)
    assert error.value.code == 2 and not wiring.FULL.exists()
    wiring.runner.run_suite.assert_not_called()


@pytest.mark.parametrize("cap", [0.25, 5.0])
def test_approved_run_starts_empty_and_never_resets_spend(cli, cap):
    args = ("--stage3b-approved", "--max-cost-usd", str(cap))
    assert not wiring.FULL.parent.exists()
    cli(*args)
    with closing(Ledger(wiring.FULL / "ledger.sqlite", readonly=True)) as ledger:
        summary = ledger.summary()
        assert summary.budget_cap_usd == cap and summary.budget_used_usd == 0
        assert {r.repo_id for r in summary.repos} == {p["repo_id"] for p in wiring.PINS.values()}
    with pytest.raises(ValueError, match="ledger exists"):
        cli(*args)
    wiring.runner.run_suite.assert_called_once_with(
        wiring.Factory(wiring.FULL), summary.run_id, directory=wiring.ROOT / "reports"
    )


@pytest.mark.parametrize("cap", [-1, 0, 5.000001, float("nan"), float("inf"), True])
def test_invalid_cap_fails_before_ledger(cli, cap):
    with pytest.raises(ValueError, match="cap"):
        wiring.run_full(cap)
    assert not wiring.FULL.exists()
    wiring.runner.run_suite.assert_not_called()


@pytest.mark.parametrize("extra", [
    (), ("--max-cost-usd", "3.5001"), ("--max-cost-usd", "0"),
    ("--max-cost-usd", "3.50", "--stage3b-approved"),
    ("--max-cost-usd", "3.50", "--resume-pilot"),
    ("--max-cost-usd", "3.50", "--resume-after-dev"),
])
def test_new_pilot_requires_own_approval_and_bounded_budget(cli, extra):
    with pytest.raises(SystemExit) as error:
        cli("--stage3p5-pilot-approved", *extra)
    assert error.value.code == 2 and not wiring.FULL.parent.exists()
    wiring.runner.run_suite.assert_not_called()


def test_new_pilot_uses_only_vectors_and_discloses_variance(cli):
    folder = wiring.ROOT / ".cache/stage3p5"
    for split in wiring.PINS:
        (folder / split).mkdir(parents=True)
        (folder / split / "embeddings-minilm-l12.sqlite").touch()
    args = ("--stage3p5-pilot-approved", "--max-cost-usd", "3.50")
    cli(*args)
    with closing(Ledger(folder / "ledger.sqlite", readonly=True)) as ledger:
        summary = ledger.summary()
        assert summary.budget_cap_usd == 3.5 and summary.budget_used_usd == 0
    assert not wiring.FULL.exists()
    with pytest.raises(ValueError, match="clean"):
        cli(*args)
    wiring.runner.run_suite.assert_called_once_with(
        wiring.Factory(folder), summary.run_id, directory=wiring.ROOT / "reports",
        enforce_std_cap=False,
    )


@pytest.mark.parametrize("stale", ["dev/index/bm25.json", "holdout/native", "ledger.sqlite"])
def test_new_pilot_refuses_dirty_cache_before_dispatch(cli, stale):
    folder = wiring.ROOT / ".cache/stage3p5"
    for split in wiring.PINS:
        (folder / split).mkdir(parents=True)
        (folder / split / "embeddings-minilm-l12.sqlite").touch()
    (folder / stale).parent.mkdir(parents=True, exist_ok=True)
    (folder / stale).touch()
    with pytest.raises(ValueError, match="clean"):
        cli("--stage3p5-pilot-approved", "--max-cost-usd", "3.50")
    wiring.runner.run_suite.assert_not_called()


def test_factory_is_spawn_safe_and_blocks_parent_before_setup(tmp_path, monkeypatch):
    factory = pickle.loads(pickle.dumps(wiring.Factory(tmp_path)))
    monkeypatch.setattr(wiring, "prepare_tree", lambda *_: pytest.fail("unexpected checkout"))
    with pytest.raises(PermissionError, match="blind child"), factory("holdout"):
        pass
    monkeypatch.setattr(wiring, "runtime", lambda *args: args)
    for split in ("dev", "holdout"):
        assert factory(split) == (tmp_path / split, tmp_path / "ledger.sqlite", split)


def test_shared_cap_across_split_meters(tmp_path):
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, billing.RESERVE)
    calls = []
    with closing(Ledger(path)) as ledger:

        def answer(split):
            meter = billing.Meter(ledger, wiring.PINS[split]["repo_id"], fake_provider(calls))
            meter.arm(split, "answer")
            meter.create(**Sampling(model=MODEL).options())

        answer("dev")
        with pytest.raises(GlobalBudgetExceeded):
            answer("holdout")
        assert len(calls) == 1
        assert ledger.db.execute("SELECT stop_reason FROM run").fetchone()[0] == "BUDGET_EXCEEDED"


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


def test_invoke_requires_settlement_and_never_retries_parse_errors(tmp_path):
    calls = []
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, 1)
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], fake_provider(calls))

        def broken():
            meter.create(**Sampling(model=MODEL).options())
            raise ValueError("invalid verdict")

        with pytest.raises(ValueError, match="invalid verdict"):
            wiring.invoke(meter, "judge", broken)
        with pytest.raises(RuntimeError, match="missing settlement"):
            wiring.invoke(meter, "judge", lambda: None)
        assert len(calls) == 1 and ledger.summary().budget_used_usd > 0
        assert not list(tmp_path.glob("*.json"))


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
        req = wiring.runner.Request("org/repo", "1" * 40, text, Sampling(), HarnessPolicy())
        return wiring.graph_answer(idx, root, NS(execute=execute), baseline, req)

    b1 = query("B1", "locator")
    assert calls[0][0].symbol == "locator" and not b1.graph.nodes and not b1.tools
    assert not b1.abstained and not b1.escalated and b1.route_type == "FAST_SINGLE_HOP"
    assert query("B2", "locator").claims[0].start_line == 1
    assert query("B2", "nonexistent").abstained and len(calls) == 3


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


@pytest.fixture
def native_source(tmp_path):
    directory = os.environ.get("LOCAL_EMBEDDING_DIR")
    if not directory:
        pytest.skip("requires the staged multilingual directory")
    root = tmp_path / "source"
    root.mkdir()
    (root / "double.py").write_text("def double(x): return x * 2\n")
    (root / "square.ts").write_text("export const square = (n: number) => n * n;\n")
    return root, Path(directory)


def test_native_reopen_uses_same_signature_and_one_call(tmp_path, native_source):
    root, directory = native_source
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
            root,
            ["double.py", "square.ts"],
            sampling,
            provider,
            directory,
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
                    HarnessPolicy(),
                )
            )
            assert kb.audit["retrieval_calls"] == 1 and result.contexts
            assert len(calls) == turn and result.text.startswith("Double")
            assert kb.audit["blocked_tool_calls"] == turn - 1
            assert "DSML" not in result.text and not result.tools


def test_b1_merge_inline_citations_for_scoring(monkeypatch):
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


def test_cache_rejects_wrong_model_shape_and_bypasses_queries(tmp_path, monkeypatch):
    encoder = CachedMiniLM(tmp_path)
    calls = []

    def encode(texts):
        calls.append(texts)
        return np.ones((len(texts), encoder.dim), dtype=np.float32)

    monkeypatch.setitem(encoder.__dict__, "_encode", encode)
    with closing(encoder.db):
        assert encoder.embed(["x", "x"]).shape == (2, 384)
        assert encoder.embed(["x"]).shape == (1, 384) and calls == [["x"]]
        encoder.db.execute("UPDATE vectors SET v=zeroblob(4096)")
        with pytest.raises(ValueError, match="cached"):
            encoder.embed(["x"])
        encoder.indexing = False
        assert encoder.embed(["x"]).shape == (1, 384) and calls == [["x"], ["x"]]


def test_dev_runtime_builds_graph_and_rechecks_pins(tmp_path, monkeypatch):
    from tokenizers import Tokenizer, models

    folder = tmp_path / "dev"
    root = folder / "snapshot"
    root.mkdir(parents=True)
    source = root / "a.py"
    source.write_text("def lookup(): return 3\n")
    pins = {source.name: sha256(source.read_bytes()).hexdigest()}
    Tokenizer(models.WordLevel({"?": 0}, unk_token="?")).save(str(folder / "tokenizer.json"))
    monkeypatch.setenv("LOCAL_EMBEDDING_DIR", str(folder))
    monkeypatch.setattr(
        CachedMiniLM,
        "_encode",
        lambda self, texts: np.ones((len(texts), self.dim), dtype=np.float32),
    )
    monkeypatch.setattr(wiring, "prepare_tree", lambda *_: (root, pins))
    monkeypatch.setattr(wiring, "client", lambda: nullcontext(fake_provider([])))
    monkeypatch.setattr(wiring, "single_call_judge", lambda call: call)
    native = Mock(return_value=nullcontext(NS()))
    monkeypatch.setattr(wiring, "native", native)
    billing.start_ledger(tmp_path / "ledger.sqlite", 1)
    factory = wiring.Factory(tmp_path)
    with factory("dev") as runtime:
        assert set(runtime.backends) == {"B0", "B1", "B2", "B3"}
        assert native.call_args.kwargs["max_rounds"] == 3
        assert not native.call_args.args[3].indexing
        pin = wiring.PINS["dev"]
        req = NS(repo_id=pin["repo_id"], commit_sha=pin["commit_sha"])
        claim = wiring.Evidence(file_path="a.py", start_line=1, end_line=1, symbol="lookup")
        assert runtime.verify(req, claim).symbol_hit
        req.commit_sha = "0" * 40
        with pytest.raises(ValueError, match="identity drift"):
            runtime.verify(req, claim)
    stats = json.loads((folder / "graph_stats.json").read_text())
    assert stats["chunks"] == stats["vectors"] == 1
    pins[source.name] = "0" * 64
    with pytest.raises(ValueError, match="scopes differ"), factory("dev"):
        pass


def test_native_propagates_injected_model_and_dimension(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("def run(): pass\n")
    encoder = HashEmbedder()
    payload = json.dumps(dict(loaded=["a.py"], bm25_available=True))
    run = Mock(return_value=NS(returncode=0, stderr="", stdout="NATIVE_RESULT=" + payload))
    monkeypatch.setattr("eval_suite.b0_deeptutor.subprocess.run", run)
    with native_b0(
        tmp_path,
        ["a.py"],
        Sampling(),
        NS(base_url=billing.ENDPOINT),
        None,
        None,
        embedder=encoder,
        home=tmp_path / "native",
    ) as kb:
        assert kb.embedder is encoder
        request = json.loads(run.call_args.kwargs["input"])
        assert request["embedding_model"] == encoder.model_id
        assert request["embedding_dim"] == encoder.dim


def test_blocked_turn_is_audited_and_scored(tmp_path, monkeypatch):
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, 1.0)
    sampling = Sampling(model=MODEL)
    kb = NativeB0(tmp_path, "", sampling, lambda u: 0.0, 10, "", max_rounds=3)
    calls = []
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], fake_provider(calls))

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
        answer = wiring.invoke(meter, "answer", kb, NS(sampling=sampling, prompt="test"))
        assert isinstance(answer, wiring.runner.Answer)
        assert answer.text == "Still searching" and not answer.abstained
        assert len(calls) == 1 and kb.audit["blocked_tool_calls"] == 2
        assert ledger.summary().budget_used_usd == pytest.approx(meter.record["cost_usd"])


def test_tool_only_turn_is_not_an_abstention():
    from dataclasses import make_dataclass
    from eval_suite._native import single_turn

    turn = make_dataclass("Turn", ["text", "visible_text", "tool_calls"])
    result = single_turn(turn("<｜｜DSML｜｜ calls></｜｜DSML｜｜ calls>", "", [{"name": "write"}]))
    assert result.text == result.visible_text == "[Blocked tool call with no answer]"
    assert not result.tool_calls


def test_rag_scope_and_other_tools():
    args = {"kb_name": "attached", "query": "scheduling"}
    assert local_search(dict(name="rag", arguments=json.dumps(args)), "attached")
    for name, value in [
        ("exec", args),
        ("rag", args | {"kb_name": "other"}),
        ("rag", args | {"source_path": "private"}),
        ("rag", args | {"query": ""}),
        ("rag", "{"),
    ]:
        assert not local_search(dict(name=name, arguments=value), "attached")


@pytest.mark.parametrize(("rounds", "refusal"), [(2, False), (2, True), (3, False)])
def test_native_tool_roundtrip_is_metered(tmp_path, native_source, rounds, refusal):
    root, directory = native_source
    calls = []

    def search(query):
        return (
            '<｜｜DSML｜｜ invoke name="rag">'
            f'<｜｜DSML｜｜ parameter name="query" string="true">{query}</｜｜DSML｜｜ parameter>'
            '<｜｜DSML｜｜ parameter name="kb_name" string="true">phase1a</｜｜DSML｜｜ parameter>'
            "</｜｜DSML｜｜ invoke>"
        )

    def create(**options):
        calls.append(options)
        frames = reply(**options)
        assert isinstance(frames, list)
        frame = frames[0]
        frame.usage.prompt_cache_hit_tokens = 0
        frame.usage.prompt_cache_miss_tokens = frame.usage.prompt_tokens
        if len(calls) < rounds:
            # Multiple tool calls in one response still authorize just one next generation.
            searches = search("double") if len(calls) == 1 else search("square")
            if rounds == 3 and len(calls) == 1:
                searches += "\n" + search("multiply input")
            frame.choices[
                0
            ].delta.content = (
                f"I will check.\n<｜｜DSML｜｜ calls>\n{searches}\n</｜｜DSML｜｜ calls>"
            )
        else:
            frame.created = 7200
            if refusal:
                frame.choices[0].delta.content = "ABSTAIN no evidence for the requested type."
        return frames

    provider = NS(chat=NS(completions=NS(create=create)))
    path = tmp_path / "mock.sqlite"
    billing.start_ledger(path, 1.0)
    sampling = Sampling(model=MODEL)
    with closing(Ledger(path)) as db:
        meter = billing.Meter(db, wiring.PINS["dev"]["repo_id"], provider)
        with native_b0(
            root,
            ["double.py", "square.ts"],
            sampling,
            meter,
            directory,
            meter.cost,
            home=tmp_path / "native",
            timeout=90,
            max_rounds=rounds,
        ) as kb:
            req = wiring.runner.Request(
                "org/repo", "1" * 40, "Explain double", sampling, HarnessPolicy()
            )
            assert kb.embedder.dim == 384
            answer = wiring.invoke(meter, "answer", kb, req)
            assert kb.audit["retrieval_calls"] == (4 if rounds == 3 else 2)
            assert kb.audit["blocked_tool_calls"] == 0
        assert "DSML" not in answer.text and answer.abstained == refusal
        assert ("ABSTAIN" if refusal else "Double the input") in answer.text
        assert len(calls) == rounds and "tools" not in calls[-1]
        assert calls[-1]["messages"][-1] == {
            "role": "user",
            "content": (
                "Retrieval tool budget is exhausted and no further tool calls are available. "
                "Answer the user's question directly now based solely on the retrieved "
                "knowledge-base excerpts, or start with ABSTAIN if the evidence is insufficient. "
                "Do not emit tool calls or further search plans."
            ),
        }
        for intermediate in calls[:-1]:
            assert calls[-1]["messages"][-1] not in intermediate["messages"]
            assert [t["function"]["name"] for t in intermediate["tools"]] == ["rag"]
        assert any(m["role"] == "tool" and "return x * 2" in str(m) for m in calls[1]["messages"])
        assert answer.usage[0].prompt_tokens == 20 * rounds
        assert answer.usage[0].completion_tokens == 3 * rounds
        assert answer.usage[0].cost_usd == pytest.approx(0.0000048 * (rounds - 1) + 0.0000096)
        assert db.summary().budget_used_usd == pytest.approx(answer.usage[0].cost_usd)
        assert (
            db.db.execute("SELECT count(*) FROM charges WHERE actual IS NOT NULL").fetchone()[0]
            == rounds
        )
        with pytest.raises(RuntimeError):
            meter.after_retrieval()


def test_second_round_reserves_again_and_cannot_reopen_a_denial(tmp_path):
    calls = []

    path = tmp_path / "mock.sqlite"
    billing.start_ledger(path, billing.RESERVE)
    with closing(Ledger(path)) as db:
        meter = billing.Meter(db, wiring.PINS["dev"]["repo_id"], fake_provider(calls))
        with pytest.raises(ValueError):
            meter.arm("bad", "judge", native_rounds=2)
        with pytest.raises(ValueError):
            meter.arm("bad", "answer", native_rounds=4)
        meter.arm("bounded", "answer", native_rounds=2)
        options = Sampling(model=MODEL).options()
        meter.create(**options)
        with pytest.raises(RuntimeError):
            meter.create(**options)
        meter.after_retrieval()
        with pytest.raises(RepoBudgetExceeded):
            meter.create(**options)
        with pytest.raises(RuntimeError):
            meter.after_retrieval()
        assert len(calls) == 1
        assert db.db.execute("SELECT stop_reason FROM run").fetchone()[0] == "BUDGET_EXCEEDED"


def test_gate_reasons_and_dev_only_private_draft(tmp_path):
    from code_harness.router import gate_generation
    from eval_suite.wiring import record_dev_draft

    root = tmp_path / "source"
    root.mkdir()
    (root / "service.py").write_text("def build_frame(): return 1")
    idx = build_index(root, "org/repo", "1" * 40, tmp_path / "idx", embedder=HashEmbedder())
    policy = wiring.RoutingPolicy()
    found = wiring.retrieve(idx, root, "build_frame", policy=policy)
    draft = ExecutionResult(
        answer="I found a frame.",
        citations=[],
        usage=[Usage(step="mock", prompt_tokens=2, completion_tokens=1, cost_usd=0, latency_ms=0)],
    )

    def checked(reason):
        audit = {}
        text, claims, usage = gate_generation(idx, root, found, policy, draft, diagnostics=audit)
        assert text.startswith("ABSTAIN") and not claims
        assert audit["decision"] == reason
        assert "0 invalid" not in text

    checked("missing_citations")
    draft.citations = [
        RawCitation(file_path="service.py", start_line=1, end_line=1, symbol="wrong")
    ]
    checked("invalid_citation")
    draft.citations[0].symbol = "build_frame"
    found.route_type = "CONFLICT_AUDIT"
    checked("missing_conflict_side")
    found.confidence = 0
    checked("insufficient_evidence")

    captured = []
    req = wiring.runner.Request(
        idx.repo_id, idx.commit_sha, "build_frame", Sampling(), HarnessPolicy()
    )
    draft.answer = "ABSTAIN cannot verify"
    draft.citations = []
    final = wiring.graph_answer(
        idx,
        root,
        NS(execute=lambda *a, **k: draft),
        "B2",
        req,
        record=lambda *a: captured.append(a),
    )
    assert final.abstained and captured[0][-1]["model_abstained"]
    assert captured[0][-1]["decision"] == "missing_citations"
    assert "cannot verify" not in final.text
    meter = NS(operation="sample")
    with pytest.raises(PermissionError):
        record_dev_draft(tmp_path, meter, "B2", req, draft, {})
    assert not (tmp_path / "drafts").exists()
    pin = wiring.PINS["dev"]
    req = NS(repo_id=pin["repo_id"], commit_sha=pin["commit_sha"], query="hidden input")
    record_dev_draft(tmp_path, meter, "B2", req, draft, captured[0][-1])
    out = tmp_path / "drafts/sample.json"
    assert json.loads(out.read_text())["draft"]["answer"] == draft.answer
    assert req.query not in out.read_text()
    draft.answer = "/" + "home/" + "private"
    record_dev_draft(tmp_path, meter, "B2", req, draft, {})
    assert json.loads(out.read_text())["draft"] is None


def test_batch_requires_settlement_and_shared_identity(tmp_path):
    path = tmp_path / "ledger.sqlite"
    run_id = billing.start_ledger(path, 4.94)
    factory = wiring.Factory(tmp_path)
    with closing(Ledger(path)) as db:
        for pin in wiring.PINS.values():
            rid = pin["repo_id"]
            for stage in ("CLONED", "INDEXED", "TASKS_READY"):
                db.update(rid, checkpoint=stage)
            meter = billing.Meter(db, rid, fake_provider([]))
            meter.arm("test", "answer")
            meter.create(**Sampling(model=MODEL).options())
        meter.guard.reserve(rid, "pending", billing.RESERVE)
        with pytest.raises(RuntimeError, match="unsettled"):
            factory.finish_batch()
        assert db.summary().counts.DONE == 0
        meter.guard.settle(rid, "pending", billing.Receipt(0.1, {"cost_usd": 0.1}))
    result = factory.finish_batch()
    assert result.counts.DONE == 2 and result.run_id == run_id
    assert result.budget_used_usd == pytest.approx(2 * 0.0001632 + 0.1)
    assert result.budget_cap_usd == 4.94


def test_resume_refuses_missing_incomplete_or_charged_blind_ledger(cli):
    args = ("--stage3b-approved", "--max-cost-usd", "4.94", "--resume-after-dev")
    with pytest.raises(ValueError, match="prior ledger"):
        cli(*args)
    path = wiring.FULL / "ledger.sqlite"
    billing.start_ledger(path, 4.94)
    with pytest.raises(ValueError, match="repository checkpoint"):
        cli(*args)
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["holdout"]["repo_id"], fake_provider([]))
        meter.arm("synthetic", "answer")
        meter.create(**Sampling(model=MODEL).options())
    with pytest.raises(ValueError, match="pre-blind ledger"):
        cli(*args)
    wiring.runner.run_suite.assert_not_called()


@pytest.mark.parametrize("valid_plan", [True, False])
def test_one_metered_plan_preserves_usage_on_invalid_json(tmp_path, valid_plan):
    from functools import partial

    calls = []
    provider = fake_provider(calls)
    original = provider.chat.completions.create

    def create(**options):
        result = original(**options)
        if len(calls) == 1:
            content = '{"terms":["frame","build","render"]}' if valid_plan else '{}'
        else:
            content = '{"answer":"ABSTAIN","citations":[]}'
        result.choices = [NS(message=NS(content=content))]
        return result

    provider.chat.completions.create = create
    root = tmp_path / "source"
    root.mkdir()
    (root / "render.py").write_text("def build_frame(): return 1")
    idx = build_index(root, "org/repo", "1" * 40, tmp_path / "idx", embedder=HashEmbedder())
    path = tmp_path / "ledger.sqlite"
    billing.start_ledger(path, 0.5)
    req = wiring.runner.Request(idx.repo_id, idx.commit_sha, "如何渲染", Sampling(), HarnessPolicy())
    with closing(Ledger(path)) as ledger:
        meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], provider)
        executor = wiring.DeepSeekApiExecutor(client=meter, model=MODEL, pricing=meter)
        answer = wiring.graph_answer(
            idx, root, executor, "B2", req,
            planner=partial(wiring.invoke, meter, "plan", executor.expand_query),
            generate=partial(wiring.invoke, meter, "answer", executor.execute),
        )
        roles = [json.loads(row[0])["role"] for row in ledger.db.execute("SELECT result FROM charges ORDER BY rowid")]
        assert roles == ["plan", "answer"] and len(calls) == 2
        assert calls[0]["max_tokens"] == 160 and calls[0]["seed"] == 42
        assert calls[0]["extra_body"] == {"thinking": {"type": "disabled"}}
        assert (calls[0]["temperature"], calls[0]["top_p"]) == (0, 1)
        assert sum(u.cost_usd for u in answer.usage) == pytest.approx(ledger.summary().budget_used_usd)
        assert sum(u.prompt_tokens for u in answer.usage) == 2000
        assert sum(u.step.startswith("expand_query") for u in answer.usage) == 1
        assert any("invalid_plan" in u.step for u in answer.usage) != valid_plan


def test_pause_hash_and_one_shot_guard(cli, monkeypatch):
    root = wiring.FULL
    root.mkdir(parents=True)
    ledger = root / "ledger.sqlite"
    billing.start_ledger(ledger, 4.94)
    path = root / "pause-checkpoint.json"
    path.write_text(json.dumps(dict(sha256={"ledger.sqlite": sha256(ledger.read_bytes()).hexdigest()})))
    with pytest.raises(ValueError, match="manifest"):
        wiring.verify_pause(root)
    monkeypatch.setattr(wiring, "PAUSE_SHA256", sha256(path.read_bytes()).hexdigest())
    assert wiring.verify_pause(root)["sha256"]
    with pytest.raises(ValueError, match="pre-blind"):
        wiring.resume_after_dev(4.94, repair=True)
    with closing(Ledger(ledger)) as db:
        db.update(wiring.PINS["holdout"]["repo_id"], checkpoint="CLONED")
    with pytest.raises(ValueError, match="asset"):
        wiring.verify_pause(root)
    wiring.runner.run_suite.assert_not_called()


@pytest.mark.parametrize("score,c4,passes", [(0.6, 1, False), (0.8, 0.3, False), (0.8, 1, True)])
def test_repaired_dev_gate_requires_gain_and_perfect_c4(score, c4, passes):
    def evaluation(value, negative):
        return wiring.runner.Evaluation(rows=[
            wiring.runner.Observation(
                sample_id=str(i), repeat=r, category="C4" if i < 3 else "C1",
                cost_usd=0, latency_ms=0, sample_score=negative if i < 3 else value,
            )
            for i in range(15) for r in (1, 2, 3)
        ])

    runs = {"B0": evaluation(0.6, 1), "B1": evaluation(0.5, 1), "B2": evaluation(score, c4)}
    assert wiring.dev_gate(runs)["passed"] is passes
    runs["B2"].rows.pop()
    with pytest.raises(ValueError):
        wiring.dev_gate(runs)


@pytest.mark.parametrize("noisy", [True, False])
def test_b2_retest_only_dispatches_new_cells_and_checks_variance(cli, monkeypatch, noisy):
    folder = wiring.FULL
    path = folder / "ledger.sqlite"
    run_id = billing.start_ledger(path, 4.94)
    (folder / "dev").mkdir()
    (folder / "dev-gate.json").write_text("previous")
    original = {b: wiring.runner.Evaluation() for b in ("B0", "B1", "B2")}
    for run in original.values():
        run.rows = [
            wiring.runner.Observation(
                sample_id=str(i), repeat=r, category="C4" if i < 3 else "C1",
                cost_usd=0, latency_ms=0, sample_score=1 if i < 3 else 0.5,
            )
            for r in (1, 2, 3) for i in range(15)
        ]

    def evaluate(runtime, items, name, policy, identity):
        assert name == "B2" and identity == run_id
        new = wiring.runner.Evaluation()
        with closing(Ledger(path)) as ledger:
            meter = billing.Meter(ledger, wiring.PINS["dev"]["repo_id"], fake_provider([]))
            for row in original[name].rows:
                score = 1 if row.category == "C4" else 0.8 - (0.2 if noisy and row.repeat == 1 else 0)
                new.rows.append(row.model_copy(update={"sample_score": score}))
                meter.arm(f"{row.sample_id}-{row.repeat}", "answer")
                meter.create(**Sampling(model=MODEL).options())
                new.dev.append(NS(trace=NS(usage=[NS(step="answer", cost_usd=meter.record["cost_usd"])])))
                if row.category != "C4":
                    meter.arm(f"judge-{row.sample_id}-{row.repeat}", "judge")
                    meter.create(**Sampling(model=MODEL).options())
        return new

    monkeypatch.setattr(wiring.runner, "evaluate", evaluate)
    factory = Mock(folder=folder, return_value=nullcontext(NS()))
    wiring.repair_dev(factory, (), run_id, original, set(), retest_b2=True)
    factory.assert_called_once_with("dev")
    assert (folder / "dev-gate.json").read_text() == "previous"
    result = json.loads((folder / "dev-retest-gate.json").read_text())
    assert result["passed"] is not noisy and result["b2_c4"] == 1
    if noisy:
        assert result["metrics"]["B2"]["std"] > 0.03
        wiring.runner.run_suite.assert_not_called()
    else:
        wiring.runner.run_suite.assert_called_once()
        selected = wiring.runner.run_suite.call_args.kwargs["completed_dev"]
        assert selected["B0"] is original["B0"] and selected["B1"] is original["B1"]
        assert selected["B2"] is not original["B2"]
    with pytest.raises(ValueError, match="already attempted"):
        wiring.verify_repair(folder)


def test_b2_retest_requires_pinned_inputs_and_exclusive_approval(cli):
    args = ("--stage3b-approved", "--max-cost-usd", "4.94", "--retest-b2")
    with pytest.raises(SystemExit):
        cli(*args)
    with pytest.raises(SystemExit):
        cli(*args, "--resume-after-dev", "--repair-dev")
    billing.start_ledger(wiring.FULL / "ledger.sqlite", 4.94)
    (wiring.FULL / "dev-gate.json").write_text("{}")
    with pytest.raises(ValueError, match="changed Dev checkpoint"):
        cli(*args, "--resume-after-dev")
    wiring.runner.run_suite.assert_not_called()


def test_resume_cloned_runtime_advances_only_after_ingestion(cli, monkeypatch):
    folder = wiring.FULL
    path = folder / "ledger.sqlite"
    billing.start_ledger(path, 4.94)
    rid = wiring.PINS["dev"]["repo_id"]
    with closing(Ledger(path)) as ledger:
        ledger.update(rid, checkpoint="CLONED")
    monkeypatch.setattr(wiring, "prepare_tree", lambda *_: (folder, {}))
    monkeypatch.setattr(wiring, "CachedMiniLM", lambda *_: NS(db=Mock()))
    monkeypatch.setattr(wiring, "client", lambda: nullcontext(fake_provider([])))
    monkeypatch.setattr(wiring, "graph_index", lambda *_: NS())
    monkeypatch.setattr(wiring, "native", lambda *a, **k: nullcontext(NS()))
    with wiring.runtime(folder, path, "dev"):
        with closing(Ledger(path, readonly=True)) as ledger:
            assert ledger.get(rid)["checkpoint"] == "TASKS_READY"


def test_pilot_rejects_other_checkpoints_and_changed_receipts(cli, monkeypatch):
    args = ("--stage3b-approved", "--max-cost-usd", "4.94", "--resume-pilot")
    with pytest.raises(SystemExit):
        cli("--micro", "--resume-pilot")
    with pytest.raises(SystemExit):
        cli(*args, "--resume-after-dev")
    with pytest.raises(ValueError, match="original pilot"):
        cli(*args)
    path = wiring.FULL / "ledger.sqlite"
    billing.start_ledger(path, 4.94)
    with pytest.raises(ValueError, match="original pilot"):
        wiring.resume_pilot(5)
    with pytest.raises(ValueError, match="checkpoint"):
        cli(*args)
    with closing(Ledger(path)) as ledger, ledger.transaction() as db:
        db.execute("UPDATE run SET resume_count=3, used=0.389308650")
    monkeypatch.setattr(wiring, "_pilot_digest", lambda *_: "changed")
    with pytest.raises(ValueError, match="digest"):
        cli(*args)
    monkeypatch.setattr(wiring, "_pilot_digest", lambda *_: wiring.PILOT_SHA256)
    with pytest.raises(ValueError, match="repository"):
        cli(*args)
    with closing(Ledger(path, readonly=True)) as ledger:
        assert ledger.summary().resume_count == 3
    wiring.runner.run_suite.assert_not_called()
