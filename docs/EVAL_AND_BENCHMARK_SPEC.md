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

**CodeTutor Harness · 代码检索、路由与自进化评测**　2026-12-16 · Phase 1A · Stage 3.5 · `INDEPENDENTLY_VERIFIED`（已合入私有 `main`） · [完整对照报告](STAGE3B_BENCHMARK_REPORT.md)

本轮在两个固定版本的代码仓库上，用 30 道真实来源题比较原生 DeepTutor、混合检索、代码图检索和自进化。修复后，代码图检索 B2 在盲测仓达到 **0.655963 ± 0.010624**，比同轮 B0 高 **0.221040**，10 胜 1 平 4 负。可答题贡献 +0.132151，拒答题贡献 +0.088889。开发仓 B2 对 B0 高 0.136028，8 胜 2 平 5 负。三轮策略都未晋升，目前能展示检索组合的实测结果和门控如何拦截提案，尚无自进化带来净收益的证据。

| 项目 | 实测条件 |
|---|---|
| Dev | `bytedance/deer-flow@ae80d6ad734a62b16a060129d7a9ad635390a698` |
| Holdout | `deepseek-ai/deepseek-harness@5cbf6b8d614020bb10f4c1343b0f26c61a40767f`，隔离子进程，只回传聚合量 |
| 样本 | 每仓 15 题，C1 / C2 / C3 / C4 分别为 4 / 5 / 3 / 3，每档三遍。三次重复仍是同一批题 |
| 模型 | DeepSeek API `deepseek-flash`，thinking 关闭，temperature 0、top_p 1、seed 42 |
| Embedding | 本地 [MiniLM-L12](adr/ADR-003-llm-local-embedding-and-eval-compat.md) 384 维量化 ONNX，两仓重建图、BM25 和原生库 |

### 修复前后的最终对照

[旧版核账](../artifacts/stage3b/pilot_verification.json) 与 [本轮汇总](../reports/summary.json) 使用相同计分口径。B0 是原生基线，B1 为混合检索，B2 加入图检索、路由和证据门，B3 独立复测三轮后保留的策略。均值和样本标准差取三次整轮均分。Win / Tie / Loss 按每题三遍均分配对，绝对差 ≤ 1e-12 算平。B1、B2 对当轮 B0，B3 对当轮 B2。均分变化为 3.5 减 3B。

| 分区 | 档位 | 3B 均值 ± 标准差 | 3B 胜 / 平 / 负 | 3.5 均值 ± 标准差 | 3.5 胜 / 平 / 负 | 均分变化 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Dev | B0 | 0.603056 ± 0.016777 | 基线 | 0.569537 ± 0.021592 | 基线 | -0.033519 |
| Dev | B1 | 0.440738 ± 0.012464 | 3 / 2 / 10 | 0.453296 ± 0.011137 | 3 / 2 / 10 | +0.012558 |
| Dev | B2 | 0.608556 ± 0.009576 | 7 / 2 / 6 | 0.705565 ± 0.016033 | 8 / 2 / 5 | +0.097009 |
| Dev | B3 | 0.614802 ± 0.026436 | 5 / 7 / 3 | 0.691407 ± 0.016131 | 2 / 10 / 3 | +0.076606 |
| Holdout | B0 | 0.333177 ± 0.045195 † | 基线 | 0.434923 ± 0.069788 † | 基线 | +0.101746 |
| Holdout | B1 | 0.460333 ± 0.008002 | 10 / 0 / 5 | 0.464574 ± 0.013456 | 8 / 1 / 6 | +0.004241 |
| Holdout | B2 | 0.582357 ± 0.003978 | 10 / 0 / 5 | 0.655963 ± 0.010624 | 10 / 1 / 4 | +0.073606 |
| Holdout | B3 | 0.569496 ± 0.037895 † | 5 / 5 / 5 | 0.636278 ± 0.041695 † | 3 / 7 / 5 | +0.066782 |

