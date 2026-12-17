"""Run as python -m eval_suite.wiring. No mode is selected implicitly."""

import argparse
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from functools import partial
from hashlib import file_digest, sha256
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
        evidence_threshold=policy.evidence_threshold,
        deep_k=policy.deep_k,
        max_tool_steps=policy.max_tool_steps,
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
        checkpoint = ledger.get(rid)["checkpoint"]
        first = checkpoint == "PENDING"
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
            if first or checkpoint == "CLONED":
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

    def checkpoint_metric(self, phase, split, baseline, mean, std, warning):
        save(
            self.folder / f"metric-{phase}-{split}-{baseline}.json",
            dict(phase=phase, split=split, baseline=baseline, mean=mean, std=std,
                 pilot_variance_warning=warning),
        )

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


PAUSE_SHA256 = "33fc27d3dd1e580d8e8c74b9f813db97c06b64572fbfdb60bfb8c320d2cae477"
REPAIR_SHA256 = "2d67e8a5805fc97b3168e2f45c124ac3514b5eb7dfcec6003ddc2d9058c6c79e"


def verify_pause(folder):
    """Pin the authorized shutdown snapshot before opening SQLite for writes."""
    raw = (folder / "pause-checkpoint.json").read_bytes()
    if sha256(raw).hexdigest() != PAUSE_SHA256:
        raise ValueError("unexpected pause manifest")
    manifest = json.loads(raw)
    for name, expected in manifest["sha256"].items():
        path = folder / name
        if path.resolve() != path.absolute() or not path.is_relative_to(folder):
            raise ValueError("unsafe asset")
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("changed pause asset")
    if (folder / "dev/repair").exists() or (folder / "dev-gate.json").exists():
        raise ValueError("repair already attempted")
    return manifest


def verify_repair(folder):
    """Pin the previous Dev gate and both generations of settled cells."""
    if (folder / "dev/retest").exists() or (folder / "dev-retest-gate.json").exists():
        raise ValueError("B2 retest already attempted")
    gate = folder / "dev-gate.json"
    digest = sha256()
    for path in [
        gate,
        *sorted((folder / "dev/cells").glob("*.json")),
        *sorted((folder / "dev/repair/cells").glob("*.json")),
    ]:
        if path.resolve() != path.absolute() or not path.is_file():
            raise ValueError("missing or unsafe Dev checkpoint")
        digest.update(sha256(path.read_bytes()).digest())
    if digest.hexdigest() != REPAIR_SHA256:
        raise ValueError("changed Dev checkpoint")
    return json.loads(gate.read_text()) | {"settled": 532}


def dev_gate(runs):
    metrics = {name: runner.aggregate(run.rows) for name, run in runs.items()}
    rows = runs["B2"].rows
    c4 = [r for r in rows if r.category == "C4"]
    if any(len(run.rows) != 45 for run in runs.values()) or len(c4) != 9:
        raise ValueError("incomplete Dev comparison")
    c4_mean = runner.aggregate(c4).mean
    hard = sum(r.hard_hallucinations for r in rows)
    false_answers = sum(r.c4_false_answers for r in rows)
    passed = (
        metrics["B2"].mean > max(metrics["B0"].mean, 0.6031)
        and metrics["B2"].std <= 0.03
        and c4_mean == 1
        and not hard
        and not false_answers
    )
    return dict(
        passed=passed,
        metrics={k: v.model_dump() for k, v in metrics.items()},
        b2_c4=c4_mean,
        hard_hallucinations=hard,
        c4_false_answers=false_answers,
    )


