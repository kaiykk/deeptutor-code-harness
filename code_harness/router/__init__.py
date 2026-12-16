"""B1 fixed hybrid, B2 adaptive and B3 policy-driven query entry point."""

from pathlib import Path
from time import perf_counter
from uuid import uuid4

from code_harness.contracts import TraceRecord
from code_harness.executor import DeepSeekApiExecutor, QueryExecutor
from code_harness.graph import GraphIndex
from code_harness.graph.files import DOCS
from code_harness.verifier import append_trace, inline_references_valid, verify_citation

from .policy import HarnessPolicy, classify_query
from .retrieval import Retrieval, measured, retrieve
from .tools import grep_symbol, read_file_range

__all__ = [
    "HarnessPolicy",
    "Retrieval",
    "append_trace",
    "classify_query",
    "grep_symbol",
    "read_file_range",
    "retrieve",
    "run_query",
]


def sufficient(found, policy):
    return bool(
        found.evidence and found.confidence > 0 and found.confidence >= policy.evidence_threshold
    )


def gate_generation(index, repo_root, found, policy, generated, *, diagnostics=None):
    """Validate a draft against the exact retrieved scope, including the abstention gate."""
    usage = []
    ranges = ", ".join(dict.fromkeys(e.file_path for e in found.evidence))
    abstain = "ABSTAIN — insufficient verified evidence. Searched: " + (
        ranges or "no matching files"
    )
    answer = abstain
    citations = []
    decision = "insufficient_evidence"
    invalid = 0
    if generated is not None:
        usage.extend(generated.usage)
    if generated is not None and sufficient(found, policy):
        start = perf_counter()
        fatal = False
        for claim in generated.citations:
            checked = verify_citation(
                repo_root, index.repo_id, index.commit_sha, claim, pins=index.graph.pins
            )
            if not checked or not checked.path_exists or not checked.lines_valid:
                fatal = True
                continue
            spans = [e for e in found.evidence if e.file_path == claim.file_path]
            if checked.symbol_hit and any(
                e.start_line <= claim.start_line and e.end_line >= claim.end_line for e in spans
            ):
                citations.append(checked)
            elif not any(
                e.start_line <= claim.end_line
                and claim.start_line <= e.end_line
                and e.start_line - 5 <= claim.start_line
                and claim.end_line <= e.end_line + 5
                for e in spans
            ):
                # Never accept an unrelated span, even in a real pinned file.
                fatal = True
        invalid = len(generated.citations) - len(citations)
        if not inline_references_valid(generated.answer, citations):
            fatal = True
            invalid += 1
        conflict = found.route_type == "CONFLICT_AUDIT"
        both = {Path(c.file_path).suffix.lower() in DOCS for c in citations} == {
            True,
            False,
        }
        if fatal or (invalid and not citations):
            decision = "invalid_citation"
        elif not generated.answer.strip():
            decision = "empty_draft"
        elif not citations:
            decision = "missing_citations"
        elif conflict and not both:
            decision = "missing_conflict_side"
        else:
            decision = "accepted"
            answer = generated.answer.strip()
        if decision != "accepted":
            # A mixed answer cannot be safely split into supported claims.
            citations = []
            answer = abstain + f". Citation gate: {decision}."
        usage.append(measured(f"verify decision={decision} invalid={invalid}", start))
    else:
        usage.append(measured("abstain:insufficient_evidence", perf_counter()))
    if diagnostics is not None:
        diagnostics.update(decision=decision, invalid_citations=invalid)
    return answer, citations, usage


def run_query(
    index: GraphIndex,
    repo_root: Path,
    query: str,
    *,
    executor: QueryExecutor | None = None,
    policy: HarnessPolicy | None = None,
    baseline: str = "B2",
    split: str = "dev",
    category: str | None = None,
    run_id: str = "interactive",
    sample_id: str | None = None,
    planner=None,
) -> TraceRecord:
    """Return an unjudged trace. Stage 2C must set passed/sample_score before reporting."""
    policy = policy or HarnessPolicy()
    executor = executor or DeepSeekApiExecutor()
    found = retrieve(index, repo_root, query, policy=policy, baseline=baseline, planner=planner)
    usage = found.usage
    generated = None
    if sufficient(found, policy):
        generated = executor.execute(query, found.evidence, hints=policy.sop_hints)
    answer, citations, generation_usage = gate_generation(
        index, repo_root, found, policy, generated
    )
    usage.extend(generation_usage)
    categories = {
        "FAST_SINGLE_HOP": "C1",
        "DEEP_MULTI_HOP": "C2",
        "CONFLICT_AUDIT": "C3",
        "OUT_OF_SCOPE": "C4",
    }
    return TraceRecord(
        mode="real",
        is_contract_preview=False,
        trace_id=uuid4().hex,
        run_id=run_id,
        sample_id=sample_id or uuid4().hex,
        repo_id=index.repo_id,
        commit_sha=index.commit_sha,
        split=split,
        category=category or categories[found.route_type],
        baseline=baseline,
        query=query,
        answer=answer,
        route_type=found.route_type,
        executor=executor.name,
        escalated=found.escalated,
        graph=found.graph,
        citations=citations,
        usage=usage,
        passed=False,
        sample_score=0.0,
    )
