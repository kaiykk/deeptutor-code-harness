"""Phase 2 only. No golden dataset loader, writer, or dependency."""

import hashlib
import re
from collections import Counter
from typing import Literal

from pydantic import Field

from code_harness.batch.manifest import SHA, RepoSpec
from code_harness.contracts import Contract, GraphSubgraph

from .graph import check_python_sources, is_doc, verified_graph
from .graph import python_graph as python_graph

QUOTAS = {"C1": 3, "C2": 4, "C3": 1, "C4": 2}
ROUTES = {
    "C1": "FAST_SINGLE_HOP",
    "C2": "DEEP_MULTI_HOP",
    "C3": "CONFLICT_AUDIT",
    "C4": "OUT_OF_SCOPE",
}


class InsufficientEvidence(ValueError):
    """Do not backfill a missing chain or doc with fabricated evidence."""


class Evidence(Contract, frozen=True):
    file_path: str = Field(min_length=1)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    symbol: str = Field(min_length=1)


class Task(Contract):
    id: str
    repo_id: str
    commit_sha: SHA
    split: Literal["batch_scale"]
    source: Literal["ast_synth"]
    phase: Literal["phase2_scale"]
    category: Literal["C1", "C2", "C3", "C4"]
    expected_route: str
    query: str = Field(min_length=1)
    should_abstain: bool
    symbol: str
    gold_evidence: list[Evidence]
    reference_answer: str


def _evidence(node):
    return Evidence(**node.model_dump(exclude={"node_id"}))


def _paths(edges):
    for a in sorted(edges):
        for b in sorted(edges[a]):
            for c in sorted(edges.get(b, ())):
                if c != a:
                    yield (a, b, c)
            yield (a, b)


def _task(repo, category, index, evidence, symbol):
    if category == "C1":
        query = f"Where is {symbol} defined in {evidence[0].file_path}? Give its line range."
    elif category == "C2":
        first, last = evidence[0], evidence[-1]
        query = (
            f"Trace the {len(evidence)}-symbol call/import path from {first.symbol} "
            f"in {first.file_path} to {last.symbol} in {last.file_path}. Cite each definition."
        )
    elif category == "C3":
        query = f"Where does {evidence[0].file_path} mention {symbol} and where is it defined in source?"
    else:
        query = f"Locate and cite the definition of {symbol} in this repository."
    answer = " → ".join(f"{e.symbol} ({e.file_path}:{e.start_line}-{e.end_line})" for e in evidence)
    return Task(
        id=f"scale-{repo.repo_id}@{repo.commit_sha}-{category}-{index}",
        repo_id=repo.repo_id,
        commit_sha=repo.commit_sha,
        split="batch_scale",
        source="ast_synth",
        phase="phase2_scale",
        category=category,
        expected_route=ROUTES[category],
        query=query,
        should_abstain=category == "C4",
        gold_evidence=evidence,
        symbol=symbol,
        reference_answer=answer or "No matching evidence.",
    )


def _doc_pair(files, definitions):
    by_name = {item.symbol: item for item in reversed(definitions)}
    for path in sorted(files):
        if is_doc(path):
            for number, line in enumerate(files[path].splitlines(), 1):
                for word in re.findall(r"\w+", line):
                    if word in by_name:
                        return [
                            Evidence(
                                file_path=path, start_line=number, end_line=number, symbol=word
                            ),
                            by_name[word],
                        ]
    raise InsufficientEvidence("no documented symbol")


def _absent(symbol, files):
    return all(symbol not in path and symbol not in text for path, text in files.items())


def _prepare(repo, files, graph):
    if repo.split != "batch_scale":
        raise ValueError("AST tasks are restricted to batch_scale")
    parsed = None if graph is None else GraphSubgraph.model_validate(graph)
    nodes, edges = verified_graph(files, parsed)
    return {key: _evidence(nodes[key]) for key in sorted(nodes)}, edges


def synthesize(
    repo: RepoSpec, files: dict[str, str], graph: GraphSubgraph | dict | None = None
) -> list[Task]:
    """Pass the entire filtered checkout, including docs and unparsed files for negatives."""
    nodes, edges = _prepare(repo, files, graph)
    defs = list(dict.fromkeys(nodes.values()))
    if len(defs) < 3:
        raise InsufficientEvidence("need three definitions")
    tasks = [_task(repo, "C1", i, [e], e.symbol) for i, e in enumerate(defs[:3], 1)]
    queries = set()
    for path in _paths(edges):
        chain = [nodes[key] for key in path]
        candidate = _task(repo, "C2", len(queries) + 1, chain, chain[0].symbol)
        if candidate.query not in queries:
            tasks.append(candidate)
            queries.add(candidate.query)
        if len(queries) == 4:
            break
    if len(queries) < 4:
        raise InsufficientEvidence("need four distinct cross-file paths")
    doc = _doc_pair(files, defs)
    tasks.append(_task(repo, "C3", 1, doc, doc[0].symbol))
    for i in (1, 2):
        digest = hashlib.sha256(f"{repo.repo_id}:{repo.commit_sha}:{i}".encode()).hexdigest()
        trap = f"{defs[i - 1].symbol}__missing_{digest[:16]}"
        while not _absent(trap, files):
            trap += "_"
        tasks.append(_task(repo, "C4", i, [], trap))
    _validate(tasks, repo, files, nodes, edges)
    return tasks


def validate_tasks(tasks, repo: RepoSpec, files: dict[str, str], graph=None) -> None:
    """Recheck a serialized batch against source, pins, directed edges and negative corpus."""
    nodes, edges = _prepare(repo, files, graph)
    _validate(tasks, repo, files, nodes, edges)


def _validate(tasks, repo, files, nodes, edges):
    if len(tasks) != 10:
        raise ValueError("expected ten tasks")
    seen = set()
    counts = Counter()
    definitions = set(nodes.values())
    pairs = {(nodes[a], nodes[b]): edges[a][b] for a in edges for b in edges[a]}
    cited = set()
    chains = set()
    for raw in tasks:
        t = Task.model_validate(raw.model_dump() if isinstance(raw, Task) else raw)
        cat, ev = t.category, t.gold_evidence
        counts[cat] += 1
        if cat == "C4":
            ok = not ev and _absent(t.symbol, files)
        elif cat == "C3":
            ok = (
                len(ev) == 2
                and is_doc(ev[0].file_path)
                and ev[1] in definitions
                and ev[0].symbol == ev[1].symbol
                and ev[0].start_line == ev[0].end_line
            )
            if ok:
                lines = files.get(ev[0].file_path, "").splitlines()
                n = ev[0].start_line
                ok = n <= len(lines) and re.search(rf"\b{re.escape(t.symbol)}\b", lines[n - 1])
        elif cat == "C2":
            ok = (
                len(ev) in (2, 3)
                and len(set(ev)) == len(ev)
                and all(pair in pairs for pair in zip(ev, ev[1:]))
            )
        else:
            ok = len(ev) == 1 and ev[0] in definitions
        if (
            not ok
            or (ev and t.symbol != ev[0].symbol)
            or t.query in seen
            or t != _task(repo, cat, counts[cat], ev, t.symbol)
        ):
            raise ValueError("invalid synthetic task or evidence")
        seen.add(t.query)
        cited.update(ev)
        if cat == "C2":
            chains.update((a, b, pairs[a, b]) for a, b in zip(ev, ev[1:]))
    if counts != QUOTAS:
        raise ValueError("wrong task distribution")
    check_python_sources(files, cited, chains)
