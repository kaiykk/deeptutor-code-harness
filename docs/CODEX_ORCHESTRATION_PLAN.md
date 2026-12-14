# CODEX_ORCHESTRATION_PLAN — Orca 阶段闸门协同、前端先行拆单与浏览器截图验收协议

> **文档状态**：`FROZEN (v3 · 2026-12-14 用户签字冻结)`（已锁定 **纯 Web 约束 + 6 份轻量 ADR 门控 + Frontend-First 前端先行 + 阶段审核闸门 + 浏览器实操截图回传**，正式激活 Stage 0）  
> **协调与独立审核方（Coordinator / Outside Judge）**：Antigravity (`agy`)  
> **受监督执行方（Supervised Workers）**：Codex CLI（运行在 Orca 独立 Git Worktree 中）  
> **最终拍板人**：用户（在 ADR 关键决策、Gate 1 前端可视化与 Gate 3 终验节点确认）
> **ADR 门控索引**：[docs/adr/README.md](./adr/README.md)（`ADR-001` ~ `ADR-006`）

---

## 1. 防跑偏总控机制：Orca 阶段闸门（Stage Gates）交互闭环

为了确保 Codex 在每一步都**严格按边界施工、绝不自行发散或跑偏**，本项目采用 **Orca Orchestration 受监督编排 + 阶段审核闸门**（而不是一次性把大文档甩给 Codex 撒手不管）：

```mermaid
sequenceDiagram
    participant U as 用户（最终拍板）
    participant A as Antigravity（Coordinator / 裁判）
    participant O as Orca Orchestration
    participant C as Codex Worker（隔离 Worktree）
    participant B as Orca 内置 Chromium / Chrome

    U->>A: 签字冻结需求包
    A->>O: run-create + task-create + gate-create（每阶段设硬闸门）
    A->>O: worker-start --agent codex --spec-file stage_spec.md
    O->>C: 启动隔离 Worktree，注入精确阶段任务卡（含 Scope/Out-of-Scope/AC）
    loop 执行中途防跑偏
        C-->>O: 遇歧义调用 orca orchestration ask
        O-->>A: 自动唤醒 Antigravity 裁决（必要时先问用户）
        A-->>C: orca orchestration reply 精确答复（必要时 send --interrupt 纠偏）
    end
    C->>B: 启动服务 → 实操点击交互 → 查 0 Console Error → 保存带标注 PNG 截图
    C->>O: 提交改动 + 自测日志 + 截图路径（worker_done）
    O->>A: 自动唤醒 Antigravity 进入 Stage Gate 审核
    A->>B: 审看 Codex 截图（原生读图）+ 独立在浏览器/终端复验
    alt 审核未通过
        A->>C: orca orchestration send 指出精确缺陷，原 Worktree 返工
    else 审核通过
        A->>U: 呈报阶段验收摘要 + 真实截图
        U->>A: 确认通过 / 提出调整意见
        A->>O: gate-resolve + 合并本阶段分支 → 解锁派发下一阶段
    end
```

### 五条防跑偏硬纪律
1. **ADR 门控先行（严禁 Codex 私自做架构拍板）**：涉及 `ADR-001 ~ ADR-006` 的任何不可逆技术选型必须经 `PROPOSED → ACCEPTED` 审批；实测若触发推翻条件，必须 `ask` 暂停并更新 ADR。
2. **一阶段一任务卡（`--spec-file`）**：每次只给 Codex 当前阶段的精确 `Goal`、`Files in Scope`、`Explicitly Out of Scope`、`Data Contract` 与 `Exit Gate`，绝不让 Stage 1 的 Codex 偷写后端代码。
3. **中途遇疑问必须 `ask`，严禁脑补**：Codex 在工作流中遇未定义细节必须通过 `orca orchestration ask` 询问 Coordinator，由我裁决或先向你确认。
4. **未过 Gate 绝不合并、绝不解锁下一阶段**：任何阶段不满足外部验收标准（测试命令 + ADR 校验 + 浏览器点击 + 截图 + 0 Console Error），直接打回原 Worktree 返工。
5. **前端验收必须过“双审”**：Stage 1 前端可视化完成时，**我先在本地独立看截图并复点，再把截图与交互清单交给你亲自拍板**——你确认前端界面与字段契约 OK 后，才启动 Stage 2 后端开发。

