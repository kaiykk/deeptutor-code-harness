"""Read-only report projection. There are no engine or evaluator imports here."""

from pathlib import Path
from typing import Literal, TypeVar

from fastapi import APIRouter, HTTPException, Response

from code_harness.contracts import (
    BatchSummary,
    EvalSummary,
    EvolutionHistory,
    PendingRun,
    Report,
    TraceRecord,
)

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"
PREVIEW = ROOT / "fixtures/contract_preview"
PENDING = PendingRun(
    status="PENDING_RUN", mode="real", is_contract_preview=False, data=None
)
Mode = Literal["real", "preview"]
Split = Literal["dev", "holdout"]
Category = Literal["C1", "C2", "C3", "C4"]
T = TypeVar("T", bound=Report)
router = APIRouter(prefix="/eval-lab")


def _read(
    response: Response, mode: Mode, filename: str, model: type[T]
) -> list[T] | None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-CodeTutor-Data-Mode"] = mode
    if mode == "preview":
        response.headers["X-CodeTutor-Contract-Preview"] = "true"
    folder = PREVIEW if mode == "preview" else REPORTS
    path = folder / filename
    try:
        if folder.is_symlink() or path.is_symlink():
            raise ValueError
        with path.open("rb") as stream:
            chunks = stream if filename.endswith(".jsonl") else [stream.read()]
            records = [
                model.model_validate_json(chunk) for chunk in chunks if chunk.strip()
            ]
        # The generated validator checks nested IDs and marker consistency.
        # Also bind the declared mode to the directory actually requested.
        if (not records and model is not TraceRecord) or any(
            item.mode != mode for item in records
        ):
            raise ValueError
        return records
    except FileNotFoundError:
        if mode == "real":
            return None
    except (ValueError, OSError):
        pass
    # Never reflect invalid file contents or validation exceptions to the client.
    raise HTTPException(
        500, "Report unavailable or invalid", headers=dict(response.headers)
    )


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get(
    "/summary",
    response_model=EvalSummary | PendingRun,
    responses={204: {"description": "No matching group"}},
)
def summary(
    response: Response,
    mode: Mode = "real",
    repo_id: str | None = None,
    split: Split | None = None,
    category: Literal[Category, "ALL"] | None = None,
) -> EvalSummary | PendingRun | Response:
    records = _read(response, mode, "summary.json", EvalSummary)
    if records is None:
        return PENDING
    report = records[0]
    report.groups = [
        g
        for g in report.groups
        if (repo_id is None or g.repo_id == repo_id)
        and (split is None or g.split == split)
        and (category is None or g.category == category)
    ]
    # EvalSummary.groups has minItems=1. An empty selection has no representation.
    if not report.groups:
        return Response(status_code=204, headers=dict(response.headers))
    return report


@router.get("/traces")
def traces(
    response: Response,
    mode: Mode = "real",
    repo_id: str | None = None,
    split: Split | None = None,
    category: Category | None = None,
    route_type: Literal[
        "FAST_SINGLE_HOP", "DEEP_MULTI_HOP", "CONFLICT_AUDIT", "OUT_OF_SCOPE"
    ]
    | None = None,
    executor: Literal["deepseek_api", "codex_cli", "dsh"] | None = None,
    passed: bool | None = None,
) -> list[TraceRecord] | PendingRun:
    records = _read(response, mode, "traces.jsonl", TraceRecord)
    if records is None:
        return PENDING
    # Holdout is aggregate-only, even if a producer accidentally emits a trace.
    return [
        t
        for t in records
        if t.split == "dev"
        and (split is None or t.split == split)
        and (repo_id is None or t.repo_id == repo_id)
        and (category is None or t.category == category)
        and (route_type is None or t.route_type == route_type)
        and (executor is None or t.executor == executor)
        and (passed is None or t.passed == passed)
    ]


@router.get("/evolution")
def evolution(response: Response, mode: Mode = "real") -> EvolutionHistory | PendingRun:
    records = _read(response, mode, "evolution.json", EvolutionHistory)
    return PENDING if records is None else records[0]


@router.get("/batch")
def batch(
    response: Response,
    mode: Mode = "real",
    status: Literal["PENDING", "RUNNING", "INDEXED", "DONE", "QUARANTINED"]
    | None = None,
    q: str = "",
) -> BatchSummary | PendingRun:
    records = _read(response, mode, "batch.json", BatchSummary)
    if records is None:
        return PENDING
    report = records[0]
    # Keep counts, budget and resume_count scoped to the whole run.
    report.repos = [
        repo
        for repo in report.repos
        if (status is None or repo.status == status)
        and q.strip().casefold() in repo.repo_id.casefold()
    ]
    return report
