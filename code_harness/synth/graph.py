"""Conservative standalone Python graph and frozen GraphSubgraph adapter."""

import ast
import re
from collections import defaultdict
from pathlib import PurePosixPath

from code_harness.contracts import GraphEdge, GraphNode, GraphSubgraph

DOC_SUFFIXES = {".md", ".rst", ".mdx", ".adoc"}
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".rs"}


def is_doc(path: str):
    p = PurePosixPath(path)
    return p.suffix.lower() in DOC_SUFFIXES or p.name.lower() == "readme"


def _module(path):
    parts = PurePosixPath(path).with_suffix("").parts
    return parts[:-1] if parts[-1] == "__init__" else parts


def _imports(path, tree):
    imported = {}
    for item in tree.body:
        if isinstance(item, ast.ImportFrom):
            base = PurePosixPath(path).parts[: -item.level] if item.level else ()
            module = tuple(item.module.split(".")) if item.module else ()
            for alias in item.names:
                imported[alias.asname or alias.name] = (*base, *module, alias.name)
        elif isinstance(item, ast.Import):
            for alias in item.names:
                name = alias.name.split(".")[0]
                imported[alias.asname or name] = (
                    tuple(alias.name.split(".")) if alias.asname else (name,)
                )
    return imported


def _calls(node):
    """Avoid attributing calls in nested definitions to their parent."""
    stack = list(node.body)
    while stack:
        item = stack.pop()
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(item, ast.Call):
            expr = item.func
            attrs = []
            while isinstance(expr, ast.Attribute):
                attrs.append(expr.attr)
                expr = expr.value
            if isinstance(expr, ast.Name):
                yield (expr.id, *reversed(attrs))
        stack.extend(ast.iter_child_nodes(item))


def _python_file(path, text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return
    imports = _imports(path, tree)
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        ident = f"{path}:{node.lineno}:{node.name}"
        definition = GraphNode(
            node_id=ident,
            symbol=node.name,
            file_path=path,
            start_line=node.lineno,
            end_line=node.end_lineno,
        )
        targets = set()
        # Only explicitly imported call targets qualify as cross-file evidence.
        shadowed = {item.arg for item in ast.walk(node) if isinstance(item, ast.arg)}
        shadowed.update(
            item.id
            for item in ast.walk(node)
            if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)
        )
        for root, *suffix in _calls(node):
            if root in imports and root not in shadowed:
                targets.add((*imports[root], *suffix))
        yield definition, targets, imports.values()


def python_graph(files: dict[str, str]) -> GraphSubgraph:
    definitions = defaultdict(list)
    calls = []
    nodes = []
    for path, text in sorted(files.items()):
        if not path.endswith(".py"):
            continue
        for node, targets, _ in _python_file(path, text):
            nodes.append(node)
            module = _module(path)
            for i in range(len(module)):
                definitions[(*module[i:], node.symbol)].append(node.node_id)
            calls.extend((node.node_id, target) for target in targets)
    edges = []
    for source, target in sorted(set(calls)):
        matches = definitions[target]
        if len(matches) == 1:
            edges.append(
                GraphEdge(source_id=source, target_id=matches[0], kind="DIRECT_CALLS", confidence=1)
            )
    return GraphSubgraph(nodes=nodes, edges=edges)


def _definition(node, lines):
    name = re.escape(node.symbol.split(".")[-1])
    # Non-Python spans come from the external parser. Reject bare mentions and comments.
    declaration = (
        rf"^\s*(?:(?:pub|export|default|async|declare|abstract|static|public)\s+)*"
        rf"(?:function|fn|class|const|let|var|type|interface|struct|enum|func)\s+{name}\b"
    )
    return re.search(declaration, lines[node.start_line - 1])


def _references(source, target, lines, kind):
    """Source check for external TS/JS, Go and Rust edges."""
    text = "\n".join(lines[source.start_line - 1 : source.end_line])
    name = target.symbol.split(".")[-1]
    if kind == "IMPORTS":
        return any(
            re.search(rf"^\s*(?:import|use)\b.*\b{re.escape(name)}\b", line) for line in lines
        )
    return re.search(rf"\b{re.escape(name)}\s*\(", text)


def _location(node):
    return (node.file_path, node.start_line, node.end_line, node.symbol)


def check_python_sources(files, evidence, chains):
    """Reparse only cited files, without rebuilding a completed index."""
    spans = {}
    for path in {e.file_path for e in evidence if e.file_path.endswith(".py")}:
        for node, targets, imports in _python_file(path, files[path]):
            spans[_location(node)] = (targets, imports)
    for e in evidence:
        if e.file_path.endswith(".py") and _location(e) not in spans:
            raise ValueError("stale definition")
    for a, b, kind in chains:
        if a.file_path.endswith(".py"):
            calls, imports = spans[_location(a)]
            targets = calls if kind == "DIRECT_CALLS" else imports
            destination = (*_module(b.file_path), b.symbol)
            if not any(destination[-len(path) :] == path for path in targets):
                raise ValueError("stale call or import")


def verified_graph(files: dict[str, str], graph: GraphSubgraph | None):
    """Resolve only definition nodes with source spans and strong cross-file edges."""
    if graph is None:
        graph = python_graph(files)
    lines = {}
    nodes = {}
    if len({n.node_id for n in graph.nodes}) != len(graph.nodes):
        raise ValueError("duplicate node id")
    for node in graph.nodes:
        path = node.file_path
        if path not in files or PurePosixPath(path).suffix not in SOURCE_SUFFIXES:
            continue
        if path.endswith(".py"):
            nodes[node.node_id] = node
            continue
        if path not in lines:
            lines[path] = files[path].splitlines()
        if node.start_line <= node.end_line <= len(lines[path]) and _definition(node, lines[path]):
            nodes[node.node_id] = node
    edges = defaultdict(dict)
    for edge in graph.edges:
        a, b = edge.source_id, edge.target_id
        if (
            edge.kind not in {"DIRECT_CALLS", "IMPORTS"}
            or edge.confidence != 1
            or a not in nodes
            or b not in nodes
            or nodes[a].file_path == nodes[b].file_path
        ):
            continue
        if nodes[a].file_path.endswith(".py") or _references(
            nodes[a], nodes[b], lines[nodes[a].file_path], edge.kind
        ):
            edges[a][b] = min(edge.kind, edges[a].get(b, edge.kind))
    return nodes, edges