---

## 2. Frontend-First 分阶段施工蓝图（含 5 个硬审核闸门）

```mermaid
flowchart TB
    FREEZE[用户签字冻结文档包] --> S0[Stage 0 · 底座初始化与共享契约锁定\nCodex 单 Worker]
    S0 --> G0{Gate 0 · Antigravity 审核\n契约 Schema + 原版可启 + 2仓SHA锁定}
    G0 -->|通过| S1[Stage 1 · 纯前端可视化先行\nCodex 单 Worker · 不动后端算法\n/eval-lab 4视图 + 双模式隔离 + 浏览器点击截图]
    S1 --> G1{Gate 1 · 双重审核（关键！）\nAntigravity 浏览器复点 + 用户看图拍板\n锁死前端即锁死后端功能边界}
    G1 -->|用户拍板通过| S2A[Stage 2A · Codex W1\nCode-GraphRAG + 检索路由 + 行级校验\nv1 DeepSeek API + QueryExecutor接口]
    G1 -->|用户拍板通过| S2B[Stage 2B · Codex W2\n2→200仓断点续跑 Harness + AST自动合成题]
    G1 -->|用户拍板通过| S2C[Stage 2C · Codex W3\nTrace归因 + RAGAS/DeepEval + Holdout门控]
    S2A --> G2{Gate 2 · Antigravity 独立单测与契约复核}
    S2B --> G2
    S2C --> G2
    G2 -->|通过| S3[Stage 3 · 前后端真数据联调 + 首轮 2 仓 30 题实跑\nB0→B3 同模型消融 + 3轮进化 + 浏览器真数据截图]
    S3 --> G3{Gate 3 · 最终闭环验收\nAntigravity 独立复验 + 面试实验卡回填 + 用户验收}
    G3 -->|闭环完成后迭代| S4[Stage 4 · v2 小功能迭代\nDeepSeek API + Codex CLI 智能分流\n+ 补第3仓 browser-use / 20→50→200 仓扩跑]
```

---

## 3. 各阶段精确范围与验收标准（Codex 直接照此施工）

### Stage 0：纯 Web 底座探针、4 变体集成实测、1 样本兼容冒烟与最小契约锁定
- **分支**：`chore/s0-bootstrap-adr-contracts-codex`
- **Codex 必须完成**：
  1. 初始化本项目 Git 仓库，接入固定版本的 `HKUDS/DeepTutor`（保留 Apache-2.0 许可，**仅接入 Web 前后端，忽略/禁用任何桌面端打包**），提交 `.env.example`（`.env` 写入 `.gitignore`，严禁读取/打印/提交真实 Key）；
  2. 实勘 `HKUDS/DeepTutor` 真实 Web 前端路由/代理、后端 API 入口、知识库入库与检索管线，产出 `docs/INTEGRATION_MAP.md` 与回填 **`ADR-005`（B0 公平基线真实入口）**；
  3. **执行 `ADR-001` 4 变体集成拓扑实测对比**（严禁跳过实测直接拍板）：运行 `uv` 依赖求解 dry-run（测 `DeepTutor` vs `tree-sitter / bge-m3 / ragas / deepeval` 是否冲突）、检查 Next.js 代理对 35s 长请求的超时行为、对比变体 A（`app.mount`）/ B（Sidecar+Route Handler BFF）/ C（混合薄路由+隔离 Worker）的实测成本，产出实测报告供 Gate 0 拍板 `ADR-001` 与 `ADR-006`；
  4. **执行 `ADR-003` 1 样本端到端最小冒烟测试**（待用户本人在本地 `.env` 填好 `DEEPSEEK_API_KEY` 后触发）：验证本地加载 `BAAI/bge-m3`（或实测轻量 `fastembed` 替代）向量化 + `DeepSeek API` 问答计费解析 + `RAGAS` + `DeepEval` 1 条样本全通零格式崩溃；
  5. 按 `ADR-006` **最小完备契约原则** 编写唯一真源 `contracts/schemas.json`（每字段标明后端真实来源，同步生成 Pydantic 与 TypeScript 类型）及预览样板 `fixtures/contract_preview/*.json`（所有 ID 带 `FIXTURE_` 前缀）；
  6. 锁定首轮 2 仓精确 `commit_sha` 写入 `manifests/phase1a_2repos.yaml`（`bytedance/deer-flow` 为 Dev，`deepseek-ai/deepseek-harness` 为 Holdout）。
