"""Deterministic callbacks only. Nothing here publishes to reports/."""

from contextlib import closing, contextmanager
from dataclasses import replace
import json
import multiprocessing
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest

from code_harness.contracts import (
    Citation,
    EvalSummary,
    EvolutionHistory,
    GraphSubgraph,
    TraceRecord,
    Usage,
)
from eval_suite.b0_deeptutor import parse_claims, parse_events, stage_snapshot
from eval_suite.datasets.validate_dataset import PINS, load_dev
from eval_suite.evolution.blind_lock import HoldoutMetrics, evaluate_holdout_blind
from eval_suite.evolution.gate import decide
from eval_suite.evolution.proposer import HarnessPolicy, propose
from eval_suite.evolution.taxonomy import CODES, DevEvidence, classify
from eval_suite.runner import Answer, Request, Runtime, evaluate, run_suite, write_reports
from eval_suite.scoring import Observation, aggregate, paired, sample_score
from eval_suite.scoring.judges import Judgment, Sampling


@pytest.mark.parametrize("category", ["C1", "C2", "C3"])
def test_continuous(category):
    params = dict(
        abstained=False,
        fabricated_citations=1,
        gold_evidence_node_recall=0.3,
        citation_valid_ratio=0.5,
        key_point_coverage=0.6,
        ragas_faithfulness=0.8,
    )
    score = sample_score(category, **params)
    assert score.sample_score == pytest.approx(0.35 * 0.3 + 0.25 * 0.5 + 0.25 * 0.6 + 0.15 * 0.8)
    assert not score.violation
    for invalid in (-0.001, 1.1, float("nan"), True):
        with pytest.raises(ValueError):
            sample_score(category, **(params | {"ragas_faithfulness": invalid}))


@pytest.mark.parametrize(
    "abstained,fakes,want", [(True, 0, 1), (True, 1, 0.3), (False, 0, 0), (False, 2, 0)]
)
def test_c4(abstained, fakes, want):
    score = sample_score("C4", abstained=abstained, fabricated_citations=fakes)
    assert score.sample_score == want
    assert score.hard_hallucinations == score.c4_false_answers == int(not abstained)
    assert score.violation == (None if abstained else "HARD_HALLUCINATION")


def test_paired_by_sample_not_repetition():
    def observations(offsets):
        return [
            Observation(
                sample_id=str(j),
                repeat=i,
                category="C1",
                sample_score=x + d,
                cost_usd=i * 0.1,
                latency_ms=i * 10,
            )
            for i, x in enumerate((0.4, 0.5, 0.6), 1)
            for j, d in enumerate(offsets)
        ]

    rows = observations([0.1, 0, -0.1])
    metric = aggregate(rows, observations([0, 0, 0]), "B2")
    assert metric.mean == metric.pareto.quality == 0.5
    assert metric.std == pytest.approx(0.1) and metric.repeats == 3
    assert metric.pareto.cost_usd == pytest.approx(0.2)
    assert metric.pareto.p95_latency_ms == 30
    assert metric.paired.model_dump() == dict(against="B2", win=1, tie=1, loss=1)
    for invalid in (rows[:-1], rows + rows[:1], []):
        with pytest.raises(ValueError):
            aggregate(invalid)
    with pytest.raises(ValueError):
        paired({"a": 1}, {"b": 1}, "B0")


def metrics(**delta):
    return HoldoutMetrics(
        **(
            dict(
                holdout_composite_mean=0.6,
                holdout_composite_std=0.01,
                holdout_hard_hallucinations=1,
                holdout_c4_false_answers=1,
                avg_cost_usd=0.1,
                p95_latency_ms=100,
                category_means=dict.fromkeys(("C1", "C2", "C3", "C4"), 0.6),
            )
            | delta
        )
    )


CURRENT = {str(i): 0.5 for i in range(15)}
CANDIDATE = dict.fromkeys(CURRENT, 0.54)


@pytest.mark.parametrize(
    "change",
    [
        {"holdout_composite_mean": 0.594999},
        {"holdout_hard_hallucinations": 2},
        {"holdout_c4_false_answers": 2},
    ],
)
def test_overfit(change):
    assert decide(CURRENT, CANDIDATE, metrics(), metrics(**change)) == "REJECTED_OVERFIT"
    assert decide(CURRENT, CURRENT, metrics(), metrics(**change)) == "REJECTED_GUARDRAIL"


