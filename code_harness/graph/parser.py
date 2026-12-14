"""Source facts only. Resolution and cross-file edges live in builder.py."""

import ast
import importlib
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from .files import DOCS, LANGUAGES


class Symbol(NamedTuple):
    kind: str
    name: str
    first: int
    last: int
    exported: bool = False


@dataclass
class Facts:
    symbols: list[Symbol] = field(default_factory=list)
    # local name -> (module specifier, imported name or empty for namespace)
    imports: dict[str, tuple[str, str]] = field(default_factory=dict)
    instances: dict[str, str] = field(default_factory=dict)
    calls: list[tuple[int, str, list[str]]] = field(default_factory=list)
    bases: list[tuple[int, str]] = field(default_factory=list)
    parse_degraded: bool = False


@lru_cache
def _grammar(language):
    from tree_sitter import Language

    package = "typescript" if language == "tsx" else language
    module = importlib.import_module("tree_sitter_" + package)
    entry = "language_" + language if package == "typescript" else "language"
    return Language(getattr(module, entry)())


def _imports(facts, language, text):
    if language == "python":
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                for item in node.names:
                    name = item.asname or item.name.split(".")[0]
                    facts.imports[name] = (item.name if item.asname else name, "")
            elif isinstance(node, ast.ImportFrom):
                module = "." * node.level + (node.module or "")
                for item in node.names:
                    facts.imports[item.asname or item.name] = (module, item.name)
    elif language in {"javascript", "typescript", "tsx"}:
        pattern = r"""(?m)^\s*import\s+(?:type\s+)?([\w\s,*{}$]+?)\s+from\s+['"]([^'"]+)"""
        for names, module in re.findall(pattern, text):
            for item in names.replace("{", ",").replace("}", "").split(","):
                parts = item.strip().removeprefix("type ").split()
                if parts:
                    facts.imports[parts[-1]] = (module, "" if parts[0] == "*" else parts[0])
        for alias, module in re.findall(r"""(\w+)\s*=\s*require\(['"]([^'"]+)['"]\)""", text):
            facts.imports[alias] = (module, "")
    elif language == "go":
        for alias, module in re.findall(r'(?m)^\s*(?:import\s+)?(?:(\w+)\s+)?"([\w./-]+)"', text):
            facts.imports[alias or module.split("/")[-1]] = (module, "")
    elif language == "rust":
        for module, name, alias in re.findall(r"use\s+([\w:]+)::(\w+)(?:\s+as\s+(\w+))?;", text):
            facts.imports[alias or name] = (module.removeprefix("crate::").replace("::", "/"), name)
    for var, cls in re.findall(r"\b(\w+)\s*=\s*(?:new\s+)?([A-Z]\w*)\s*\(", text):
        facts.instances[var] = cls


KINDS = {
    "function_definition": "Function",
    "function_declaration": "Function",
    "function_item": "Function",
    "method_declaration": "Function",
    "method_definition": "Function",
    "class_definition": "Class",
    "class_declaration": "Class",
    "struct_item": "Class",
    "trait_item": "Interface",
    "interface_declaration": "Interface",
    "const_item": "ConfigKey",
    "const_spec": "ConfigKey",
}


def _text(node):
    return node.text.decode() if node else ""


def _tree(facts, language, source):
    from tree_sitter import Parser

    root = Parser(_grammar(language)).parse(source.encode()).root_node
    if root.has_error:
        raise SyntaxError
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(reversed(node.named_children))
        get = node.child_by_field_name
        line = node.start_point.row + 1
        kind = KINDS.get(node.type)
        name = _text(get("name"))
        if node.type == "type_spec":
            kind = "Interface" if get("type").type == "interface_type" else "Class"
        elif node.type == "variable_declarator":
            value = get("value")
            if value and value.type in {"arrow_function", "function_expression"}:
                kind = "Function"
            elif name.isupper():
                kind = "ConfigKey"
        elif node.type == "assignment" and _text(get("left")).isupper():
            name, kind = _text(get("left")), "ConfigKey"
        if kind and name:
            parent = node.parent.parent if node.type == "variable_declarator" else node.parent
            exported = (
                parent.type == "export_statement"
                or (language == "python" and parent.type == "module" and not name.startswith("_"))
                or (language == "go" and name[0].isupper())
                or (
                    language == "rust"
                    and any(c.type == "visibility_modifier" for c in node.children)
                )
            )
            facts.symbols.append(Symbol(kind, name, line, node.end_point.row + 1, exported))
            if get("superclasses"):
                facts.bases.extend(
                    (line, _text(base)) for base in get("superclasses").named_children
                )
        elif node.type == "extends_clause":
            facts.bases.append((node.parent.parent.start_point.row + 1, _text(get("value"))))
        elif node.type in {"call", "call_expression", "new_expression"}:
            target = _text(get("function") or get("constructor")).replace("::", ".")
            args = get("arguments")
            keys = (
                [
                    _text(c)[1:-1]
                    for c in args.named_children
                    if c.type in {"string", "string_literal", "interpreted_string_literal"}
                ]
                if args
                else []
            )
            facts.calls.append((line, target, keys))