- **Explicitly Out of Scope**：不改写业务算法、不写前端业务视图、不跑完整 30 题评测、不触碰桌面端。
- **Gate 0 验收标准（Antigravity 审核 + 用户确认 ADR 拍板）**：
  - `ADR-001`（4 变体实测对比结论）、`ADR-003`（1 样本冒烟全通）、`ADR-005`（B0 原版真实入口）、`ADR-006`（依赖隔离与最小契约）全部填满实测证据并签字切换为 **`ACCEPTED`**；
  - `pytest tests/test_contracts.py` 全绿；原版 DeepTutor Web 前后端健康检查本地可正常启动。

---

### Stage 1：前端可视化先行（Frontend-First · 核心拍板阶段）
- **分支**：`feat/s1-frontend-eval-lab-codex`
- **前置依赖**：Gate 0 通过
- **Codex 必须完成（纯前端 + 只读文件/Fixture 薄 API，不写任何后端算法）**：
  1. 在 DeepTutor Web 导航中非破坏式挂载 **`Eval & Trace Lab`（`/eval-lab`）** 以及顶部/侧边 **代码仓切换外壳**；
  2. **按 `ADR-006` 经由真实本地 HTTP 只读薄 API（`/api/eval-lab/*`）实现严格双模式切换**（**严禁前端直接静态 import 本地 JSON**）：
     - 默认 `REAL` 模式：HTTP API 读取真实 `reports/` 数据，空数据时返回 `PENDING_RUN` 并渲染规范空态与 CLI 运行提示；
     - `CONTRACT_PREVIEW` 模式（`?mode=preview`）：HTTP API 读取 `fixtures/contract_preview/*.json` 并返回 `"is_contract_preview": true`，页面顶部常驻不可关闭的醒目琥珀色水印横幅 **`CONTRACT PREVIEW · SCHEMA SAMPLE（非真实评测数据）`**；
  3. 完整实现 4 大可交互视图（全部按钮、筛选项、弹窗、图表 Hover/点击均真实可操作）：
     - **Tab 1 · 消融对比与帕累托总览**：`B0→B3`（含 v2 `B4 智能分流` 预留列）指标表、Dev/Holdout 切换、C1–C4 题型过滤、质量-成本 & 质量-延迟散点图；
     - **Tab 2 · Trace & 代码调用链显微镜**：可筛选样本列表 + 路由与执行器标签（`FAST / DEEP / escalated`、`deepseek_api / codex_cli`）+ 可点击交互代码调用链子图 + 行级 `file:line` 确定性校验绿/红灯与源码摘录 + Token/Cost/Latency 拆解；
     - **Tab 3 · 自进化曲线与 Failure 复盘墙**：Dev vs Holdout 多轮进化双折线、6 类 Failure Taxonomy 堆叠图、晋升与被拒（`REJECTED_OVERFIT`）Proposal Diff 查看器、3 张 Failure Case 修复故事卡；
     - **Tab 4 · 批处理 Harness 监控台**：仓库状态机统计、进度条、USD 预算消耗/上限护栏表、单仓状态与隔离原因列表（兼容 2 仓到 200 仓分页筛选）；
  4. 按第 4 节《浏览器真实点击与截图验收协议》完成真实点击测试、导出 6 张全流程截图与 0 Console Error 证明，并沉淀一份轻量 Playwright UI 回归脚本 `tests/e2e/eval_lab.spec.ts`。
- **Explicitly Out of Scope**：不写 Tree-sitter 图谱、不写 RAG/路由逻辑、不调用 DeepSeek API、不写 RAGAS/DeepEval。
- **Gate 1 验收标准（Antigravity 复验 + 用户亲自拍板！）**：
  - TypeScript 严格检查 & Next.js 生产构建零报错；
  - 浏览器实测 `REAL (PENDING_RUN)` 与 `CONTRACT_PREVIEW` 两种模式均 **0 Console Error / 0 Page Error**；
  - 全部 6 张关键交互状态截图交由 Antigravity 看图核验并在本机独立复点一遍；
  - **用户审看截图并确认“前端呈现的 4 块功能就是后续后端要实现的范围”后，才解锁 Stage 2！**

