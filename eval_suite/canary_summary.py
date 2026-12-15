"""Create a redacted summary from settled Dev receipts. No model or dataset calls."""

from contextlib import closing
from decimal import Decimal
import json
from statistics import mean

from code_harness.batch.ledger import Ledger
from .billing import OFF_PEAK, PEAK
from .indexing import CANARY
from .wiring import BASELINES, IDS, ROOT, save

ROLES = ("answer", "judge")
FIELDS = ("prompt_tokens", "cached_tokens", "uncached_tokens", "completion_tokens", "cost_usd")
COUNTS = {"C1": 4, "C2": 5, "C3": 3, "C4": 3}


def totals(bills, questions):
    if not bills or questions < len(bills):
        raise ValueError("missing bills")
    result = {k: sum(Decimal(str(b[k])) for b in bills) for k in FIELDS}
    return dict(
        calls=len(bills),
        totals={k: float(v) if k == "cost_usd" else int(v) for k, v in result.items()},
        per_call={k: float(v / len(bills)) for k, v in result.items()},
        per_question={k: float(v / questions) for k, v in result.items()},
    )


def forecast(rows, indexing_s):
    """One observation per stratum. B3 and the blind anchor use B2 as proxy."""

    def project(field, role=None):
        def measured(row):
            if role is None:
                return row[field]
            return row["bills"].get(role, {}).get(field, 0)

        means = {
            b: sum(measured(r) * COUNTS[r["category"]] for r in rows if r["baseline"] == b) / 15
            for b in BASELINES
        }
        final = 90 * (means["B0"] + means["B1"] + 2 * means["B2"])
        anchor = 45 * means["B2"]
        trials = 3 * 30 * 3 * means["B2"]
        return dict(
            weighted_means=means,
            final=final,
            blind_anchor=anchor,
            trials=trials,
            total=final + anchor + trials,
            single_repeat_trials_total=final + anchor + trials / 3,
        )

    seconds = project("wall_s")
    seconds["cold_two_repo_index_s"] = 2 * indexing_s
    seconds["with_index_s"] = seconds["total"] + 2 * indexing_s
    return dict(
        answers=675,
        judges=540,
        trial_repeats_one=dict(answers=495, judges=396),
        costs_usd=project("cost_usd"),
        costs_by_role_usd={r: project("cost_usd", r) for r in ROLES},
        peak_no_cache_usd=project("peak_no_cache_usd"),
        seconds=seconds,
    )