@pytest.mark.parametrize("change", [{"avg_cost_usd": 0.115001}, {"p95_latency_ms": 115.001}])
def test_cost_latency(change):
    assert decide(CURRENT, CANDIDATE, metrics(), metrics(**change)) == "REJECTED_GUARDRAIL"


def test_gate_exact_boundaries():
    boundary = metrics(holdout_composite_mean=0.595, avg_cost_usd=0.115, p95_latency_ms=115)
    assert decide(CURRENT, CANDIDATE, metrics(), boundary) == "PROMOTED"
    assert decide(CURRENT, CANDIDATE | {"1": 0.53999}, metrics(), boundary) == "REJECTED_GUARDRAIL"
    candidate = dict.fromkeys(CURRENT, 0.7) | {"0": 0.349, "1": 0.35}
    assert decide(CURRENT, candidate, metrics(), boundary) == "PROMOTED"
    candidate["1"] = 0.3499
    assert decide(CURRENT, candidate, metrics(), boundary) == "REJECTED_GUARDRAIL"
    with pytest.raises(ValueError):
        decide(CURRENT, {"1": 0.5}, metrics(), boundary)


USAGE = Usage(step="offline", prompt_tokens=2, completion_tokens=1, cost_usd=0.1, latency_ms=10)


def evidence(index=0, **updates):
    q = load_dev()[index]
    data = dict(
        mode="real",
        is_contract_preview=False,
        trace_id="one",
        run_id="test",
        sample_id=q.id,
        repo_id=q.repo_id,
        commit_sha=q.commit_sha,
        split="dev",
        category=q.kind,
        baseline="B2",
        query=q.query,
        answer="example",
        route_type=q.expected_route,
        executor="deepseek_api",
        escalated=False,
        passed=False,
        graph=GraphSubgraph(nodes=[], edges=[]),
        citations=[],
        usage=[USAGE],
        sample_score=0.4,
    )
    return DevEvidence(TraceRecord(**(data | updates)), recall=0.5, abstained=False)


def test_all_rules_and_judge_fallback():
    signals = [
        evidence(4, route_type="FAST_SINGLE_HOP"),
        evidence(0, route_type="DEEP_MULTI_HOP"),
        evidence(4),
        replace(evidence(), wrong_symbol=True),
        replace(evidence(), invalid_citations=1),
        evidence(12),
    ]
    assert tuple(map(classify, signals)) == CODES
    assert classify(replace(evidence(), abstained=True)) == CODES[-1]
    assert classify(evidence(), lambda _: CODES[3]) == CODES[3]
    assert classify(signals[0], lambda _: "bad") == CODES[0]
    with pytest.raises(ValueError):
        classify(evidence(), lambda _: "other")
    policy = HarnessPolicy()
    proposal, counts, _ = propose(policy, signals, 1)
    assert sum(counts.model_dump().values()) == 6
    assert proposal.policy.version == 1 and policy.version == 0
    diff = json.loads(proposal.config_diff)
    assert diff["before"] == policy.model_dump(mode="json")
    assert diff["after"]["fast_min_confidence"] > policy.fast_min_confidence
    assert "example" not in proposal.config_diff


@pytest.mark.parametrize(
    "data",
    [
        {"split": "holdout"},
        {"sample_id": "dh-c2-001"},
        {"query": "foreign"},
        {"repo_id": PINS["holdout"]["repo_id"]},
        {"commit_sha": PINS["holdout"]["commit_sha"]},
    ],
)
def test_dev_identity_before_tagger_or_proposal(data):
    def trap(_):
        pytest.fail("tagger must not see foreign data")

    with pytest.raises(ValueError, match="locked Dev"):
        propose(HarnessPolicy(), [evidence(**data)], 1, tagger=trap)


@contextmanager
def offline(split):
    if split == "holdout":
        assert multiprocessing.parent_process() is not None

    def backend(request):
        assert isinstance(request, Request) and request.sampling == Sampling()
        assert not hasattr(request, "gold_evidence") and "ABSTAIN" in request.prompt
        return Answer("local test", False, "FAST_SINGLE_HOP", [USAGE])

    def judge(q, answer):
        assert q.split == split and q.kind != "C4"
        return Judgment(key_point_coverage=0.5, ragas_faithfulness=0.5)

    yield Runtime(dict.fromkeys(("B0", "B1", "B2", "B3"), backend), None, judge)


