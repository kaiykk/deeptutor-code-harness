"""No model calls. Recompute all flags and excerpts from the pinned tree."""

import hashlib
import re
from pathlib import Path

from code_harness.contracts import Citation, TraceRecord
from code_harness.executor import RawCitation
from code_harness.graph.files import read_source


def verify_citation(
    repo_root: Path,
    repo_id: str,
    commit_sha: str,
    claim: RawCitation,
    *,
    pins: dict[str, str] | None = None,
) -> Citation | None:
    """None denotes coordinates unrepresentable by the frozen Citation schema."""
    start, end = claim.start_line, claim.end_line
    if min(start, end) < 1:
        return None
    text = read_source(Path(repo_root), claim.file_path, pins)
    lines = text.splitlines() if text is not None else []
    valid = start <= end <= len(lines)
    excerpt = "\n".join(lines[start - 1 : end]) if valid else ""
    context = "\n".join(lines[max(0, start - 6) : end + 5]) if valid else ""
    pattern = r"(?<!\w)" + re.escape(claim.symbol) + r"(?!\w)"
    file_anchor = claim.symbol in (claim.file_path, Path(claim.file_path).stem)
    hit = bool(valid and claim.symbol.strip() and (file_anchor or re.search(pattern, context)))
    return Citation(
        repo_id=repo_id,
        commit_sha=commit_sha,
        **claim.model_dump(),
        excerpt=excerpt,
        excerpt_hash=hashlib.sha256(excerpt.encode()).hexdigest(),
        path_exists=text is not None,
        lines_valid=valid,
        symbol_hit=hit,
    )


def inline_references_valid(answer: str, citations: list[Citation]) -> bool:
    """Reject file:line and file#Lline claims omitted from structured citations."""
    for match in re.finditer(r"(?<![\w./-])([\w./-]+\.\w+)(?::L?|#L)(\d+)(?:-L?(\d+))?", answer):
        path, start, end = match.groups()
        if len(start) > 9 or (end and len(end) > 9):
            return False
        if not any(
            c.file_path == path and c.start_line <= int(start) <= int(end or start) <= c.end_line
            for c in citations
        ):
            return False
    return True


def append_trace(path: Path, trace: TraceRecord):
    """Holdout traces remain in memory for the aggregate-only gate."""
    record = TraceRecord.model_validate_json(trace.model_dump_json())
    if record.split != "dev" or record.mode != "real":
        raise ValueError("Only real dev traces may be appended")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(record.model_dump_json() + "\n")