多跳 C2 的 B2 均分在 Dev 从 0.456222 升至 0.677806，在 Holdout 从 0.528000 升至 0.683056。同期 Holdout B0 也升了 0.101746，B2 领先幅度从 0.249180 缩至 0.221040。Holdout B2 单次执行费 0.000745131 USD、P95 5.206 秒，B0 分别为 0.004799781 USD、20.316 秒。执行费含规划和生成，评审另计。

### 三轮自进化与证据边界

[三轮判决](../reports/evolution.json) 均为 `REJECTED_GUARDRAIL`，`PROMOTED` 与 `REJECTED_OVERFIT` 各 0 次。初始盲测锚点为 0.628352 ± 0.040321 †，只用于门控。各轮 Dev 配对均对原 B2。

| 轮次与参数 | Dev 均值 ± 标准差 | Dev 胜 / 平 / 负 | Holdout 均值 ± 标准差 | Dev 增益 |
|---|---:|---:|---:|---:|
| 1 · 证据阈值 0.45 → 0.40，工具步数 3 → 4 | 0.718431 ± 0.028597 | 4 / 9 / 2 | 0.668140 ± 0.028283 | +0.012866 |
| 2 · 图跳数 2 → 3，深搜候选 12 → 16 | 0.717376 ± 0.041622 † | 4 / 7 / 4 | 0.681936 ± 0.008514 | +0.011811 |
| 3 · 快路阈值 0.70 → 0.65，优先精确符号 | 0.677778 ± 0.028775 | 3 / 9 / 3 | 0.644290 ± 0.031340 † | −0.027787 |

- 三轮 Dev 增益都低于 +0.04，盲测平均执行费用均高于含 0.0003 USD 安全垫的 0.0009544476 USD 上限。锚点和候选跨越不同计费时段。[同费率复算](STAGE3B_BENCHMARK_REPORT.md) 下，Dev 增益仍不足。B3 沿用 B2，Dev 和 Holdout 分别低 0.014157 和 0.019685，差值都在各自 B3 的一个标准差内。
- **方差披露**　† 表示 `std > 0.03`。[ADR-002 §5 / §5.1](adr/ADR-002-eval-independence-and-small-sample-gating.md) 下本轮 5 项告警为初始盲测锚点、第 2 轮 Dev、第 3 轮 Holdout、最终 Holdout B0 和 B3。旧版为三轮候选 Holdout 和最终 Holdout B0、B3。本试验仅支持方向性观察，Phase 1B 再独立扩标至 40–60 题并做配对检验。
- **真实 Dev 失例**　[DeerMem 误拒答](STAGE3B_BENCHMARK_REPORT.md#deermem) · [快照证据漏召](STAGE3B_BENCHMARK_REPORT.md#snapshot) · [检查点路由过度](STAGE3B_BENCHMARK_REPORT.md#routing)。每例附原轨迹、候选复测与三遍均分。
- **全程费用**　[Stage 3B](../artifacts/stage3b/pilot_verification.json) 累计 0.974819040 USD，含恢复及诊断。[本轮](../artifacts/stage3p5/pilot_verification.json) 1,881 笔全结，Dev 0.927088572、Holdout 0.995341788，共 **1.922430360 / 3.50 USD**，剩余 1.577569640 USD。按 2 仓摊销 0.961215180 USD/仓，按 30 题摊销 0.064081012 USD/题，含评审、重复测量与进化。耗时 3 小时 47 分 48 秒，含原生入库。
- **复核**　`golden-a55d7e0b5854462bb966e9716f42fbe8` · [315 条 Dev 轨迹](../reports/traces.jsonl) · [批次](../reports/batch.json) · [中文看板](../artifacts/stage3p5_ui/browser_verification.json)。B4、第 3 仓和 20 / 50 / 200 仓扩跑均为 `PENDING_RUN`。
