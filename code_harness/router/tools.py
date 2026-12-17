"""Literal, bounded filesystem tools. No shell, patterns or network."""

from pathlib import Path
import re

from code_harness.graph.files import LANGUAGES, read_source, source_paths


def source_links(text):
    """Relative multi-component source paths only. A link is never used directly as a path."""
    for name in re.findall(r"(?<![\w./-])(?:[\w-]+/)+[\w.-]+", text):
        if Path(name).suffix.lower() in LANGUAGES:
            yield name


def _line_ranker(keywords):
    from code_harness.graph.store import terms

    literals = {w.lower() for w in keywords}
    wanted = set(terms(" ".join(keywords)))

    def score(line):
        lower = line.lower()
        hits = len(wanted.intersection(terms(line))) + sum(2 for w in literals if w in lower)
        header = lower.lstrip().startswith(("from ", "import ", "use ", "#include"))
        return hits, not header

    return score


def grep_symbol(
    repo_root: Path, pattern: str, *, pins=None, diversify=False, prefer_links=False, keywords=()
) -> list[tuple[str, int]]:
    if not pattern.strip() or len(pattern) > 128:
        return []
    root = Path(repo_root)
    matches = []
    ranked = []
    score = _line_ranker(keywords)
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
                    hits, body = score(content)
                    priority = (linked, body, hits, invoked)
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
        return [hit for _, hit in sorted(ranked, key=lambda pair: pair[0], reverse=True)]
    return matches


def read_file_range(repo_root: Path, file_path: str, start: int, end: int, *, pins=None) -> str:
    if not 1 <= start <= end < start + 80:
        return ""
    text = read_source(Path(repo_root), file_path, pins)
    if not text:
        return ""
    return "\n".join(text.splitlines()[start - 1 : end])[:2400]


def focused_window(source, start, end, keywords, *, target_span=None, char_limit=2400):
    """Choose a 50-line excerpt, keeping the best line inside the requested match."""
    lines = source.splitlines()[start - 1 : end]
    width = 50
    first = 0
    if len(lines) > width or sum(map(len, lines)) + len(lines) > char_limit:
        score = _line_ranker(keywords)
        lo, hi = target_span or (start, end)
        candidates = range(max(0, lo - start), min(len(lines), hi - start + 1))
        target = max(candidates, key=lambda i: score(lines[i]), default=0)
        first = max(0, min(target - 12, len(lines) - width))
        size = sum(len(line) + 1 for line in lines[first : target + 1])
        while first < target and size > char_limit + 1:
            size -= len(lines[first]) + 1
            first += 1
    return start + first, "\n".join(lines[first : first + width])[:char_limit].rstrip("\n")
