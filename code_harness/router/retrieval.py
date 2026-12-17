"""Bounded graph search and verifiable retrieval logs for B1, B2 and B3."""

import re
from collections import Counter
from itertools import zip_longest
from pathlib import Path
from time import perf_counter

from pydantic import BaseModel

from code_harness.contracts import GraphSubgraph, Usage
from code_harness.executor import Evidence
from code_harness.graph import GraphIndex
from code_harness.graph.files import DOCS, LANGUAGES, read_source
from code_harness.graph.store import asks_for_tests, is_test_path, terms

from .policy import HarnessPolicy, Intent, classify_query
from .tools import focused_window, grep_symbol, source_links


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


LOW_PRIORITY = set(
    """task config configuration default settings limit window todo status mode type name value
    error file data list item model agent tool tools read write check run time wait""".split()
)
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


def _missing(required, text):
    return [
        name for name in required
        if not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I | re.ASCII)
    ]


def _keywords(query, expansion=()):
    text = " ".join([query, *expansion])
    words = _focus(text)[1]
    words.extend(w for w in terms(text) if CJK.match(w))
    return list(dict.fromkeys(w for w in words if w.lower() not in LOW_PRIORITY)) or words


def _strength(query, evidence, unique, cosine=0.0, expansion=()):
    if not evidence:
        return 0.0
    required, words = _focus(query)
    text = "\n".join(e.excerpt for e in evidence)
    available = set(terms(text))
    available.update(w.lower() for w in re.findall(TOKEN, text))
    if _missing(required, text):
        return 0.0
    wanted = {w.lower() for w in words}
    chinese = {w for w in terms(query) if len(w) == 2 and CJK.match(w)}
    if not CJK.search(query):
        wanted = wanted or set(terms(query)) - STOP
        overlap = len(wanted & available) / max(1, len(wanted))
        strength = 0.95 if unique and overlap == 1 else 0.8 * overlap
        if not unique and len(wanted) == 1:
            strength = min(strength, 0.6)
    else:
        signals = [max(0.0, min(1.0, cosine))]
        if wanted:
            signals.append(len(wanted & available) / len(wanted))
        if chinese and len(CJK.findall(text)) >= max(4, len(text) // 10):
            signals.append(len(chinese & available) / len(chinese))
        strength = sum(signals) / len(signals)
        if unique and required:
            strength = min(1.0, strength + 0.1)
        if wanted and not wanted & available:
            strength = min(strength, 0.4)
        if len(wanted) == 1 and not required:
            strength = min(strength, 0.6)
    # Keep the denominator independent of the plan. Only two distinct,
    # corroborated tokens can contribute, never parts of an original identifier.
    extra = set(terms(" ".join(expansion))) - STOP - LOW_PRIORITY - set(terms(query))
    matched = extra & available
    strength = min(1.0, strength + 0.125 * min(2, len(matched)))
    if CJK.search(query) and cosine < 0.25 and not required:
        strength = min(strength, 0.4)
    if not asks_for_tests(query) and all(is_test_path(e.file_path) for e in evidence):
        return min(strength, 0.4)
    return strength


def _expand(index, seed_ids, policy, relevance, query):
    selected = dict.fromkeys(seed_ids)
    frontier = list(selected)
    counts = Counter()
    keywords = _keywords(query)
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
                    if (
                        edge.kind in {"DIRECT_CALLS", "IMPORTS", "DOC_MENTIONS"}
                        and node.file_path != index.graph.nodes[node_id].file_path
                    ):
                        weight *= 2
                    if index.graph.kinds[other] not in {"File", "Module"}:
                        # A class member that names the subject of the question
                        # should outrank incidental mentions of the parent.
                        weight += 2 * bool(focus.intersection(terms(node.symbol)))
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
    first, excerpt = focused_window(
        source, node.start_line, node.end_line, keywords, char_limit=1600
    )
    if not excerpt.strip():
        return None
    return Evidence(
        file_path=node.file_path,
        symbol=node.symbol,
        start_line=first,
        end_line=first + excerpt.count("\n"),
        excerpt=excerpt,
    )


def _audit_seeds(index, root, result, seeds, keywords, scores, testing, policy):
    """Rank each side independently, even if one side is absent from global top-k."""
    best = {}
    for i, score in enumerate(scores):
        if score <= 0:
            continue
        chunk = index.sparse.chunks[i]
        node = index.graph.nodes[chunk.node_id]
        path = node.file_path
        suffix = Path(path).suffix.lower()
        if not testing and path in index.test_paths:
            continue
        if suffix not in DOCS and suffix not in LANGUAGES:
            continue
        if path in index.community_docs:
            score *= 0.3
        side = suffix in DOCS
        if side not in best or score > best[side][0]:
            best[side] = score, node, chunk
    for _, node, chunk in best.values():
        hit = node.model_copy(update=chunk.model_dump())
        item = _excerpt(root, hit, index.graph.pins, keywords)
        if item and item not in result.evidence:
            if node.node_id not in seeds:
                if len(seeds) >= policy.deep_k:
                    continue
                seeds.append(node.node_id)
            result.evidence.append(item)


def _supplement(index, root, query, result, policy, seeds, pool, expansion=()):
    """Recover independent source and documentation anchors before the graph walk."""
    required = _focus(query)[0]
    keywords = _keywords(query, expansion)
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


def _grep_pattern(index, root, query, result, pool, anchors, expansion):
    required, keywords = _focus(query)
    seen = "\n".join(e.excerpt for e in result.evidence)
    for word in _missing(required, seen):
        if re.fullmatch(TOKEN, word) and word.lower() not in LOW_PRIORITY:
            return word
    for word in [*required, *keywords]:
        if re.fullmatch(TOKEN, word) and word.lower() not in LOW_PRIORITY:
            return word
    if not expansion:
        return None

    # grep is case-sensitive. Use the spelling in pinned code, with local
    # definitions first, then tokens supported across the retrieved files.
    options = {w.lower() for w in _focus(" ".join(expansion))[1]} - LOW_PRIORITY
    nodes = [*anchors, *(h.node for h in pool)]
    paths = dict.fromkeys(n.file_path for n in nodes if Path(n.file_path).suffix in LANGUAGES)
    for node in nodes:
        if node.file_path in paths and node.symbol.lower() in options and (
            index.graph.kinds[node.node_id] in {"Class", "Function", "Interface"}
        ):
            return node.symbol
    support = Counter()
    for path in paths:
        source = read_source(root, path, index.graph.pins) or ""
        support.update(dict.fromkeys(
            (w for w in re.findall(TOKEN, source) if w.lower() in options), 1
        ))
    if support:
        return support.most_common(1)[0][0]
    for node in [*anchors, *result.graph.nodes]:
        if (
            index.graph.kinds[node.node_id] in {"Class", "Function", "Interface"}
            and index.definitions[node.symbol.lower()] == 1
            and node.symbol.lower() not in LOW_PRIORITY
        ):
            return node.symbol
    return None


def _extra_chunks(index, result, scores):
    """One positive, non-overlapping BM25 match per previously seen long file."""
    spans = {}
    for item in result.evidence:
        if index.file_lengths[item.file_path] > 60:
            spans.setdefault(item.file_path, []).append((item.start_line, item.end_line))
    best = {}
    if not spans:
        return []
    for i, score in enumerate(scores):
        if score <= 0:
            continue
        chunk = index.sparse.chunks[i]
        node = index.graph.nodes[chunk.node_id]
        path = node.file_path
        if path not in spans or (path in best and score <= best[path][0]):
            continue
        if any(a <= chunk.end_line and b >= chunk.start_line for a, b in spans[path]):
            continue
        best[path] = score, (path, chunk.start_line, chunk.end_line, node.symbol)
    return [hit for _, hit in sorted(best.values(), key=lambda pair: -pair[0])]


def _dynamic(index, root, query, result, policy, pool, anchors, expansion=(), *, scores=None):
    if not policy.max_tool_steps:
        return
    start = perf_counter()
    keywords = _keywords(query, expansion)
    if scores is None:
        scores = index.sparse.bm25(" ".join(keywords)) if index.sparse.chunks else []
    rereads = _extra_chunks(index, result, scores)
    pattern = _grep_pattern(index, root, query, result, pool, anchors, expansion)
    pins = index.graph.pins
    audit = result.route_type == "CONFLICT_AUDIT"
    testing = asks_for_tests(query)
    seen = {e.file_path for e in result.evidence}
    related = {p for path in seen for p in index.related_files[path]} - seen
    ranked = dict.fromkeys(n.file_path for n in anchors)
    ranked.update(dict.fromkeys(h.node.file_path for h in pool))

    def priority(path):
        preferred = DOCS if audit else LANGUAGES
        return (
            not testing and path in index.test_paths,
            path not in related,
            Path(path).suffix.lower() not in preferred,
            path not in ranked,
        )

    def covered(path, line):
        return any(
            e.file_path == path and e.start_line <= line <= e.end_line for e in result.evidence
        )

    steps = policy.max_tool_steps
    hits = []
    if pattern and (steps > 1 or not rereads):
        paths = sorted(dict.fromkeys([*ranked, *pins]), key=priority)
        hits = grep_symbol(
            root,
            pattern,
            pins={p: pins[p] for p in paths},
            diversify=True,
            prefer_links=audit,
            keywords=keywords,
        )
        result.usage.append(measured(f"L3 grep_symbol {pattern!r} hits={len(hits)}", start))
        steps -= 1

    # Ranked neighbouring files can still supply evidence when no literal is safe to grep.
    neighbours = {}
    for hit in pool:
        node = hit.node
        if (
            node.file_path in related
            and hit.score > 0
            and (testing or node.file_path not in index.test_paths)
        ):
            neighbours.setdefault(
                node.file_path, (node.file_path, node.start_line, node.end_line, node.symbol)
            )
    grep_hits = [(p, line, line, None) for p, line in sorted(hits, key=lambda h: covered(*h))]
    linked = [hit for hit in grep_hits if hit[0] in related]
    linked.extend(neighbours.values())
    # Share the bounded reads between deeper local spans and new callers.
    pending = [hit for pair in zip_longest(rereads, linked) for hit in pair if hit]
    pending.extend(hit for hit in grep_hits if hit[0] not in related)
    for _ in range(steps):
        if not pending:
            break
        path, lo, hi, symbol = pending.pop(0)
        start = perf_counter()
        source = read_source(root, path, pins)
        first, excerpt = lo, ""
        if source and not covered(path, lo):
            # Add context only within the remaining gap. Never spend the window
            # on the import header when grep/BM25 selected a later occurrence.
            left, right = 1, index.file_lengths[path]
            for e in result.evidence:
                if e.file_path == path:
                    if e.end_line < lo:
                        left = max(left, e.end_line + 1)
                    elif e.start_line > lo:
                        right = min(right, e.start_line - 1)
            first, excerpt = focused_window(
                source, left, right, keywords, target_span=(lo, min(hi, right))
            )
        end = first + excerpt.count("\n")
        added = bool(excerpt.strip() and (symbol or pattern in excerpt))
        if added:
            result.evidence.append(
                Evidence(
                    file_path=path,
                    start_line=first,
                    end_line=end,
                    symbol=symbol or pattern,
                    excerpt=excerpt,
                )
            )
            if audit and pattern and Path(path).suffix.lower() in DOCS:
                target = _linked_chunk(index, excerpt, pattern)
                if target:
                    name, line, label = target
                    pending.insert(0, (name, line, line + 39, label))
            pending = [hit for hit in pending if not covered(hit[0], hit[1])]
        result.usage.append(
            measured(f"L3 read_file_range {path}:{first}-{end} added={int(added)}", start)
        )


def _fuse(original, translated, limit, *, keep=3):
    """Pin the fast hits, then alternate ranks with original winning ties."""
    def key(hit):
        return hit.node.node_id, hit.node.start_line

    selected = {key(h): h for h in original[:keep]}
    for pair in zip_longest(original[keep:], translated):
        for hit in pair:
            if len(selected) >= limit:
                return list(selected.values())[:limit]
            if hit is not None and hit.score > 0:
                selected.setdefault(key(hit), hit)
    return list(selected.values())[:limit]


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
    keywords = _keywords(query)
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

    # Routing and the initial evidence prefix are final before any paid plan.
    expansion = []
    if planner:
        plan = planner(query)
        if plan is not None:
            expansion, bill = plan
            result.usage.append(bill)
    if expansion:
        start = perf_counter()
        expanded = " ".join(expansion)
        keywords = _keywords(query, expansion)
        translated = index.search(expanded, policy.deep_k * 8, exact=True)
        pool = _fuse(pool, translated, policy.deep_k * 8, keep=len(hits))
        result.usage.append(measured(f"hybrid expanded={len(expansion)}", start))

    start = perf_counter()
    # Give an audit both kinds of sources. For long mixed-language questions
    # diversify the starting documents before walking the graph. Graph hops
    # alone cannot repair a seed set confined to one unrelated neighbourhood.
    anchors = []
    scores = None
    if result.route_type == "CONFLICT_AUDIT":
        scores = index.sparse.bm25(" ".join(keywords)) if index.sparse.chunks else []
        _audit_seeds(index, root, result, seeds, keywords, scores, asks_for_tests(query), policy)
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
        or any(index.file_lengths[e.file_path] > 60 for e in result.evidence)
        or not result.graph.edges
        or result.escalated
        or result.confidence < policy.min_confidence
        or any(
            not any(e.source_id == n.node_id for e in result.graph.edges)
            for n in result.graph.nodes
        )
    ):
        _dynamic(index, root, query, result, policy, pool, anchors, expansion, scores=scores)
    result.confidence = _strength(query, result.evidence, unique, cosine, expansion)
    if result.route_type == "CONFLICT_AUDIT":
        suffixes = {Path(e.file_path).suffix.lower() for e in result.evidence}
        if not suffixes.intersection(DOCS) or not suffixes.intersection(LANGUAGES):
            result.confidence = 0
    return result
