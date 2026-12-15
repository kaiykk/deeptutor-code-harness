"""Create a redacted summary from settled Dev receipts. No model or dataset calls."""

from contextlib import closing
from decimal import Decimal
import json
from statistics import mean

from code_harness.batch.ledger import Ledger
from code_harness.embeddings import LocalMultilingualEmbedder
from .billing import CANARY_CAP, CANARY_RESERVE, OFF_PEAK, PEAK, tariff
from .indexing import CANARY, LEGACY
from .wiring import BASELINES, IDS, ROOT, legacy_spend, save

ROLES = ("answer", "judge")
FIELDS = ("prompt_tokens", "cached_tokens", "uncached_tokens", "completion_tokens", "cost_usd")
COUNTS = {"C1": 4, "C2": 5, "C3": 3, "C4": 3}


def totals(bills, questions):
    if not bills or questions < 1:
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
                if field == "answer_calls":
                    return sum(k.startswith("answer") for k in row["bills"])
                return row[field]
            return sum(
                bill[field] for key, bill in row["bills"].items() if key.split("-")[0] == role
            )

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
        generation_calls=project("answer_calls"),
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
        or proof["reserve"] != CANARY_RESERVE
        or proof["used"]
        or proof["dispatched"]
        or proof["charges"]
        or proof["stop_reason"] != "BUDGET_EXCEEDED"
    ):
        raise ValueError("invalid proof")
    with closing(Ledger(folder / "ledger.sqlite", readonly=True)) as db:
        summary = db.summary()
        stopped = db.db.execute("SELECT stop_reason FROM run").fetchone()[0]
        if summary.budget_cap_usd != CANARY_CAP or summary.budget_used_usd > CANARY_CAP or stopped:
            raise ValueError("budget mismatch")
        bills = {}
        for op, raw, actual in db.db.execute("SELECT operation,result,actual FROM charges"):
            if not raw or actual is None or (bill := json.loads(raw))["cost_usd"] != actual:
                raise ValueError("incomplete settlement")
            rate = tariff(bill["created"])
            cost = (
                bill["cached_tokens"] * rate.cached_input_per_million
                + bill["uncached_tokens"] * rate.input_per_million
                + bill["completion_tokens"] * rate.output_per_million
            ) / 1_000_000
            if (
                cost != Decimal(str(actual))
                or bill["prompt_tokens"] != bill["cached_tokens"] + bill["uncached_tokens"]
            ):
                raise ValueError("unreconciled usage")
            bills[op] = bill
    used = sum(Decimal(str(b["cost_usd"])) for b in bills.values())
    required = {
        f"{b}-{q}-{role}"
        for b in BASELINES
        for q in IDS
        for role in (("answer",) if q == IDS[-1] else ROLES)
    }
    for q in IDS:
        for i in (2, 3):
            op = f"B0-{q}-answer-round-{i}"
            if op not in bills:
                break
            required.add(op)
    if bills.keys() != required or used != Decimal(str(summary.budget_used_usd)):
        raise ValueError("incomplete or unreconciled canary")
    rows, by_baseline = [], {}
    for baseline in BASELINES:
        by_baseline[baseline] = {}
        for role in ROLES:
            by_baseline[baseline][role] = totals(
                [v for k, v in bills.items() if k.startswith(baseline + "-") and v["role"] == role],
                len(IDS),
            )
        for category, qid in enumerate(IDS, 1):
            key = f"{baseline}-{qid}"
            row = read(key + "-metrics.json")
            roles = ("answer",) if row["category"] == "C4" else ROLES
            if (row["sample_id"], row["baseline"], row["category"]) != (
                qid,
                baseline,
                f"C{category}",
            ):
                raise ValueError("row identity mismatch")
            receipt = {r: bills[f"{key}-{r}"] for r in roles}
            for i in (2, 3):
                suffix = f"answer-round-{i}"
                if f"{key}-{suffix}" in bills:
                    receipt[suffix] = bills[f"{key}-{suffix}"]
            row["answer_calls"] = len(receipt) - int("judge" in roles)
            times = {r: read(f"{key}-{r}-timing.json") for r in roles}
            raw = read(key + "-answer.json")
            if times["answer"].get("recovery"):
                row["recovery"] = times["answer"]["recovery"]
            row["tool_calls"] = len(raw["tools"])
            row["additional_inline_citations"] = row["citations"] - len(raw["claims"])
            for r, bill in receipt.items():
                if bill["role"] != r.split("-")[0]:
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
            incomplete=sum(bool(r.get("incomplete")) for r in cells),
            mean_score=mean(r["sample_score"] for r in cells),
            mean_latency_ms=mean(r["latency_ms"] for r in cells),
            abstained=sum(r["abstained"] for r in cells),
        )
    audit = read("b0-audit.json")
    audit["skipped"] = len(audit["skipped"])
    stats = read("graph_stats.json")
    prediction = forecast(rows, audit["ingestion_s"] + stats["indexing_s"])
    previous = legacy_spend()
    remaining = Decimal("5") - previous - used
    return dict(
        status="COMPLETED",
        gate="PENDING_3A_REVIEW",
        cap_usd=summary.budget_cap_usd,
        response_models=sorted({b["model"] for b in bills.values()}),
        protocol=dict(
            b0="native_cli_attached_kb_only_max_three_generations",
            judge="single_joint_verdict_ragas_faithfulness_deepeval_task_completion",
            cost="reported_usage_times_tariff",
            projection="dev_stratified_b2_proxy_for_b3_and_blind_anchor",
        ),
        scope=read("filter.json"),
        repeats=1,
        temperature=0,
        top_p=1,
        seed=42,
        embedding=LocalMultilingualEmbedder.model_id,
        dim=LocalMultilingualEmbedder.dim,
        b0=audit,
        graph=stats,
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
        previous_usd=float(previous),
        cumulative_usd=float(previous + used),
        remaining_usd=float(remaining),
        forecast=prediction,
    )


