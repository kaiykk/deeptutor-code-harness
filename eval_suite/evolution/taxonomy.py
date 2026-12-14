"""Rules first. An optional external tagger sees only verified Dev failures."""

from dataclasses import dataclass
from collections import Counter

from code_harness.contracts import FailureCounts, TraceRecord
from .blind_lock import require_dev

CODES = tuple(FailureCounts.model_fields)


@dataclass(frozen=True)
class DevEvidence:
    trace: TraceRecord
    recall: float
    abstained: bool
    wrong_symbol: bool = False
    invalid_citations: int = 0


def classify(item: DevEvidence, tagger=None) -> str | None:
    trace = item.trace
    q = require_dev(trace)
    if not 0 <= item.recall <= 1:
        raise ValueError("invalid recall")
    if q.should_abstain != item.abstained:
        return "FALSE_ABSTENTION_OR_OVERCONFIDENCE"
    if item.invalid_citations or any(
        not (c.path_exists and c.lines_valid and c.symbol_hit) for c in trace.citations
    ):
        return "CITATION_HALLUCINATION"
    if item.wrong_symbol:
        return "SYMBOL_DISAMBIGUATION_ERR"
    if q.kind in ("C2", "C3") and trace.route_type == "FAST_SINGLE_HOP" and item.recall < 0.7:
        return "ROUTER_UNDER_TRIGGER"
    if q.kind == "C1" and trace.route_type in ("DEEP_MULTI_HOP", "CONFLICT_AUDIT"):
        return "ROUTER_OVER_TRIGGER"
    if q.kind == "C2" and item.recall < 0.7:
        return "GRAPH_HOP_MISSING"
    if not trace.passed and tagger is not None:
        code = tagger(trace)
        if code not in CODES:
            raise ValueError("unrecognized failure")
        return code
    return None


def attribute(items, tagger=None):
    tagged = [(item.trace, classify(item, tagger)) for item in items]
    counts = Counter(code for _, code in tagged if code)
    return FailureCounts(**{code: counts[code] for code in CODES}), tagged