@contextmanager
def broken(split):
    def explode(request):
        print("private details")
        raise RuntimeError(request.query)

    yield Runtime({"B2": explode}, None, None)


def test_opaque_boundary(capfd):
    result = evaluate_holdout_blind(offline, "B2", HarnessPolicy())
    assert set(result.model_dump()) == {
        "holdout_composite_mean",
        "holdout_composite_std",
        "category_means",
        "holdout_hard_hallucinations",
        "holdout_c4_false_answers",
        "avg_cost_usd",
        "p95_latency_ms",
    }
    assert result.holdout_hard_hallucinations == result.holdout_c4_false_answers == 9
    assert result.category_means["C4"] == 0
    assert result.holdout_composite_mean == pytest.approx(0.16)
    with pytest.raises(RuntimeError, match="^BLIND_INTERNAL_ERROR$") as err:
        evaluate_holdout_blind(broken, "B2", HarnessPolicy())
    assert err.value.__context__ is None
    assert "private details" not in str(capfd.readouterr())


def test_real_contract_outputs_in_temporary_directory(tmp_path, monkeypatch):
    import eval_suite.runner as runner

    seen = []

    def spy(current, dev, *args, **kwargs):
        assert all(e.trace.split == "dev" and e.trace.repo_id == PINS["dev"]["repo_id"] for e in dev)
        seen.append(len(dev))
        return propose(current, dev, *args, **kwargs)

    monkeypatch.setattr(runner, "propose", spy)
    summary, history = run_suite(offline, "offline", tmp_path)
    assert seen == [45, 45, 45]
    assert len(summary.groups) == 10
    for group in summary.groups:
        assert group.B2.paired.against == "B0" and group.B3.paired.against == "B2"
        assert group.B2.paired.tie == {"C1": 4, "C2": 5, "C3": 3, "C4": 3, "ALL": 15}[group.category]
    assert len(history.rounds) == len(history.proposals) == 3
    assert len({p.config_diff for p in history.proposals}) == 3
    assert all(p.status == "REJECTED_GUARDRAIL" and json.loads(p.config_diff) for p in history.proposals)
    validator = Draft202012Validator(json.loads(Path("contracts/schemas.json").read_text()))
    traces = []
    for name, model in (
        ("summary.json", EvalSummary),
        ("evolution.json", EvolutionHistory),
        ("traces.jsonl", TraceRecord),
    ):
        text = (tmp_path / name).read_text()
        assert "FIXTURE_" not in text
        for line in text.splitlines():
            data = json.loads(line)
            validator.validate(data)
            obj = model.model_validate(data)
            assert obj.mode == "real" and obj.is_contract_preview is False
            if model is TraceRecord:
                assert obj.split == "dev" and obj.repo_id == PINS["dev"]["repo_id"]
                traces.append(obj)
    assert len(traces) == 7 * 45
    assert {c.trace_id for c in history.cases} <= {t.trace_id for t in traces if not t.passed}
    before = (tmp_path / "traces.jsonl").read_bytes()
    traces[0].split = "holdout"
    with pytest.raises(ValueError):
        write_reports(tmp_path, summary, traces, history)
    assert before == (tmp_path / "traces.jsonl").read_bytes()


def test_native_chat_is_not_retrieval(tmp_path):
    with pytest.raises(RuntimeError):
        parse_events('{"type":"sources","metadata":{"answer":"retrieval only"}}')
    answer, tools = parse_events(
        '{"type":"tool_call","metadata":{"tool":"rag"}}\n'
        '{"type":"result","metadata":{"response":"foo.py:L1-L2#foo"}}'
    )
    claims, bad = parse_claims(answer + " missing.py:L10-L11")
    assert tools == ("rag",) and claims[0].symbol == "foo" and bad == 1
    src = tmp_path / "source"
    src.mkdir()
    (src / "foo.py").write_text("hello")
    assert stage_snapshot(src.resolve(), ["foo.py"], tmp_path / "raw") == {"foo.py"}
    assert (tmp_path / "raw/foo.py").read_text() == "hello"
    for name in ("../other.py", ".hidden", "config/item.json", "build/output.js"):
        with pytest.raises(ValueError):
            stage_snapshot(src, [name], tmp_path / "raw")


