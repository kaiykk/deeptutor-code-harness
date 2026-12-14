# PRD — CodeTutor Harness（基于 HKUDS/DeepTutor 的多仓库 Code-GraphRAG 与自进化评测工作台）

> **文档状态**：`FROZEN (v3 · 2026-12-14 用户签字冻结)`（已锁定纯 Web 形态与 6 份 ADR 门控，正式进入 Stage 0）  
> **创建 / 修订日期**：2026-12-14  
> **起草与审核方**：Antigravity (`agy` · Coordinator / Outside Judge)  
> **执行交接目标**：Codex CLI（通过 Orca Orchestration + 隔离 Worktree + 阶段/ADR 审核闸门分步实施）  
> **上游魔改底座**：[`HKUDS/DeepTutor`](https://github.com/HKUDS/DeepTutor)（Apache-2.0，Python + Next.js，★67.3k；**仅魔改其 Web 应用形态，角色是应用底座，不是被测语料仓**）
> **架构决策门控索引**：[docs/adr/README.md](./adr/README.md)（`ADR-001` ~ `ADR-006`）

---

## 1. 项目定位与核心价值（面试官视角）

### 1.1 一句话定位
基于 `HKUDS/DeepTutor` 二次开发的**开源代码库架构深挖与多仓库自动化评测 Harness**：把单一文档学习工作区升级为**支持多语言确定性 Code-GraphRAG 索引、检索与执行自适应路由、行级证据强绑定拒答、Holdout 跨仓门控自进化闭环，以及可扩展至 200 仓的自动化批处理 Harness 系统**。

### 1.2 对标产品四段式（行业参照，严格区别于个人履历）
- **对标产品**：DeepWiki（Devin）/ 字节 TRAE 代码库理解 / 腾讯 ima 知识库 Agent。
- **产品背景**：研发团队面对多语言、插件化的大型代码库，需要快速完成架构 Onboarding、跨文件调用链追踪与文档-代码冲突审计。
- **现有方案 / 原版 DeepTutor 未解决的问题**：
  1. **纯文本分块 RAG 在代码库上严重断链**：原版面向教材/PDF 的 chunk 切分与纯 LLM 实体抽取无法稳定还原跨文件函数调用、类继承、事件/插件注册链，极易出现幻觉引用；
  2. **缺少检索与成本分流机制**：简单符号定位与复杂跨模块调用链走同一条重链路，延迟与 Token 成本失控；
  3. **单仓手工调优无法规模化**：真正体现 Harness 工程壁垒的，是同一套无人工介入管线能在异构开源仓库（2 仓闭环 → 3 仓精标 → 20/50/200 仓压测）上稳定建图、评测、断点续跑与防过拟合进化；
  4. **无客观证据链**：缺少机器可验证的 `file:line` 校验器、独立跨仓 Holdout 留出集和可视化面试证据面板。
- **本项目切入点**：以 `HKUDS/DeepTutor` 为前端与应用底座，采取 **「前端契约先行（Frontend-First）→ 后端按契约实现 → 真数据闭环实跑 → 智能分流小迭代」** 路线，集中火力交付可运行、可量化、可回放、可解释的面试证据闭环。

### 1.3 目标岗位信号与撞车规避
- **主投岗位**：Agent 算法工程师 / RAG 与搜索工程师 / Agent Harness & Eval 工程师。
- **对应个人能力锚点**：
  - `G08`（确定性 Code-GraphRAG、实体消歧、Fast/Deep 检索自适应路由与拒答）
  - `G03 / G04`（Trace 失败聚类归因、结构化 Skill/策略提炼、独立跨仓 Holdout 泛化门控与反例留档）
  - 工程加分项：**200 仓断点续跑容错批处理 Harness** + **v2 异构执行器智能分流（DeepSeek API + Codex CLI）**。
- **撞车规避**：避开通用 DeepResearch、金融财报纯 RAG、普通 Code Review 三大重灾区。

### 1.4 诚信红线与前端双模式隔离契约（贯穿全程，严禁违反）
1. **阶段规模诚实披露**：
   - **Phase 1A（首轮 2 仓闭环 Pilot）**：`Dev = bytedance/deer-flow`（15 题）+ `Holdout = deepseek-ai/deepseek-harness`（15 题），共 **30 题**；先低成本跑通全链路并测出真实单仓开销；
   - **Phase 1B（扩充精标）**：按需加码至 40–60 题并补入第 3 仓 `browser-use/browser-use`（跨领域异步浏览器 Holdout）；
   - **Phase 2（规模化 200 仓 Harness 实测）**：同一套批处理管线阶梯压测 `2 → 20 → 50 → 200` 仓，实跑多少披露多少。
2. **前端严格双模式隔离（解决“前端先行可视化”与“绝不伪造实验数字”的兼顾）**：
   - **`DATA_MODE=REAL`（默认交付与面试态）**：只读取真实 `reports/` JSON 与 JSONL Trace；未实跑前一律展示规范的 `PENDING_RUN` 空态，**严禁硬编码假数字**；
   - **`DATA_MODE=CONTRACT_PREVIEW`（仅 Stage 1 前端验收预览态）**：读取契约样板 `fixtures/contract_preview/*.json`，且页面顶部必须常驻不可隐藏的醒目横幅 **`CONTRACT PREVIEW · SCHEMA SAMPLE（非真实评测结果）`**，专供用户与审核方在浏览器中实际点击全部交互并锁定后端功能契约。
3. **保留全部原始 Trace**：所有真实评测数字必须可逐条回溯到落盘 JSONL Trace。

---

## 2. 系统总体架构与开发顺序（前端契约先行）

### 2.1 开发顺序原则：ADR 门控 + 先定契约 + 纯 Web 前端先行，再写后端
前端界面直接定义后端必须提供的能力与数据字段；任何高影响架构分叉必须通过 [docs/adr/README.md](./adr/README.md) 的 **`PROPOSED → ACCEPTED`** ADR 门控审批（禁止 Codex 私自拍板）：
1. **Stage 0（底座探针、4 变体集成实测与共享契约）**：接入 `HKUDS/DeepTutor`（仅 Web 部分），实测对比 4 种集成拓扑并签字冻结 `ADR-001 / ADR-003 / ADR-005 / ADR-006`，跑通 1 样本 `DeepSeek API + 本地 bge-m3 + RAGAS + DeepEval` 冒烟测试，定义最小完备契约 `contracts/schemas.json` 与 `docs/INTEGRATION_MAP.md`；
2. **Stage 1（纯 Web 前端可视化先行 · 真实薄 HTTP API）**：在 DeepTutor Web 端挂载独立页 `/eval-lab` 与代码仓切换外壳，**强制经由真实本地 HTTP 只读 API（严禁前端直接静态 import JSON）** 跑通 `CONTRACT_PREVIEW` + `REAL(PENDING_RUN)` 双模式与浏览器点击截图验收，**由用户先拍板前端，反推锁死后端所有功能接口**；
3. **Stage 2（后端引擎按契约并行施工）**：按 `ADR-002 / ADR-004` 并行交付三层 Code-GraphRAG 引擎、批处理 Harness、独立评测集与 Holdout 盲锁自进化闭环；
4. **Stage 3（前后端真数据接通 + 首轮 2 仓 30 题实跑验收）**：切回 `DATA_MODE=REAL`，产出真实 `B0→B3` 同模型消融（3 次重复 `mean ± std` + 题数胜负平）与 3 轮进化数据并完成浏览器实跑复验；
5. **Stage 4（v2 小功能迭代）**：上线 `DeepSeek API + Codex CLI` 异构智能分流，以及按需扩充精标题数（40–60 题 + 补 `browser-use`）与 20/50/200 仓批处理压测。

### 2.2 系统架构图

```mermaid
flowchart TB
    subgraph UI["1. 前端先行与面试证据看板 (Stage 1 · DeepTutor 独立路由 /eval-lab)"]
        SW[代码仓切换工作台外壳] --> PANEL[Eval & Trace Lab 4大视图\nREAL默认态 / CONTRACT_PREVIEW预览态]
    end

    subgraph Contract["共享契约唯一真源 (Stage 0 · contracts/)"]
        SCHEMA[EvalSummary / TraceRecord / GraphSubgraph\nEvolutionRun / BatchStatus Schema]
    end
    PANEL -.严格绑定.-> SCHEMA

    subgraph Control["2. 批处理 Harness 控制面 (code_harness/batch)"]
        M[repos_manifest.yaml\nPin commit_sha + 预算护栏] --> SCH[SQLite 断点续跑账本\n状态机 + 容错隔离]
        SCH --> CLONE[浅克隆 --depth=1\n大文件/脏语法熔断]
    end

    subgraph Index["3. 确定性 Code-GraphRAG 索引层 (code_harness/graph)"]
        CLONE --> AST[Tree-sitter 多语言解析\nPython / TS / JS / Go / Rust 降级容错]
        AST --> CG[代码结构图谱\nDEFINES / IMPORTS / CALLS / INHERITS / REGISTERS]
        CLONE --> DOC[README / Docs 分块]
        CG <-->|符号↔文档对齐| DOC
        CG --> STORE[(repo_id@sha 隔离存储\nGraph + BM25 + Vector)]
    end

    subgraph Query["4. 自适应路由与可插拔执行层 (code_harness/router)"]
        Q[用户/评测 Query] --> RT{检索意图路由器\nFast vs DeepSearch}
        RT -->|单跳定位| FP[Fast Path\n符号+BM25+Vector]
        RT -->|多跳/冲突审计| DP[DeepSearch Path\n1-2跳子图扩展+多轮补读]
        FP --> EXEC[可插拔 QueryExecutor 接口\nv1: 统一 DeepSeek API\nv2迭代: 常规DeepSeek API / 复杂Codex CLI]
        DP --> EXEC
        EXEC --> BIND[行级证据强绑定 & 确定性校验 & 拒答门控]
    end

    subgraph Evolve["5. Trace / 归因 / Holdout 自进化闭环 (eval_suite/)"]
        BIND --> TRACE[结构化 JSONL Trace 落盘]
        TRACE --> VER[Outside Judge 联合判分\n确定性代码校验器 + RAGAS + DeepEval]
        VER --> TAX[6类 Failure Taxonomy 归因]
        TAX --> PROP[候选 Skill / 路由策略 Proposal]
        PROP --> GATE{Holdout 跨仓泛化门控\nDev涨分 + Holdout不退化 + 成本护栏}
        GATE -->|PASS| PROMOTE[晋升 Skill Registry]
        GATE -->|FAIL| REJECT[归档 REJECTED_OVERFIT 反例]
    end

    TRACE --> SCHEMA
    VER --> SCHEMA
    GATE --> SCHEMA
    SCH --> SCHEMA
```

---

## 3. 四大核心功能需求规格

### 模块 1（Stage 1 优先落地）：DeepTutor 前端「Eval & Trace 面试证据面板」与工作台外壳
在 `HKUDS/DeepTutor` Web 端非破坏式新增 1 个独立导航入口 **`Eval & Trace Lab`（`/eval-lab`）** 与代码仓切换选择器，完整定义后端必须交付的 4 大可视化能力：
1. **视图 1 · 消融对比与帕累托总览（对应后端 `eval_summary.json`）**
   - 渲染 `B0 原版 DeepTutor` → `B1 Hybrid` → `B2 Code-GraphRAG + 检索路由` → `B3 自进化`（及 v2 的 `B4 异构智能分流` 预留列）指标对比表；
   - 交互式 **质量 vs 成本 / 质量 vs 延迟 帕累托散点图**（支持按 `Dev / Holdout` 切分与 C1–C4 题型过滤）；
   - 顶部显式模式徽章：`REAL DATA`（无数据时清晰展示 `PENDING_RUN` 引导卡）vs `CONTRACT PREVIEW`（带醒目非真实数据水印，供 Stage 1 点击验收）。
2. **视图 2 · 单条 Trace 与代码调用链显微镜（对应后端 `traces/*.jsonl`）**
   - 左侧可筛选样本列表（按仓库、C1–C4 类别、路由类型、执行器 `deepseek_api / codex_cli`、通过/失败状态过滤）；
   - 中间展示 **检索路由决策标签（含是否 `escalated`）、召回的代码调用链交互子图（可点击节点高亮关联源码位置）**；
   - 右侧展示回答正文、每条 `file_path:Lstart-Lend` 引用的**确定性校验绿/红灯与源码片段预览**、以及 Token / Latency / Cost 拆解。
3. **视图 3 · 自进化曲线与 Failure Taxonomy 复盘墙（对应后端 `evolution_history.json`）**
   - 展示多轮迭代在 **Dev vs Holdout** 上的双折线曲线；
   - 6 类 Failure Taxonomy 分布变化图；
   - 候选 Proposal 列表（高亮展示 `PROMOTED` 与被门控拦下的 `REJECTED_OVERFIT` / `REJECTED_GUARDRAIL` 及其配置 Diff）；
   - 置顶展示 **3 个经典 Failure Case 修复故事卡**（失败 Trace 链接 → 归因 → 修复动作 → 复跑验证结果）。
4. **视图 4 · 多仓库批处理 Harness 控制台（对应后端 `batch_summary.json`）**
   - 展示清单仓库状态分布（`DONE / INDEXED / RUNNING / QUARANTINED / PENDING`）、断点续跑计数、已消耗/上限 USD 预算进度条、单仓耗时与异常隔离原因表（支撑从 2 仓平滑展示到 200 仓）。

### 模块 2（Stage 2 后端 · 主线 A）：三层 Code-GraphRAG、检索路由与可插拔执行层
- **FR-2.1 命名空间隔离的三层代码图谱（详见 [ADR-004](./adr/ADR-004-code-graphrag-three-layer-edges.md)）**：按 `repo_id@commit_sha` 严格隔离；L1 Tree-sitter 确定性抽取 `DEFINES / EXPORTS / IMPORTS / INHERITS / DIRECT_CALLS / DOC_MENTIONS`（异常降级词法分块不崩溃）；L2 通用导入作用域消歧与字符串事件/注册共现弱边（应对插件 DI 与状态机断链，严禁单仓硬编码）；L3 DeepSearch 受限动态补证（`grep_symbol` / `read_file_range` 兜底）。
- **FR-2.2 Query 检索路由与本地开源 Embedding（详见 [ADR-003](./adr/ADR-003-llm-local-embedding-and-eval-compat.md)）**：输出 `route_type ∈ {FAST_SINGLE_HOP, DEEP_MULTI_HOP, CONFLICT_AUDIT, OUT_OF_SCOPE}`；Embedding 统一采用本地开源轻量模型（`BAAI/bge-m3` / `fastembed` ONNX，0 API 费用）；Fast Path 走符号+BM25+向量混合检索，DeepSearch Path 走 1–2 跳子图扩展+受限补读；Fast 置信度不足自动升级（`escalated: true`）。
- **FR-2.3 可插拔执行层（v1 单后端 → v2 智能分流迭代）**：
  - 抽象统一 `QueryExecutor` 接口，所有执行器统一产出标准回答、引用列表与 `TraceRecord`；
  - **v1（控变量闭环）**：Fast Path 与 DeepSearch Path 均默认走 **`DeepSeek API`**（OpenAI-Compatible），确保 `B0→B3` 消融实验严格同模型控变量且精确记录 Token/USD 成本；同时接口层兼容后续挂接 `dsh` / `codex cli`；
  - **v2（独立小迭代）**：实现 **`CodexCliExecutor`**（无头只读调用本机 `codex` CLI）与执行器分流开关——常规/单跳题交 `DeepSeek API`，复杂多跳/冲突审计/低置信度升级题交 `codex cli`，并产出「纯 API vs 异构智能分流」对比实验数据。
- **FR-2.4 行级证据强绑定与无证据拒答（Abstention）**：每条关键结论绑定 `{ repo_id, commit_sha, file_path, start_line, end_line, symbol, excerpt_hash }`，输出前经**确定性代码校验器（非 LLM）**验证存在性与符号命中；无证据时显式拒答并列出已检索范围。

### 模块 3（Stage 2 后端 · 规模化壁垒）：2 → 200 仓断点续跑批处理 Harness
- **FR-3.1 声明式清单（`manifests/*.yaml`）**：支持 `phase1a_2repos.yaml`（首轮 2 仓）、`phase1b_3repos.yaml` 与 `batch_200.yaml`，强制锁定 `commit_sha` 与单仓/全局 `max_cost_usd`、`timeout_sec`。
- **FR-3.2 脏仓库防御与断点续跑**：强制 `--depth=1 --filter=blob:none --single-branch`、跳过 `>256KB` 单文件与构建产物/二进制、SQLite 状态机账本（中断 `--resume` 零重复花钱）、指数退避重试与成本熔断闸。
- **FR-3.3 AST 零人工任务合成器**：基于确定性代码图谱为任意新仓自动合成 10 道可机检验证题（覆盖 C1–C4），支撑后续从 2 仓扩展到 200 仓。

### 模块 4（Stage 2 后端 · 主线 C）：Trace 归因与 Holdout 跨仓自进化闭环
- **FR-4.1 全链路结构化 JSONL Trace**：记录路由、执行器类型（`deepseek_api / codex_cli / dsh`）、召回子图、工具调用、引用、确定性校验结果、延迟与 Token/成本。
- **FR-4.2 联合判分与 6 类 Failure Taxonomy**：确定性校验器 + `RAGAS` + `DeepEval`（pytest），自动聚类归因 6 类典型失败模式。
- **FR-4.3 Proposal 生成与 Holdout 跨仓晋升门控**：仅修改版本化 Skill / 路由策略配置（不改核心代码）；必须满足 **Dev 涨分 + Holdout 不退化 + 确定性指标不退化 + 延迟/成本护栏** 才晋升，未通过一律留档为 `REJECTED_OVERFIT` / `REJECTED_GUARDRAIL`。

---

## 4. 明确 Non-Goals（坚决不做，防范围膨胀）

1. **坚决不做桌面端**：第一版纯 Web 应用（浏览器访问），严禁开发、适配或打包任何 Electron / Tauri / 原生桌面端客户端（详见 [ADR-001](./adr/ADR-001-web-only-and-deeptutor-integration-topology.md)）；
2. 不重做 DeepTutor 原有账号体系、商业化鉴权、计费支付、多租户 RBAC；
3. 不改造 15 路外部 IM 机器人渠道、视频学习、电子书阅读器、Co-Writer 等无关模块；
4. 不做全站 UI 大换皮，前端聚焦做好 **`Eval & Trace Lab` 4 大视图 + 代码仓切换入口**；
5. Stage 1 严禁前端直接静态 import 本地 JSON（必须走真实薄 HTTP API），严禁偷跑后端算法或写假实测报告；
6. 严禁在聊天对话中发送、或在代码/日志/截图/Git 历史中暴露任何 API Key、`.env`、Token。

---

## 5. 面试闭环验收标准（Definition of Done）

1. **Visual & Contract First（Stage 1 达标）**：前端 4 大视图在浏览器真实点击全流程无报错，经 Antigravity 截图初审 + 用户亲自拍板，锁定后端功能契约；
2. **Runnable（Stage 3 达标）**：一键启动魔改版 DeepTutor 与 CLI 评测管线，真数据模式零 Console Error 渲染；
3. **Measurable（首轮 2 仓 30 题真实跑通）**：在 `bytedance/deer-flow`（Dev 15 题）+ `deepseek-ai/deepseek-harness`（Holdout 15 题）上产出完整 `B0→B3` 同模型（DeepSeek API）消融数据与 3 轮进化 Dev/Holdout 曲线，并输出单仓真实成本账单；
4. **Replayable & Explainable**：所有评测样本均可回溯 JSONL Trace 并在前端显微镜回放，回填完整《面试实验卡》与 3 个真实 Failure Case 修复故事；
5. **Iterative Scale（Stage 4 · v2 迭代）**：在首轮闭环基础上，平滑交付 `DeepSeek API + codex cli` 智能分流对照卡，并按实测成本决定扩充至第 3 仓 `browser-use` 及 20→50→200 仓批处理压测。
