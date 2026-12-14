"""Offline authoring audit. Runtime callers use only the split-specific loaders."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import subprocess

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLONES = ROOT / "data/cloned_repos"
PINS = {
    r["split"]: r for r in yaml.safe_load((ROOT / "manifests/phase1a_2repos.yaml").read_text())["repos"]
}
ROUTES = {
    "C1_SINGLE_HOP": "FAST_SINGLE_HOP",
    "C2_MULTI_HOP": "DEEP_MULTI_HOP",
    "C3_CONFLICT_AUDIT": "CONFLICT_AUDIT",
    "C4_ABSTENTION": "OUT_OF_SCOPE",
}
COUNTS = dict(zip(ROUTES, [4, 5, 3, 3], strict=True))


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True, str_min_length=1)
    file_path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    symbol: str

    @model_validator(mode="after")
    def check_range(self):
        path = PurePosixPath(self.file_path)
        if (
            path.is_absolute()
            or ".." in path.parts
            or "\\" in self.file_path
            or self.start_line > self.end_line
            or not path.suffix
        ):
            raise ValueError("invalid source span")
        return self


class Question(BaseModel):
    model_config = Evidence.model_config | ConfigDict(frozen=True)
    id: str = Field(pattern=r"^(df|dh)-c[1-4]-\d{3}$")
    repo_id: str
    commit_sha: str
    split: str
    source: str
    category: str
    expected_route: str
    query: str
    should_abstain: bool
    gold_evidence: list[Evidence]
    required_key_points: list[str] = Field(min_length=1)
    reference_answer: str
    negative_symbol: str | None = None

    @property
    def kind(self):
        return self.category[:2]

    @model_validator(mode="after")
    def check_metadata(self):
        pin = PINS.get(self.split)
        if not pin or (self.repo_id, self.commit_sha) != (pin["repo_id"], pin["commit_sha"]):
            raise ValueError("wrong split or revision")
        prefix = "df" if self.split == "dev" else "dh"
        if (
            self.source != "independent_real_docs_code"
            or ROUTES.get(self.category) != self.expected_route
            or not self.id.startswith(f"{prefix}-{self.kind.lower()}-")
        ):
            raise ValueError("invalid provenance or route")
        if self.should_abstain != (self.kind == "C4"):
            raise ValueError("wrong abstention flag")
        if self.should_abstain:
            if self.gold_evidence or not self.negative_symbol or self.negative_symbol not in self.query:
                raise ValueError("missing negative control")
        else:
            paths = {e.file_path for e in self.gold_evidence}
            if self.negative_symbol or len(paths) < (1 if self.kind == "C1" else 2):
                raise ValueError("insufficient evidence")
            if self.kind == "C3" and {p.endswith(".md") for p in paths} != {True, False}:
                raise ValueError("audit requires docs and source")
        return self


def _load(split: str) -> tuple[Question, ...]:
    path = HERE / f"phase1a_{split}.jsonl"
    content = path.read_bytes()
    if sha256(content).hexdigest() != json.loads((HERE / "checksums.json").read_text())[path.name]:
        raise ValueError("dataset checksum mismatch")
    items = tuple(Question.model_validate_json(line) for line in content.splitlines())
    if (
        any(q.split != split for q in items)
        or Counter(q.category for q in items) != COUNTS
        or len({q.id for q in items}) != 15
        or len({q.query for q in items}) != 15
    ):
        raise ValueError("invalid dataset partition")
    return items


def load_dev():
    return _load("dev")


def verify_source(repo: Path, q: Question):
    git = ["git", "-C", str(repo)]
    if subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip() != q.commit_sha:
        raise ValueError("clone does not match manifest")
    for e in q.gold_evidence:
        lines = (
            subprocess.check_output([*git, "show", f"{q.commit_sha}:{e.file_path}"]).decode().splitlines()
        )
        if e.end_line > len(lines) or not any(
            e.symbol in line for line in lines[max(0, e.start_line - 6) : e.end_line + 5]
        ):
            raise ValueError(f"{q.id}: invalid lines or missing symbol")
    if q.should_abstain:
        # Exit 1 is absence. Never treat a failed search as a passing negative.
        result = subprocess.run(
            [
                *git,
                "grep",
                "-q",
                "-I",
                "-i",
                "-F",
                "-e",
                q.negative_symbol,
                q.commit_sha,
                "--",
                ".",
                ":(exclude,glob)**/.env*",
                ":(exclude,glob)**/*.key",
                ":(exclude,glob)**/*.pem",
                ":(exclude,glob)**/config/**",
                ":(exclude,glob)**/*credentials*",
            ]
        )
        if result.returncode != 1:
            raise ValueError(f"{q.id}: negative search failed or found a match")


def validate(clones=CLONES):
    for split in ("dev", "holdout"):
        items = _load(split)
        repo = clones / items[0].repo_id.split("/")[-1]
        status = "SKIPPED (clone absent)"
        if repo.exists():
            for item in items:
                verify_source(repo, item)
            status = f"verified {sum(len(q.gold_evidence) for q in items)} spans, 3 absent controls"
        print(f"{split} {items[0].commit_sha} 15/15 schema + SHA256, 4/5/3/3, 0 ast_synth, {status}")


if __name__ == "__main__":
    validate()