---

### Stage 2：后端核心引擎按契约并行开发（3 个 Codex Worker 零冲突）
- **前置依赖**：Gate 1 经用户拍板通过（若用户在 Gate 1 调整了前端字段，先更新 `contracts/schemas.json` 再启动本阶段）
- **三个独立目录并行 Worker**：
  - **Stage 2A（`feat/s2a-graphrag-router-codex`）**：`code_harness/graph/**`、`code_harness/router/**`、`code_harness/verifier/**`、`adapters/deeptutor/**`
    - 严格按 `ADR-004` 实现三层代码图谱（L1 Tree-sitter + L2 通用导入消歧/字符串注册弱边 + L3 DeepSearch 受限补证），按 `repo_id@sha` 隔离存储、本地 `BAAI/bge-m3` 向量化、Fast/DeepSearch 检索路由、统一可插拔 `QueryExecutor` 接口（**v1 默认实现 `DeepSeekApiExecutor`**，预留 `dsh` / `codex cli` 插口）、行级确定性校验与拒答门控、以及按 `ADR-001` 选定拓扑的 Web 接口对接。
  - **Stage 2B（`feat/s2b-batch-harness-codex`）**：`code_harness/batch/**`、`code_harness/synth/**`、`manifests/**`
    - 实现浅克隆防巨仓、大文件/脏语法过滤、SQLite 断点续跑账本（`--resume` 零重复花钱）、单仓/全局 USD 预算熔断闸、并发池与指数退避重试、以及基于 AST 的零人工 10 题/仓自动合成器（**严格限定仅用于 Phase 2 200 仓压测，绝不混入黄金精标集**）。
  - **Stage 2C（`feat/s2c-eval-evolution-codex`）**：`eval_suite/**`
    - 严格按 `ADR-002` 与 `ADR-005` 接入独立真实来源的 **30 题黄金评测集**（从真实 Issues/PR/Docs 独立构建并锁哈希，Holdout `deepseek-harness` 15 题物理盲锁，禁止进化 Prompt 读取）；
    - 实现 `B0`（原版真实管线公平基线）→ `B1` → `B2` → `B3` 同模型（`DeepSeek API` + 本地 `BAAI/bge-m3`，`temperature=0` + 核心档位 3 次重复 `mean ± std` + 配对题数胜负平）评测管线、确定性校验器 + RAGAS + DeepEval（pytest）、6 类 Failure Taxonomy 归因、Skill/策略 Proposal 生成器与 **`ADR-002` 连续复合主分 Holdout 跨仓盲跑门控**，输出严格匹配 `contracts/schemas.json` 的真实 `reports/*.json` 与 `traces/*.jsonl`。
- **Gate 2 验收标准（Antigravity 独立复核）**：
  - 三个 Worker 全部单测全绿（含图谱隔离单测、幻觉路径拦截单测、批处理崩溃 `--resume` 故障注入单测、Holdout `REJECTED_OVERFIT` / `REJECTED_GUARDRAIL` 门控单测）；
  - 产出数据严格通过 `contracts/schemas.json` Schema 校验，不破坏 Stage 1 前端类型。

---

### Stage 3：前后端真数据接通与首轮 2 仓 30 题实跑闭环
- **分支**：`feat/s3-e2e-real-benchmark-codex`
- **前置依赖**：Gate 2 合并回 `main`
- **Codex 必须完成**：
  1. 实跑首轮 2 仓（`deer-flow` + `deepseek-harness`）30 题的 `B0 → B1 → B2 → B3` 同模型消融与 3 轮进化闭环，全部真实报告与 JSONL Trace 落盘至 `reports/`；
  2. 记录并输出首轮 2 仓的真实 Token/USD 成本账单；
  3. 切回前端默认 `DATA_MODE=REAL`，运行 Playwright + Orca 浏览器真数据全流程点击截图验收；
  4. 按真实数据回填 `docs/EVAL_AND_BENCHMARK_SPEC.md` 中的《面试实验卡》与 3 个真实 Failure Case 修复故事。
