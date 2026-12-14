"""ADR-002. Replicates are repeated experiments, not independent questions."""

from collections.abc import Iterable
from math import ceil, isfinite
from statistics import mean, stdev

from pydantic import BaseModel, ConfigDict, Field

from code_harness.contracts import BaselineMetric, CoreMetric, PairCounts, ParetoPoint

REPEATS = 3


class Score(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)
    sample_score: float = Field(ge=0, le=1)
    hard_hallucinations: int = Field(default=0, ge=0, le=1)
    c4_false_answers: int = Field(default=0, ge=0, le=1)

    @property
    def violation(self):
        return "HARD_HALLUCINATION" if self.hard_hallucinations else None


def sample_score(
    category: str,
    *,
    abstained: bool,
    fabricated_citations: int,
    gold_evidence_node_recall=None,
    citation_valid_ratio=None,
    key_point_coverage=None,
    ragas_faithfulness=None,
) -> Score:
    if type(abstained) is not bool or type(fabricated_citations) is not int or fabricated_citations < 0:
        raise ValueError("invalid abstention or citation flags")
    if category == "C4":
        if not abstained:
            return Score(sample_score=0.0, hard_hallucinations=1, c4_false_answers=1)
        return Score(sample_score=0.3 if fabricated_citations else 1.0)
    terms = (gold_evidence_node_recall, citation_valid_ratio, key_point_coverage, ragas_faithfulness)
    if category not in ("C1", "C2", "C3") or not all(
        type(x) in (float, int) and 0 <= x <= 1 for x in terms
    ):
        raise ValueError("expected four finite unit scores")
    return Score(sample_score=sum(w * x for w, x in zip((0.35, 0.25, 0.25, 0.15), terms, strict=True)))


class Observation(Score):
    sample_id: str
    category: str
    repeat: int = Field(ge=1, le=REPEATS)
    cost_usd: float = Field(ge=0)
    latency_ms: float = Field(ge=0)


def sample_means(rows: Iterable[Observation]) -> dict[str, float]:
    by_id = {}
    for r in rows:
        group = by_id.setdefault(r.sample_id, {})
        if r.repeat in group:
            raise ValueError("duplicate repeat")
        group[r.repeat] = r.sample_score
    if not by_id or any(len(group) != REPEATS for group in by_id.values()):
        raise ValueError("three complete repeats required")
    return {key: mean(group.values()) for key, group in by_id.items()}


def paired(candidate, baseline, against: str) -> PairCounts:
    if not candidate or candidate.keys() != baseline.keys():
        raise ValueError("incomplete pairings")
    diffs = [candidate[k] - baseline[k] for k in candidate]
    if not all(isfinite(x) for x in diffs):
        raise ValueError("invalid score")
    return PairCounts(
        against=against,
        win=sum(x > 1e-12 for x in diffs),
        loss=sum(x < -1e-12 for x in diffs),
        tie=sum(abs(x) <= 1e-12 for x in diffs),
    )


def aggregate(rows: list[Observation], baseline=None, against="B0"):
    scores = sample_means(rows)
    runs = [mean(r.sample_score for r in rows if r.repeat == i) for i in range(1, REPEATS + 1)]
    latency = sorted(r.latency_ms for r in rows)
    point = ParetoPoint(
        quality=mean(runs),
        cost_usd=mean(r.cost_usd for r in rows),
        p95_latency_ms=latency[ceil(0.95 * len(latency)) - 1],
    )
    fields = dict(mean=point.quality, std=stdev(runs), repeats=REPEATS, pareto=point)
    if baseline is None:
        return BaselineMetric(**fields)
    return CoreMetric(**fields, paired=paired(scores, sample_means(baseline), against))
