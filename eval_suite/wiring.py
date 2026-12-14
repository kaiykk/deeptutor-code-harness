"""Run as python -m eval_suite.wiring. No mode is selected implicitly."""

import argparse
from contextlib import closing, contextmanager
from dataclasses import dataclass
from decimal import Decimal
import fcntl
from functools import partial
import json
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from pydantic import TypeAdapter

from code_harness.batch.ledger import Ledger
from code_harness.executor import DeepSeekApiExecutor
from code_harness.router import HarnessPolicy as RoutingPolicy, gate_generation, retrieve
from code_harness.verifier import verify_citation
from . import runner
from .billing import Meter, client, micro_breaker, start_ledger
from .datasets.validate_dataset import PINS, ROOT, Evidence, load_dev
from .evolution.blind_lock import require_blind
from .evolution.proposer import HarnessPolicy
from .indexing import CANARY, MODEL, CachedM3, graph_index, native, prepare_canary, prepare_tree
from .scoring.judges import DeepSeekJSON, Judgment, Sampling, single_call_judge

IDS = tuple(f"df-c{i}-001" for i in range(1, 5))
BASELINES = ("B0", "B1", "B2")
FULL = ROOT / ".cache/stage3b"


def canary_items():
    index = {q.id: q for q in load_dev()}
    items = tuple(index[key] for key in IDS)
    if tuple(q.kind for q in items) != ("C1", "C2", "C3", "C4") or any(
        q.split != "dev" or q.repo_id != "bytedance/deer-flow" for q in items
    ):
        raise ValueError("canary identity drift")
    return items


def policy_for(policy):
    defaults = RoutingPolicy()
    return RoutingPolicy(
        version=f"v{policy.version}",
        min_confidence=policy.fast_min_confidence,
        max_hops=policy.graph_hops,
        prefer_exact_symbol=policy.prefer_exact_symbol,
        sop_hints=" ".join((defaults.sop_hints, *policy.sop)),
    )


def graph_answer(index, root, executor, baseline, req):
    if (req.repo_id, req.commit_sha) != (index.repo_id, index.commit_sha):
        raise ValueError("graph identity drift")
    policy = policy_for(req.policy)
    found = retrieve(index, root, req.query, baseline=baseline, policy=policy)
    # One paid draft per cell, even when B2 will suppress the draft for insufficient evidence.
    draft = executor.execute(req.prompt, found.evidence, hints=policy.sop_hints)
    if not draft.answer.strip():
        raise ValueError("missing structured answer")
    if baseline == "B1":
        text, citations, usage = draft.answer.strip(), draft.citations, draft.usage
    else:
        text, citations, usage = gate_generation(index, root, found, policy, draft)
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


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    tmp.replace(path)


def invoke(meter, role, fn, *args, key=None, folder=None):
    """Only the four Dev canary samples are checkpointed. Never replay an ambiguous bill."""
    operation = f"{key}-{role}" if key else uuid4().hex
    adapter = TypeAdapter(runner.Answer if role == "answer" else Judgment)
    if key:
        path = folder / f"{operation}.json"
        row = meter.guard.ledger.db.execute(
            "SELECT result FROM charges WHERE operation=?", (operation,)
        ).fetchone()
        if row or path.exists():
            if not row or not row["result"] or not path.exists():
                raise RuntimeError("incomplete paid checkpoint, reconcile before continuing")
            return adapter.validate_json(path.read_bytes())
    meter.arm(operation, role)
    t = perf_counter()
    value = fn(*args)
    elapsed = (perf_counter() - t) * 1000
    if not meter.record or meter.record["role"] != role:
        raise RuntimeError("missing settlement")
    if key:
        save(folder / f"{operation}-timing.json", {"wall_ms": elapsed})
        save(path, adapter.dump_python(value, mode="json"))
    return value


@contextmanager
def runtime(folder, ledger_path, split, *, canary=False):
    if split != "dev":
        if canary:
            raise PermissionError("canary is Dev only")
        require_blind()
    clean, pins = prepare_tree(split, folder)
    sampling = Sampling(model=MODEL)
    encoder = CachedM3(folder)
    with closing(encoder.db), closing(Ledger(ledger_path)) as ledger, client() as provider:
        meter = Meter(ledger, PINS[split]["repo_id"], provider)
        index = graph_index(folder, split, clean, pins, encoder)
        executor = DeepSeekApiExecutor(client=meter, model=MODEL, pricing=meter)
        call = DeepSeekJSON(meter, sampling, lambda _: None, retry=False)
        judge = single_call_judge(call)
        with native(folder, clean, pins, encoder, meter, meter.cost) as kb:
            encoder.indexing = False
            kb.timeout = 300
            backends = {"B0": kb}
            for baseline in ("B1", "B2") if canary else ("B1", "B2", "B3"):
                backends[baseline] = partial(graph_answer, index, clean, executor, baseline)
            verify = partial(verified, index, clean)
            if canary:
                yield backends, verify, judge, meter, kb
            else:
                yield runner.Runtime(
                    {b: partial(invoke, meter, "answer", fn) for b, fn in backends.items()},
                    verify,
                    partial(invoke, meter, "judge", judge),
                    sampling,
                )


