"""One-shot boundary for validated numeric aggregates or a fixed failure code."""

from contextlib import redirect_stderr, redirect_stdout
from contextvars import ContextVar
from enum import Enum
from functools import cache
import json
import multiprocessing
import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from code_harness.batch.budget import GlobalBudgetExceeded, RepoBudgetExceeded
from code_harness.contracts import Slice, TraceRecord
from eval_suite.datasets.validate_dataset import PINS, load_dev
from eval_suite.scoring.judges import JudgeParseError

_blind = ContextVar("blind", default=False)


class BlindError(Enum):
    STD = "BLIND_STD_EXCEEDED"
    BUDGET = "BLIND_BUDGET_EXCEEDED"
    JUDGE = "BLIND_JUDGE_PARSE_ERROR"
    VALIDATION = "BLIND_VALIDATION_ERROR"
    INTERNAL = "BLIND_INTERNAL_ERROR"


class StdExceeded(RuntimeError):
    pass


# Match the entire frame, never forward arbitrary JSON strings from the child.
_ERROR_FRAMES = {e: json.dumps({"error_code": e.value}).encode() for e in BlindError}
_FRAME_CODES = {frame: code for code, frame in _ERROR_FRAMES.items()}


def _failure(exc):
    if isinstance(exc, StdExceeded):
        return BlindError.STD
    if isinstance(exc, (GlobalBudgetExceeded, RepoBudgetExceeded)):
        return BlindError.BUDGET
    if isinstance(exc, JudgeParseError):
        return BlindError.JUDGE
    if isinstance(exc, ValueError):
        return BlindError.VALIDATION
    return BlindError.INTERNAL


def require_blind():
    if not _blind.get() or multiprocessing.parent_process() is None:
        raise PermissionError("Holdout requires a blind child process")


@cache
def _dev_index():
    return {q.id: q for q in load_dev()}


def require_dev(trace: TraceRecord):
    q = _dev_index().get(trace.sample_id)
    if (
        q is None
        or trace.split != "dev"
        or trace.mode != "real"
        or trace.is_contract_preview
        or any((c.repo_id, c.commit_sha) != (q.repo_id, q.commit_sha) for c in trace.citations)
        or (trace.repo_id, trace.commit_sha, trace.query, trace.category)
        != (q.repo_id, q.commit_sha, q.query, q.kind)
    ):
        raise ValueError("only locked Dev traces permitted")
    return q


class HoldoutMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)
    holdout_composite_mean: float = Field(ge=0, le=1)
    holdout_composite_std: float = Field(ge=0, le=1)
    category_means: dict[Literal["C1", "C2", "C3", "C4"], float]
    holdout_hard_hallucinations: int = Field(ge=0)
    holdout_c4_false_answers: int = Field(ge=0)
    avg_cost_usd: float = Field(ge=0)
    p95_latency_ms: float = Field(ge=0)

    @model_validator(mode="after")
    def complete(self):
        if len(self.category_means) != 4 or not all(0 <= x <= 1 for x in self.category_means.values()):
            raise ValueError("incomplete category means")
        return self


def _child(pipe, operation, args):
    # Never return pickled objects, exception strings, logs, traces or partial results.
    with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
        try:
            from .gate import _blind_run

            _blind.set(True)
            result = _blind_run(operation, *args)
            adapter = _adapter(operation)
            payload = adapter.dump_json(result)
            _check(operation, payload)
        except BaseException as exc:
            payload = _ERROR_FRAMES[_failure(exc)]
        try:
            pipe.send_bytes(payload)
        finally:
            pipe.close()


def _adapter(operation):
    if operation not in ("metrics", "summary"):
        raise ValueError("unknown blind operation")
    return TypeAdapter(HoldoutMetrics if operation == "metrics" else list[Slice])


def _check(operation, payload):
    result = _adapter(operation).validate_json(payload)
    if operation == "summary":
        if (
            len(result) != 5
            or {g.category for g in result} != {"ALL", "C1", "C2", "C3", "C4"}
            or any(
                g.repo_id != PINS["holdout"]["repo_id"]
                or g.split != "holdout"
                or g.B4 is not None
                or g.B1.repeats != 3
                or (g.B1.paired.against, g.B2.paired.against, g.B3.paired.against)
                != ("B0", "B0", "B2")
                for g in result
            )
        ):
            raise ValueError("invalid blind slices")
    return result


def _isolated(operation, *args, timeout):
    # A first blind invocation may include a cold local index of the entire repository.
    timeout += getattr(args[0], "indexing_timeout", 0) if args else 0
    ctx = multiprocessing.get_context("spawn")
    reader, writer = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_child, args=(writer, operation, args))
    process.start()
    writer.close()
    error = BlindError.INTERNAL
    try:
        if reader.poll(timeout):
            payload = reader.recv_bytes(65536)
            if payload in _FRAME_CODES:
                error = _FRAME_CODES[payload]
            elif payload:
                return _check(operation, payload)
    except (ValueError, OSError, EOFError):
        pass
    finally:
        reader.close()
        process.join(1)
        if process.is_alive():
            process.kill()
            process.join()
    raise RuntimeError(error.value) from None


def evaluate_holdout_blind(
    factory, baseline, policy, *, timeout=7200, enforce_std_cap: bool = True
) -> HoldoutMetrics:
    return _isolated("metrics", factory, baseline, policy, enforce_std_cap, timeout=timeout)
