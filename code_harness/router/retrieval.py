"""Bounded graph search and verifiable retrieval logs for B1, B2 and B3."""

import re
from collections import Counter
from pathlib import Path
from time import perf_counter

from pydantic import BaseModel

from code_harness.contracts import GraphSubgraph, Usage
from code_harness.executor import Evidence
from code_harness.graph import GraphIndex
from code_harness.graph.files import DOCS, read_source
from code_harness.graph.store import terms

from .policy import HarnessPolicy, Intent, classify_query
from .tools import grep_symbol, read_file_range


def measured(step, start):
    return Usage(
        step=step,
        prompt_tokens=0,
        completion_tokens=0,
        cost_usd=0.0,
        latency_ms=(perf_counter() - start) * 1000,
    )


class Retrieval(BaseModel):
    intent: Intent
    route_type: str
    escalated: bool = False
    confidence: float = 0
    evidence: list[Evidence] = []
    graph: GraphSubgraph
    usage: list[Usage] = []


STOP = set(
    """where what when why who how which show me please find locate implementation
define defined function class symbol method file code repository feature support supports
the a an it to is are does do in of on and or for from this that can you by trace call calls
chain workflow flow across with through documentation readme docs conflict vs between""".split()
)


def _focus(query):
    quoted = re.findall(r"[`]([^`]+)[`]", query)
    words = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", query)
    explicit = [w for w in words if "_" in w or re.search("[a-z][A-Z]", w)]
    called = re.findall(r"([a-zA-Z_]\w*)\s*\(", query, re.ASCII)
    features = re.findall(
        r"(?:\bsupports?\b|支持)\s+(?:the\s+)?([a-zA-Z_][a-zA-Z0-9_]*)", query, re.I
    )
    required = list(dict.fromkeys(quoted + called + explicit + features))
    keywords = [w for w in words if w.lower() not in STOP and len(w) > 1]
    return required, keywords


def _strength(query, evidence, exact):
    if not evidence:
        return 0.0
    required, words = _focus(query)
    text = "\n".join(e.excerpt for e in evidence)
    available = set(terms(text))
    if any(
        not re.search(
            r"(?<!\w)" + re.escape(name.removesuffix("()")) + r"(?!\w)", text, re.I | re.ASCII
        )
        for name in required
    ):
        return 0.0
    wanted = set(w.lower() for w in words) or set(terms(query)) - STOP
    overlap = len(wanted & available) / max(1, len(wanted))
    if exact and (not wanted or overlap > 0.5):
        return 0.95
    return 0.8 * overlap


def _expand(index, seed_ids, policy):
    selected = dict.fromkeys(seed_ids)
    frontier = list(selected)
    counts = Counter()
    priority = {
        "DOC_MENTIONS": 1,
        "DIRECT_CALLS": 1,
        "INHERITS": 1,
        "IMPORTS": 0.5,
        "DEFINES": 0.3,
        "EXPORTS": 0.3,
    }
    for _ in range(policy.max_hops):
        candidates = []
        for node_id in frontier:
            for other, edge in index.adjacent[node_id]:
                if other in selected:
                    continue
                weight = priority.get(edge.kind, 0)
                if edge.confidence < 1:
                    weight = (
                        policy.event_weight
                        if edge.kind == "REGISTRY_EVENT_LINK"
                        else policy.import_weight
                    )
                if weight > 0:
                    candidates.append((weight, other, edge))
        frontier = []
        for _, other, edge in sorted(candidates, key=lambda c: -c[0]):
            if len(selected) >= policy.deep_k:
                break
            if other not in selected:
                selected[other] = None
                frontier.append(other)
                counts["L1" if edge.confidence == 1 else "L2"] += 1
    edges = [
        edge
        for edge in index.graph.edges
        if edge.source_id in selected and edge.target_id in selected
    ]
    return GraphSubgraph(nodes=[index.graph.nodes[key] for key in selected], edges=edges), counts


def _excerpt(root, node, pins):
    source = read_source(root, node.file_path, pins)
    if not source:
        return None
    lines = source.splitlines()[node.start_line - 1 : min(node.end_line, node.start_line + 39)]
    excerpt = "\n".join(lines)[:1600]
    if not excerpt.strip():
        return None
    return Evidence(
        file_path=node.file_path,
        symbol=node.symbol,
        start_line=node.start_line,
        end_line=node.start_line + excerpt.count("\n"),
        excerpt=excerpt,
    )


