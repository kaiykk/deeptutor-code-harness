"""Read-only Dev retrieval check. No generation, judge, ledger, clone or indexing path."""

import json

from code_harness.embeddings import BgeM3Embedder
from code_harness.graph import load_index
from code_harness.graph.files import read_source
from code_harness.router import retrieve, sufficient
from .indexing import CANARY
from .wiring import HarnessPolicy, canary_items, policy_for


def visible_hit(item, gold):
    if item.file_path != gold.file_path:
        return False
    start = max(item.start_line, gold.start_line)
    end = min(item.end_line, gold.end_line)
    if end < start:
        return False
    lines = item.excerpt.splitlines()[start - item.start_line : end - item.start_line + 1]
    return any(gold.symbol in line for line in lines)


def inspect_cell(index, root, question, baseline, previous, policy):
    if baseline not in ("B1", "B2") or question.split != "dev":
        raise PermissionError("Only B1/B2 Dev retrieval is supported")
    if (question.repo_id, question.commit_sha) != (index.repo_id, index.commit_sha):
        raise ValueError("index identity drift")
    # Neither labels nor the old retrieval participate in ranking.
    found = retrieve(index, root, question.query, baseline=baseline, policy=policy)
    gold = question.gold_evidence
    prior = sum(
        any(g.file_path == path and g.symbol in text for path, text in previous["retrieved"])
        for g in gold
    )
    # Count only evidence that reaches the generator. A graph node may cover
    # hundreds of lines even though its excerpt was clipped to the first 40.
    positions = [
        next(
            (rank for rank, item in enumerate(found.evidence, 1) if visible_hit(item, g)),
            None,
        )
        for g in gold
    ]
    steps = sum(u.step.startswith("L3 ") for u in found.usage)
    if steps > policy.max_tool_steps or len(found.graph.nodes) > policy.deep_k:
        raise ValueError("retrieval budget exceeded")
    return dict(
        id=question.id,
        baseline=baseline,
        route=found.route_type,
        escalated=found.escalated,
        confidence=round(found.confidence, 4),
        l3_steps=steps,
        evidence_count=len(found.evidence),
        gold_count=len(gold),
        prior_path_symbol_hits=prior,
        current_span_symbol_hits=sum(x is not None for x in positions),
        evidence_positions=positions,
        evidence_gate=sufficient(found, policy) if baseline == "B2" else None,
    )


def inspect_canary():
    questions = canary_items()
    first = questions[0]
    pin = json.loads((CANARY / "filter.json").read_text())
    root = CANARY / "snapshot"
    model = CANARY / "m3"
    index = load_index(
        CANARY / "index",
        first.repo_id,
        first.commit_sha,
        embedder=BgeM3Embedder(model if model.is_dir() else None),
    )
    if (
        (pin["repo_id"], pin["commit_sha"]) != (index.repo_id, index.commit_sha)
        or len(index.graph.pins) != pin["filtered_files"]
        or any(read_source(root, name, index.graph.pins) is None for name in index.graph.pins)
    ):
        raise ValueError("pinned snapshot changed")
    policy = policy_for(HarnessPolicy())
    rows = []
    for q in questions:
        for b in ("B1", "B2"):
            trace = json.loads((CANARY / f"{b}-{q.id}-trace.json").read_text())
            if (
                trace["baseline"],
                trace["repo_id"],
                trace["commit_sha"],
                trace["sample_id"],
                trace["query"],
            ) != (b, q.repo_id, q.commit_sha, q.id, q.query):
                raise ValueError("historical trace identity drift")
            previous = json.loads((CANARY / f"{b}-{q.id}-answer.json").read_text())
            rows.append(inspect_cell(index, root, q, b, previous, policy))
    return dict(mode="offline_retrieval_only", commit_sha=index.commit_sha, rows=rows)


if __name__ == "__main__":
    print(json.dumps(inspect_canary(), indent=2))
