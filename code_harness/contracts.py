# Generated from contracts/schemas.json by scripts/generate_contracts.py. Do not edit.
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Report(Contract):
    @model_validator(mode="after")
    def validate_source(self):
        preview = self.mode == "preview"
        if self.is_contract_preview != preview:
            raise ValueError("preview marker does not match mode")

        def check(obj):
            if isinstance(obj, list):
                for item in obj:
                    check(item)
            if isinstance(obj, dict):
                for name, value in obj.items():
                    if name.endswith("_id"):
                        if value.startswith("FIXTURE_") != preview or value == "FIXTURE_":
                            raise ValueError(f"{name} does not match data source")
                    else:
                        check(value)

        check(self.model_dump())
        return self


class PendingRun(Contract):
    status: Literal['PENDING_RUN']
    mode: Literal['real']
    is_contract_preview: Literal[False]
    data: None


class PairCounts(Contract):
    against: Literal['B0', 'B1', 'B2', 'B3', 'B4']
    win: int = Field(ge=0)
    tie: int = Field(ge=0)
    loss: int = Field(ge=0)


class ParetoPoint(Contract):
    quality: float = Field(ge=0, le=1)
    cost_usd: float = Field(ge=0)
    p95_latency_ms: float = Field(ge=0)


class BaselineMetric(Contract):
    mean: float = Field(ge=0, le=1)
    std: float = Field(ge=0)
    repeats: Literal[3]
    pareto: ParetoPoint


class CoreMetric(Contract):
    mean: float = Field(ge=0, le=1)
    std: float = Field(ge=0)
    repeats: Literal[3]
    paired: PairCounts
    pareto: ParetoPoint


class Metric(Contract):
    mean: float = Field(ge=0, le=1)
    std: float = Field(ge=0)
    repeats: int = Field(ge=1)
    paired: PairCounts
    pareto: ParetoPoint


class Slice(Contract):
    repo_id: str = Field(min_length=1)
    split: Literal['dev', 'holdout']
    category: Literal['ALL', 'C1', 'C2', 'C3', 'C4']
    B0: BaselineMetric
    B1: Metric
    B2: CoreMetric
    B3: CoreMetric
    B4: Metric = Field(default=None, exclude_if=lambda value: value is None)


class EvalSummary(Report):
    mode: Literal['preview', 'real']
    is_contract_preview: bool
    run_id: str = Field(min_length=1)
    groups: list[Slice] = Field(min_length=1)


class GraphNode(Contract):
    node_id: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    file_path: str = Field(min_length=1)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class GraphEdge(Contract):
    source_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    kind: Literal['DEFINES', 'EXPORTS', 'IMPORTS', 'INHERITS', 'DIRECT_CALLS', 'DOC_MENTIONS', 'REGISTRY_EVENT_LINK']
    confidence: float = Field(ge=0, le=1)


class GraphSubgraph(Contract):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class Citation(Contract):
    repo_id: str = Field(min_length=1)
    commit_sha: str = Field(pattern='^[a-f0-9]{40}$')
    file_path: str = Field(min_length=1)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    symbol: str = Field(min_length=1)
    excerpt: str
    excerpt_hash: str = Field(pattern='^[a-f0-9]{64}$')
    path_exists: bool
    lines_valid: bool
    symbol_hit: bool


class Usage(Contract):
    step: str = Field(min_length=1)
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    cost_usd: float = Field(ge=0)
    latency_ms: float = Field(ge=0)


class TraceRecord(Report):
    mode: Literal['preview', 'real']
    is_contract_preview: bool
    trace_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    sample_id: str = Field(min_length=1)
    repo_id: str = Field(min_length=1)
    commit_sha: str = Field(pattern='^[a-f0-9]{40}$')
    split: Literal['dev', 'holdout']
    category: Literal['C1', 'C2', 'C3', 'C4']
    baseline: Literal['B0', 'B1', 'B2', 'B3', 'B4']
    query: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    route_type: Literal['FAST_SINGLE_HOP', 'DEEP_MULTI_HOP', 'CONFLICT_AUDIT', 'OUT_OF_SCOPE']
    executor: Literal['deepseek_api', 'codex_cli', 'dsh']
    escalated: bool
    passed: bool
    graph: GraphSubgraph
    citations: list[Citation]
    usage: list[Usage] = Field(min_length=1)
    sample_score: float = Field(ge=0, le=1)


class FailureCounts(Contract):
    ROUTER_UNDER_TRIGGER: int = Field(ge=0)
    ROUTER_OVER_TRIGGER: int = Field(ge=0)
    GRAPH_HOP_MISSING: int = Field(ge=0)
    SYMBOL_DISAMBIGUATION_ERR: int = Field(ge=0)
    CITATION_HALLUCINATION: int = Field(ge=0)
    FALSE_ABSTENTION_OR_OVERCONFIDENCE: int = Field(ge=0)


class Round(Contract):
    round: int = Field(ge=1)
    dev_mean: float = Field(ge=0, le=1)
    holdout_mean: float = Field(ge=0, le=1)
    failures: FailureCounts


class Proposal(Contract):
    proposal_id: str = Field(min_length=1)
    round: int = Field(ge=1)
    status: Literal['PROMOTED', 'REJECTED_OVERFIT', 'REJECTED_GUARDRAIL']
    config_diff: str = Field(min_length=1)


class FailureCase(Contract):
    trace_id: str = Field(min_length=1)
    cause: Literal['ROUTER_UNDER_TRIGGER', 'ROUTER_OVER_TRIGGER', 'GRAPH_HOP_MISSING', 'SYMBOL_DISAMBIGUATION_ERR', 'CITATION_HALLUCINATION', 'FALSE_ABSTENTION_OR_OVERCONFIDENCE']
    action: str = Field(min_length=1)
    rerun_result: str = Field(min_length=1)


class EvolutionHistory(Report):
    mode: Literal['preview', 'real']
    is_contract_preview: bool
    run_id: str = Field(min_length=1)
    rounds: list[Round] = Field(min_length=1)
    proposals: list[Proposal]
    cases: list[FailureCase] = Field(min_length=3, max_length=3)


class StateCounts(Contract):
    PENDING: int = Field(ge=0)
    RUNNING: int = Field(ge=0)
    INDEXED: int = Field(ge=0)
    DONE: int = Field(ge=0)
    QUARANTINED: int = Field(ge=0)


class RepoStatus(Contract):
    repo_id: str = Field(min_length=1)
    commit_sha: str = Field(pattern='^[a-f0-9]{40}$')
    split: Literal['dev', 'holdout']
    status: Literal['PENDING', 'RUNNING', 'INDEXED', 'DONE', 'QUARANTINED']
    elapsed_ms: float = Field(ge=0)
    cost_usd: float = Field(ge=0)
    quarantine_reason: str = Field(default=None, exclude_if=lambda value: value is None, min_length=1)


class BatchSummary(Report):
    mode: Literal['preview', 'real']
    is_contract_preview: bool
    run_id: str = Field(min_length=1)
    counts: StateCounts
    resume_count: int = Field(ge=0)
    budget_used_usd: float = Field(ge=0)
    budget_cap_usd: float = Field(ge=0)
    repos: list[RepoStatus]


Payload = PendingRun | EvalSummary | TraceRecord | EvolutionHistory | BatchSummary