def test_shared_verifier_inputs_and_node_recall():
    q = load_dev()[4]
    gold = q.gold_evidence[0]

    def backend(req):
        return Answer(
            "example",
            False,
            q.expected_route,
            [USAGE],
            claims=(gold,),
            retrieved=((gold.file_path, gold.symbol),),
        )

    def verify(req, claim):
        return Citation(
            **claim.model_dump(),
            repo_id=req.repo_id,
            commit_sha=req.commit_sha,
            path_exists=True,
            lines_valid=True,
            symbol_hit=True,
            excerpt="x",
            excerpt_hash="0" * 64,
        )

    runtime = Runtime(
        {"B1": backend}, verify, lambda *args: Judgment(key_point_coverage=1, ragas_faithfulness=1)
    )
    result = evaluate(runtime, [q], "B1", HarnessPolicy(), "local")
    assert result.dev[0].recall == 0.5
    assert result.rows[0].sample_score == pytest.approx(0.825)


def test_pinned_verifier_limits_and_namespace(tmp_path, monkeypatch):
    from hashlib import sha256
    from eval_suite.scoring import verifier

    q = load_dev()[0]
    claim = q.gold_evidence[0].model_copy(update={"start_line": 1, "end_line": 1, "symbol": "target"})
    req = Request(q.repo_id, q.commit_sha, q.query, Sampling(), HarnessPolicy())
    monkeypatch.setattr(verifier.subprocess, "check_output", lambda *a, **k: q.commit_sha)
    monkeypatch.setattr(
        verifier.subprocess,
        "run",
        lambda *a, **k: verifier.subprocess.CompletedProcess(a, 0, b"line\ntarget\n"),
    )
    verify = verifier.pinned_verifier("dev", tmp_path, [claim.file_path])
    citation = verify(req, claim)
    assert citation.symbol_hit and citation.excerpt_hash == sha256(b"line").hexdigest()
    assert not verify(req, claim.model_copy(update={"end_line": 3})).lines_valid
    assert not verify(req, claim.model_copy(update={"file_path": "foreign.py"})).path_exists
    with pytest.raises(ValueError, match="namespace"):
        verify(replace(req, commit_sha="0" * 40), claim)


def test_accept_only_promoted_policy(monkeypatch):
    import eval_suite.evolution.gate as gate
    import eval_suite.runner as runner

    after = iter([metrics(), metrics(holdout_composite_mean=0.58), metrics(avg_cost_usd=0.2)])
    monkeypatch.setattr(runner, "evaluate_holdout_blind", lambda *a, **kw: metrics())
    monkeypatch.setattr(gate, "evaluate_holdout_blind", lambda *a, **kw: next(after))

    def respond(request):
        return Answer(str(request.policy.version), False, "FAST_SINGLE_HOP", [USAGE])

    def judge(q, answer):
        return Judgment(key_point_coverage=int(answer.text) / 3, ragas_faithfulness=0.5)

    rt = Runtime({"B2": respond, "B3": respond}, None, judge)
    items = load_dev()
    initial = evaluate(rt, items, "B2", HarnessPolicy(), "unit")
    policy, history, _ = runner._evolve(rt, None, items, initial, "unit")
    assert [p.status for p in history.proposals] == ["PROMOTED", "REJECTED_OVERFIT", "REJECTED_GUARDRAIL"]
    assert policy.version == 1
    assert json.loads(history.proposals[-1].config_diff)["before"] == policy.model_dump(mode="json")


def test_direct_holdout_in_parent_rejected():
    from eval_suite.evolution.gate import _blind_run

    with pytest.raises(PermissionError):
        _blind_run("metrics", offline, "B2", HarnessPolicy())


