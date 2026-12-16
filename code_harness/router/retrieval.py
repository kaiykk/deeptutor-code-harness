"""Bounded graph search and verifiable retrieval logs for B1, B2 and B3."""

import re
from collections import Counter
from pathlib import Path
from time import perf_counter

from pydantic import BaseModel

from code_harness.contracts import GraphSubgraph, Usage
from code_harness.executor import Evidence
from code_harness.graph import GraphIndex
from code_harness.graph.files import DOCS, LANGUAGES, read_source
from code_harness.graph.store import asks_for_tests, is_test_path, terms

from .policy import HarnessPolicy, Intent, classify_query
from .tools import focused_window, grep_symbol, read_file_range, source_links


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


LOW_PRIORITY = {"task", "config", "configuration", "default", "settings"}
TOKEN = r"[a-zA-Z_][a-zA-Z0-9_]*(?:[-.][a-zA-Z0-9_]+)*"
CJK = re.compile(r"[\u4e00-\u9fff]")


def _focus(query):
    quoted = re.findall(r"\x60([^\x60]+)\x60", query)
    words = re.findall(TOKEN, query)
    explicit = [w for w in words if "_" in w or "-" in w or re.search("[a-z][A-Z]", w)]
    called = re.findall(r"(" + TOKEN + r")\s*\(", query)
    features = re.findall(r"(?:\bsupports?\b|支持)\s*(?:the\s+)?(" + TOKEN + ")", query, re.I)
    required = list(
        dict.fromkeys(w.removesuffix("()") for w in quoted + called + explicit + features)
    )
    keywords = dict.fromkeys(w for w in words if w.lower() not in STOP and len(w) > 1)
    return required, sorted(keywords, key=lambda w: w.lower() in LOW_PRIORITY)


