# ADR-002：评测集独立性、防出题自证陷阱与小样本统计门控

- **状态**：`ACCEPTED (Principles Frozen 2026-12-14; Gate 2/3 Verified)`（针对用户重点指出的最严重风险专项设计，已随 v3 需求包冻结生效）
- **日期**：2026-12-14
- **关联闸门**：需求冻结前审定 · Gate 2 / Gate 3 强制审计

## 1. Context（我们此前绕开的两大致命隐患）
1. **隐患 A · 出题自证陷阱（Circular Benchmark / Data Leakage）**：
   - 若让开发 `Code-GraphRAG` 的同一 Agent/策略顺手出黄金 30 题，或拿 AST 自动合成题充当算法对比基准，面试官可直接戳穿：“你按 AST 结构出题再拿 AST 检索器去考原版文本 RAG，纯属裁判与运动员同源。”
2. **隐患 B · 小样本“小学数学硬伤”（Statistical Variance Explosion）**：
   - 首轮 Pilot 收敛为 `Dev 15 题 + Holdout 15 题`（其中 C4 拒答题每仓仅 3 题）。
   - 若沿用简单 0/1 准确率：15 题中 **1 题随机波动 = 6.7%**，C4 里 **1 题波动 = 33.3%**。原草稿中 `holdout_citation_acc >= current - 0.01` 在 15 题上完全没有统计意义，一次采样温度抖动就能随机否决或放行进化 Proposal。

## 2. Decision（五条铁律彻底根治）

### 铁律 1：黄金精标题的独立真实来源（彻底去 AST 偏置）
- Phase 1A 首轮 30 题（`deer-flow` 15 题 + `deepseek-harness` 15 题）**严禁由 AST 合成器生成**。
- 必须从两个仓库的 **真实 GitHub Issues / PR 讨论 / 架构文档 / Release Notes / 真实新开发者 Onboarding 疑问** 中人工整理或由**独立一次性出题会话**抽取，并经人类/审核方逐题核验其“对真实开发者有价值且不偏向特定索引结构”后锁定 SHA-256 哈希。
- **AST 自动化合成题**（`code_harness/synth/`）**严格限定仅用于 Phase 2 200 仓工程批处理与吞吐/容错压测**，在前端面板与报告中与黄金精标集分栏展示，绝不混淆口径。

### 铁律 2：三角色物理隔离与 Holdout 盲锁机制
- **角色物理隔离**：出题流程 ≠ 引擎开发（Stage 2A）≠ Dev 归因与 Proposal 生成（Stage 2C）。
- **Holdout 物理盲锁**：`eval_suite/datasets/phase1a_holdout.jsonl`（`deepseek-harness` 15 题）在 Stage 2A 开发与自进化循环中**禁止读入任何开发或进化 Prompt**；进化脚本仅允许通过 `eval_suite/evolution/gate.py` 执行**盲跑**，且只向进化日志返回聚合分与类别统计（不回传 Holdout 错题文本或标准答案给 Proposal 生成器）。

### 铁律 3：连续细粒度复合主分（替代粗粒度 0/1 跳变）
为了大幅降低 15 题小样本上的阶跃方差，每道题计算连续综合分 `sample_score ∈ [0, 1]`：
- **C1 / C2 / C3（有答案题）**：
  - `0.35 × gold_evidence_node_recall`（多跳关键文件/符号集合的连续覆盖率，非全有或全无）
  - `+ 0.25 × citation_valid_ratio`（回答中全部引用经确定性校验通过的比例）
  - `+ 0.25 × key_point_coverage`（`required_key_points` 逐条要点命中比例，连续值）
  - `+ 0.15 × ragas_faithfulness`（语义忠实度）
- **C4（无证据拒答陷阱题）**：
  - 正确拒答且零伪造引用 = `1.0`；正确拒答但夹带 1 条伪造路径 = `0.3`；未拒答硬编 = `0.0`（且触发 `HARD_HALLUCINATION` 违规计数）。

### 铁律 4：确定性控方差 + 重复测波动 + 诚实披露题数
1. 所有评测推理与 Judge 调用强制 `temperature = 0`、`top_p = 1`（并固定可配置 seed）。
2. 核心对照实验（`B0`、`B2`、`B3`）在 30 题上执行 **3 次重复运行**，报告 **`mean ± std`**，证明改进量显著大于运行方差（`Δmean > 2 × std`）。
3. 报告与《面试实验卡》**严禁只写孤立百分比**，必须并列展示 **连续主分均值 ± 标准差** 与 **配对题级胜/平/负（Win / Tie / Loss）精确题数**（例如 `Dev: 0.58 → 0.76 (+0.18), 9 Win / 5 Tie / 1 Loss`）。

