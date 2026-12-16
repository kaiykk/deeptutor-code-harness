"""Phase 1A orchestration. Importing this module never starts an experiment."""

from collections.abc import Callable
from dataclasses import dataclass, field
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator

from code_harness.contracts import (
    BatchSummary,
    Citation,
    EvalSummary,
    EvolutionHistory,
    FailureCase,
    GraphSubgraph,
    Round,
    Slice,
    TraceRecord,
    Usage,
)
from .datasets.validate_dataset import Evidence, ROOT, load_dev
from .evolution.blind_lock import _isolated, evaluate_holdout_blind, require_blind, require_dev
from .evolution.gate import check_std, gate_candidate
from .evolution.proposer import HarnessPolicy, propose
from .evolution.taxonomy import DevEvidence, classify
from .scoring import REPEATS, Observation, aggregate, sample_means, sample_score
from .scoring.judges import Judgment, Sampling

REAL = dict(mode="real", is_contract_preview=False)


@dataclass(frozen=True)
class Request:
    repo_id: str
    commit_sha: str
    query: str
    sampling: Sampling
    policy: HarnessPolicy

    @property
    def prompt(self):
        return (
            self.query + "\n请根据仓库证据回答。每条结论附相对路径与行号，"
            "格式为 path/to/file:L10-L15#symbol。证据不足时以 ABSTAIN 开头并说明检索范围。"
        )


@dataclass
class Answer:
    text: str
    abstained: bool
    route_type: str
    usage: list[Usage]
    graph: GraphSubgraph = field(default_factory=lambda: GraphSubgraph(nodes=[], edges=[]))
    claims: tuple[Evidence, ...] = ()
    contexts: tuple[str, ...] = ()
    retrieved: tuple[tuple[str, str], ...] = ()  # native file / retrieved text (no invented graph)
    tools: tuple[str, ...] = ()
    expected_tools: tuple[str, ...] | None = None
    escalated: bool = False
    wrong_symbol: bool = False
    malformed_citations: int = 0


@dataclass
class Runtime:
    backends: dict[str, Callable[[Request], Answer]]
    verify: Callable[[Request, Evidence], Citation]
    judge: Callable[..., Judgment]
    sampling: Sampling = Sampling()
    tagger: Callable | None = None
    checkpoint: Callable | None = None


@dataclass
class Evaluation:
    rows: list[Observation] = field(default_factory=list)
    dev: list[DevEvidence] = field(default_factory=list)


def _hit(gold, answer):
    return any(
        n.file_path == gold.file_path
        and n.start_line <= gold.end_line
        and gold.start_line <= n.end_line
        and n.symbol == gold.symbol
        for n in answer.graph.nodes
    ) or any(path == gold.file_path and gold.symbol in text for path, text in answer.retrieved)


def _score(runtime, req, q, answer):
    citations = []
    for claim in answer.claims:
        citation = runtime.verify(req, claim)
        if (
            citation.repo_id != req.repo_id
            or citation.commit_sha != req.commit_sha
            or any(getattr(citation, k) != v for k, v in claim.model_dump().items())
        ):
            raise ValueError("verifier scope mismatch")
        citations.append(citation)
    valid = sum(c.path_exists and c.lines_valid and c.symbol_hit for c in citations)
    total = len(citations) + answer.malformed_citations
    failed = total - valid
    recall = sum(_hit(e, answer) for e in q.gold_evidence) / max(1, len(q.gold_evidence))
    terms = {}
    if not q.should_abstain:
        judgment = runtime.judge(q, answer)
        terms = dict(
            gold_evidence_node_recall=recall,
            citation_valid_ratio=valid / max(1, total),
            key_point_coverage=judgment.key_point_coverage,
            ragas_faithfulness=judgment.ragas_faithfulness,
        )
    score = sample_score(q.kind, abstained=answer.abstained, fabricated_citations=failed, **terms)
    return score, citations, recall, failed


