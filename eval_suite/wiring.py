"""Run as python -m eval_suite.wiring. No mode is selected implicitly."""

import argparse
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4

from code_harness.batch.ledger import Ledger
from code_harness.executor import DeepSeekApiExecutor
from code_harness.router import (
    HarnessPolicy as RoutingPolicy,
    gate_generation,
    retrieve,
)
from code_harness.verifier import verify_citation
from . import runner
from .b0_deeptutor import NativeB0, parse_claims
from .billing import Meter, client, micro_breaker, stage_cap, start_ledger
from .datasets.validate_dataset import PINS, ROOT, Evidence
from .evolution.blind_lock import require_blind, require_dev
from .indexing import MODEL, CachedMiniLM, graph_index, native, prepare_tree
from .scoring.judges import DeepSeekJSON, Sampling, single_call_judge

FULL = ROOT / ".cache/stage3b"


def policy_for(policy):
    defaults = RoutingPolicy()
    return RoutingPolicy(
        version=f"v{policy.version}",
        min_confidence=policy.fast_min_confidence,
        max_hops=policy.graph_hops,
        prefer_exact_symbol=policy.prefer_exact_symbol,
        sop_hints=" ".join((defaults.sop_hints, *policy.sop)),
    )


def graph_answer(index, root, executor, baseline, req, *, record=None, planner=None, generate=None):
    if (req.repo_id, req.commit_sha) != (index.repo_id, index.commit_sha):
        raise ValueError("graph identity drift")
    policy = policy_for(req.policy)
    found = retrieve(index, root, req.query, baseline=baseline, policy=policy, planner=planner)
    # One paid draft per cell, even when B2 will suppress the draft for insufficient evidence.
    draft = (generate or executor.execute)(req.prompt, found.evidence, hints=policy.sop_hints)
    diagnostics = dict(
        decision="ungated",
        model_abstained=draft.answer.strip().startswith("ABSTAIN"),
        confidence=found.confidence,
        route=found.route_type,
        escalated=found.escalated,
    )
    if baseline == "B1":
        text, citations, usage = draft.answer.strip(), draft.citations, draft.usage
    else:
        text, citations, usage = gate_generation(
            index, root, found, policy, draft, diagnostics=diagnostics
        )
    if record is not None:
        record(baseline, req, draft, diagnostics)
    if not draft.answer.strip():
        raise ValueError("missing structured answer")
    claims, malformed = [], 0
    for c in citations:
        try:
            claims.append(Evidence(**c.model_dump(include=set(Evidence.model_fields))))
        except ValueError:
            malformed += 1
    return runner.Answer(
        text=text,
        abstained=text.startswith("ABSTAIN"),
        claims=tuple(claims),
        malformed_citations=malformed,
        route_type=found.route_type,
        escalated=found.escalated,
        graph=found.graph,
        usage=found.usage + usage,
        retrieved=tuple((e.file_path, e.excerpt) for e in found.evidence),
        contexts=tuple(e.excerpt for e in found.evidence),
        tools=tuple(u.step.split()[1] for u in found.usage if u.step.startswith("L3 ")),
    )


def verified(index, root, req, claim):
    if (req.repo_id, req.commit_sha) != (index.repo_id, index.commit_sha):
        raise ValueError("verifier identity drift")
    return verify_citation(root, index.repo_id, index.commit_sha, claim, pins=index.graph.pins)


def answer_for_scoring(meter, baseline, backend, req):
    """Count B1 references returned in prose even if the JSON array omitted them.

    Keep the judge input unchanged. B0 already parses prose and B2/B3
    reject unlisted references in their citation gate.
    """
    answer = invoke(meter, "answer", backend, req)
    if baseline != "B1":
        return answer
    inline, malformed = parse_claims(answer.text)
    extras = tuple(c for c in inline if c not in answer.claims)
    return replace(
        answer,
        claims=answer.claims + extras,
        malformed_citations=answer.malformed_citations + malformed,
    )


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    tmp.replace(path)


def record_dev_draft(folder, meter, baseline, req, draft, diagnostics):
    """Private Dev audit only. Never add a rejected draft to a trace or judge context."""
    from scripts.check_publish_hygiene import findings, local_identifiers

    pin = PINS["dev"]
    if (req.repo_id, req.commit_sha) != (pin["repo_id"], pin["commit_sha"]):
        raise PermissionError("Dev drafts only")
    payload = draft.model_dump(mode="json", include={"answer", "citations"})
    redacted = any(findings(json.dumps(payload, ensure_ascii=False).encode(), local_identifiers()))
    directory = folder / "drafts"
    directory.mkdir(mode=0o700, exist_ok=True)
    save(
        directory / (meter.operation + ".json"),
        dict(
            baseline=baseline,
            query_sha256=sha256(req.query.encode()).hexdigest(),
            diagnostics=diagnostics,
            draft=None if redacted else payload,
            redacted=redacted,
        ),
    )