### 铁律 5：修正后的小样本 Holdout 门控公式（适配 15 题 Pilot）
替换原草稿中脱离小样本数学现实的 `-0.01` 阈值，改为在 `eval_suite/evolution/gate.py` 中写死：
```text
PASS iff:
  # 1. Dev 集出现实质性净提升（远高于噪声水平）
  dev_composite_mean(cand) - dev_composite_mean(curr) >= +0.04
  AND dev_regressed_samples(cand vs curr, drop > 0.15) <= 1

  # 2. Holdout 跨仓集不退化（连续主分零退化 + 确定性底线零新增严重违规）
  AND holdout_composite_mean(cand) >= holdout_composite_mean(curr) - 0.005
  AND holdout_hard_hallucinations(cand) <= holdout_hard_hallucinations(curr)
  AND holdout_c4_false_answers(cand) <= holdout_c4_false_answers(curr)

  # 3. 工程护栏
  AND avg_cost_usd(cand) <= avg_cost_usd(curr) * 1.15
  AND p95_latency_ms(cand) <= p95_latency_ms(curr) * 1.15
ELSE:
  if dev_up and (holdout_down or holdout_hard_fail_up):
      status = REJECTED_OVERFIT
  else:
      status = REJECTED_GUARDRAIL
```

## 3. Statistical Power Boundary（统计功效诚实边界）
- **首轮 30 题（Dev 15 + Holdout 15）定位**：低成本快速验证整套管线、暴露真实 Failure Mode、实测单题成本与方向性收益。
- **面试最终统计升级路线**：首轮闭环跑通并确认单题成本极低后，在 Phase 1B 将精标集扩充至 **40–60 题**（含补入第 3 仓 `browser-use/browser-use`），并补充 Bootstrap 置信区间 / 配对检验，确保写入简历的最终核心数字具备充分统计说服力。

## 4. Verification & Reversal Trigger
- **验证**：Stage 2C 单测必须覆盖上述门控公式全部边界（包括 `REJECTED_OVERFIT` 与 `HARD_HALLUCINATION` 拦截），且检查黄金集元数据不含 `source: ast_synth`。
- **推翻触发条件**：若 3 次重复实测显示 `DeepSeek API` 在 `temperature=0` 下单轮方差 `std > 0.03`，须立即先将 Pilot 精标题数扩至 40–60 题后再进行自进化对比。

## 5. Phase 1A 30 题 Pilot 方差披露附注

2026-12-16 用户正式授权方案 2。仅对 Stage 3B 首轮 Pilot（Dev 15 题、Holdout 15 题）的指定续跑入口，若唯一触发项是三次整轮均分的样本标准差 `std > 0.03`，将第 4 节的中止改为记录 `pilot_variance_warning` 并继续。锚点、候选和最终对照分别保留聚合诊断。报告与《面试实验卡》须列明告警、各档 `mean ± std` 和按题配对的 Win / Tie / Loss。B1、B2 对 B0，B3 对 B2。小样本结果只作方向性观察，独立扩标至 40–60 题及统计检验留至 Phase 1B。

其余入口默认严格执行第 4 节。`decide()` 七项晋升条件、三次重复、物理盲锁和原账本 4.94 USD 硬上限保持不变。盲测失败只可返回五种固定错误码之一。任何其他错误仍须中止并保留现场。

### 5.1 Stage 3.5 平均成本的绝对安全垫

2026-12-16 起，晋升时以美元为单位，按十进制计算候选单次平均成本上限。第 2 节铁律 5 中的成本条件更新为 `after <= max(before × 1.15, before + 0.0003)`。等于上限可通过成本检查。基线低于 $0.002 时，极小的绝对增量也会产生很大的成本比。例如基线为 $0.00023 时，上限为 $0.00053，候选 $0.00043 可通过成本检查。基线达到 $0.002 后，仍由 1.15 倍约束。

其余六项条件保持不变。Dev 增益至少 0.04，下降超过 0.15 的题至多 1 道，Holdout 均分下降至多 0.005，硬幻觉与 C4 误答均不得新增，P95 延迟不超过基线的 1.15 倍。该修正只影响后续提案判定，不回写历史报告，不变更盲锁、总预算或运行授权。
