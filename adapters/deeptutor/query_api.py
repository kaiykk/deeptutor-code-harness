"""Variant A. Only the server's pinned dev allowlist can select local data."""

from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from code_harness.contracts import TraceRecord

ROOT = Path(__file__).resolve().parents[2]
INDEX_DIR = ROOT / "data/indices"
REPOS = ROOT / "data/cloned_repos"
MANIFEST = ROOT / "manifests/phase1a_2repos.yaml"
router = APIRouter()


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    repo_id: str = Field(min_length=1, max_length=180)
    commit_sha: str = Field(pattern="^[a-f0-9]{40}$")
    query: str = Field(min_length=1, max_length=4096)


def _available():
    import yaml

    from code_harness.graph import namespace

    for repo in yaml.safe_load(MANIFEST.read_text())["repos"]:
        if repo["split"] != "dev":
            continue
        pair = (repo["repo_id"], repo["commit_sha"])
        key = namespace(*pair)
        folder = INDEX_DIR / key
        root = REPOS / key
        if (
            root.is_dir()
            and not root.is_symlink()
            and not folder.is_symlink()
            and all(
                (folder / file).is_file() and not (folder / file).is_symlink()
                for file in ("meta.json", "graph.json", "bm25.json", "vectors.npy")
            )
        ):
            yield pair, root


@lru_cache(maxsize=1)
def _index(directory, repo_id, commit_sha):
    from code_harness.graph import load_index

    return load_index(directory, repo_id, commit_sha)


@router.get("/indices")
def indices(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return [{"repo_id": repo, "commit_sha": sha} for (repo, sha), _ in _available()]


@router.post("/query", response_model=TraceRecord)
def query(request: Query, response: Response):
    from code_harness.router import run_query

    response.headers["Cache-Control"] = "no-store"
    response.headers["X-CodeTutor-Evaluation"] = "PENDING_RUN"
    pair = (request.repo_id, request.commit_sha)
    root = dict(_available()).get(pair)
    if root is None:
        raise HTTPException(404, "Pinned dev index unavailable")
    try:
        return run_query(_index(INDEX_DIR, *pair), root, request.query)
    except Exception:
        # Keep provider diagnostics, local paths and model output out of HTTP errors.
        raise HTTPException(503, "Query unavailable") from None
