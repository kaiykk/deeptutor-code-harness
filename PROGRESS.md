# PROGRESS.md — CodeTutor Harness 跨工具共享进度

## 当前状态
- **阶段**：`GATE_2_READY_FOR_STAGE_3`（Stage 1.5 与 Stage 2A / 2B / 2C 已全部通过独立复验并零冲突合入 `main`；全量 156/156 测试通过 + 隐私/路径零泄露扫描通过并自动推送至 `kaiykk/deeptutor-code-harness`；等待用户确认 Gate 2 放行 **Stage 3 首轮 2 仓 30 题实跑**）。
- **远端发布策略**：已启用 `scripts/publish_verified_main.py`（自动执行 `scripts/check_publish_hygiene.py --check-history` 零泄露扫描后推送至 `kaiykk/deeptutor-code-harness`）。
- **当前活跃任务**：
  - `Stage 0` · 状态：`DONE`（`INDEPENDENTLY_VERIFIED`）
  - `Stage 1`（Pure-Web `/eval-lab` 4 视图 + 变体 A 只读 HTTP API）· 状态：`DONE`（`INDEPENDENTLY_VERIFIED`）
  - `Stage 1.5`（GitHub 隐私质检脚本 + 首次推送 `kaiykk/deeptutor-code-harness`）· 状态：`DONE`（`INDEPENDENTLY_VERIFIED`）
  - `Stage 2A`（三层 Code-GraphRAG + 自适应路由 + 行级确定性校验 + `DeepSeekApiExecutor`）· 状态：`DONE`（`INDEPENDENTLY_VERIFIED`，已合入 `main`）
  - `Stage 2B`（`2→200` 仓断点续跑批处理 Harness + Phase 2 AST 合成器）· 状态：`DONE`（`INDEPENDENTLY_VERIFIED`，已合入 `main`）
  - `Stage 2C`（独立真实源 30 题黄金集 + B0–B3 评测管线 + RAGAS/DeepEval + Holdout 盲锁自进化门控）· 状态：`DONE`（`INDEPENDENTLY_VERIFIED`，已合入 `main`）
  - `Stage 3`（端到端联调 + 首轮 2 仓 30 题 `B0→B3` 实跑与 3 轮进化 + 真数据浏览器复验）· 状态：`BLOCKED_BY_GATE_2`（待用户放行）
- **分工模式**：Antigravity (`agy`) 负责 ADR 门控审查、Orca 阶段编排与独立复验；Codex (`codex`，`gpt-6.3-astra / xhigh`) 在隔离 Worktree 并行实现、验收后执行发版质检并自动推送 GitHub；用户在关键 Gate 拍板。

---

## 进度日志

### 2026-12-14 · codex · Stage 3A · IN_PROGRESS
- `kaiykk/s3a-canary-pilot-codex` 单写者认领。Gate 2 仅授权 4 道 Dev、B0–B2 各一轮和 0.50 USD 子预算。Stage 3B 待复审。
- `LOCALLY_VERIFIED` 已核对清单、Dev 锁定版本与浅克隆。0.0001 USD 熔断重新开库证实 BUDGET_EXCEEDED，0 派发、0 支出。已通过 16 项新增测试和 152 项既有测试。4 项依赖真实 Holdout 的测试留待解锁。下一步完成两套全量索引并按限额实跑。私有产物仅留在 `.cache/stage3a_canary/`。

### 2026-12-14 · agy & codex · Stage 1.5 首推与 Stage 2A / 2B / 2C 全量集成复验通过并自动推送 GitHub
- **已完成事项**：
  1. **Stage 1.5**（`e41ff2a`）：完成 `scripts/check_publish_hygiene.py`、`scripts/publish_verified_main.py`、`README.md` 及 31/31 隐私质检单测，创建私有仓库 `kaiykk/deeptutor-code-harness` 并完成首次推送。
  2. **Stage 2A**（`12731dd`）：完成三层 Code-GraphRAG 索引与隔离存储（`code_harness/graph/`）、自适应路由与 L3 动态补证（`code_harness/router/`）、行级确定性校验与拒答（`code_harness/verifier/`）、可插拔 `DeepSeekApiExecutor`（`code_harness/executor/`）及懒加载查询端点（`adapters/deeptutor/query_api.py`），53/53 单测通过。
  3. **Stage 2B**（`fbcdcdd`）：完成 `2→200` 仓声明式清单校验、SQLite 断点续跑账本、并发预算熔断闸（`code_harness/batch/`）与 Phase 2 AST 零人工任务合成器（`code_harness/synth/`），50/50 单测通过。
  4. **Stage 2C**（`d1d3557`）：基于两仓真实文档与源码独立构建 30 题黄金评测集（`bytedance/deer-flow` Dev 15 题 + `deepseek-ai/deepseek-harness` 物理盲锁 Holdout 15 题，4/5/3/3 切分、54 处行级证据区间与 6 个负样本全部机检通过、0 AST 合成题、SHA-256 锁定），实现 `ADR-002` 连续复合主分、3 次重复方差、配对胜负平、6 类 Failure 归因、盲锁门控与 `ADR-005` B0 原生适配器，46/46 单测通过。
  5. **全量联合复验与自动推送**：三路分支零冲突合入 `main`；联合运行 `pytest tests/ eval_suite/tests/test_judges.py` **156/156 全部通过（11.51s）**；运行 `scripts/check_publish_hygiene.py --check-history` 确认 **0 密钥、0 `.env`、0 本机路径/身份残留**，已自动推送至 `origin/main`。