def evaluate(runtime, items, baseline, policy, run_id="blind", phase="final"):
    items = tuple(items)
    if any(q.split != "dev" for q in items):
        require_blind()
    result = Evaluation()
    for repeat in range(1, REPEATS + 1):
        for q in items:
            req = Request(q.repo_id, q.commit_sha, q.query, runtime.sampling, policy)
            answer = runtime.backends[baseline](req)
            if not answer.usage or not answer.text.strip() or answer.malformed_citations < 0:
                raise ValueError("incomplete backend response")
            score, citations, recall, failed = _score(runtime, req, q, answer)
            result.rows.append(
                Observation(
                    **score.model_dump(),
                    sample_id=q.id,
                    category=q.kind,
                    repeat=repeat,
                    cost_usd=sum(u.cost_usd for u in answer.usage),
                    latency_ms=sum(u.latency_ms for u in answer.usage),
                )
            )
            if q.split == "dev":
                # UI pass badge is diagnostic only. Promotion uses continuous scores.
                trace = TraceRecord(
                    **REAL,
                    trace_id=f"{run_id}-{phase}-{baseline}-{q.id}-{repeat}",
                    run_id=run_id,
                    sample_id=q.id,
                    repo_id=q.repo_id,
                    commit_sha=q.commit_sha,
                    split=q.split,
                    category=q.kind,
                    baseline=baseline,
                    query=q.query,
                    answer=answer.text,
                    route_type=answer.route_type,
                    executor="deepseek_api",
                    escalated=answer.escalated,
                    passed=not failed
                    and q.should_abstain == answer.abstained
                    and score.sample_score >= 0.7,
                    graph=answer.graph,
                    citations=citations,
                    usage=answer.usage,
                    sample_score=score.sample_score,
                )
                evidence = DevEvidence(trace, recall, answer.abstained, answer.wrong_symbol, failed)
                if classify(evidence):
                    trace.passed = False
                result.dev.append(evidence)
                if runtime.checkpoint:
                    runtime.checkpoint(evidence, result.rows[-1])
    return result


def slices(item, matrix):
    groups = []
    for category in ("ALL", "C1", "C2", "C3", "C4"):
        rows = {
            name: [r for r in data if category == "ALL" or r.category == category]
            for name, data in matrix.items()
        }
        metrics = {"B0": aggregate(rows["B0"])}
        for name in ("B1", "B2", "B3"):
            against = "B2" if name == "B3" else "B0"
            metrics[name] = aggregate(rows[name], rows[against], against).model_dump()
        groups.append(Slice(repo_id=item.repo_id, split=item.split, category=category, **metrics))
    return groups


def _record_metric(factory, phase, split, name, metric, enforce_std_cap):
    if split == "holdout" and phase != "final":
        value, std = metric.holdout_composite_mean, metric.holdout_composite_std
    else:
        value, std = metric.mean, metric.std
    # B1 is descriptive only under ADR-002. Preserve the strict core checks.
    warning = check_std(std, enforce_std_cap=enforce_std_cap) if name != "B1" else std > 0.03
    if hasattr(factory, "checkpoint_metric"):
        factory.checkpoint_metric(phase, split, name, value, std, warning)


def _evolve(runtime, factory, items, initial, run_id, *, enforce_std_cap: bool = True):
    policy = HarnessPolicy()
    active = initial
    before = evaluate_holdout_blind(factory, "B2", policy, enforce_std_cap=enforce_std_cap)
    _record_metric(factory, "anchor", "holdout", "B2", before, enforce_std_cap)
    rounds, proposals, cases, traces = [], [], {}, []
    tried = []
    alternatives = {}
    for number in range(1, 4):
        candidate, failures, tagged = propose(policy, active.dev, number, runtime.tagger, tried=tried)
        action = candidate.policy.sop[-1]
        tried.append(action)
        trial = evaluate(runtime, items, "B3", candidate.policy, run_id, f"trial{number}")
        trial_metric = aggregate(trial.rows)
        _record_metric(factory, f"trial{number}", "dev", "B3", trial_metric, enforce_std_cap)
        traces.extend(e.trace for e in trial.dev)
        current, proposed = sample_means(active.rows), sample_means(trial.rows)
        record, after = gate_candidate(
            factory, candidate, current, proposed, before, enforce_std_cap=enforce_std_cap
        )
        _record_metric(factory, f"trial{number}", "holdout", "B3", after, enforce_std_cap)
        if hasattr(factory, "checkpoint_gate"):
            factory.checkpoint_gate(record, before, after)
        proposals.append(record)
        rounds.append(
            Round(
                round=number,
                dev_mean=trial_metric.mean,
                holdout_mean=after.holdout_composite_mean,
                failures=failures,
            )
        )
        cause = json.loads(record.config_diff)["cause"]
        selected = False
        for trace, code in tagged:
            key = trace.sample_id
            if code == cause and not trace.passed and key not in cases:
                story = FailureCase(
                    trace_id=trace.trace_id,
                    cause=code,
                    action=action,
                    rerun_result=f"{current[key]:.6f} → {proposed[key]:.6f} ({record.status})",
                )
                if not selected:
                    cases[key] = story
                    selected = True
                else:
                    alternatives.setdefault(key, story)
        if record.status == "PROMOTED":
            active, policy, before = trial, candidate.policy, after
    for key, story in alternatives.items():
        if len(cases) < 3:
            cases.setdefault(key, story)
    if len(cases) < 3:
        raise ValueError("three distinct observed Dev failures required for EvolutionHistory")
    history = EvolutionHistory(
        **REAL, run_id=run_id, rounds=rounds, proposals=proposals, cases=list(cases.values())
    )
    return policy, history, traces