def invoke(meter, role, fn, *args, **kwargs):
    rounds = fn.max_rounds if isinstance(fn, NativeB0) else 1
    meter.arm(uuid4().hex, role, native_rounds=rounds)
    value = fn(*args, **kwargs)
    if not meter.record or meter.record["role"] != role:
        raise RuntimeError("missing settlement")
    return value


def checkpoint_dev(folder, evidence, observation):
    """Keep completed Dev cells on a gate failure without publishing partial reports."""
    trace = evidence.trace
    require_dev(trace)
    directory = folder / "cells"
    directory.mkdir(mode=0o700, exist_ok=True)
    save(
        directory / (sha256(trace.trace_id.encode()).hexdigest() + ".json"),
        dict(
            trace=trace.model_dump(),
            observation=observation.model_dump(),
            recall=evidence.recall,
            invalid_citations=evidence.invalid_citations,
        ),
    )


@contextmanager
def runtime(folder, ledger_path, split):
    if split != "dev":
        require_blind()
    start = monotonic()
    clean, pins = prepare_tree(split, folder)
    sampling = Sampling(model=MODEL)
    encoder = CachedMiniLM(folder)
    with (
        closing(encoder.db),
        closing(Ledger(ledger_path)) as ledger,
        client() as provider,
    ):
        rid = PINS[split]["repo_id"]
        first = ledger.get(rid)["checkpoint"] == "PENDING"
        if first:
            ledger.update(rid, checkpoint="CLONED")
        meter = Meter(ledger, rid, provider)
        index = graph_index(folder, split, clean, pins, encoder)
        executor = DeepSeekApiExecutor(client=meter, model=MODEL, pricing=meter)
        call = DeepSeekJSON(meter, sampling, lambda _: None, retry=False)
        judge = single_call_judge(call)
        with native(folder, clean, pins, encoder, meter, meter.cost, max_rounds=3) as kb:
            encoder.indexing = False
            kb.timeout = 300
            record = partial(record_dev_draft, folder, meter) if split == "dev" else None
            hybrid = partial(graph_answer, index, clean, executor, "B1", record=record)
            backends = {
                "B0": partial(answer_for_scoring, meter, "B0", kb),
                "B1": partial(answer_for_scoring, meter, "B1", hybrid),
            }
            for baseline in ("B2", "B3"):
                backends[baseline] = partial(
                    graph_answer,
                    index,
                    clean,
                    executor,
                    baseline,
                    record=record,
                    planner=partial(invoke, meter, "plan", executor.expand_query),
                    generate=partial(invoke, meter, "answer", executor.execute),
                )
            if first:
                ledger.update(rid, checkpoint="INDEXED")
                ledger.update(rid, checkpoint="TASKS_READY")
            # Dev stays open while the synchronous blind child runs. Subtract its time.
            other = PINS["holdout"]["repo_id"]
            prior = ledger.get(other)["elapsed_ms"]
            session = runner.Runtime(
                backends,
                partial(verified, index, clean),
                partial(invoke, meter, "judge", judge),
                sampling,
                checkpoint=partial(checkpoint_dev, folder) if split == "dev" else None,
            )
            try:
                yield session
            finally:
                nested = ledger.get(other)["elapsed_ms"] - prior if split == "dev" else 0
                elapsed = ledger.get(rid)["elapsed_ms"] + (monotonic() - start) * 1000 - nested
                ledger.update(rid, elapsed_ms=elapsed)
                if split == "dev" and first and hasattr(kb, "audit"):
                    save(folder / "b0-audit.json", kb.audit)


@dataclass(frozen=True)
class Factory:
    """Spawn-safe public configuration. No labels, clients or private callbacks."""

    folder: Path
    indexing_timeout: int = 172800

    def __call__(self, split):
        return runtime(self.folder / split, self.folder / "ledger.sqlite", split)

    def checkpoint_gate(self, record, before, after):
        save(
            self.folder / f"gate-{record.round}.json",
            dict(
                proposal=record.model_dump(),
                before=before.model_dump(),
                after=after.model_dump(),
            ),
        )

    def finish_batch(self):
        """Only called after both final split evaluations and all three decisions."""
        from decimal import Decimal

        with closing(Ledger(self.folder / "ledger.sqlite")) as ledger:
            db = ledger.db
            run = db.execute("SELECT * FROM run").fetchone()
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or run["stop_reason"]:
                raise RuntimeError("batch ledger halted or corrupt")
            total = Decimal(0)
            for pin in PINS.values():
                rid = pin["repo_id"]
                row = ledger.get(rid)
                charges = db.execute("SELECT actual, result FROM charges WHERE repo_id=?", (rid,))
                spent = Decimal(0)
                for actual, result in charges:
                    if actual is None or not result or json.loads(result)["cost_usd"] != actual:
                        raise RuntimeError("unsettled or mismatched charge")
                    spent += Decimal(str(actual))
                if (
                    row["checkpoint"] != "TASKS_READY"
                    or not spent
                    or spent != Decimal(str(row["cost_usd"]))
                ):
                    raise RuntimeError("incomplete repository ledger")
                total += spent
            if total != Decimal(str(run["used"])) or total > Decimal(str(run["cap"])):
                raise RuntimeError("batch budget mismatch")
            for pin in PINS.values():
                for stage in ("EVALUATED", "DIAGNOSED", "DONE"):
                    ledger.update(pin["repo_id"], checkpoint=stage)
            return ledger.summary()


