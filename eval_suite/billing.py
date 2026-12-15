"""Single dispatch boundary shared by CLI chat, the graph executor and Outside Judge."""

from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from threading import Lock
from time import perf_counter
from types import SimpleNamespace

from code_harness.batch.budget import BudgetGuard, GlobalBudgetExceeded, RepoBudgetExceeded, Receipt
from code_harness.batch.ledger import Ledger
from code_harness.batch.manifest import Manifest, RepoSpec
from code_harness.executor import Pricing
from scripts.check_publish_hygiene import findings, local_identifiers
from .datasets.validate_dataset import PINS
from .indexing import MODEL

# https://api-docs.deepseek.com/quick_start/pricing/ (2026-12-14).
PEAK = Pricing(
    input_per_million="0.30", cached_input_per_million="0.006", output_per_million="1.20"
)
OFF_PEAK = Pricing(
    input_per_million="0.15", cached_input_per_million="0.003", output_per_million="0.60"
)
OUTPUT_LIMIT = 4096
CANARY_CAP = 0.25
# The full 1M-token reservation exceeds the entire four-question budget.
# Bound the complete UTF-8 request before dispatch, with 4x headroom for
# provider framing. Never truncate a request to make it fit.
CANARY_BYTES = 128 * 1024
CANARY_INPUT = 4 * CANARY_BYTES


def peak_reserve(prompt_limit):
    return float(
        (prompt_limit * PEAK.input_per_million + OUTPUT_LIMIT * PEAK.output_per_million) / 1_000_000
    )


RESERVE = peak_reserve(1_048_576)
CANARY_RESERVE = peak_reserve(CANARY_INPUT)
ENDPOINT = "https://api.deepseek.com"


def tariff(created):
    dt = datetime.fromtimestamp(created, timezone.utc)
    # A weekday holiday in China is cheaper. Fail conservatively on that boundary.
    return PEAK if dt.weekday() < 5 and (1 <= dt.hour < 4 or 6 <= dt.hour < 10) else OFF_PEAK


def start_ledger(path: Path, cap: float, *, full=False):
    if not 0 < cap <= (5 if full else 0.50):
        raise ValueError("invalid stage cap")
    path.parent.mkdir(parents=True, exist_ok=True)
    repos = [
        RepoSpec(**(PINS[s] | dict(max_cost_usd=cap, timeout_sec=86400)))
        for s in (("dev", "holdout") if full else ("dev",))
    ]
    with closing(Ledger(path)) as ledger:
        ledger.start(Manifest(max_cost_usd=cap, timeout_sec=86400, repos=repos), resume=False)


def client():
    from openai import OpenAI

    return OpenAI(
        api_key=os.environ["DEEPSEEK_API_KEY"], base_url=ENDPOINT, timeout=120, max_retries=0
    )