def run_suite(
    factory, run_id: str, directory=Path("reports"), *, completed_dev=None, enforce_std_cap: bool = True
):
    """factory(split) must create a fresh context-managed Runtime in each process."""
    items = load_dev()
    policies = {name: HarnessPolicy() for name in ("B0", "B1", "B2")}
    with factory("dev") as runtime:
        runs = completed_dev
        if runs is None:
            runs = {k: evaluate(runtime, items, k, v, run_id) for k, v in policies.items()}
        for name in ("B0", "B1", "B2"):
            _record_metric(factory, "final", "dev", name, aggregate(runs[name].rows), enforce_std_cap)
        policies["B3"], history, traces = _evolve(
            runtime, factory, items, runs["B2"], run_id, enforce_std_cap=enforce_std_cap
        )
        runs["B3"] = evaluate(runtime, items, "B3", policies["B3"], run_id)
        _record_metric(factory, "final", "dev", "B3", aggregate(runs["B3"].rows), enforce_std_cap)
    traces.extend(e.trace for run in runs.values() for e in run.dev)
    groups = slices(items[0], {k: v.rows for k, v in runs.items()})
    groups.extend(_isolated("summary", factory, None, policies, timeout=28800))
    for group in groups:
        if group.category == "ALL" and group.split == "holdout":
            for name in policies:
                _record_metric(factory, "final", "holdout", name, getattr(group, name), enforce_std_cap)
    summary = EvalSummary(**REAL, run_id=run_id, groups=groups)
    batch = factory.finish_batch() if hasattr(factory, "finish_batch") else None
    write_reports(directory, summary, traces, history, batch)
    return summary, history


def write_reports(
    directory: Path,
    summary: EvalSummary,
    traces: list[TraceRecord],
    history: EvolutionHistory,
    batch: BatchSummary | None = None,
):
    """Validate the whole generation before replacing any file."""
    validator = Draft202012Validator(json.loads((ROOT / "contracts/schemas.json").read_text()))
    outputs = {"traces.jsonl": traces, "evolution.json": [history]}
    if batch is not None:
        outputs["batch.json"] = [batch]
    outputs["summary.json"] = [summary]
    for obj in (item for records in outputs.values() for item in records):
        data = obj.model_dump()
        type(obj).model_validate(data)
        validator.validate(data)
        if obj.mode != "real" or obj.is_contract_preview or obj.run_id != summary.run_id:
            raise ValueError("mixed reports")
    for t in traces:
        require_dev(t)
    if len({t.trace_id for t in traces}) != len(traces):
        raise ValueError("duplicate trace")
    if not {c.trace_id for c in history.cases} <= {t.trace_id for t in traces if not t.passed}:
        raise ValueError("missing Dev failure traces")
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as tmp:
        for name, records in outputs.items():
            (Path(tmp) / name).write_text("".join(r.model_dump_json() + "\n" for r in records))
        for name in outputs:
            (Path(tmp) / name).replace(directory / name)