def repair_dev(factory, items, run_id, original, previous, *, retest_b2=False):
    """Keep paid generations separate, selecting only one cell per trace ID."""
    from math import fsum, isclose

    folder = factory.folder
    audit = folder / ("dev/retest" if retest_b2 else "dev/repair")
    audit.mkdir(mode=0o700)
    baselines = ("B2",) if retest_b2 else ("B1", "B2")
    runs = {k: v for k, v in original.items() if k not in baselines}
    with factory("dev") as runtime:
        runtime.checkpoint = partial(checkpoint_dev, audit)
        for baseline in baselines:
            runs[baseline] = runner.evaluate(
                runtime, items, baseline, runner.HarnessPolicy(), run_id
            )
    gate = dev_gate(runs)
    with closing(Ledger(folder / "ledger.sqlite", readonly=True)) as ledger:
        db = ledger.db
        run = db.execute("SELECT * FROM run").fetchone()
        bills = []
        settled = []
        for op, rid, actual, result in db.execute(
            "SELECT operation,repo_id,actual,result FROM charges"
        ):
            if rid != PINS["dev"]["repo_id"] or actual is None or not result:
                raise ValueError("unexpected charge before blind dispatch")
            bill = json.loads(result)
            if bill["cost_usd"] != actual:
                raise ValueError("Dev receipt mismatch")
            settled.append(actual)
            if op not in previous:
                bills.append(bill)
        usage = [u for b in baselines for e in runs[b].dev for u in e.trace.usage]
        plans = sum(u.step.startswith("expand_query") for u in usage)
        if (
            run["run_id"] != run_id
            or run["stop_reason"]
            or run["cap"] != 4.94
            or run["used"] > run["cap"]
            or not isclose(fsum(settled), run["used"], rel_tol=0, abs_tol=1e-12)
            or len(settled) != len(previous) + len(bills)
            or len(bills) != 81 * len(baselines) + plans
            or sum(b["role"] == "answer" for b in bills) != 45 * len(baselines)
            or sum(b["role"] == "judge" for b in bills) != 36 * len(baselines)
            or sum(b["role"] == "plan" for b in bills) != plans
            or not isclose(
                fsum(b["cost_usd"] for b in bills if b["role"] != "judge"),
                fsum(u.cost_usd for u in usage),
                rel_tol=0,
                abs_tol=1e-12,
            )
        ):
            raise ValueError("repair settlement mismatch")
        gate.update(
            run_id=run_id,
            plans=plans,
            used=run["used"],
            repair_cost=fsum(b["cost_usd"] for b in bills),
        )
    save(folder / ("dev-retest-gate.json" if retest_b2 else "dev-gate.json"), gate)
    print(json.dumps(gate), flush=True)
    if not gate["passed"]:
        return None
    return runner.run_suite(factory, run_id, directory=ROOT / "reports", completed_dev=runs)


def _load_cells(run_id, items, sources):
    runs, history = {}, []
    for directory, b in sources:
        result = runner.Evaluation()
        history.append(result)
        runs[b] = result
        for repeat in range(1, runner.REPEATS + 1):
            for q in items:
                tid = f"{run_id}-final-{b}-{q.id}-{repeat}"
                filename = sha256(tid.encode()).hexdigest() + ".json"
                cell = json.loads((directory / filename).read_text())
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
    return runs, history