class Meter:
    """One *physical* paid request per authorized slot. No transport or schema retries."""

    base_url = ENDPOINT

    def __init__(self, ledger, repo_id, provider, *, canary=False):
        self.canary = canary
        self.guard = BudgetGuard(ledger)
        self.repo_id = repo_id
        self.provider = provider
        self.chat = SimpleNamespace(completions=self)
        self.lock = Lock()
        self.slot = None
        self.dispatched = 0
        self.record = None
        self.pricing = None
        self.reply = None

    def arm(self, operation, role, *, native_rounds=1):
        if role not in ("answer", "judge") or (role != "answer" and native_rounds != 1):
            raise ValueError("invalid role")
        if type(native_rounds) is not int or not 1 <= native_rounds <= 3:
            raise ValueError("invalid native round limit")
        with self.lock:
            if self.slot or self.guard.halted.is_set():
                raise RuntimeError("outstanding or halted request")
            self.record = None
            self.reply = None
            self.slot = (operation, role)
            self.operation = operation
            self.limit = native_rounds
            self.round = 1

    def after_retrieval(self):
        """Open one more B0 slot only after a settled turn and a fresh native KB hit."""
        with self.lock:
            if (
                self.slot
                or self.guard.halted.is_set()
                or not self.record
                or self.record["role"] != "answer"
                or self.round >= self.limit
            ):
                raise RuntimeError("no native follow-up slot")
            self.round += 1
            self.slot = (f"{self.operation}-round-{self.round}", "answer")
            self.record = self.reply = None

    def cost(self, usage):
        return self.pricing.cost(usage)

    def create(self, **options):
        with self.lock:
            if not self.slot or self.guard.halted.is_set():
                raise RuntimeError("no live slot")
            operation, role = self.slot
            self.slot = None
        if (
            options.get("model") != MODEL
            or options.get("temperature") != 0
            or options.get("top_p") != 1
        ):
            raise ValueError("sampling drift")
        options.pop("max_completion_tokens", None)
        options.update(
            max_tokens=min(options.get("max_tokens") or OUTPUT_LIMIT, OUTPUT_LIMIT),
            seed=42,
            extra_body={"thinking": {"type": "disabled"}},
        )
        if self.limit > 1:
            tools = [t for t in options.pop("tools", []) if t["function"]["name"] == "rag"]
            options.pop("tool_choice", None)
            options.pop("parallel_tool_calls", None)
            if self.round < self.limit and tools:
                options.update(tools=tools, tool_choice="auto")
        elif options.get("tools"):
            options["tool_choice"] = "none"
        payload = json.dumps(options, ensure_ascii=False).encode()
        if self.canary and len(payload) > CANARY_BYTES:
            raise ValueError("canary request too large")
        if any(findings(payload, local_identifiers())):
            raise ValueError("private material in provider payload")
        try:
            reserve = CANARY_RESERVE if self.canary else RESERVE
            prior = self.guard.reserve(self.repo_id, operation, reserve)
        except (GlobalBudgetExceeded, RepoBudgetExceeded):
            self.guard.halted.set()
            self.guard.ledger.stop("BUDGET_EXCEEDED")
            raise
        if prior is not None:
            raise RuntimeError("already settled")
        start = perf_counter()
        try:
            self.dispatched += 1
            response = self.provider.chat.completions.create(**options)
            if options.get("stream"):
                # Settle even if the native subprocess detaches during delivery.
                response = list(response)
                frames = [frame for frame in response if frame.usage]
                if len(frames) != 1:
                    raise ValueError("missing or ambiguous usage")
                result = frames[0]
            else:
                result = response
            if result.model.lower() not in {
                MODEL,
                "deepseek-v4-flash",
                "deepseek-v4.1-flash",
                "deepseek-v4.1-flash-1017",
                "deepseek-v4.1-flash-1214",
            }:
                raise ValueError("unpriced model")
            usage = result.usage
            prompt, completion = usage.prompt_tokens, usage.completion_tokens
            hit, miss = usage.prompt_cache_hit_tokens, usage.prompt_cache_miss_tokens
            if (
                any(type(x) is not int or x < 0 for x in (prompt, completion, hit, miss))
                or prompt != hit + miss
                or not prompt
                or not completion
                or completion > OUTPUT_LIMIT
                or prompt > (CANARY_INPUT if self.canary else 1_048_576)
            ):
                raise ValueError("invalid usage")
            self.pricing = tariff(result.created)
            actual = self.cost(usage)
            bill = dict(
                role=role,
                model=result.model,
                created=result.created,
                tariff="peak" if self.pricing == PEAK else "off_peak",
                prompt_tokens=prompt,
                cached_tokens=hit,
                uncached_tokens=miss,
                completion_tokens=completion,
                cost_usd=actual,
                latency_ms=(perf_counter() - start) * 1000,
            )
            self.guard.settle(self.repo_id, operation, Receipt(actual, bill))
            self.record = bill
            self.reply = response
            return response
        except Exception:
            self.guard.halted.set()
            self.guard.ledger.stop("RECONCILE_UNSETTLED")
            raise RuntimeError("provider request not settled, do not retry") from None


def micro_breaker(folder, provider):
    path = folder / "micro.sqlite"
    start_ledger(path, 0.0001)
    with closing(Ledger(path)) as ledger:
        meter = Meter(ledger, PINS["dev"]["repo_id"], provider, canary=True)
        meter.arm("micro", "answer")
        try:
            meter.create(
                messages=[dict(role="user", content="guard")], model=MODEL, temperature=0, top_p=1
            )
        except (GlobalBudgetExceeded, RepoBudgetExceeded):
            pass
        else:
            raise RuntimeError("micro-breaker failed")
    with closing(Ledger(path, readonly=True)) as db:
        row = db.db.execute("SELECT cap, used, stop_reason FROM run").fetchone()
        charges = db.db.execute("SELECT count(*) FROM charges").fetchone()[0]
        proof = dict(row) | dict(
            reserve=CANARY_RESERVE, dispatched=meter.dispatched, charges=charges
        )
    if proof["stop_reason"] != "BUDGET_EXCEEDED" or proof["used"] or charges or meter.dispatched:
        raise RuntimeError("micro-breaker did not persist")
    (folder / "micro.json").write_text(json.dumps(proof))
    return proof