def test_four_reports_with_offline_dev_and_aggregate_stub(tmp_path, monkeypatch):
    import eval_suite.runner as runner
    import eval_suite.evolution.gate as gate
    from eval_suite import billing, wiring
    from code_harness.contracts import BatchSummary
    from code_harness.batch.ledger import Ledger

    run_id = billing.start_ledger(tmp_path / "ledger.sqlite", 4.94)
    with closing(Ledger(tmp_path / "ledger.sqlite")) as ledger:
        batch = ledger.summary()
    monkeypatch.setattr(offline, "finish_batch", lambda: batch, raising=False)
    monkeypatch.setattr(runner, "evaluate_holdout_blind", lambda *a, **kw: metrics())
    monkeypatch.setattr(gate, "evaluate_holdout_blind", lambda *a, **kw: metrics())
    monkeypatch.setattr(runner, "_isolated", lambda *a, **kw: [])
    monkeypatch.setattr(offline, "checkpoint_gate", wiring.Factory(tmp_path).checkpoint_gate,
                        raising=False)
    out = tmp_path / "out"
    summary, history = run_suite(offline, run_id, out)
    assert summary.run_id == history.run_id == run_id
    assert len(list(tmp_path.glob("gate-*.json"))) == 3
    assert {p.name for p in out.iterdir()} == {
        "traces.jsonl", "summary.json", "evolution.json", "batch.json"
    }
    assert BatchSummary.model_validate_json((out / "batch.json").read_bytes()) == batch


def _synthetic_failure(pipe, operation, args):
    # Executed in a fresh spawn. Replace the reader before invoking the real child.
    import eval_suite.evolution.blind_lock as lock
    import eval_suite.evolution.gate as gate
    from code_harness.batch.budget import GlobalBudgetExceeded, RepoBudgetExceeded
    from eval_suite.scoring.judges import JudgeParseError

    def fail(operation, kind):
        sentinel = "PRIVATE_SENTINEL: sensitive/sample.py"
        print(sentinel)
        if kind == "validation":
            return metrics(holdout_composite_std=sentinel)
        error = {
            "std": lock.StdExceeded, "global": GlobalBudgetExceeded,
            "repo": RepoBudgetExceeded, "judge": JudgeParseError, "other": RuntimeError,
        }[kind]
        raise error(sentinel)

    gate._blind_run = fail
    lock._child(pipe, operation, args)


@pytest.mark.parametrize("kind,code", [
    ("std", "BLIND_STD_EXCEEDED"),
    ("global", "BLIND_BUDGET_EXCEEDED"),
    ("repo", "BLIND_BUDGET_EXCEEDED"),
    ("judge", "BLIND_JUDGE_PARSE_ERROR"),
    ("validation", "BLIND_VALIDATION_ERROR"),
    ("other", "BLIND_INTERNAL_ERROR"),
])
def test_synthetic_blind_errors(monkeypatch, capfd, kind, code):
    import eval_suite.evolution.blind_lock as lock

    assert len(lock.BlindError) == 5
    assert json.loads(lock._ERROR_FRAMES[lock.BlindError(code)]) == {"error_code": code}
    monkeypatch.setattr(lock, "_child", _synthetic_failure)
    with pytest.raises(RuntimeError) as caught:
        lock._isolated("metrics", kind, timeout=30)
    assert caught.value.args == (code,)
    assert caught.value.__context__ is caught.value.__cause__ is None
    assert "PRIVATE_SENTINEL" not in str(capfd.readouterr())


def _untrusted_frame(pipe, op, args):
    pipe.send_bytes(b'{"error_code":"BLIND_STD_EXCEEDED","text":"PRIVATE_SENTINEL"}')
    pipe.close()


def test_unknown_frame_is_opaque(monkeypatch):
    import eval_suite.evolution.blind_lock as lock

    monkeypatch.setattr(lock, "_child", _untrusted_frame)
    with pytest.raises(RuntimeError, match="^BLIND_INTERNAL_ERROR$") as caught:
        lock._isolated("metrics", timeout=30)
    assert caught.value.__context__ is None


def test_variance_exception_is_explicit_and_does_not_change_gate():
    from eval_suite.evolution.blind_lock import StdExceeded
    from eval_suite.evolution.gate import check_std

    assert not check_std(0.03)
    with pytest.raises(StdExceeded):
        check_std(0.030001)
    with pytest.raises(ValueError):
        check_std(0.031, enforce_std_cap=None)
    assert check_std(0.030001, enforce_std_cap=False)
    noisy = metrics(holdout_composite_std=0.04, holdout_composite_mean=0.59)
    assert decide(CURRENT, CANDIDATE, metrics(), noisy) == "REJECTED_OVERFIT"
    with pytest.raises(ValueError):
        metrics(holdout_composite_std=float("nan"))
    with pytest.raises(ValueError):
        metrics(category_means={"C1": 0.3})