def resume_after_dev(cap, *, repair=False, retest_b2=False):
    """Only resume before the first blind request, never replay a paid cell."""
    from math import fsum, isclose
    from .datasets.validate_dataset import load_dev

    path = FULL / "ledger.sqlite"
    if not path.is_file():
        raise ValueError("no prior ledger")
    if repair and retest_b2:
        raise ValueError("choose one checkpoint")
    pause = verify_repair(FULL) if retest_b2 else verify_pause(FULL) if repair else None
    with closing(Ledger(path)) as ledger, ledger.transaction() as db:
        run = db.execute("SELECT * FROM run").fetchone()
        if (
            not run
            or run["resume_count"] != (2 if retest_b2 else int(repair))
            or (
                pause is not None
                and (
                    run["cap"] != 4.94
                    or run["run_id"] != pause["run_id"]
                    or run["used"] != pause["used"]
                    or db.execute("SELECT count(*) FROM charges").fetchone()[0] != pause["settled"]
                )
            )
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
            expected = "TASKS_READY" if split == "dev" else ("CLONED" if pause else "PENDING")
            if (
                row["commit_sha"] != pin["commit_sha"]
                or row["checkpoint"] != expected
                or row["status"] != expected
                or row["max_cost_usd"] != run["cap"]
                or row["cost_usd"] != (run["used"] if split == "dev" else 0)
                or row["split"] != split
            ):
                raise ValueError("unexpected repository checkpoint")
        run_id = run["run_id"]
        items = load_dev()
        sources = [(FULL / "dev/cells", b) for b in ("B0", "B1", "B2")]
        if retest_b2:
            sources.extend((FULL / "dev/repair/cells", b) for b in ("B1", "B2"))
        runs, history = _load_cells(run_id, items, sources)
        if retest_b2 and dev_gate(runs)["metrics"] != pause["metrics"]:
            raise ValueError("previous Dev comparison changed")
        paid = []
        for actual, result in db.execute("SELECT actual, result FROM charges"):
            bill = json.loads(result)
            if actual != bill["cost_usd"]:
                raise ValueError("Dev receipt mismatch")
            paid.append(bill)
        if (
            sum(c["role"] == "judge" for c in paid) != 36 * len(history)
            or sum(c["role"] == "plan" for c in paid) != (pause["plans"] if retest_b2 else 0)
            or not isclose(fsum(c["cost_usd"] for c in paid), run["used"], abs_tol=1e-12, rel_tol=0)
            or not isclose(
                fsum(c["cost_usd"] for c in paid if c["role"] in ("answer", "plan")),
                fsum(o.cost_usd for r in history for o in r.rows),
                abs_tol=1e-12,
                rel_tol=0,
            )
        ):
            raise ValueError("Dev checkpoint charges differ")
        previous = {r[0] for r in db.execute("SELECT operation FROM charges")}
        db.execute("UPDATE run SET resume_count=resume_count+1")
    if repair or retest_b2:
        return repair_dev(Factory(FULL), items, run_id, runs, previous, retest_b2=retest_b2)
    return runner.run_suite(Factory(FULL), run_id, directory=ROOT / "reports", completed_dev=runs)


PILOT_SHA256 = "f79e7045a27ac3fcd0034b799f1893d7cf67fbd40ead1733fe16a2754700821d"


def _pilot_digest(folder, db):
    """Bind logical SQLite rows (independent of WAL layout), caches and Dev generations."""
    digest = sha256()
    for table in ("run", "repos", "charges"):
        for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid"):
            digest.update(json.dumps(tuple(row), allow_nan=False).encode() + b"\n")
    files = [folder / "dev-retest-gate.json"]
    for subdir, count in (("cells", 135), ("repair/cells", 90), ("retest/cells", 45)):
        cells = sorted((folder / "dev" / subdir).glob("*.json"))
        if len(cells) != count:
            raise ValueError("unexpected number of saved Dev cells")
        files.extend(cells)
    for split in ("dev", "holdout"):
        base = folder / split
        files.extend([base / "native/ingested.json", base / "native/embedding-port"])
        indexes = list((base / "index").glob("*/meta.json"))
        if len(indexes) != 1:
            raise ValueError("expected one pinned graph index")
        for name in ("meta.json", "bm25.json", "dense_ids.npy", "graph.json", "vectors.npy"):
            files.append(indexes[0].parent / name)
    for path in files:
        if path.resolve() != path.absolute() or not path.is_file():
            raise ValueError("missing or unsafe pilot asset")
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
        with path.open("rb") as stream:
            digest.update(file_digest(stream, "sha256").digest())
    return digest.hexdigest()


def resume_pilot(cap):
    """Consume the one approved post-anchor checkpoint, with no Dev dispatch."""
    from decimal import Decimal
    from .datasets.validate_dataset import load_dev

    path = FULL / "ledger.sqlite"
    if stage_cap(cap) != 4.94 or not path.is_file() or path.resolve() != path.absolute():
        raise ValueError("expected original pilot ledger and cap")
    if any(FULL.glob("gate-*.json")) or any(FULL.glob("metric-*.json")):
        raise ValueError("pilot already attempted")
    with closing(Ledger(path)) as ledger, ledger.transaction() as db:
        run = db.execute("SELECT * FROM run").fetchone()
        if (
            not run or run["resume_count"] != 3 or run["stop_reason"]
            or run["used"] != 0.389308650 or run["cap"] != 4.94
            or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone()
            or _pilot_digest(FULL, db) != PILOT_SHA256
        ):
            raise ValueError("unexpected pilot checkpoint or digest")
        run_id = run["run_id"]
        total = Decimal(0)
        for split, count in (("dev", 649), ("holdout", 126)):
            pin = PINS[split]
            row = ledger.get(pin["repo_id"])
            bills = db.execute(
                "SELECT actual, result FROM charges WHERE repo_id=?", (pin["repo_id"],)
            ).fetchall()
            if (
                row["split"] != split or row["commit_sha"] != pin["commit_sha"]
                or row["checkpoint"] != "TASKS_READY" or row["status"] != "TASKS_READY"
                or row["max_cost_usd"] != run["cap"] or len(bills) != count
                or any(a is None or not r or json.loads(r)["cost_usd"] != a for a, r in bills)
            ):
                raise ValueError("unexpected pilot repository or unsettled receipts")
            cost = sum(Decimal(str(a)) for a, _ in bills)
            if cost != Decimal(str(row["cost_usd"])):
                raise ValueError("pilot repository charge mismatch")
            total += cost
        gate = json.loads((FULL / "dev-retest-gate.json").read_text())
        sources = [
            (FULL / "dev/cells", "B0"),
            (FULL / "dev/repair/cells", "B1"),
            (FULL / "dev/retest/cells", "B2"),
        ]
        runs, _ = _load_cells(run_id, load_dev(), sources)
        comparison = dev_gate(runs)
        if (
            total != Decimal(str(run["used"])) or gate["run_id"] != run_id
            or not comparison["passed"] or any(gate[k] != v for k, v in comparison.items())
        ):
            raise ValueError("pilot settlement or Dev gate mismatch")
        db.execute("UPDATE run SET resume_count=resume_count+1")
    return runner.run_suite(
        Factory(FULL), run_id, directory=ROOT / "reports", completed_dev=runs, enforce_std_cap=False
    )


def run_full(cap):
    """Use the caller-approved Stage 3B budget across both isolated splits."""
    run_id = start_ledger(FULL / "ledger.sqlite", cap)
    return runner.run_suite(Factory(FULL), run_id, directory=ROOT / "reports")


def run_stage3p5_pilot(cap):
    """One fresh ADR-002 §5 run. Only per-split MiniLM vectors may predate it."""
    folder = ROOT / ".cache/stage3p5"
    if stage_cap(cap) > 3.50:
        raise ValueError("Stage 3.5 cap exceeds 3.50 USD")
    if (
        folder.resolve() != folder
        or not folder.is_dir()
        or set(folder.iterdir()) != {folder / split for split in PINS}
    ):
        raise ValueError("expected clean Stage 3.5 cache")
    for split in PINS:
        directory = folder / split
        vectors = directory / "embeddings-minilm-l12.sqlite"
        if (
            vectors.resolve() != vectors
            or not vectors.is_file()
            or set(directory.iterdir()) != {vectors}
        ):
            raise ValueError("expected clean split with only MiniLM vectors")
    run_id = start_ledger(folder / "ledger.sqlite", cap)
    return runner.run_suite(
        Factory(folder), run_id, directory=ROOT / "reports", enforce_std_cap=False
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--micro", action="store_true")
    mode.add_argument("--stage3b-approved", action="store_true")
    mode.add_argument(
        "--stage3p5-pilot-approved", action="store_true",
        help="fresh Stage 3.5 pilot with ADR-002 §5 variance disclosure (cap <= 3.50 USD)",
    )
    parser.add_argument(
        "--max-cost-usd", type=stage_cap, help="approved run budget in USD (0 < cap <= 5)"
    )
    parser.add_argument("--resume-after-dev", action="store_true")
    checkpoint = parser.add_mutually_exclusive_group()
    checkpoint.add_argument("--repair-dev", action="store_true")
    checkpoint.add_argument("--retest-b2", action="store_true")
    checkpoint.add_argument("--resume-pilot", action="store_true")
    args = parser.parse_args()
    if (args.repair_dev or args.retest_b2) and not args.resume_after_dev:
        parser.error("repair requires the approved checkpoint")
    if args.resume_pilot and (not args.stage3b_approved or args.resume_after_dev):
        parser.error("the approved pilot uses a distinct checkpoint")
    if args.resume_after_dev and not args.stage3b_approved:
        parser.error("resume requires approved Stage 3B")
    if (args.stage3b_approved or args.stage3p5_pilot_approved) != (args.max_cost_usd is not None):
        parser.error("only an approved run requires --max-cost-usd")
    if args.stage3p5_pilot_approved and args.max_cost_usd > 3.50:
        parser.error("Stage 3.5 cap exceeds 3.50 USD")
    os.umask(0o077)
    if args.micro:
        # No credentials or transport required to prove a pre-dispatch denial.
        print(micro_breaker(FULL, None))
    elif args.stage3p5_pilot_approved:
        run_stage3p5_pilot(args.max_cost_usd)
    elif args.resume_pilot:
        resume_pilot(args.max_cost_usd)
    elif args.resume_after_dev:
        resume_after_dev(args.max_cost_usd, repair=args.repair_dev, retest_b2=args.retest_b2)
    else:
        run_full(args.max_cost_usd)


if __name__ == "__main__":
    main()