- **证据等级**：`INDEPENDENTLY_VERIFIED`（4 路 Codex `gpt-6.3-astra / xhigh` 交付 + Antigravity 全量独立复跑与数据集核验）。
- **阻塞点 / 待确认项**：Gate 2（`gate_c19541e311c4`）待用户审阅并确认 Stage 3 首轮 2 仓 30 题在线 DeepSeek 实跑预算护栏。
- **下一步原子动作**：用户确认放行 Gate 2 后，解锁 Stage 3 执行全链路真跑（`B0→B3` + 3 轮进化），切回前端 `REAL DATA` 浏览器实测截图，自动回填《面试实验卡》并再次自动推送 GitHub。

### 2026-12-14 · agy · Gate 1 独立复验与用户通过、隐私路径脱敏、启动 GitHub 自动推送与 Stage 2 并行施工
- **已完成事项**：
  1. 独立复验 Stage 1 交付物（`pytest` 29/29 通过、严格 `tsc --noEmit` 0 错、Playwright 3/3 通过、Orca 浏览器控制台 0 错、上游后端 0 改、冻结契约 0 改、前端静态导入 fixture 0 处、6 张 `1440×900` 截图逐张审看通过），用户确认 **通过 Gate 1**。
  2. 将 Stage 1 合并至 `main`，放行 Orca Gate 1 并释放 Stage 1 Worker；同时完成所有受跟踪文件的本机绝对路径与主机名脱敏，重置基线作者为 GitHub noreply 邮箱（零本地路径、零凭据进入 GitHub 历史）。
  3. 同步写入「阶段验收合格后先过隐私/路径扫描再自动 push 至 `kaiykk/deeptutor-code-harness`」协作规则。
  4. 并行派发 4 个隔离 Worktree Codex Worker（均为 `gpt-6.3-astra / xhigh`）：`Stage 1.5`（发版质检 + 建仓首推）、`Stage 2A`、`Stage 2B`、`Stage 2C`，并挂载 **Gate 2** 阻塞 Stage 3 真跑。
- **证据等级**：`INDEPENDENTLY_VERIFIED`（Stage 1 全项复验通过，发版路径与密钥扫描 0 命中）。
- **下一步原子动作**：等待 `Stage 1.5` 完成首次 GitHub 推送及 `Stage 2A/2B/2C` 完成单测自验后，进入 Gate 2 独立复核并自动推送 Stage 2 成果。

### 2026-12-14 · codex · Stage 1 Pure-Web `/eval-lab` 与变体 A 只读 API 交付
- **产物**：`adapters/deeptutor/app.py`、`adapters/deeptutor/eval_lab.py`、`scripts/dev_web.py`、`upstream/deeptutor/web/app/(workspace)/eval-lab/*`（7 新增 + 侧栏 2 处挂载）、`tests/test_eval_lab_api.py`、`tests/e2e/eval_lab.spec.ts`、`artifacts/stage1_ui/`（6 张 1440×900 PNG + `browser_verification.json`）、`docs/STAGE1_EVAL_LAB.md`。
- **证据等级**：`INDEPENDENTLY_VERIFIED`（Codex 自测 + Antigravity 独立复验全部通过，已合并 `main`）。

### 2026-12-14 · agy & codex · Stage 0 底座探针、4 变体实测、ADR-003 在线冒烟与 Gate 0 签字通过
- **已完成事项**：
  1. 锁定纯 Web 版 `HKUDS/DeepTutor` v1.7.7（`1961fbe`）与组合 A 两仓 SHA（`bytedance/deer-flow@ae80d6ad` Dev + `deepseek-ai/deepseek-harness@5cbf6b8d` Holdout）。
  2. 完成 `ADR-001` 四变体实测（259 包零冲突，原版代理 30 分钟超时，8 次 35s 延迟/SSE 全 200），正式采纳 **变体 A（外层 `FastAPI app.mount`，0 改上游后端，保留 C 作退路）**。
  3. 完成 `ADR-003` 本地 `BAAI/bge-m3` ONNX 实测与在线 1 样本 `DeepSeek API + RAGAS 0.4.4 (0.6824) + DeepEval 4.3.7 (1.0)` 冒烟测试（`PASSED`）。
  4. `ADR-001` ~ `ADR-006` 全部签字 `ACCEPTED`，`contracts/schemas.json` + Pydantic + TS + `FIXTURE_` 样板 12/12 单测通过，Gate 0 放行并合入 `main`。
- **证据等级**：`INDEPENDENTLY_VERIFIED`。