def summarize(folder):
    def read(name):
        return json.loads((folder / name).read_text())

    proof = read("micro.json")
    if (
        proof["cap"] != 0.0001
        or proof["used"]
        or proof["dispatched"]
        or proof["charges"]
        or proof["stop_reason"] != "BUDGET_EXCEEDED"
    ):
        raise ValueError("invalid proof")
    with closing(Ledger(folder / "ledger.sqlite", readonly=True)) as db:
        summary = db.summary()
        stopped = db.db.execute("SELECT stop_reason FROM run").fetchone()[0]
        if summary.budget_cap_usd != 0.50 or summary.budget_used_usd > 0.50 or stopped:
            raise ValueError("budget mismatch")
        bills = {
            op: json.loads(raw) for op, raw in db.db.execute("SELECT operation,result FROM charges")
        }
    used = sum(Decimal(str(b["cost_usd"])) for b in bills.values())
    if len(bills) != 21 or used != Decimal(str(summary.budget_used_usd)):
        raise ValueError("incomplete or unreconciled canary")
    rows, by_baseline = [], {}
    for baseline in BASELINES:
        by_baseline[baseline] = {}
        for role in ROLES:
            by_baseline[baseline][role] = totals(
                [v for k, v in bills.items() if k.startswith(baseline + "-") and v["role"] == role],
                len(IDS),
            )
        for qid in IDS:
            key = f"{baseline}-{qid}"
            row = read(key + "-metrics.json")
            roles = ("answer",) if row["category"] == "C4" else ROLES
            if (row["sample_id"], row["baseline"]) != (qid, baseline):
                raise ValueError("row identity mismatch")
            receipt = {r: bills[f"{key}-{r}"] for r in roles}
            times = {r: read(f"{key}-{r}-timing.json") for r in roles}
            raw = read(key + "-answer.json")
            if times["answer"].get("recovery") == "offline_native_parse":
                row["recovery"] = "offline_native_parse"
            row["tool_calls"] = len(raw["tools"])
            row["additional_inline_citations"] = row["citations"] - len(raw["claims"])
            for r, bill in receipt.items():
                if bill["role"] != r:
                    raise ValueError("misclassified usage")
            for field in (
                "gold_evidence_node_recall",
                "citation_valid_ratio",
                "key_point_coverage",
                "ragas_faithfulness",
            ):
                row.setdefault(field, None)
            row.update(
                bills=receipt,
                cost_usd=float(sum(Decimal(str(b["cost_usd"])) for b in receipt.values())),
                peak_no_cache_usd=sum(
                    float(
                        (
                            b["prompt_tokens"] * PEAK.input_per_million
                            + b["completion_tokens"] * PEAK.output_per_million
                        )
                        / 1_000_000
                    )
                    for b in receipt.values()
                ),
                wall_s=sum(times[r]["wall_ms"] for r in roles) / 1000,
                judge_wall_ms=times.get("judge", {}).get("wall_ms"),
            )
            if "judge" in roles:
                row.update(read(key + "-judge.json")["diagnostics"])
            rows.append(row)
        cells = [r for r in rows if r["baseline"] == baseline]
        by_baseline[baseline].update(
            mean_score=mean(r["sample_score"] for r in cells),
            mean_latency_ms=mean(r["latency_ms"] for r in cells),
            abstained=sum(r["abstained"] for r in cells),
        )
    audit = read("b0-audit.json")
    audit["skipped"] = len(audit["skipped"])
    stats = read("graph_stats.json")
    # Native and graph timers restart after a shutdown. Keep the observed segment
    # separate from historical intervals reconstructed from the private logs.
    history = read("index_intervals.json") if (folder / "index_intervals.json").exists() else {}
    audit["active_s"] = audit["ingestion_s"] + sum(history.get("b0_previous_intervals_s", ()))
    stats["active_s"] = stats["indexing_s"] + sum(history.get("graph_previous_intervals_s", ()))
    prediction = forecast(rows, audit["active_s"] + stats["active_s"])
    remaining = float(Decimal("5") - Decimal(str(summary.budget_used_usd)))
    return dict(
        status="COMPLETED",
        gate="PENDING_3A_REVIEW",
        cap_usd=summary.budget_cap_usd,
        response_models=sorted({b["model"] for b in bills.values()}),
        protocol=dict(
            b0="native_cli_single_generation_no_followup",
            judge="single_joint_verdict_ragas_faithfulness_deepeval_task_completion",
            cost="reported_usage_times_tariff",
            projection="dev_stratified_b2_proxy_for_b3_and_blind_anchor",
        ),
        scope=read("filter.json"),
        repeats=1,
        temperature=0,
        top_p=1,
        seed=42,
        embedding="BAAI/bge-m3 ONNX",
        b0=audit,
        graph=stats,
        indexing_history=history,
        rows=rows,
        micro=proof,
        tariff_per_million=dict(
            peak=PEAK.model_dump(mode="json"), off_peak=OFF_PEAK.model_dump(mode="json")
        ),
        by_baseline=by_baseline,
        billing={
            r: totals([b for b in bills.values() if b["role"] == r], len(rows)) for r in ROLES
        },
        used_usd=summary.budget_used_usd,
        remaining_usd=remaining,
        forecast=prediction,
    )


if __name__ == "__main__":
    output = ROOT / "artifacts/stage3a/canary_summary.json"
    summary = summarize(CANARY)
    output.parent.mkdir(parents=True, exist_ok=True)
    save(output, summary)