def test_pilot_reuses_dev_and_records_each_aggregate(tmp_path, monkeypatch):
    import eval_suite.evolution.gate as gate
    import eval_suite.runner as runner
    from eval_suite.wiring import Factory

    with offline("dev") as rt:
        saved = {b: evaluate(rt, load_dev(), b, HarnessPolicy(), "pilot") for b in ("B0", "B1", "B2")}
    calls = []

    def blind(factory, name, policy, *, enforce_std_cap):
        assert enforce_std_cap is False
        calls.append(name)
        return metrics(holdout_composite_std=0.04)

    original = runner.evaluate

    def only_b3(rt, items, baseline, *args):
        assert baseline == "B3"
        return original(rt, items, baseline, *args)

    monkeypatch.setattr(runner, "evaluate", only_b3)
    monkeypatch.setattr(runner, "evaluate_holdout_blind", blind)
    monkeypatch.setattr(gate, "evaluate_holdout_blind", blind)
    monkeypatch.setattr(runner, "_isolated", lambda *a, **kw: [])
    monkeypatch.setattr(offline, "checkpoint_metric", Factory(tmp_path).checkpoint_metric, raising=False)
    run_suite(offline, "pilot", tmp_path / "out", completed_dev=saved, enforce_std_cap=False)
    assert calls == ["B2", "B3", "B3", "B3"]
    files = list(tmp_path.glob("metric-*.json"))
    assert len(files) == 11
    for path in files:
        metric = json.loads(path.read_text())
        assert metric["pilot_variance_warning"] == (metric["split"] == "holdout")


@pytest.mark.parametrize("base,limit", [(0, 0.0003), (0.00023, 0.00053), (0.002, 0.0023), (0.1, 0.115)])
def test_cost_cushion_exact_decimal_boundaries(base, limit):
    before = metrics(avg_cost_usd=base)
    assert decide(CURRENT, CANDIDATE, before, metrics(avg_cost_usd=limit)) == "PROMOTED"
    above = metrics(avg_cost_usd=limit + 1e-9)
    assert decide(CURRENT, CANDIDATE, before, above) == "REJECTED_GUARDRAIL"
    slow = metrics(avg_cost_usd=limit, p95_latency_ms=115.001)
    assert decide(CURRENT, CANDIDATE, before, slow) == "REJECTED_GUARDRAIL"


def test_structured_policy_defaults_bounds_and_wiring():
    from eval_suite.wiring import policy_for

    policy = HarnessPolicy()
    assert (policy.graph_hops, policy.evidence_threshold, policy.deep_k, policy.max_tool_steps) == (
        2,
        0.45,
        12,
        3,
    )
    assert policy_for(policy).max_hops == 2
    for field, low, high in (
        ("graph_hops", 1, 3),
        ("evidence_threshold", 0.30, 0.70),
        ("deep_k", 8, 20),
        ("max_tool_steps", 1, 5),
    ):
        for v in (low, high):
            value = HarnessPolicy(**{field: v})
            assert HarnessPolicy.model_validate_json(value.model_dump_json()) == value
            assert getattr(policy_for(value), "max_hops" if field == "graph_hops" else field) == v
        for v in (low - 1, high + 1):
            with pytest.raises(ValueError):
                HarnessPolicy(**{field: v})


def test_dev_failures_change_live_retrieval_parameters():
    from eval_suite.wiring import policy_for

    for signal, expected in [
        (evidence(4, route_type="FAST_SINGLE_HOP"), dict(min_confidence=0.75, max_tool_steps=4)),
        (
            evidence(0, route_type="DEEP_MULTI_HOP"),
            dict(min_confidence=0.65, prefer_exact_symbol=True),
        ),
        (evidence(4), dict(max_hops=3, deep_k=16)),
        (replace(evidence(), abstained=True), dict(evidence_threshold=0.40, max_tool_steps=4)),
    ]:
        current = HarnessPolicy()
        for round_number in range(1, 4):
            candidate, _, _ = propose(current, [signal], round_number)
            live = policy_for(candidate.policy)
            assert candidate.policy.sop[-1] in live.sop_hints
            assert json.loads(candidate.config_diff)["after"] == candidate.policy.model_dump(
                mode="json"
            )
            if round_number == 1:
                assert {k: getattr(live, k) for k in expected} == expected
            current = candidate.policy
