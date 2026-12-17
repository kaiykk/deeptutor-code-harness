# EVAL_AND_BENCHMARK_SPEC — 评测科学、锚点仓库与自进化门控规格

> **文档状态**：`FROZEN (v3 · 2026-12-14 用户签字冻结)`  
> **所属项目**：CodeTutor Harness（基于 `HKUDS/DeepTutor` 纯 Web 应用）  
> **关联 ADR 门控**：[ADR-002 评测独立性与小样本门控](./adr/ADR-002-eval-independence-and-small-sample-gating.md) · [ADR-003 本地 Embedding 与兼容冒烟](./adr/ADR-003-llm-local-embedding-and-eval-compat.md) · [ADR-005 B0 公平基线协议](./adr/ADR-005-b0-fair-baseline-protocol.md)  
> **核心原则**：Outside Judge · 杜绝出题自证陷阱 · 小样本连续复合分与方差透明披露 · Holdout 物理盲锁 · 只写真跑指标

---

## 1. 阶梯锚点仓库设计（首轮 2 仓起步 → 补第 3 仓 → 200 仓扩跑）

### 1.1 Phase 1A：首轮闭环 2 仓（组合 A · 跨语言且国内大厂面试官最熟）
以下 2 个仓库已于 `2026-12-14` 通过 GitHub API 实时核验，首轮先用这 **2 仓 × 30 题** 跑通端到端闭环并测出真实单仓开销：

