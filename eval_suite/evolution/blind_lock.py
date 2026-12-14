"""One-shot process boundary. Only validated numeric aggregates cross back."""

from contextlib import redirect_stderr, redirect_stdout
from contextvars import ContextVar
from functools import cache
import multiprocessing
import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from code_harness.contracts import Slice, TraceRecord
from eval_suite.datasets.validate_dataset import PINS, load_dev

_blind = ContextVar("blind", default=False)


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
            pipe.send_bytes(payload)
        except BaseException:
            pipe.send_bytes(b"")
        finally:
            pipe.close()


def _adapter(operation):
    return TypeAdapter(HoldoutMetrics if operation == "metrics" else list[Slice])


def _check(operation, payload):
    result = _adapter(operation).validate_json(payload)
    if operation == "summary":
        if (
            len(result) != 5
            or {g.category for g in result} != {"ALL", "C1", "C2", "C3", "C4"}
            or any(g.repo_id != PINS["holdout"]["repo_id"] or g.split != "holdout" for g in result)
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
    try:
        if reader.poll(timeout):
            payload = reader.recv_bytes(65536)
            if payload:
                return _check(operation, payload)
    except (ValueError, OSError, EOFError):
        pass
    finally:
        reader.close()
        process.join(1)
        if process.is_alive():
            process.kill()
            process.join()
    raise RuntimeError("blind evaluation failed or timed out")


def evaluate_holdout_blind(factory, baseline, policy, *, timeout=7200) -> HoldoutMetrics:
    return _isolated("metrics", factory, baseline, policy, timeout=timeout)
