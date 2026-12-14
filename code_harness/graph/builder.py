"""Deterministic L1 edges and bounded L2 links. No repository-specific rules."""

import hashlib
import posixpath
import re
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from pydantic import BaseModel

from code_harness.contracts import GraphEdge, GraphNode

from .files import DOCS, LANGUAGES, read_source, source_paths
from .parser import Facts, Symbol, parse_file


class Graph(BaseModel):
    nodes: dict[str, GraphNode] = {}
    kinds: dict[str, str] = {}
    edges: list[GraphEdge] = []
    parse_degraded: dict[str, bool] = {}
    pins: dict[str, str] = {}


def _family(path):
    language = LANGUAGES.get(Path(path).suffix.lower())
    return "js" if language in {"typescript", "javascript", "tsx"} else language


def _modules(paths):
    modules = defaultdict(set)
    for path in paths:
        if Path(path).suffix.lower() not in LANGUAGES:
            continue
        stem = posixpath.splitext(path)[0]
        modules[_family(path), stem].add(path)
        if Path(stem).name in {"index", "__init__", "mod"} or path.endswith(".go"):
            modules[_family(path), posixpath.dirname(stem)].add(path)
    return modules


def _targets(path, spec, name, modules):
    folder = posixpath.dirname(path)
    family = _family(path)
    if path.endswith(".py"):
        depth = len(spec) - len(spec.lstrip("."))
        module = spec.lstrip(".").replace(".", "/")
        if depth:
            module = posixpath.join(folder, "../" * (depth - 1), module)
        module = posixpath.normpath(module)
        child = posixpath.normpath(posixpath.join(module, name))
        if name and (family, child) in modules:
            return modules[family, child], ""
    elif spec.startswith("."):
        module = posixpath.normpath(posixpath.join(folder, spec))
        if Path(module).suffix in LANGUAGES:
            module = posixpath.splitext(module)[0]
    else:
        module = spec
    for key in (module, posixpath.join("src", module), posixpath.join(folder, module)):
        if (family, key) in modules:
            return modules[family, key], name
    return set(), name


KEY_CALL = re.compile(
    r"register|subscribe|listen|emit|dispatch|trigger|publish|notify|config|inject|"
    r"^on[A-Z]|^(on|once|off|send|bind|get|set|provide|use|plugin|add_node|add_edge)$",
    re.I,
)
STOP = {
    "true",
    "false",
    "none",
    "null",
    "value",
    "data",
    "string",
    "default",
    "error",
    "message",
    "name",
    "type",
    "test",
    "info",
    "debug",
    "status",
    "config",
    "result",
    "success",
    "event",
}


def _valid_key(key):
    return (
        4 <= len(key) <= 96
        and key.lower() not in STOP
        and not key.isnumeric()
        and re.fullmatch(r"[\w:./-]+", key)
    )