| 切分角色 | 仓库名称 | 实时指标（2026-12-14） | 架构特点与选型理由 | 首轮题量 |
|---|---|---|---|---:|
| **Dev 仓**<br>（允许归因与 Skill 进化） | [`bytedance/deer-flow`](https://github.com/bytedance/deer-flow) | ★ 86,435 · Python + TS · ~124MB · MIT | 字节 SuperAgent Harness 2.0：LangGraph 编排、Subagent、三级 Context、Sandbox、Skills、Memory、Frontend 多子包及 v1→v2 演化 | **15 题** |
| **Holdout 独立留出仓**<br>（**严禁参与调优与进化**） | [`deepseek-ai/deepseek-harness`](https://github.com/deepseek-ai/deepseek-harness) | ★ 294,698 · TypeScript + Python SDK · MIT | DeepSeek 官方全插件化 Harness（Cordis 无特权内核，组件靠注册/事件解耦），与 Dev 仓**跨语言、跨架构零重叠**，纯文本 RAG 极易断链 | **15 题** |

### 1.2 Phase 1B（可选加码第 3 仓）与 Phase 2（20 → 50 → 200 仓扩跑）
- **Phase 1B（首轮跑通并核验成本后按需加码）**：
  - 可将首轮 2 仓扩充至 40 题，并补入第 3 个跨领域复杂仓 **[`browser-use/browser-use`](https://github.com/browser-use/browser-use)**（★ 123,424 · Python · ~44MB · MIT · 异步浏览器/CDP 隐身与 GUI Agent）作为扩充 Holdout（或将 `deer-flow + deepseek-harness` 合并为 Dev 30 题，`browser-use` 作为独立 Holdout 30 题，形成完整 60 题黄金基准）。
- **Phase 2（200 仓规模化 Harness 批处理压测）**：
  - 在 `manifests/batch_200.yaml` 按语言（Python 45% / TS&JS 35% / Go 10% / Rust 10%）、体量（中型 60% / 大型 30% / 脏仓边界 10%）、领域分层采样；
  - 严格按 **`2 仓 Pilot → 20 仓全链路 → 50 仓故障注入与断点续跑 → 200 仓批处理`** 阶梯推进，以首轮 2 仓实测单仓成本作为后续每阶段预算上限依据（`max_cost_usd` 可配）；
  - 每个新仓由确定性 AST/调用图自动合成 **10 道可机检验证题**（3 单跳 + 4 多跳调用链 + 1 文档代码对齐 + 2 无证据拒答陷阱），实现 200 仓零人工标注扩展。

> **可复现契约**：Codex 在 Stage 0 初始化时即锁定首轮 2 仓的精确 `commit_sha` 写入 `manifests/phase1a_2repos.yaml`，永久固化行号与评测基准。

---

## 2. Phase 1A 首轮黄金评测集设计（2 仓 × 15 题 = 30 题 · 严防出题自证陷阱）

> **强制执行 [ADR-002](./adr/ADR-002-eval-independence-and-small-sample-gating.md)**：
> - **独立真实来源（去 AST 偏置）**：本 30 题严禁由 AST 自动合成器生成，必须从两仓真实 GitHub Issues / PR / 架构文档 / Release Notes / 新手 Onboarding 问题中由独立流程整理并锁定 SHA-256；AST 合成题仅限用于 Phase 2 200 仓工程压测；
> - **三角色隔离与 Holdout 盲锁**：出题 ≠ 引擎开发 ≠ 进化归因；`phase1a_holdout.jsonl`（`deepseek-harness` 15 题）在开发与自进化期间物理盲锁，仅允许 `gate.py` 盲跑出聚合指标；
> - **小样本统计严谨性**：推理与 Judge 强制 `temperature=0`；核心档位（`B0 / B2 / B3`）做 **3 次重复运行** 报告 `mean ± std` + **配对题级 Win/Tie/Loss 绝对题数**；首轮跑通验证低成本后，写入简历的最终核心对比可在 Phase 1B 扩至 **40–60 题** 保证统计显著性。

每仓 15 题，严格覆盖 4 类能力：

| 题目类别 | Dev (`deer-flow`) | Holdout (`deepseek-harness`) | 考察能力 | 期望检索路由 | 客观判定方式 |
|---|---:|---:|---|---|---|
| **C1 · 单跳符号与配置定位** | 4 | 4 | 精准查找与低延迟响应 | `FAST_SINGLE_HOP` | 确定性路径/行区间命中 + 延迟达标 |
| **C2 · 跨文件多跳调用链与架构机制** | 5 | 5 | Code-GraphRAG 图谱多跳检索与证据聚合 | `DEEP_MULTI_HOP` | 关键中间节点集合 Recall + RAGAS Faithfulness |
| **C3 · 跨版本/文档与代码冲突审计** | 3 | 3 | 实体消歧、以源码为准纠正过期文档 | `CONFLICT_AUDIT` | 指出真实源码行为 + 绑定冲突双方证据 |
| **C4 · 无证据 / 伪需求拒答陷阱** | 3 | 3 | 抑制幻觉、拒绝编造不存在的函数/特性 | `OUT_OF_SCOPE` 或 DeepSearch 后拒答 | 确定性检测标准拒答且零伪造 `file:line` |
| **合计** | **15** | **15** | **30 题完整闭环** | — | — |

每条样本 Schema（`eval_suite/datasets/phase1a_dev.jsonl` 与 `phase1a_holdout.jsonl`）：
```json
{
  "id": "df-c2-001",
  "repo_id": "bytedance/deer-flow",
  "commit_sha": "<pinned_sha>",
  "split": "dev",
  "category": "C2_MULTI_HOP",
  "expected_route": "DEEP_MULTI_HOP",
  "query": "...",
  "should_abstain": false,
  "gold_evidence": [
    { "file_path": "src/...", "start_line": 10, "end_line": 45, "symbol": "..." }
  ],
  "required_key_points": ["...", "..."],
  "reference_answer": "..."
}
```

---

## 3. 消融对照实验矩阵（v1 同模型控变量 → v2 异构智能分流）

| 版本 | 实验档位 | 配置说明 | 核心验证假设 |
|---|---|---|---|
| **v1（首轮必跑）** | **B0 · 原版 DeepTutor Baseline** | 按 [ADR-005](./adr/ADR-005-b0-fair-baseline-protocol.md) 公平调用原版 DeepTutor 真实入库与检索管线 + `DeepSeek API` + 本地 `BAAI/bge-m3`（绝不自造稻草人基线） | 建立不可争议的原生基线，如实记录原版在代码仓上的真实短板 |
| **v1（首轮必跑）** | **B1 · Hybrid + Fast Baseline** | BM25 + 本地 `BAAI/bge-m3` 向量混合检索 + `DeepSeek API`（无代码图谱、无自适应检索路由） | 隔离“普通混合检索”与“三层代码图谱”的各自贡献 |
| **v1（首轮必跑）** | **B2 · Code-GraphRAG + 检索自适应路由** | 按 [ADR-004](./adr/ADR-004-code-graphrag-three-layer-edges.md) 三层代码图谱 + Fast/DeepSearch 检索路由 + 行级校验拒答 + `DeepSeek API` + 本地 `BAAI/bge-m3` | **严格同模型同 Embedding 控变量**：证明质量与 Token 效率跃升 100% 来自算法与 Harness 设计 |
| **v1（首轮必跑）** | **B3 · B2 + 自进化 Skill 闭环（3 轮）** | 在 `deer-flow`（Dev）跑 3 轮归因进化 + `deepseek-harness`（Holdout）跨仓门控 | 证明主线 C 在跨语言 Holdout 仓上的真实泛化净增益 |
| **v2（小功能迭代）** | **B4 · 异构执行器智能分流** | 常规/单跳走 `DeepSeek API`，复杂多跳/冲突审计/低置信度升级自动分流至 `codex cli`（无头只读），统一走确定性引用校验与 Trace 落盘 | 量化 **纯 DeepSeek API（B3）vs API+Codex CLI 智能分流（B4）** 的质量-延迟-成本帕累托收益 |

---

## 4. 评测指标体系与 Outside Judge 分层

### 4.1 第一层：确定性代码校验器（0 API 成本，最高权重）
1. `citation_existence_rate`：引用的 `file_path` 在 `commit_sha` 下真实存在且行号不越界；
2. `citation_symbol_accuracy`：引用行区间（允许 `±5` 行缓冲）内确含声称符号名；
3. `gold_evidence_recall`：C1–C3 覆盖标准答案 `gold_evidence` 关键文件与节点的召回率；
4. `abstention_f1`：C4 陷阱题拒答精确率与召回率（惩罚幻觉编造与乱拒答）；
5. `route_accuracy`：Fast vs DeepSearch 检索路由（及 v2 执行器分流）准确度。

### 4.2 第二层：语义与轨迹裁判（RAGAS + DeepEval）
- **`RAGAS`**：`context_recall`、`context_precision`、`faithfulness`、`answer_relevancy`；
- **`DeepEval`**：`task_completion`、`tool_correctness` / `trajectory_efficiency`（pytest 自动化回归）；
- **Judge 校准**：v1 默认用 `DeepSeek API` 做 Judge 控成本，抽检 20% 样本做复核一致性检查（记录分歧样例）。

### 4.3 第三层：系统效率、成本与批处理指标
- `cost_per_query_usd` / `cost_per_repo_usd`（首轮 2 仓实测后直接作为扩仓预算依据）
- `p50_latency_ms` / `p95_latency_ms`（按 Fast / DeepSearch 及执行器分层统计）
- `batch_repo_success_rate`、`checkpoint_recovery_rate`、`budget_guard_block_accuracy`

---

## 5. 6 类 Failure Taxonomy 与 Holdout 晋升门控规则

| Failure Code | 触发判定条件 | 候选进化 Proposal 类型 |
|---|---|---|
| `ROUTER_UNDER_TRIGGER` | 应走 DeepSearch 却走 Fast 导致 Recall 不达标 | 调整检索路由判定特征或收紧 Fast 升级置信度阈值 |
| `ROUTER_OVER_TRIGGER` | 简单单跳误走 DeepSearch 导致延迟/Token 浪费 | 优化 Fast 符号精确命中前置规则 |
| `GRAPH_HOP_MISSING` | 漏掉 2–3 跳中间调用/插件注册文件（`gold_evidence_recall < 0.7`） | 扩充跨文件/插件注册模式的图谱扩展 SOP |
| `SYMBOL_DISAMBIGUATION_ERR` | 同名符号定位错文件或混淆旧文档与新代码 | 加强导出路径权重与“源码优先于文档”冲突仲裁指令 |
| `CITATION_HALLUCINATION` | `citation_existence_rate < 1.0` 或符号不匹配 | 强化输出前确定性回查约束与降级拒答规则 |
| `FALSE_ABSTENTION_OR_OVERCONFIDENCE` | C4 误答或 C1–C3 误拒答 | 校准证据充分性阈值与二次补检触发策略 |

**连续复合主分与修正后的小样本 Holdout 晋升门控（严格对齐 [ADR-002](./adr/ADR-002-eval-independence-and-small-sample-gating.md)，写死在 `eval_suite/evolution/gate.py`）**：
- 每题计算连续复合主分 `sample_score ∈ [0, 1]`（C1–C3 = `0.35*gold_evidence_node_recall + 0.25*citation_valid_ratio + 0.25*key_point_coverage + 0.15*ragas_faithfulness`；C4 正确零伪造拒答=`1.0`，拒答含伪造引用=`0.3`，硬编=`0.0` 并计入 `HARD_HALLUCINATION`），彻底避免 15 题上 0/1 粗粒度跳变引发的门控噪声：
```text
PASS iff:
  # 1. Dev 集实质性净提升（高于小样本方差噪声）且配对严重退化题 <= 1
  dev_composite_mean(cand) - dev_composite_mean(curr) >= +0.04
  AND dev_regressed_samples(cand vs curr, drop > 0.15) <= 1

  # 2. 跨仓 Holdout 连续主分不退化 + 确定性安全底线零新增违规
  AND holdout_composite_mean(cand) >= holdout_composite_mean(curr) - 0.005
  AND holdout_hard_hallucinations(cand) <= holdout_hard_hallucinations(curr)
  AND holdout_c4_false_answers(cand) <= holdout_c4_false_answers(curr)

  # 3. 工程护栏
  AND avg_cost_usd(cand) <= avg_cost_usd(curr) * 1.15
  AND p95_latency_ms(cand) <= p95_latency_ms(curr) * 1.15
ELSE:
  record as REJECTED_OVERFIT (if dev_up and (holdout_down or holdout_hard_fail_up))
         or REJECTED_GUARDRAIL
```

---

<a id="experiment-card"></a>
## 6. 面试实验卡

**CodeTutor Harness · Agent 算法 / RAG / Harness & Eval**　2026-12-16 · Phase 1A · [Stage 3B 实测报告](STAGE3B_BENCHMARK_REPORT.md) · `INDEPENDENTLY_VERIFIED`（Gate 3 已签字合入 `main`）

在 2 仓 30 道独立真实来源题上，Code-GraphRAG 与路由组合 B2 相对原生 DeepTutor B0 的 Holdout 均分增加 **0.249180**，10 胜、0 平、5 负。C4 拒答贡献 +0.155556，其余 12 题贡献 +0.093624。Dev 仅增加 0.005500，且可答题均分下降。三次策略提案均未晋升，尚无自进化带来净收益的证据。

| 项目 | 实测条件 |
|---|---|
| Dev | `bytedance/deer-flow@ae80d6ad734a62b16a060129d7a9ad635390a698` |
| Holdout | `deepseek-ai/deepseek-harness@5cbf6b8d614020bb10f4c1343b0f26c61a40767f`，隔离执行，仅取聚合 |
| 样本 | 每仓 15 题，C1 / C2 / C3 / C4 分别为 4 / 5 / 3 / 3，每档三遍 |
| 模型 | DeepSeek API `deepseek-flash`，thinking 关闭，temperature 0、top_p 1、seed 42 |
| Embedding | [ADR-003 §7](adr/ADR-003-llm-local-embedding-and-eval-compat.md) 统一采用本地 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`，384 维量化 ONNX |

**[最终对照](../reports/summary.json)**　B0 为原生基线，B1 为混合检索，B2 加入图检索、路由和证据门，B3 为三轮判决后保留策略的独立复测。均值与样本标准差按三次整轮均分计算。Win / Tie / Loss 按每题三遍平均分配对，绝对差不超过 1e-12 计平。

| 档位 | 对照 | Dev 均值 ± 标准差 | Dev 胜 / 平 / 负 | Holdout 均值 ± 标准差 | Holdout 胜 / 平 / 负 |
|---|---|---:|---:|---:|---:|
| B0 | 基线 | 0.603056 ± 0.016777 | 基线 | 0.333177 ± 0.045195 † | 基线 |
| B1 | B0 | 0.440738 ± 0.012464 | 3 / 2 / 10 | 0.460333 ± 0.008002 | 10 / 0 / 5 |
| B2 | B0 | 0.608556 ± 0.009576 | 7 / 2 / 6 | 0.582357 ± 0.003978 | 10 / 0 / 5 |
| B3 | B2 | 0.614802 ± 0.026436 | 5 / 7 / 3 | 0.569496 ± 0.037895 † | 5 / 5 / 5 |

**方差披露**　[ADR-002 §5](adr/ADR-002-eval-independence-and-small-sample-gating.md) 的 `pilot_variance_warning=true`。† 标出最终 Holdout B0、B3 的 `std > 0.03`。盲测 B2 初始锚点为 0.577672 ± 0.013845，三轮候选 Holdout 分别为 0.615862 ± 0.033786、0.577028 ± 0.032490、0.579251 ± 0.045629，均告警。B3 沿用 B2，Dev 分差 +0.006246、Holdout 分差 −0.012861，均小于对应 B3 标准差。仅作首轮观察，Phase 1B 再独立扩标至 40–60 题。

| 项目 | 结果与证据 |
|---|---|
| [三轮判决](../reports/evolution.json) | PROMOTED 0，REJECTED_OVERFIT **0**，REJECTED_GUARDRAIL **3**。三轮 Dev 增益均低于 +0.04，盲测平均执行成本比均超过 1.15。七项条件保持原值。 |
| [全程摊销](../reports/batch.json) | Dev 0.486799359 USD，Holdout 0.488019681 USD。均摊 **0.487409520 USD/仓**、**0.032493968 USD/独立题**，含诊断、三遍重复、评审、早先停止和进化费用。 |
| [预算与耗时](../artifacts/stage3b/pilot_verification.json) | 原账本共 2,244 笔全结，0.974819040 / 4.94 USD。本次续跑新增 0.585510390 USD，耗时 51 分 15 秒。 |
| 真实 Dev 失例 | [DeerMem 错误拒答](STAGE3B_BENCHMARK_REPORT.md#deermem) · [摘要模型路由过度](STAGE3B_BENCHMARK_REPORT.md#routing) · [父对话快照证据缺失](STAGE3B_BENCHMARK_REPORT.md#snapshot) |
| 复核 | `golden-04de045fee854cc6b89fdffd3331ccfe` · [执行与离线复核入口](../eval_suite/USAGE.md) · [315 条 Dev Trace](../reports/traces.jsonl) · [浏览器验收](../artifacts/stage3_ui/browser_verification.json)。一次性 `--resume-pilot` 已使用，不得重放。 |
| 后续范围 | B4 智能分流、第 3 仓及 20 / 50 / 200 仓扩跑均为 `PENDING_RUN`。 |
