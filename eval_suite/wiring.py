"""Run as python -m eval_suite.wiring. No mode is selected implicitly."""

import argparse
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

from code_harness.batch.ledger import Ledger
from code_harness.executor import DeepSeekApiExecutor
from code_harness.router import HarnessPolicy as RoutingPolicy, gate_generation, retrieve
from code_harness.verifier import verify_citation
from . import runner
from .b0_deeptutor import NativeB0, parse_claims
from .billing import Meter, client, micro_breaker, stage_cap, start_ledger
from .datasets.validate_dataset import PINS, ROOT, Evidence
from .evolution.blind_lock import require_blind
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


def graph_answer(index, root, executor, baseline, req, *, record=None):
    if (req.repo_id, req.commit_sha) != (index.repo_id, index.commit_sha):
        raise ValueError("graph identity drift")
    policy = policy_for(req.policy)
    found = retrieve(index, root, req.query, baseline=baseline, policy=policy)
    # One paid draft per cell, even when B2 will suppress the draft for insufficient evidence.
    draft = executor.execute(req.prompt, found.evidence, hints=policy.sop_hints)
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


def invoke(meter, role, fn, *args):
    rounds = fn.max_rounds if isinstance(fn, NativeB0) else 1
    meter.arm(uuid4().hex, role, native_rounds=rounds)
    value = fn(*args)
    if not meter.record or meter.record["role"] != role:
        raise RuntimeError("missing settlement")
    return value


@contextmanager
def runtime(folder, ledger_path, split):
    if split != "dev":
        require_blind()
    clean, pins = prepare_tree(split, folder)
    sampling = Sampling(model=MODEL)
    encoder = CachedMiniLM(folder)
    with closing(encoder.db), closing(Ledger(ledger_path)) as ledger, client() as provider:
        meter = Meter(ledger, PINS[split]["repo_id"], provider)
        index = graph_index(folder, split, clean, pins, encoder)
        executor = DeepSeekApiExecutor(client=meter, model=MODEL, pricing=meter)
        call = DeepSeekJSON(meter, sampling, lambda _: None, retry=False)
        judge = single_call_judge(call)
        with native(folder, clean, pins, encoder, meter, meter.cost, max_rounds=3) as kb:
            encoder.indexing = False
            kb.timeout = 300
            backends = {"B0": kb}
            record = partial(record_dev_draft, folder, meter) if split == "dev" else None
            for baseline in ("B1", "B2", "B3"):
                backends[baseline] = partial(
                    graph_answer, index, clean, executor, baseline, record=record
                )
            yield runner.Runtime(
                {b: partial(answer_for_scoring, meter, b, fn) for b, fn in backends.items()},
                partial(verified, index, clean),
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


def run_full(cap):
    """Use the caller-approved Stage 3B budget across both isolated splits."""
    start_ledger(FULL / "ledger.sqlite", cap)
    return runner.run_suite(Factory(FULL), "phase1a", directory=ROOT / "reports")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--micro", action="store_true")
    mode.add_argument("--stage3b-approved", action="store_true")
    parser.add_argument(
        "--max-cost-usd", type=stage_cap, help="Stage 3B budget in USD (0 < cap <= 5)"
    )
    args = parser.parse_args()
    if args.stage3b_approved != (args.max_cost_usd is not None):
        parser.error("only approved Stage 3B requires --max-cost-usd")
    os.umask(0o077)
    if args.micro:
        # No credentials or transport required to prove a pre-dispatch denial.
        print(micro_breaker(FULL, None))
    else:
        run_full(args.max_cost_usd)


if __name__ == "__main__":
    main()