- **Gate 3 验收标准（Antigravity 独立复验 + 用户终验）**：
  - 零占位数据、零 Console Error；任意点击前端 Trace 都能对照真实仓库源码行号；
  - Antigravity 独立复核报告与浏览器渲染，状态升级为 `INDEPENDENTLY_VERIFIED`。

---

### Stage 4（v2 小功能迭代）：异构智能分流 + 阶梯扩仓
- **定位**：在 Stage 3 首轮闭环稳固后的增量小迭代（不阻塞首轮面试交付）
- **迭代 A（智能分流小功能）**：实现 `CodexCliExecutor`（无头只读调用本机 `codex` CLI，可选兼容 `dsh`），在路由器中开启智能分流策略——常规/单跳交 `DeepSeek API`，复杂多跳/架构冲突/低置信度升级交 `codex cli`——在同 30 题上实跑 `B4` 并向前端总览表与显微镜写入「纯 API vs 智能分流」真实对比卡。
- **迭代 B（阶梯扩仓）**：依据首轮 2 仓实测的单仓真实成本设定全局预算上限，按需补入第 3 仓 `browser-use/browser-use`，并执行 `20 → 50 → 200` 仓自动化批处理压测与断点续跑验证。

---

## 4. 浏览器真实点击与截图反馈协议（Stage 1 & Stage 3 必过门禁）

为保证“所见即所得”，Codex 在完成任何前端阶段后，**严禁只说“build 成功了”就交差**，必须执行以下真浏览器操作并交回证据包：

### 4.1 主路径：Orca 内置 Chromium 浏览器 CLI（零配置、不抢桌面鼠标焦点）
Codex 在对应 Worktree 中启动前端服务后，执行并记录以下步骤（全部落盘到 `artifacts/<stage>/`）：
1. **打开页面**：`orca tab create --url http://localhost:3000/eval-lab?mode=preview --json` 获取稳定 `page_id`；
2. **获取 DOM 交互元素引用**：`orca snapshot --page <page_id>` 读取按钮/Tab/筛选器引用 `@eN`；
3. **模拟真实用户逐项点击**：
   - 使用 `orca click --page <page_id> --element eN` 与 `orca fill` 依次执行：
     - 切换 `REAL (PENDING_RUN)` 空态与 `CONTRACT_PREVIEW` 预览态；
     - 在 Tab 1 切换 `Dev / Holdout` 与题型筛选，Hover/点击帕累托散点；
     - 进入 Tab 2 点击不同 Trace 样本、展开代码调用链子图节点、检查行级引用校验灯与源码摘录；
     - 进入 Tab 3 点击不同进化轮次，点开一条 `REJECTED_OVERFIT` Proposal 查看 Diff，展开 1 张 Failure Case 故事卡；
     - 进入 Tab 4 切换仓库状态筛选，检查批处理监控台与预算进度条；
4. **控制台零报错检查**：`orca console --page <page_id> --json` 导出控制台日志，硬性要求 **0 Console Error / 0 Uncaught Page Error**；
5. **保存高清截图**：在每个关键状态调用 `orca screenshot --page <page_id> --annotate`（或无标注干净版）保存 **至少 6 张 PNG 截图**（`01_real_pending.png`、`02_overview_ablation.png`、`03_trace_graph_detail.png`、`04_evolution_diff.png`、`05_batch_monitor.png`、`06_repo_workspace_switcher.png`）；
6. **沉淀回归脚本（支持本机 Chrome 复跑）**：同时保留一份 `Playwright` 回归测试（`tests/e2e/eval_lab.spec.ts`，支持 `--project=chromium` 或 `channel="chrome"` 驱动本机 Chrome 一键重跑点击与截屏）。

### 4.2 截图与结果怎么反馈给 Antigravity 与用户？
1. Codex 在 `worker_done` 汇报中附上：**点击操作清单 + `orca console` 输出摘要 + 6 张 PNG 截图绝对路径 + Playwright 测试退出码**；
2. Orca 自动唤醒 Antigravity：
   - 我直接用 `read_file` **逐张查看真实 PNG 截图**（核对排版、水印、信息密度、有无遮挡错位）；
   - 必要时我在本机用 `orca tab / click / screenshot` **亲自打开页面独立复点一遍（Outside Judge）**；
3. 核验通过后，我将**验收结论 + 关键截图路径/摘要**直接呈现给你审核，由你拍板是否进入下一阶段。
