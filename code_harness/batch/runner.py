"""One writer per run, one worker per repository, one atomic checkpoint per step."""

from __future__ import annotations

import fcntl
import hashlib
import json
import random
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from code_harness.contracts import BatchSummary
from code_harness.synth import (
    InsufficientEvidence,
    python_graph,
    synthesize,
    validate_tasks,
)

from .budget import BudgetGuard, GlobalBudgetExceeded, Receipt, RepoBudgetExceeded
from .ledger import STATES, TERMINAL, Ledger
from .manifest import Manifest, RepoSpec
from .repository import MAX_REPO_BYTES, RetryableError, Scan, scan_repo, shallow_clone


def _write(path: Path, text: str):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


class _Deadline(Exception):
    pass


class _Quarantine(Exception):
    pass


@dataclass
class StepContext:
    repo: RepoSpec
    work_dir: Path
    run_id: str
    guard: BudgetGuard
    deadline: float
    max_repo_bytes: int
    step: str = ""
    _scan: Scan | None = None

    @property
    def checkout(self):
        return self.work_dir / "checkout"

    @property
    def remaining_sec(self):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise _Deadline
        return left

    @property
    def scan(self) -> Scan:
        if self._scan is None:
            self._scan = scan_repo(self.checkout, self.max_repo_bytes)
            self.guard.ledger.update(
                self.repo.repo_id,
                skipped=json.dumps(self._scan.skipped),
                scanned_bytes=self._scan.total_bytes,
            )
        if self._scan.quarantine_reason:
            raise _Quarantine(self._scan.quarantine_reason)
        return self._scan

    @property
    def files(self):
        return self.scan.files

    def paid(self, operation: str, cost_usd: float, invoke: Callable[[str], object]):
        """Authorize once and persist a JSON result. invoke MUST honor the idempotency key.

        Use a distinct stable operation per billable request, including sample and
        repeat. A crash between external completion and receipt storage can only
        be resolved by the provider or an idempotent adapter. Never store secrets
        or holdout sample text here. Return a receipt, not a raw API response.
        """
        _ = self.remaining_sec
        repo_id = self.repo.repo_id
        identity = [self.run_id, repo_id, self.repo.commit_sha, self.step, operation]
        key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        cached = self.guard.reserve(repo_id, key, cost_usd)
        if cached is None:
            result = invoke(key)
            receipt = result if isinstance(result, Receipt) else Receipt(cost_usd, result)
            cached = self.guard.settle(repo_id, key, receipt)
        return json.loads(cached)


Step = Callable[[StepContext], None]


def _clone(ctx):
    shallow_clone(ctx.repo, ctx.checkout, ctx.remaining_sec)


def _index(ctx):
    _write(ctx.work_dir / "graph.json", python_graph(ctx.files).model_dump_json())


def _synth(ctx):
    graph = json.loads((ctx.work_dir / "graph.json").read_text())
    tasks = synthesize(ctx.repo, ctx.files, graph)
    _write(ctx.work_dir / "phase2_scale.json", json.dumps([t.model_dump() for t in tasks]))


def _evaluate(ctx):
    # Offline scale smoke test only. This does not measure any model quality.
    tasks = json.loads((ctx.work_dir / "phase2_scale.json").read_text())
    graph = json.loads((ctx.work_dir / "graph.json").read_text())
    validate_tasks(tasks, ctx.repo, ctx.files, graph)


def _diagnose(ctx):
    scan = ctx.scan
    _write(
        ctx.work_dir / "scan.json",
        json.dumps({"files": len(scan.files), "bytes": scan.total_bytes, "skipped": scan.skipped}),
    )


@dataclass
class Steps:
    clone_fn: Step = _clone
    index_fn: Step = _index
    synth_fn: Step = _synth
    eval_fn: Step | None = None
    diagnose_fn: Step = _diagnose
    gate_fn: Step | None = None

    def for_repo(self, repo):
        # Never cross-dispatch scale generation, Dev evaluation, or holdout diagnosis.
        scale = repo.split == "batch_scale"
        blind = repo.split == "holdout"
        evaluate = self.gate_fn if blind else self.eval_fn
        return {
            "CLONED": self.clone_fn,
            "INDEXED": self.index_fn,
            "TASKS_READY": self.synth_fn if scale else None,
            "EVALUATED": evaluate or (_evaluate if scale else None),
            "DIAGNOSED": None if blind else self.diagnose_fn,
            "DONE": None,
        }


def _transient(exc):
    return isinstance(
        exc, (RetryableError, ConnectionError, TimeoutError, subprocess.TimeoutExpired)
    ) or getattr(exc, "status_code", None) in (408, 429, 500, 502, 503, 504)