@dataclass(frozen=True)
class Factory:
    """Spawn-safe public configuration. No labels, clients or private callbacks."""

    folder: Path
    indexing_timeout: int = 172800

    def __call__(self, split):
        return runtime(self.folder / split, self.folder / "ledger.sqlite", split)


def run_canary():
    with (CANARY / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _run_canary()


def _run_canary():
    items = canary_items()
    ledger_path = CANARY / "ledger.sqlite"
    proof = json.loads((CANARY / "micro.json").read_text())
    if (
        proof["stop_reason"] != "BUDGET_EXCEEDED"
        or proof["cap"] != 0.0001
        or proof["used"]
        or proof["charges"]
        or proof["dispatched"]
    ):
        raise RuntimeError("micro-breaker required")
    if not ledger_path.exists():
        start_ledger(ledger_path, 0.5)
    with closing(Ledger(ledger_path, readonly=True)) as db:
        row = db.db.execute("SELECT cap,stop_reason FROM run").fetchone()
        if row["cap"] != 0.5 or row["stop_reason"]:
            raise RuntimeError("canary budget unavailable")
    with runtime(CANARY, ledger_path, "dev", canary=True) as (backends, verify, judge, meter, kb):
        for baseline in BASELINES:
            for q in items:
                key = f"{baseline}-{q.id}"
                checkpoint = partial(invoke, meter, key=key, folder=CANARY)
                rt = runner.Runtime(
                    {baseline: partial(checkpoint, "answer", backends[baseline])},
                    verify,
                    partial(checkpoint, "judge", judge),
                    Sampling(model=MODEL),
                )
                result = runner.evaluate(
                    rt, [q], baseline, HarnessPolicy(), "stage3a", "canary", repeats=1
                )
                ev = result.dev[0]
                save(CANARY / f"{key}-trace.json", ev.trace.model_dump())
                save(
                    CANARY / f"{key}-metrics.json",
                    dict(
                        sample_id=q.id,
                        category=q.kind,
                        baseline=baseline,
                        route_type=ev.trace.route_type,
                        escalated=ev.trace.escalated,
                        abstained=ev.abstained,
                        invalid_citations=ev.invalid_citations,
                        sample_score=ev.trace.sample_score,
                        latency_ms=result.rows[0].latency_ms,
                        **result.details[0],
                    ),
                )
                if baseline == "B0" and meter.dispatched:
                    save(CANARY / "b0-audit.json", kb.audit)
                print("settled", key, meter.guard.ledger.summary().budget_used_usd, flush=True)


def run_full(cap):
    # A separate command after Gate 3A only. All spawned gates debit this same balance.
    with closing(Ledger(CANARY / "ledger.sqlite", readonly=True)) as db:
        used, stop = db.db.execute("SELECT used, stop_reason FROM run").fetchone()
        count = db.db.execute("SELECT COUNT(*) FROM charges WHERE actual IS NOT NULL").fetchone()[0]
    if stop or count != 21 or Decimal(str(cap)) + Decimal(str(used)) > Decimal(5):
        raise ValueError("incomplete canary or cap above remaining Stage 3 budget")
    start_ledger(FULL / "ledger.sqlite", cap, full=True)
    return runner.run_suite(Factory(FULL), "phase1a", directory=ROOT / "reports")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--micro", action="store_true")
    mode.add_argument("--prepare-canary", action="store_true")
    mode.add_argument("--canary", action="store_true")
    mode.add_argument("--stage3b-approved", action="store_true")
    parser.add_argument("--coreml", action="store_true")
    parser.add_argument("--max-cost-usd", type=float)
    args = parser.parse_args()
    if args.stage3b_approved != (args.max_cost_usd is not None):
        parser.error("only approved Stage 3B requires --max-cost-usd")
    if args.coreml and not args.prepare_canary:
        parser.error("--coreml requires --prepare-canary")
    os.umask(0o077)
    if args.micro:
        with client() as provider:
            print(micro_breaker(CANARY, provider))
    elif args.prepare_canary:
        prepare_canary(coreml=args.coreml)
    elif args.canary:
        run_canary()
    else:
        run_full(args.max_cost_usd)


if __name__ == "__main__":
    main()