def compare_indexes(summary):
    """Recover old timings from the preserved interval log, not from rounded hours."""
    import faiss

    def old(name):
        return json.loads((LEGACY / name).read_text())

    intervals = old("index_intervals.json")
    b0 = old("b0-audit.json")["ingestion_s"] + sum(intervals["b0_previous_intervals_s"])
    graph = old("graph_stats.json")
    graph_s = graph["indexing_s"] + sum(intervals["graph_previous_intervals_s"])
    summary["benchmark"] = json.loads((CANARY / "benchmark.json").read_text())
    legacy = dict(
        embedding="BAAI/bge-m3",
        dim=1024,
        b0=dict(active_s=b0),
        graph=dict(active_s=graph_s, chunks=graph["chunks"], vectors=graph["chunks"]),
    )
    for folder, version, result in ((LEGACY, 2, legacy), (CANARY, 1, summary)):
        kb = folder / f"native/data/knowledge_bases/phase1a/version-{version}"
        index = faiss.read_index(str(kb / "default__vector_store.json"))
        store = json.loads((kb / "docstore.json").read_bytes())
        chunks = len(store["docstore/data"])
        if len(store["docstore/ref_doc_info"]) != summary["scope"]["filtered_files"]:
            raise ValueError("native file count drift")
        del store
        if index.d != result["dim"] or chunks != index.ntotal:
            raise ValueError("native vector or document count drift")
        result["b0"].update(chunks=chunks, vectors=index.ntotal)
    summary.update(
        legacy=legacy,
        speedup=dict(
            b0=b0 / summary["b0"]["ingestion_s"], graph=graph_s / summary["graph"]["indexing_s"]
        ),
    )


if __name__ == "__main__":
    output = ROOT / "artifacts/stage3a/canary_summary.json"
    summary = summarize(CANARY)
    compare_indexes(summary)
    output.parent.mkdir(parents=True, exist_ok=True)
    save(output, summary)