def resume_after_dev(cap):
    """Only resume before the first blind request, never replay a paid cell."""
    from math import fsum, isclose
    from .datasets.validate_dataset import load_dev

    path = FULL / "ledger.sqlite"
    if not path.is_file():
        raise ValueError("no prior ledger")
    with closing(Ledger(path)) as ledger, ledger.transaction() as db:
        run = db.execute("SELECT * FROM run").fetchone()
        if (
            not run
            or run["resume_count"] != 0
            or run["cap"] != stage_cap(cap)
            or run["stop_reason"]
            or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute(
                "SELECT count(*) FROM charges WHERE result IS NULL OR actual IS NULL"
            ).fetchone()[0]
            or db.execute(
                "SELECT count(*) FROM charges WHERE repo_id != ?",
                (PINS["dev"]["repo_id"],),
            ).fetchone()[0]
        ):
            raise ValueError("not a settled pre-blind ledger")
        for split, pin in PINS.items():
            row = ledger.get(pin["repo_id"])
            expected = "TASKS_READY" if split == "dev" else "PENDING"
            if (
                row["commit_sha"] != pin["commit_sha"]
                or row["checkpoint"] != expected
                or row["split"] != split
            ):
                raise ValueError("unexpected repository checkpoint")
        run_id = run["run_id"]
        runs = {b: runner.Evaluation() for b in ("B0", "B1", "B2")}
        items = load_dev()
        for b, result in runs.items():
            for repeat in range(1, runner.REPEATS + 1):
                for q in items:
                    tid = f"{run_id}-final-{b}-{q.id}-{repeat}"
                    cell = json.loads(
                        (
                            FULL / "dev/cells" / (sha256(tid.encode()).hexdigest() + ".json")
                        ).read_text()
                    )
                    trace = runner.TraceRecord.model_validate(cell["trace"])
                    obs = runner.Observation.model_validate(cell["observation"])
                    require_dev(trace)
                    if (
                        (trace.run_id, trace.trace_id, trace.baseline, trace.sample_id)
                        != (run_id, tid, b, q.id)
                        or (obs.sample_id, obs.repeat, obs.category, obs.sample_score)
                        != (q.id, repeat, q.kind, trace.sample_score)
                        or obs.cost_usd != sum(u.cost_usd for u in trace.usage)
                    ):
                        raise ValueError("Dev checkpoint mismatch")
                    result.rows.append(obs)
                    result.dev.append(
                        runner.DevEvidence(
                            trace,
                            cell["recall"],
                            trace.answer.strip().startswith("ABSTAIN"),
                            invalid_citations=cell["invalid_citations"],
                        )
                    )
        paid = [json.loads(r[0]) for r in db.execute("SELECT result FROM charges")]
        if (
            sum(c["role"] == "judge" for c in paid) != 108
            or not isclose(fsum(c["cost_usd"] for c in paid), run["used"], abs_tol=1e-12, rel_tol=0)
            or not isclose(
                fsum(c["cost_usd"] for c in paid if c["role"] == "answer"),
                fsum(o.cost_usd for r in runs.values() for o in r.rows),
                abs_tol=1e-12,
                rel_tol=0,
            )
        ):
            raise ValueError("Dev checkpoint charges differ")
        db.execute("UPDATE run SET resume_count=resume_count+1")
    return runner.run_suite(Factory(FULL), run_id, directory=ROOT / "reports", completed_dev=runs)


def run_full(cap):
    """Use the caller-approved Stage 3B budget across both isolated splits."""
    run_id = start_ledger(FULL / "ledger.sqlite", cap)
    return runner.run_suite(Factory(FULL), run_id, directory=ROOT / "reports")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--micro", action="store_true")
    mode.add_argument("--stage3b-approved", action="store_true")
    parser.add_argument(
        "--max-cost-usd", type=stage_cap, help="Stage 3B budget in USD (0 < cap <= 5)"
    )
    parser.add_argument("--resume-after-dev", action="store_true")
    args = parser.parse_args()
    if args.resume_after_dev and not args.stage3b_approved:
        parser.error("resume requires approved Stage 3B")
    if args.stage3b_approved != (args.max_cost_usd is not None):
        parser.error("only approved Stage 3B requires --max-cost-usd")
    os.umask(0o077)
    if args.micro:
        # No credentials or transport required to prove a pre-dispatch denial.
        print(micro_breaker(FULL, None))
    elif args.resume_after_dev:
        resume_after_dev(args.max_cost_usd)
    else:
        run_full(args.max_cost_usd)


if __name__ == "__main__":
    main()
