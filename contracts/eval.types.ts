// Generated from contracts/schemas.json by scripts/generate_contracts.py. Do not edit.

export interface PendingRun {
  status: "PENDING_RUN";
  mode: "real";
  is_contract_preview: false;
  data: null;
}

export interface PairCounts {
  against: "B0" | "B1" | "B2" | "B3" | "B4";
  win: number;
  tie: number;
  loss: number;
}

export interface ParetoPoint {
  quality: number;
  cost_usd: number;
  p95_latency_ms: number;
}

export interface BaselineMetric {
  mean: number;
  std: number;
  repeats: 3;
  pareto: ParetoPoint;
}

export interface CoreMetric {
  mean: number;
  std: number;
  repeats: 3;
  paired: PairCounts;
  pareto: ParetoPoint;
}

export interface Metric {
  mean: number;
  std: number;
  repeats: number;
  paired: PairCounts;
  pareto: ParetoPoint;
}

export interface Slice {
  repo_id: string;
  split: "dev" | "holdout";
  category: "ALL" | "C1" | "C2" | "C3" | "C4";
  B0: BaselineMetric;
  B1: Metric;
  B2: CoreMetric;
  B3: CoreMetric;
  B4?: Metric;
}

export interface EvalSummary {
  mode: "preview" | "real";
  is_contract_preview: boolean;
  run_id: string;
  groups: Array<Slice>;
}

export interface GraphNode {
  node_id: string;
  symbol: string;
  file_path: string;
  start_line: number;
  end_line: number;
}

export interface GraphEdge {
  source_id: string;
  target_id: string;
  kind: "DEFINES" | "EXPORTS" | "IMPORTS" | "INHERITS" | "DIRECT_CALLS" | "DOC_MENTIONS" | "REGISTRY_EVENT_LINK";
  confidence: number;
}

export interface GraphSubgraph {
  nodes: Array<GraphNode>;
  edges: Array<GraphEdge>;
}

export interface Citation {
  repo_id: string;
  commit_sha: string;
  file_path: string;
  start_line: number;
  end_line: number;
  symbol: string;
  excerpt: string;
  excerpt_hash: string;
  path_exists: boolean;
  lines_valid: boolean;
  symbol_hit: boolean;
}

export interface Usage {
  step: string;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: number;
  latency_ms: number;
}

export interface TraceRecord {
  mode: "preview" | "real";
  is_contract_preview: boolean;
  trace_id: string;
  run_id: string;
  sample_id: string;
  repo_id: string;
  commit_sha: string;
  split: "dev" | "holdout";
  category: "C1" | "C2" | "C3" | "C4";
  baseline: "B0" | "B1" | "B2" | "B3" | "B4";
  query: string;
  answer: string;
  route_type: "FAST_SINGLE_HOP" | "DEEP_MULTI_HOP" | "CONFLICT_AUDIT" | "OUT_OF_SCOPE";
  executor: "deepseek_api" | "codex_cli" | "dsh";
  escalated: boolean;
  passed: boolean;
  graph: GraphSubgraph;
  citations: Array<Citation>;
  usage: Array<Usage>;
  sample_score: number;
}

export interface FailureCounts {
  ROUTER_UNDER_TRIGGER: number;
  ROUTER_OVER_TRIGGER: number;
  GRAPH_HOP_MISSING: number;
  SYMBOL_DISAMBIGUATION_ERR: number;
  CITATION_HALLUCINATION: number;
  FALSE_ABSTENTION_OR_OVERCONFIDENCE: number;
}

export interface Round {
  round: number;
  dev_mean: number;
  holdout_mean: number;
  failures: FailureCounts;
}

export interface Proposal {
  proposal_id: string;
  round: number;
  status: "PROMOTED" | "REJECTED_OVERFIT" | "REJECTED_GUARDRAIL";
  config_diff: string;
}

export interface FailureCase {
  trace_id: string;
  cause: "ROUTER_UNDER_TRIGGER" | "ROUTER_OVER_TRIGGER" | "GRAPH_HOP_MISSING" | "SYMBOL_DISAMBIGUATION_ERR" | "CITATION_HALLUCINATION" | "FALSE_ABSTENTION_OR_OVERCONFIDENCE";
  action: string;
  rerun_result: string;
}

export interface EvolutionHistory {
  mode: "preview" | "real";
  is_contract_preview: boolean;
  run_id: string;
  rounds: Array<Round>;
  proposals: Array<Proposal>;
  cases: Array<FailureCase>;
}

export interface StateCounts {
  PENDING: number;
  RUNNING: number;
  INDEXED: number;
  DONE: number;
  QUARANTINED: number;
}

export interface RepoStatus {
  repo_id: string;
  commit_sha: string;
  split: "dev" | "holdout";
  status: "PENDING" | "RUNNING" | "INDEXED" | "DONE" | "QUARANTINED";
  elapsed_ms: number;
  cost_usd: number;
  quarantine_reason?: string;
}

export interface BatchSummary {
  mode: "preview" | "real";
  is_contract_preview: boolean;
  run_id: string;
  counts: StateCounts;
  resume_count: number;
  budget_used_usd: number;
  budget_cap_usd: number;
  repos: Array<RepoStatus>;
}

export type Payload = PendingRun | EvalSummary | TraceRecord | EvolutionHistory | BatchSummary;