def _process(ctx, steps, resume, global_deadline, max_retries, backoff):
    ledger = ctx.guard.ledger
    rid = ctx.repo.repo_id
    row = ledger.get(rid)
    start = time.monotonic()
    ctx.deadline = min(global_deadline, start + ctx.repo.timeout_sec - row["elapsed_ms"] / 1000)
    callbacks = steps.for_repo(ctx.repo)
    checkpoint = row["checkpoint"]
    retries = row["retries"]
    attempt = row["attempt_count"] + 1
    ledger.update(rid, attempt_count=attempt, resume_count=row["resume_count"] + int(resume))

    def elapsed():
        return row["elapsed_ms"] + (time.monotonic() - start) * 1000

    def quarantine(reason, error):
        ledger.update(
            rid,
            status="QUARANTINED",
            quarantine_reason=reason,
            last_error=error,
            elapsed_ms=elapsed(),
        )

    while checkpoint != "DONE" and not ctx.guard.halted.is_set():
        ctx.step = STATES[STATES.index(checkpoint) + 1]
        try:
            _ = ctx.remaining_sec
            if ctx.step in {"TASKS_READY", "EVALUATED"} and not callbacks["EVALUATED"]:
                # Phase 1 is index-only until the independent evaluator/gate is wired in.
                return
            if ctx.step == "CLONED":
                ctx.work_dir.mkdir(parents=True, exist_ok=True)
            callback = callbacks[ctx.step]
            if callback:
                callback(ctx)
            if ctx.step == "CLONED":
                _ = ctx.scan  # Filter before any downstream step, including custom indexers.
        except GlobalBudgetExceeded:
            ledger.stop("BUDGET_EXCEEDED_GLOBAL")
            ledger.update(rid, last_error="BUDGET_EXCEEDED_GLOBAL", elapsed_ms=elapsed())
            return
        except RepoBudgetExceeded:
            quarantine("BUDGET_EXCEEDED_REPO", "BUDGET_EXCEEDED_REPO")
            return
        except _Quarantine as exc:
            quarantine(str(exc), "SCAN_LIMIT")
            return
        except InsufficientEvidence:
            quarantine("INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE")
            return
        except Exception as exc:
            error = type(exc).__name__
            if time.monotonic() >= global_deadline:
                ledger.stop("TIMEOUT_GLOBAL")
                ledger.update(rid, last_error="TIMEOUT_GLOBAL", elapsed_ms=elapsed())
                return
            if time.monotonic() >= ctx.deadline or isinstance(exc, _Deadline):
                quarantine("TIMEOUT_REPO", error)
                return
            if not _transient(exc):
                quarantine("STEP_FAILED", error)
                return
            if retries >= max_retries:
                quarantine("RETRIES_EXHAUSTED", error)
                return
            retries += 1
            ledger.update(
                rid,
                status="FAILED_RETRYABLE",
                retries=retries,
                last_error=error,
                elapsed_ms=elapsed(),
            )
            delay = min(60, backoff * 2 ** (retries - 1)) * random.uniform(0.5, 1)
            if ctx.guard.halted.wait(min(delay, max(0, ctx.deadline - time.monotonic()))):
                return
            attempt += 1
            ledger.update(rid, attempt_count=attempt)
            continue
        checkpoint = ctx.step
        ledger.update(rid, checkpoint=checkpoint, elapsed_ms=elapsed())
        retries = 0


def run_batch(
    manifest: Manifest,
    output_dir: Path,
    *,
    steps: Steps | None = None,
    concurrency: int = 4,
    limit: int | None = None,
    resume: bool = False,
    max_retries: int = 3,
    backoff: float = 1.0,
    max_repo_bytes: int = MAX_REPO_BYTES,
) -> BatchSummary:
    """output_dir contains ledger.sqlite, private work/, and public reports/batch.json."""
    if (
        concurrency < 1
        or (limit is not None and limit < 1)
        or max_retries < 0
        or backoff < 0
        or max_repo_bytes < 1
    ):
        raise ValueError("invalid dispatch limits")
    manifest = Manifest.model_validate(manifest.model_dump())
    manifest.require_limits()
    manifest = manifest.model_copy(update={"repos": manifest.repos[:limit]})
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    steps = steps or Steps()
    with (root / ".batch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(Ledger(root / "ledger.sqlite")) as ledger:
            run_id = ledger.start(manifest, resume)
            resume = ledger.summary().resume_count > 0
            guard = BudgetGuard(ledger)
            deadline = time.monotonic() + manifest.timeout_sec
            reports = root / "reports"
            reports.mkdir(exist_ok=True)
            pending = iter(
                r for r in manifest.repos if ledger.get(r.repo_id)["status"] not in TERMINAL
            )
            active = set()

            def publish():
                summary = ledger.summary()
                _write(reports / "batch.json", summary.model_dump_json(indent=2))
                return summary

            try:
                with ThreadPoolExecutor(max_workers=concurrency) as pool:
                    while True:
                        while len(active) < concurrency and not guard.halted.is_set():
                            if time.monotonic() >= deadline:
                                ledger.stop("TIMEOUT_GLOBAL")
                                break
                            repo = next(pending, None)
                            if repo is None:
                                break
                            work = root / "work" / repo.repo_id / repo.commit_sha
                            ctx = StepContext(repo, work, run_id, guard, deadline, max_repo_bytes)
                            active.add(
                                pool.submit(
                                    _process, ctx, steps, resume, deadline, max_retries, backoff
                                )
                            )
                        if not active:
                            break
                        completed, active = wait(active, return_when=FIRST_COMPLETED)
                        for future in completed:
                            future.result()
                        publish()
            finally:
                result = publish()
            return result