def _dynamic(index, root, query, result, policy):
    if not policy.max_tool_steps:
        return
    required, keywords = _focus(query)
    seen = "\n".join(e.excerpt for e in result.evidence)
    missing = [w for w in required if w not in seen]
    options = missing or required or keywords or [query]
    pattern = options[0]
    start = perf_counter()
    hits = grep_symbol(root, pattern, pins=index.graph.pins)
    result.usage.append(measured(f"L3 grep_symbol {pattern!r} hits={len(hits)}", start))

    # Prefer previously unseen call sites over re-reading a seed definition.
    def covered(pair):
        path, line = pair
        return any(
            e.file_path == path and e.start_line <= line <= e.end_line for e in result.evidence
        )

    for path, line in sorted(hits, key=covered)[: policy.max_tool_steps - 1]:
        start = perf_counter()
        first = max(1, line - 3)
        excerpt = read_file_range(root, path, first, line + 5, pins=index.graph.pins)
        added = bool(excerpt and pattern in excerpt and not covered((path, line)))
        if added:
            result.evidence.append(
                Evidence(
                    file_path=path,
                    start_line=first,
                    end_line=first + excerpt.count("\n"),
                    symbol=pattern,
                    excerpt=excerpt,
                )
            )
        result.usage.append(
            measured(f"L3 read_file_range {path}:{first}-{line + 5} added={int(added)}", start)
        )


def retrieve(
    index: GraphIndex,
    repo_root: Path,
    query: str,
    *,
    policy: HarnessPolicy | None = None,
    baseline: str = "B2",
) -> Retrieval:
    if not query.strip() or baseline not in {"B1", "B2", "B3"}:
        raise ValueError("Expected non-empty query and B1/B2/B3 baseline")
    root = Path(repo_root)
    policy = policy or HarnessPolicy()
    start = perf_counter()
    hybrid_only = baseline == "B1"
    intent = (
        Intent(route_type="FAST_SINGLE_HOP", confidence=1, rationale="fixed B1 hybrid")
        if hybrid_only
        else classify_query(query)
    )
    result = Retrieval(
        intent=intent, route_type=intent.route_type, graph=GraphSubgraph(nodes=[], edges=[])
    )
    result.usage.append(
        measured(
            f"route {policy.version} {intent.route_type} {intent.confidence} {intent.rationale}",
            start,
        )
    )
    if result.route_type == "OUT_OF_SCOPE":
        return result

    start = perf_counter()
    hits = index.search(query, policy.fast_k, exact=True)
    for hit in hits:
        if item := _excerpt(root, hit.node, index.graph.pins):
            result.evidence.append(item)
    exact = any(h.exact for h in hits)
    if policy.prefer_exact_symbol and not hybrid_only and sum(h.exact for h in hits) == 1:
        # A promoted policy may stop after a unique direct match. Never skip the evidence gate.
        if result.route_type == "FAST_SINGLE_HOP" and _strength(query, result.evidence, exact) >= policy.evidence_threshold:
            result.graph.nodes = [index.graph.nodes[i] for i in dict.fromkeys(h.node.node_id for h in hits)]
            result.confidence = _strength(query, result.evidence, exact)
            result.usage.append(measured("hybrid unique exact", start))
            return result
    result.confidence = _strength(query, result.evidence, exact)
    result.usage.append(
        measured(f"hybrid hits={len(hits)} confidence={result.confidence:.3f}", start)
    )
    if hybrid_only:
        return result
    if result.route_type == "FAST_SINGLE_HOP" and result.confidence < policy.min_confidence:
        result.route_type = "DEEP_MULTI_HOP"
        result.escalated = True
    seeds = list(dict.fromkeys(h.node.node_id for h in hits))
    if result.route_type == "FAST_SINGLE_HOP":
        result.graph.nodes = [index.graph.nodes[i] for i in seeds]
        return result

    start = perf_counter()
    result.graph, counts = _expand(index, seeds, policy)
    for node in result.graph.nodes[len(seeds) :]:
        if item := _excerpt(root, node, index.graph.pins):
            if item not in result.evidence:
                result.evidence.append(item)
    result.usage.append(measured(f"expand L1={counts['L1']} L2={counts['L2']}", start))
    if (
        not result.graph.edges
        or result.escalated
        or result.confidence < policy.min_confidence
        or any(
            not any(e.source_id == n.node_id for e in result.graph.edges)
            for n in result.graph.nodes
        )
    ):
        _dynamic(index, root, query, result, policy)
    result.confidence = _strength(query, result.evidence, exact)
    if result.route_type == "CONFLICT_AUDIT":
        if {Path(e.file_path).suffix.lower() in DOCS for e in result.evidence} != {True, False}:
            result.confidence = 0
    return result