def build_graph(root: Path, blobs: dict[str, str] | None = None) -> Graph:
    graph = Graph()
    facts = {}
    by_path = defaultdict(list)
    by_name = defaultdict(list)
    definitions = defaultdict(list)
    owners_by_id = {}
    containers = {}
    documents = {}
    events = defaultdict(set)
    edges = set()

    def link(src, dst, kind, confidence=1.0):
        if src != dst:
            edges.add((src, dst, kind, confidence))

    def add(path, symbol):
        key = f"{path}:{symbol.first}:{symbol.kind}:{symbol.name}"
        node_id = "n_" + hashlib.sha256(key.encode()).hexdigest()[:24]
        graph.nodes[node_id] = GraphNode(
            node_id=node_id,
            symbol=symbol.name,
            file_path=path,
            start_line=symbol.first,
            end_line=symbol.last,
        )
        graph.kinds[node_id] = symbol.kind
        return node_id

    for path in source_paths(root):
        if blobs is not None and path not in blobs:
            continue
        text = read_source(root, path)
        if text is None:
            continue
        data = text.encode()
        if blobs is not None:
            header = f"blob {len(data)}\0".encode()
            if hashlib.sha1(header + data).hexdigest() != blobs[path]:
                raise ValueError("Working copy differs from pinned Git blob")
        if not text.strip():
            continue
        graph.pins[path] = hashlib.sha256(data).hexdigest()
        lines = text.splitlines()
        try:
            parsed = parse_file(path, text)
        except Exception:  # Quarantine unexpected per-file extraction failures to lexical chunks.
            parsed = Facts(parse_degraded=True)
        facts[path] = parsed
        graph.parse_degraded[path] = parsed.parse_degraded
        container = add(path, Symbol("File", path, 1, len(lines)))
        if Path(path).suffix.lower() in LANGUAGES:
            module = add(path, Symbol("Module", Path(path).stem, 1, len(lines)))
            link(container, module, "DEFINES")
            container = module
        containers[path] = container
        if Path(path).suffix.lower() in DOCS:
            documents[path] = lines
        parents = []
        for symbol in sorted(parsed.symbols, key=lambda s: (s.first, -s.last)):
            if not symbol.name or not 1 <= symbol.first <= symbol.last <= len(lines):
                continue
            node = add(path, symbol)
            while parents and graph.nodes[parents[-1]].end_line < symbol.last:
                parents.pop()
            owners_by_id[node] = parents[-1] if parents else container
            link(owners_by_id[node], node, "DEFINES")
            if symbol.kind in {"Class", "Function", "Interface"}:
                parents.append(node)
            if symbol.exported:
                link(container, node, "EXPORTS")
            by_path[path].append(node)
            if symbol.kind != "DocSection":
                by_name[symbol.name].append(node)
                definitions[path, symbol.name].append(node)
            if symbol.kind == "ConfigKey" and _valid_key(symbol.name):
                events[symbol.name].add(node)

    modules = _modules(facts)
    for path, parsed in facts.items():
        container = containers[path]
        imports = {}
        for alias, (spec, name) in parsed.imports.items():
            paths, imported = _targets(path, spec, name, modules)
            imports[alias] = (paths, imported)
            for other in sorted(paths):
                link(container, containers[other], "IMPORTS")

        def resolve(target):
            first, *rest = target.split(".")
            first = parsed.instances.get(first, first)
            if first in imports:
                paths, name = imports[first]
                symbol = rest[-1] if rest else name
                ids = [i for p in paths for i in definitions.get((p, symbol), ())]
                if rest and name and any((p, name) in definitions for p in paths):
                    # In a module with several classes implementing the same method,
                    # restrict instance calls to the class that was actually imported.
                    ids = [i for i in ids if graph.nodes[owners_by_id[i]].symbol == name]
                elif path.endswith(".py"):
                    ids = [i for i in ids if graph.kinds[owners_by_id[i]] == "Module"]
                if len(ids) == 1:
                    return ids[0], 0.75 if rest else 1.0
            elif not rest or first in {"self", "this"}:
                ids = definitions.get((path, rest[-1] if rest else first), ())
                if len(ids) == 1:
                    return ids[0], 1.0
            return None

        # A call belongs to its innermost enclosing function, or the module.
        owners = {}
        for node in by_path[path]:
            span = graph.nodes[node]
            if graph.kinds[node] in {"Class", "Function", "Interface"}:
                for line in range(span.start_line, span.end_line + 1):
                    owners[line] = node
        classes = {
            graph.nodes[n].start_line: n
            for n in by_path[path]
            if graph.kinds[n] in {"Class", "Interface"}
        }
        for line, base in parsed.bases:
            if resolved := resolve(base):
                link(classes.get(line, container), resolved[0], "INHERITS")
        for line, target, keys in parsed.calls:
            caller = owners.get(line, container)
            if resolved := resolve(target):
                link(caller, resolved[0], "DIRECT_CALLS", resolved[1])
            if KEY_CALL.search(target.split(".")[-1]):
                for key in keys:
                    if _valid_key(key):
                        events[key].add(caller)

    for path, lines in documents.items():
        sections = by_path[path] or [containers[path]]
        for node in sections:
            span = graph.nodes[node]
            text = "\n".join(lines[span.start_line - 1 : span.end_line])
            for name in sorted(set(re.findall(r"\b\w+\b", text))):
                if len(by_name.get(name, ())) == 1:
                    link(node, by_name[name][0], "DOC_MENTIONS")

    for sites in events.values():
        if 2 <= len(sites) <= 12:  # reject hubs before generating the quadratic clique
            for src, dst in combinations(sorted(sites), 2):
                link(src, dst, "REGISTRY_EVENT_LINK", 0.65)
    graph.edges = [
        GraphEdge(source_id=a, target_id=b, kind=k, confidence=w) for a, b, k, w in sorted(edges)
    ]
    return graph
