"""Create a redacted summary from settled Dev receipts. No model or dataset calls."""

from contextlib import closing
from decimal import Decimal
import json
from math import isclose

from code_harness.batch.ledger import Ledger
from .billing import OFF_PEAK, PEAK
from .indexing import CANARY
from .wiring import BASELINES, IDS, ROOT, save

ROLES = ("answer", "judge")
FIELDS = ("prompt_tokens", "cached_tokens", "uncached_tokens", "completion_tokens", "cost_usd")
COUNTS = {"C1": 4, "C2": 5, "C3": 3, "C4": 3}


def totals(bills):
    if not bills:
        raise ValueError("missing bills")
    result = {k: sum(Decimal(str(b[k])) for b in bills) for k in FIELDS}
    return dict(
        calls=len(bills),
        totals={k: float(v) for k, v in result.items()},
        per_call={k: float(v / len(bills)) for k, v in result.items()},
    )


def forecast(rows, indexing_s):
    """One observation per stratum. B3 and the blind anchor use B2 as proxy."""

    def project(field):
        means = {
            b: sum(r[field] * COUNTS[r["category"]] for r in rows if r["baseline"] == b) / 15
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
        costs_usd=project("cost_usd"),
        peak_no_cache_usd=project("peak_no_cache_usd"),
        seconds=seconds,
    )


def summarize(folder):
    def read(name):
        return json.loads((folder / name).read_text())

    proof = read("micro.json")
    if (
        proof["used"]
        or proof["dispatched"]
        or proof["charges"]
        or proof["stop_reason"] != "BUDGET_EXCEEDED"
    ):
        raise ValueError("invalid proof")
    with closing(Ledger(folder / "ledger.sqlite", readonly=True)) as db:
        summary = db.summary()
        if summary.budget_cap_usd != 0.50 or summary.budget_used_usd > 0.50:
            raise ValueError("budget mismatch")
        bills = {
            op: json.loads(raw) for op, raw in db.db.execute("SELECT operation,result FROM charges")
        }
    if len(bills) != 21 or not isclose(
        sum(b["cost_usd"] for b in bills.values()), summary.budget_used_usd, abs_tol=1e-12
    ):
        raise ValueError("incomplete or unreconciled canary")
    rows, by_baseline = [], {}
    for baseline in BASELINES:
        by_baseline[baseline] = {}
        for role in ROLES:
            by_baseline[baseline][role] = totals(
                [v for k, v in bills.items() if k.startswith(baseline + "-") and v["role"] == role]
            )
        for qid in IDS:
            key = f"{baseline}-{qid}"
            row = read(key + "-metrics.json")
            roles = ("answer",) if row["category"] == "C4" else ROLES
            if (row["sample_id"], row["baseline"]) != (qid, baseline):
                raise ValueError("row identity mismatch")
            receipt = {r: bills[f"{key}-{r}"] for r in roles}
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
                cost_usd=sum(b["cost_usd"] for b in receipt.values()),
                peak_no_cache_usd=sum(
                    (b["prompt_tokens"] * 0.3 + b["completion_tokens"] * 1.2) / 1e6
                    for b in receipt.values()
                ),
                wall_s=sum(read(f"{key}-{r}-timing.json")["wall_ms"] for r in roles) / 1000,
            )
            if "judge" in roles:
                row.update(read(key + "-judge.json")["diagnostics"])
            rows.append(row)
    audit = read("b0-audit.json")
    audit["skipped"] = len(audit["skipped"])
    stats = read("graph_stats.json")
    prediction = forecast(rows, audit["ingestion_s"] + stats["indexing_s"])
    remaining = float(Decimal("5") - Decimal(str(summary.budget_used_usd)))
    return dict(
        status="COMPLETED",
        scope=read("filter.json"),
        repeats=1,
        temperature=0,
        top_p=1,
        seed=42,
        embedding="BAAI/bge-m3 ONNX",
        b0=audit,
        graph=stats,
        rows=rows,
        micro=proof,
        tariff_per_million=dict(
            peak=PEAK.model_dump(mode="json"), off_peak=OFF_PEAK.model_dump(mode="json")
        ),
        by_baseline=by_baseline,
        billing={r: totals([b for b in bills.values() if b["role"] == r]) for r in ROLES},
        used_usd=summary.budget_used_usd,
        remaining_usd=remaining,
        forecast=prediction,
    )


if __name__ == "__main__":
    output = ROOT / "artifacts/stage3a/canary_summary.json"
    summary = summarize(CANARY)
    output.parent.mkdir(parents=True, exist_ok=True)
    save(output, summary)