def _python_ast(facts, source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            cls = isinstance(node, ast.ClassDef)
            facts.symbols.append(
                Symbol(
                    "Class" if cls else "Function",
                    node.name,
                    node.lineno,
                    node.end_lineno,
                    node.col_offset == 0 and not node.name.startswith("_"),
                )
            )
            if cls:
                facts.bases.extend((node.lineno, ast.unparse(b)) for b in node.bases)
        elif isinstance(node, ast.Call):
            facts.calls.append(
                (
                    node.lineno,
                    ast.unparse(node.func),
                    [
                        a.value
                        for a in node.args
                        if isinstance(a, ast.Constant) and isinstance(a.value, str)
                    ],
                )
            )
        elif (
            isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id.isupper()
        ):
            facts.symbols.append(
                Symbol("ConfigKey", node.targets[0].id, node.lineno, node.end_lineno, True)
            )


DECL = re.compile(
    r"\b(class|struct|interface|trait|function|def|fn|func|type)\s+(?:\([^)]*\)\s*)?(\w+)"
)
ARROW = re.compile(r"\b(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>")
METHOD = re.compile(r"(?:^|[{;])\s*(?:(?:public|private|async|static)\s+)*(\w+)\s*\([^)]*\)\s*\{")
CALL = re.compile(r"""\b([\w.]+)\s*\(\s*(?:['"]([^'"\n]+)['"])?""")


def _lexical(facts, source, language):
    lines = source.splitlines()
    for line, text in enumerate(lines, 1):
        decl = DECL.search(text)
        method = METHOD.search(text) if language in {"typescript", "tsx", "javascript"} else None
        match = decl or ARROW.search(text) or method
        if match:
            name = match.groups()[-1]
            kind = (
                {
                    "class": "Class",
                    "struct": "Class",
                    "type": "Class",
                    "interface": "Interface",
                    "trait": "Interface",
                }.get(match[1], "Function")
                if decl
                else "Function"
            )
            if match[1] == "type" and "interface" in text:
                kind = "Interface"
            last = line
            if "{" in text:
                depth = text.count("{") - text.count("}")
                while depth > 0 and last < min(len(lines), line + 256):
                    depth += lines[last].count("{") - lines[last].count("}")
                    last += 1
            exported = bool(re.search(r"\b(export|pub)\b", text)) or (
                language == "go" and name[0].isupper()
            )
            facts.symbols.append(Symbol(kind, name, line, last, exported))
            if base := re.search(r"\bextends\s+([\w.]+)", text):
                facts.bases.append((line, base[1]))
        for func, key in CALL.findall(text):
            facts.calls.append((line, func, [key] if key else []))


def parse_file(path: str, source: str) -> Facts:
    suffix = Path(path).suffix.lower()
    language = LANGUAGES.get(suffix)
    lines = source.splitlines()
    facts = Facts()
    if suffix in DOCS:
        headings = [
            (i, t.lstrip("# ").strip())
            for i, t in enumerate(lines, 1)
            if re.match(r"^#{1,6}\s+\S", t)
        ]
        for (i, name), (end, _) in zip(headings, headings[1:] + [(len(lines) + 1, "")]):
            facts.symbols.append(Symbol("DocSection", name or Path(path).stem, i, end - 1))
    elif not language:
        for i, text in enumerate(lines, 1):
            if key := re.match(r"""^\s*["']?([\w.-]+)["']?\s*[:=]""", text):
                facts.symbols.append(Symbol("ConfigKey", key[1], i, i))
    else:
        try:
            _tree(facts, language, source)
        except Exception:  # Missing/incompatible optional grammar or a malformed tree.
            facts = Facts(parse_degraded=True)
            try:
                if language == "python":
                    _python_ast(facts, source)
                else:
                    _lexical(facts, source, language)
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                facts = Facts(parse_degraded=True)
                _lexical(facts, source, language)
        try:
            _imports(facts, language, source)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            facts.parse_degraded = True
    return facts
