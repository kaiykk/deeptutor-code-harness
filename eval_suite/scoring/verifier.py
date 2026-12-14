"""Default citation verifier. Scope source reads to a pre-filtered pinned file list."""

from functools import lru_cache
from hashlib import sha256
import subprocess

from code_harness.contracts import Citation
from eval_suite.datasets.validate_dataset import PINS


def pinned_verifier(split, clone, files):
    pin = PINS[split]
    allowed = frozenset(files)
    git = ["git", "-C", str(clone)]
    revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    if revision != pin["commit_sha"]:
        raise ValueError("wrong verifier revision")

    @lru_cache(maxsize=128)
    def read(path):
        if path not in allowed:
            return None
        result = subprocess.run([*git, "show", f"{revision}:{path}"], capture_output=True, check=True)
        return result.stdout.decode().splitlines()

    def verify(request, claim):
        if (request.repo_id, request.commit_sha) != (pin["repo_id"], revision):
            raise ValueError("wrong verifier namespace")
        lines = read(claim.file_path)
        valid = lines is not None and 1 <= claim.start_line <= claim.end_line <= len(lines)
        excerpt = "\n".join(lines[claim.start_line - 1 : claim.end_line]) if valid else ""
        hit = valid and any(
            claim.symbol in s for s in lines[max(0, claim.start_line - 6) : claim.end_line + 5]
        )
        return Citation(
            **claim.model_dump(),
            repo_id=request.repo_id,
            commit_sha=revision,
            path_exists=lines is not None,
            lines_valid=valid,
            symbol_hit=hit,
            excerpt=excerpt,
            excerpt_hash=sha256(excerpt.encode()).hexdigest(),
        )

    return verify
