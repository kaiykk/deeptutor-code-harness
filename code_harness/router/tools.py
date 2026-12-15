"""Literal, bounded filesystem tools. No shell, patterns or network."""

from pathlib import Path
import re

from code_harness.graph.files import LANGUAGES, read_source, source_paths


def source_links(text):
    """Relative multi-component source paths only. A link is never used directly as a path."""
    for name in re.findall(r"(?<![\w./-])(?:[\w-]+/)+[\w.-]+", text):
        if Path(name).suffix.lower() in LANGUAGES:
            yield name


def grep_symbol(
    repo_root: Path, pattern: str, *, pins=None, diversify=False, prefer_links=False
) -> list[tuple[str, int]]:
    if not pattern.strip() or len(pattern) > 128:
        return []
    root = Path(repo_root)
    matches = []
    ranked = []
    paths = pins if pins is not None else source_paths(root)
    for path in paths:
        text = read_source(root, path, pins)
        if not text:
            continue
        best = None
        for line, content in enumerate(text.splitlines(), 1):
            if pattern in content:
                if diversify:
                    # Prefer a use over an import or comment in the same file.
                    linked = prefer_links and any(source_links(content))
                    invoked = pattern + "(" in content and not content.lstrip().startswith(
                        ("class ", "def ", "function ", "#", "//")
                    )
                    priority = 2 if linked else int(invoked)
                    if best is None or priority > best[0]:
                        best = (priority, line)
                    continue
                matches.append((path, line))
                if len(matches) >= 12:
                    return matches
        if best:
            ranked.append((best[0], (path, best[1])))
            if len(ranked) >= 12:
                break
    if diversify:
        return [hit for _, hit in sorted(ranked, key=lambda pair: -pair[0])]
    return matches


def read_file_range(repo_root: Path, file_path: str, start: int, end: int, *, pins=None) -> str:
    if not 1 <= start <= end < start + 80:
        return ""
    text = read_source(Path(repo_root), file_path, pins)
    if not text:
        return ""
    return "\n".join(text.splitlines()[start - 1 : end])[:2400]
