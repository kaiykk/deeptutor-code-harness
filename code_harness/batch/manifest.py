"""Manifest validation and deterministic selection from an already pinned inventory."""

from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import Field, StringConstraints, model_validator

from code_harness.contracts import Contract

SHA = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Cost = Annotated[float, Field(ge=0)]
Timeout = Annotated[float, Field(gt=0)]
LANGUAGES = {"python": 90, "ts-js": 70, "go": 20, "rust": 20}
TIERS = {"medium": 120, "large": 60, "edge-dirty": 20}
ALIASES = {"ts": "ts-js", "js": "ts-js", "typescript": "ts-js", "javascript": "ts-js"}
HOLDOUT = "deepseek-ai/deepseek-harness"


class RepoSpec(Contract):
    repo_id: str = Field(pattern=r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*$")
    git_url: str = Field(pattern=r"^https://[A-Za-z0-9.-]+(?::[0-9]+)?/[A-Za-z0-9_./-]+$")
    commit_sha: SHA
    split: Literal["dev", "holdout", "batch_scale"]
    primary_languages: list[Name] = Field(default_factory=list)
    size_tier: Literal["medium", "large", "edge-dirty"] | None = None
    domain: Name | None = None
    target_questions: int = Field(gt=0)
    max_cost_usd: Cost | None
    timeout_sec: Timeout | None

    @model_validator(mode="before")
    @classmethod
    def from_legacy(cls, data):
        # The frozen Phase 1 manifest omits URL and stratification metadata.
        if isinstance(data, dict) and data.get("split") in ("dev", "holdout"):
            return {"git_url": f"https://github.com/{data.get('repo_id')}.git", **data}
        return data

    @property
    def language(self) -> str:
        first = self.primary_languages[0].lower()
        return ALIASES.get(first, first)

    @model_validator(mode="after")
    def check_repo(self) -> Self:
        if self.repo_id.startswith("FIXTURE_") or self.commit_sha == "0" * 40:
            raise ValueError("expected a real repo_id and a pinned SHA")
        slug = self.git_url.split("/", 3)[-1].removesuffix(".git").lower()
        if slug != self.repo_id.lower():
            raise ValueError("git_url must match repo_id")
        if slug == HOLDOUT and self.split != "holdout":
            raise ValueError("locked holdout")
        if self.split == "batch_scale":
            if not self.primary_languages or self.language not in LANGUAGES:
                raise ValueError("unsupported primary language")
            if not self.size_tier or not self.domain or self.target_questions != 10:
                raise ValueError("scale requires size_tier, domain and 10 questions")
            if self.timeout_sec is None or self.max_cost_usd is None:
                raise ValueError("scale requires explicit limits")
        return self


def _unique(repos: list[RepoSpec]) -> None:
    if len({r.repo_id.lower() for r in repos}) != len(repos):
        raise ValueError("duplicate repo_id")


def validate_strata(repos: list[RepoSpec]) -> None:
    _unique(repos)
    if any(r.split != "batch_scale" for r in repos):
        raise ValueError("scale repos only")
    if Counter(r.language for r in repos) != LANGUAGES:
        raise ValueError(f"expected language counts {LANGUAGES}")
    if Counter(r.size_tier for r in repos) != TIERS:
        raise ValueError(f"expected size counts {TIERS}")


class Manifest(Contract):
    max_cost_usd: Cost | None
    timeout_sec: Timeout | None
    repos: list[RepoSpec] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def check_batch(self) -> Self:
        _unique(self.repos)
        if any(r.split == "batch_scale" for r in self.repos):
            if any(r.split != "batch_scale" for r in self.repos):
                raise ValueError("golden and scale runs must be separate")
            if self.max_cost_usd is None or self.timeout_sec is None:
                raise ValueError("scale requires global limits")
            if len(self.repos) == 200:
                validate_strata(self.repos)
        return self

    def require_limits(self):
        if any(x.max_cost_usd is None or x.timeout_sec is None for x in [self, *self.repos]):
            raise ValueError(
                "set global and per-repository max_cost_usd and timeout_sec before running"
            )


class _Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise ValueError("duplicate YAML key")
        return mapping


def load_manifest(path: str | Path) -> Manifest:
    path = Path(path)
    data = yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)
    manifest = Manifest.model_validate(data)
    if path.name == "batch_200.yaml":
        validate_strata(manifest.repos)
    expected = {"phase1a_2repos.yaml": 2, "phase1b_3repos.yaml": 3}.get(path.name)
    if expected and (len(manifest.repos) != expected or manifest.repos[0].split == "batch_scale"):
        raise ValueError("invalid Phase 1 manifest")
    return manifest


def build_batch_200(
    candidates: list[RepoSpec], *, max_cost_usd: float, timeout_sec: float
) -> Manifest:
    """Bipartite max flow meets both margins even for skewed candidate inventories."""
    _unique(candidates)
    buckets = defaultdict(lambda: defaultdict(deque))
    capacity = defaultdict(Counter)

    def edge(a, b, n):
        capacity[a][b] = n
        capacity[b][a] = 0

    for lang, n in LANGUAGES.items():
        edge("start", lang, n)
    for tier, n in TIERS.items():
        edge(tier, "end", n)
    for repo in sorted(candidates, key=lambda r: r.repo_id):
        if repo.split != "batch_scale":
            raise ValueError("scale repos only")
        buckets[repo.language, repo.size_tier][repo.domain].append(repo)
    # Try approximately proportional cells first, then allow any feasible allocation.
    for lang, nl in LANGUAGES.items():
        for tier, nt in TIERS.items():
            edge(lang, tier, min(nl * nt // 200, sum(map(len, buckets[lang, tier].values()))))

    def augment():
        parent = {"start": None}
        queue = deque(["start"])
        while queue:
            a = queue.popleft()
            for b, n in capacity[a].items():
                if n > 0 and b not in parent:
                    parent[b] = a
                    queue.append(b)
        if "end" not in parent:
            return False
        b = "end"
        while b != "start":
            a = parent[b]
            capacity[a][b] -= 1
            capacity[b][a] += 1
            b = a
        return True

    while augment():
        pass
    for (lang, tier), groups in buckets.items():
        capacity[lang][tier] = sum(map(len, groups.values())) - capacity[tier][lang]
    while augment():
        pass
    if sum(capacity["start"].values()):
        raise ValueError("insufficient candidates for language and size quotas")

    # Rotate domains within cells and interleave cells so --limit doesn't take a single block.
    selected = []
    for (lang, tier), groups in sorted(buckets.items()):
        domains = deque(groups[k] for k in sorted(groups))
        count = capacity[tier][lang]
        for i in range(count):
            group = domains.popleft()
            selected.append(((i + 0.5) / count, group.popleft()))
            if group:
                domains.append(group)
    repos = [r for _, r in sorted(selected, key=lambda item: item[0])]
    return Manifest(max_cost_usd=max_cost_usd, timeout_sec=timeout_sec, repos=repos)
