"""Fixed ADR-002 thresholds and sole runtime reader of the locked partition."""

from decimal import Decimal
from statistics import mean

from code_harness.contracts import Proposal
from eval_suite.datasets.validate_dataset import _load
from eval_suite.scoring import aggregate
from .blind_lock import HoldoutMetrics, StdExceeded, evaluate_holdout_blind, require_blind


def check_std(std, *, enforce_std_cap: bool = True):
    if type(enforce_std_cap) is not bool:
        raise ValueError("expected an explicit variance policy")
    if std > 0.03 and enforce_std_cap:
        raise StdExceeded("ADR-002 requires a larger pilot before evolution")
    return std > 0.03


def _blind_run(operation, factory, baseline, policy, enforce_std_cap: bool = True):
    from eval_suite.runner import evaluate, slices

    require_blind()
    items = _load("holdout")
    with factory("holdout") as runtime:
        if operation == "metrics":
            rows = evaluate(runtime, items, baseline, policy).rows
            overall = aggregate(rows)
            check_std(overall.std, enforce_std_cap=enforce_std_cap)
            return HoldoutMetrics(
                holdout_composite_mean=overall.mean,
                holdout_composite_std=overall.std,
                category_means={
                    c: mean(r.sample_score for r in rows if r.category == c)
                    for c in ("C1", "C2", "C3", "C4")
                },
                holdout_hard_hallucinations=sum(r.hard_hallucinations for r in rows),
                holdout_c4_false_answers=sum(r.c4_false_answers for r in rows),
                avg_cost_usd=overall.pareto.cost_usd,
                p95_latency_ms=overall.pareto.p95_latency_ms,
            )
        if operation != "summary":
            raise ValueError("unknown evaluation")
        rows = {name: evaluate(runtime, items, name, config).rows for name, config in policy.items()}
        return slices(items[0], rows)


def _decimal(value):
    return Decimal(str(value))


def decide(
    current: dict[str, float], candidate: dict[str, float], before: HoldoutMetrics, after: HoldoutMetrics
) -> str:
    if (
        len(current) != 15
        or current.keys() != candidate.keys()
        or not all(0 <= x <= 1 for scores in (current, candidate) for x in scores.values())
    ):
        raise ValueError("expected 15 paired Dev samples")
    gain = mean(_decimal(candidate[k]) - _decimal(current[k]) for k in current)
    drops = sum(_decimal(current[k]) - _decimal(candidate[k]) > Decimal(".15") for k in current)
    regressed = (
        _decimal(after.holdout_composite_mean) < _decimal(before.holdout_composite_mean) - Decimal(".005")
        or after.holdout_hard_hallucinations > before.holdout_hard_hallucinations
        or after.holdout_c4_false_answers > before.holdout_c4_false_answers
    )
    if gain > 0 and regressed:
        return "REJECTED_OVERFIT"
    cost = _decimal(before.avg_cost_usd)
    cost_limit = max(cost * Decimal("1.15"), cost + Decimal("0.0003"))
    if (
        gain < Decimal(".04")
        or drops > 1
        or _decimal(after.avg_cost_usd) > cost_limit
        or _decimal(after.p95_latency_ms) > _decimal(before.p95_latency_ms) * Decimal("1.15")
    ):
        return "REJECTED_GUARDRAIL"
    return "PROMOTED"


def gate_candidate(factory, proposal, current, candidate, before, *, enforce_std_cap: bool = True):
    after = evaluate_holdout_blind(factory, "B3", proposal.policy, enforce_std_cap=enforce_std_cap)
    record = Proposal(
        proposal_id=proposal.id,
        round=proposal.round,
        config_diff=proposal.config_diff,
        status=decide(current, candidate, before, after),
    )
    return record, after