def _strength(query, evidence, unique, cosine=0.0, expansion=()):
    if not evidence:
        return 0.0
    required, words = _focus(query)
    text = "\n".join(e.excerpt for e in evidence)
    available = set(terms(text))
    available.update(w.lower() for w in re.findall(TOKEN, text))
    if any(
        not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I | re.ASCII)
        for name in required
    ):
        return 0.0
    wanted = {w.lower() for w in words}
    chinese = {w for w in terms(query) if len(w) == 2 and CJK.match(w)}
    if not CJK.search(query) and not expansion:
        wanted = wanted or set(terms(query)) - STOP
        overlap = len(wanted & available) / max(1, len(wanted))
        strength = 0.95 if unique and overlap == 1 else 0.8 * overlap
        if not unique and len(wanted) == 1:
            strength = min(strength, 0.6)
    else:
        # Hypotheses from the planner are soft signals only. Never let them
        # satisfy an absent literal or vote twice for a term in the question.
        extra = set(terms(" ".join(expansion))) - STOP - LOW_PRIORITY - wanted
        lexical = wanted | extra
        signals = [max(0.0, min(1.0, cosine))]
        if lexical:
            overlap = len(lexical & available) / len(lexical)
            signals.append(overlap)
        if chinese and len(CJK.findall(text)) >= max(4, len(text) // 10):
            signals.append(len(chinese & available) / len(chinese))
        strength = sum(signals) / len(signals)
        if unique and required:
            strength = min(1.0, strength + 0.1)
        # A single generic word or a weak semantic match alone cannot
        # establish high confidence on a mixed-language question.
        if lexical and not lexical.intersection(available):
            strength = min(strength, 0.4)
        if len(lexical) == 1 and not required:
            strength = min(strength, 0.6)
        if cosine < 0.25 and not required:
            strength = min(strength, 0.4)
    if not asks_for_tests(query) and all(is_test_path(e.file_path) for e in evidence):
        return min(strength, 0.4)
    return strength


def _expand(index, seed_ids, policy, relevance, query):
    selected = dict.fromkeys(seed_ids)
    frontier = list(selected)
    counts = Counter()
    _, keywords = _focus(query)
    focus = {w.lower() for w in keywords}
    testing = asks_for_tests(query)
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
                    node = index.graph.nodes[other]
                    if index.graph.kinds[other] not in {"File", "Module"}:
                        # A class member that names the subject of the question
                        # should outrank incidental mentions of the parent.
                        weight += bool(focus.intersection(terms(node.symbol)))
                    if edge.kind == "DOC_MENTIONS":
                        weight /= max(1, index.definitions[node.symbol.lower()])
                    if not testing and node.file_path in index.test_paths:
                        weight *= 0.5
                    candidates.append(
                        (weight * (1 + relevance.get(other, 0)), node_id, other, edge)
                    )
        frontier = []
        # Interleave the neighbours of each seed. A high-degree module should
        # not exhaust the graph budget before another seed gets its first edge.
        per_seed = Counter()
        ranked = []
        for score, parent, other, edge in sorted(candidates, key=lambda c: -c[0]):
            ranked.append((per_seed[parent], -score, other, edge))
            per_seed[parent] += 1
        for _, _, other, edge in sorted(ranked, key=lambda c: c[:2]):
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


def _excerpt(root, node, pins, keywords=()):
    source = read_source(root, node.file_path, pins)
    if not source:
        return None
    first, excerpt = focused_window(source, node.start_line, node.end_line, keywords)
    if not excerpt.strip():
        return None
    return Evidence(
        file_path=node.file_path,
        symbol=node.symbol,
        start_line=first,
        end_line=first + excerpt.count("\n"),
        excerpt=excerpt,
    )


def _supplement(index, root, query, result, policy, seeds, pool, expansion=()):
    """Recover independent source and documentation anchors before the graph walk."""
    required, keywords = _focus(query)
    keywords += _focus(" ".join(expansion))[1]
    anchors = set(terms(" ".join(keywords if expansion else required or keywords))) - STOP
    testing = asks_for_tests(query)
    if anchors and anchors.isdisjoint(index.sparse.postings):
        return []
    # Cross-language matches can be buried by unrelated lexical matches.
    # Re-rank a bounded pool by semantics only after checking excerpt content.
    candidates = []
    for hit in pool if expansion else sorted(pool, key=lambda h: -h.cosine):
        node = hit.node
        if not testing and node.file_path in index.test_paths:
            continue
        item = _excerpt(root, node, index.graph.pins, keywords)
        if item and (not anchors or anchors.intersection(terms(item.excerpt))):
            candidates.append((node, item))
    # Reserve half the node budget for graph edges.
    budget = max(0, policy.deep_k // 2 - len(seeds))
    for group in (LANGUAGES, DOCS):
        selected = set()
        for node, item in candidates:
            if Path(node.file_path).suffix.lower() not in group or node.file_path in selected:
                continue
            if budget and node.node_id not in seeds:
                selected.add(node.file_path)
                seeds.append(node.node_id)
                result.evidence.append(item)
                budget -= 1
            if len(selected) == 2:
                break
    return [node for node, _ in candidates]


def _linked_chunk(index, excerpt, pattern):
    """Match a documented example to an indexed chunk in one unambiguous pinned source."""
    for name in source_links(excerpt):
        if pattern not in name:
            continue
        matches = [p for p in index.graph.pins if p == name or p.endswith("/" + name)]
        if len(matches) != 1:
            continue
        path = matches[0]
        scores = index.sparse.bm25(excerpt)
        ids = (
            i
            for i, c in enumerate(index.sparse.chunks)
            if index.graph.nodes[c.node_id].file_path == path and scores[i] > 0
        )
        best = max(ids, key=scores.__getitem__, default=None)
        if best is not None:
            chunk = index.sparse.chunks[best]
            return path, chunk.start_line, index.graph.nodes[chunk.node_id].symbol
    return None


def _dynamic(index, root, query, result, policy, pool, anchors, expansion=()):
    if not policy.max_tool_steps:
        return
    required, keywords = _focus(query)
    seen = "\n".join(e.excerpt for e in result.evidence)
    missing = [w for w in required if w not in seen]
    options = [w for w in missing if re.fullmatch(TOKEN, w)] or [
        *keywords, *_focus(" ".join(expansion))[1]
    ]
    if not options:
        return

    def rarity(word):
        count = len(index.sparse.postings.get(word.lower(), ()))
        literal = "-" in word or "." in word
        return word.lower() in LOW_PRIORITY, not (count or literal), count

    pattern = min(options, key=rarity)
    start = perf_counter()
    # Rank files before the bounded grep truncates its output.
    pins = index.graph.pins
    ranked = dict.fromkeys(n.file_path for n in anchors)
    ranked.update(dict.fromkeys(h.node.file_path for h in pool))
    testing = asks_for_tests(query)
    audit = result.route_type == "CONFLICT_AUDIT"
    if not audit and not required and index.definitions[pattern.lower()] > 1:
        # Follow a disambiguated implementation to its callers instead of
        # grepping the repository for a common, overloaded name.
        selected = {n.node_id for n in result.graph.nodes}
        for node in anchors:
            if (
                index.graph.kinds[node.node_id] in {"Class", "Interface"}
                and node.node_id in selected
                and index.definitions[node.symbol.lower()] == 1
            ):
                pattern = node.symbol
                break

    def priority(path):
        preferred = DOCS if audit else LANGUAGES
        return (
            not testing and path in index.test_paths,
            Path(path).suffix.lower() not in preferred,
            path not in ranked,
        )

    paths = sorted(dict.fromkeys([*ranked, *pins]), key=priority)
    hits = grep_symbol(
        root,
        pattern,
        pins={path: pins[path] for path in paths},
        diversify=True,
        prefer_links=audit,
    )
    result.usage.append(measured(f"L3 grep_symbol {pattern!r} hits={len(hits)}", start))

    # Prefer previously unseen call sites over re-reading a seed definition.
    def covered(pair):
        path, line = pair
        return any(
            e.file_path == path and e.start_line <= line <= e.end_line for e in result.evidence
        )

    pending = [(path, line, None) for path, line in sorted(hits, key=covered)]
    for _ in range(policy.max_tool_steps - 1):
        if not pending:
            break
        path, line, symbol = pending.pop(0)
        start = perf_counter()
        linked = symbol is not None
        first = line if linked else max(1, line - 8)
        end = first + 39 if audit else line + 12
        excerpt = read_file_range(root, path, first, end, pins=index.graph.pins)
        added = bool(excerpt and (linked or pattern in excerpt) and not covered((path, line)))
        if added:
            result.evidence.append(
                Evidence(
                    file_path=path,
                    start_line=first,
                    end_line=first + excerpt.count("\n"),
                    symbol=symbol or pattern,
                    excerpt=excerpt,
                )
            )
            if audit and Path(path).suffix.lower() in DOCS:
                target = _linked_chunk(index, excerpt, pattern)
                if target:
                    pending.insert(0, target)
        result.usage.append(
            measured(f"L3 read_file_range {path}:{first}-{end} added={int(added)}", start)
        )


def _fuse(original, translated, limit):
    votes = Counter()
    candidates = {}
    lexical = sorted((h for h in translated if h.bm25 > 0), key=lambda h: -h.bm25)
    for hits in (translated, original, lexical):
        for rank, hit in enumerate(hits):
            key = (hit.node.node_id, hit.node.start_line)
            votes[key] += (0.5 if hits is lexical else 1) / (5 + rank)
            if key not in candidates or hit.score > candidates[key].score:
                candidates[key] = hit
    return [candidates[key] for key, _ in votes.most_common(limit)]


def retrieve(
    index: GraphIndex,
    repo_root: Path,
    query: str,
    *,
    policy: HarnessPolicy | None = None,
    baseline: str = "B2",
    planner=None,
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
        intent=intent,
        route_type=intent.route_type,
        graph=GraphSubgraph(nodes=[], edges=[]),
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
    pool = index.search(query, policy.fast_k if hybrid_only else policy.deep_k * 8, exact=True)
    keywords = _focus(query)[1]
    hits = pool[: policy.fast_k]
    for hit in hits:
        if item := _excerpt(root, hit.node, index.graph.pins, keywords):
            result.evidence.append(item)
    unique = any(h.unique for h in hits)
    cosine = max((h.cosine for h in hits), default=0.0)
    result.confidence = _strength(query, result.evidence, unique, cosine)
    result.usage.append(
        measured(f"hybrid hits={len(hits)} confidence={result.confidence:.3f}", start)
    )
    if hybrid_only:
        return result
    expansion = []
    if planner and (CJK.search(query) or result.confidence < policy.min_confidence):
        plan = planner(query)
        if plan is not None:
            expansion, bill = plan
            result.usage.append(bill)
    if expansion:
        start = perf_counter()
        expanded = " ".join(expansion)
        keywords += _focus(expanded)[1]
        # Fuse independent ranks. Keep both the untranslated semantic search
        # and the expanded BM25 + vector search in the bounded candidate pool.
        translated = index.search(expanded, policy.deep_k * 8, exact=True)
        pool = _fuse(pool, translated, policy.deep_k * 8)
        hits = pool[: policy.fast_k]
        result.evidence = [
            item for hit in hits if (item := _excerpt(root, hit.node, index.graph.pins, keywords))
        ]
        unique = any(h.unique for h in hits)
        cosine = max(cosine, max((h.cosine for h in hits), default=0.0))
        result.confidence = _strength(query, result.evidence, unique, cosine, expansion)
        result.usage.append(
            measured(
                f"hybrid expanded={len(expansion)} confidence={result.confidence:.3f}",
                start,
            )
        )
    shortcut = (
        policy.prefer_exact_symbol
        and unique
        and sum(h.exact for h in hits) == 1
        and result.confidence >= policy.evidence_threshold
    )
    if (
        result.route_type == "FAST_SINGLE_HOP"
        and not shortcut
        and result.confidence < policy.min_confidence
    ):
        result.route_type = "DEEP_MULTI_HOP"
        result.escalated = True
    seeds = list(dict.fromkeys(h.node.node_id for h in hits))
    if result.route_type == "FAST_SINGLE_HOP":
        result.graph.nodes = [index.graph.nodes[i] for i in seeds]
        return result

    start = perf_counter()
    # Give an audit both kinds of sources. For long mixed-language questions
    # diversify the starting documents before walking the graph. Graph hops
    # alone cannot repair a seed set confined to one unrelated neighbourhood.
    anchors = []
    if (
        expansion
        or result.route_type == "CONFLICT_AUDIT"
        or result.confidence < policy.min_confidence
    ):
        anchors = _supplement(index, root, query, result, policy, seeds, pool, expansion)
    relevance = {h.node.node_id: h.score for h in reversed(pool)}
    result.graph, counts = _expand(index, seeds, policy, relevance, " ".join([query, *expansion]))
    for node in result.graph.nodes[len(seeds) :]:
        if item := _excerpt(root, node, index.graph.pins, keywords):
            if item not in result.evidence:
                result.evidence.append(item)
    result.usage.append(measured(f"expand L1={counts['L1']} L2={counts['L2']}", start))
    if (
        expansion
        or not result.graph.edges
        or result.escalated
        or result.confidence < policy.min_confidence
        or any(
            not any(e.source_id == n.node_id for e in result.graph.edges)
            for n in result.graph.nodes
        )
    ):
        _dynamic(index, root, query, result, policy, pool, anchors, expansion)
    result.confidence = _strength(query, result.evidence, unique, cosine, expansion)
    if result.route_type == "CONFLICT_AUDIT":
        if {Path(e.file_path).suffix.lower() in DOCS for e in result.evidence} != {
            True,
            False,
        }:
            result.confidence = 0
    return result
