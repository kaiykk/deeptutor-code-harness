"""Literal, bounded filesystem tools. No shell, patterns or network."""

from pathlib import Path

from code_harness.graph.files import read_source, source_paths


def grep_symbol(repo_root: Path, pattern: str, *, pins=None) -> list[tuple[str, int]]:
    if not pattern.strip() or len(pattern) > 128:
        return []
    root = Path(repo_root)
    matches = []
    paths = pins if pins is not None else source_paths(root)
    for path in paths:
        text = read_source(root, path, pins)
        if not text:
            continue
        for line, content in enumerate(text.splitlines(), 1):
            if pattern in content:
                matches.append((path, line))
                if len(matches) >= 12:
                    return matches
    return matches


def read_file_range(repo_root: Path, file_path: str, start: int, end: int, *, pins=None) -> str:
    if not 1 <= start <= end < start + 80:
        return ""
    text = read_source(Path(repo_root), file_path, pins)
    if not text:
        return ""
    return "\n".join(text.splitlines()[start - 1 : end])[:2400]
