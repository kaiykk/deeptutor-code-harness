# PROGRESS.md — CodeTutor Harness 跨工具共享进度

## 当前状态
- **当前阶段 · 2026-12-15 · codex · STAGE_3A2_READY_FOR_GATE_3A_REVIEW**。见 [试跑报告](docs/STAGE3A_CANARY_REPORT.md)、[脱敏汇总](artifacts/stage3a/canary_summary.json)、[ADR-003 第 7 节](docs/adr/ADR-003-llm-local-embedding-and-eval-compat.md)。B0 四格未完成，等待独立复审。只使用 [离线复核命令](eval_suite/USAGE.md)，禁止复跑付费请求、执行历史恢复命令或启动 3B。
- **远端发布策略**：已启用 `scripts/publish_verified_main.py`（自动执行 `scripts/check_publish_hygiene.py --check-history` 零泄露扫描后推送至 `kaiykk/deeptutor-code-harness`）。
- **当前活跃任务**：
  - `Stage 0` · 状态：`DONE`（`INDEPENDENTLY_VERIFIED`）
  - `Stage 1`（Pure-Web `/eval-lab` 4 视图 + 变体 A 只读 HTTP API）· 状态：`DONE`（`INDEPENDENTLY_VERIFIED`）
  - `Stage 1.5`（GitHub 隐私质检脚本 + 首次推送 `kaiykk/deeptutor-code-harness`）· 状态：`DONE`（`INDEPENDENTLY_VERIFIED`）
  - `Stage 2A`（三层 Code-GraphRAG + 自适应路由 + 行级确定性校验 + `DeepSeekApiExecutor`）· 状态：`DONE`（`INDEPENDENTLY_VERIFIED`，已合入 `main`）
  - `Stage 2B`（`2→200` 仓断点续跑批处理 Harness + Phase 2 AST 合成器）· 状态：`DONE`（`INDEPENDENTLY_VERIFIED`，已合入 `main`）
  - `Stage 2C`（独立真实源 30 题黄金集 + B0–B3 评测管线 + RAGAS/DeepEval + Holdout 盲锁自进化门控）· 状态：`DONE`（`INDEPENDENTLY_VERIFIED`，已合入 `main`）
  - `Stage 3A` · 状态为 `LOCALLY_VERIFIED`，12 次生成、9 次评审已结算，等待复审。
  - `Stage 3A.1` · 状态为 `LOCALLY_VERIFIED`，仅验证离线检索与模拟生成流程，真实回答质量待验证。
  - `Stage 3A.2` · 状态为 `LOCALLY_VERIFIED`，MiniLM 冷建与四题在线诊断已核账，B0 正常作答检查失败。
  - `Stage 3B` · 状态为 `BLOCKED_BY_GATE_3A`，两仓 30 题与进化尚未运行。
- **分工模式**：Antigravity (`agy`) 负责 ADR 门控审查、Orca 阶段编排与独立复验；Codex (`codex`，`gpt-6.3-astra / xhigh`) 在隔离 Worktree 并行实现、验收后执行发版质检并自动推送 GitHub；用户在关键 Gate 拍板。

---

## 进度日志

### 2026-12-15 · codex · Stage 3A.2 在线封口 · LOCALLY_VERIFIED
- 分支 `kaiykk/s3a-canary-pilot-codex`。工程提交 `da16a4b`，保留拦截失败与诊断的修复 `f176d50`。产物见页首。B0 冷建快 10.11×，图索引快 29.97×。B1 答出 C1，B2 答出 C1/C2，两者 C4 均正确拒答。10 条引用均有效，9 次评审走通。B0 四格仍停在计划，C4 未拒答。
- 19 次生成、9 次评审，0.042296568 USD，无未结算。累计 0.056808504 USD，余 4.943191496 USD。按当前行为估算 3B 完整执行约 1.997938584 USD，含两仓串行冷建约 1.85 h。正式模式仍会因 B0 拦截而中止。离线 193 项通过、4 项真实盲测依赖排除，Ruff、Git 空白及排除盲测 JSONL 的卫生检查通过。
- **下一步**。独立复核 B0 未完成的处理和费用外推，再决定 Gate 3A。保持盲锁，不改策略、不再派发、不写正式看板、不推送。

### 2026-12-15 · codex · Stage 3A.2 首格中断与离线核账 · LOCALLY_VERIFIED
- B0 首格第三轮仍请求工具，已拦截且保留失败。三轮结算 0.006273036 USD。用原生事件、25 个原始块 ID 与文档库校对，沿用首次正文、时延及费用。只读重放零派发。受限试跑允许标记失败并收集诊断，正式模式仍报错。补充回归后 193 项通过，4 项盲测排除。沿用同一账本，只执行未派发部分。

### 2026-12-15 · codex · Stage 3A.2 双索引冷建 · LOCALLY_VERIFIED
- 工程提交 `da16a4b`。新目录 `.cache/stage3a_v2/`，B0 1,151.59 秒，4,168 份原文与图的校验和相符，34,449 块及向量，未降级。图 506.90 秒，97,739 个稀疏块与 24,914 条稠密向量。新旧图谱与 BM25 文件逐字节相同，全部稠密下标、文本哈希和单位范数通过。耗时与边界见 ADR-003 第 7 节。下一步核对四题回执与累计开销，不改提示或检索权重。

### 2026-12-15 · codex · Stage 3A.2 离线工程 · LOCALLY_VERIFIED
- 已核对 MiniLM 固定版本与 5 份运行时文件，独立基准见 [ADR-003 第 7 节](docs/adr/ADR-003-llm-local-embedding-and-eval-compat.md)。完成纯 CPU 接线、图索引 v2、B0 动态维度、独立账本与多轮汇总，删除加速补丁。微额试验零派发、零费用。按 [离线复核命令](eval_suite/USAGE.md) 跑过 192 项，4 项会加载盲测数据，已排除。旧账本 21 笔合计 0.014511936 USD。
- 后续节点按顺序核对两套冷建、受控确认四题、独立复审 Gate 3A。新缓存仅在 `.cache/stage3a_v2/`。保留旧目录，以下历史命令不可用于新索引。

### 2026-12-15 · codex · Stage 3A.1 离线修复 · LOCALLY_VERIFIED

在 `kaiykk/s3a-canary-pilot-codex` 复用 `1988edc` 的四题 Dev 索引与轨迹。B0 先前被单次生成截断，原生 CLI 已用模拟响应验证检索后回答、拒答和三轮上限。只开放当前知识库的只读检索，每轮独立预留、按当时费率结算，原单轮账本不复用到多轮。B1/B2 修正高频同名符号挤占、混合语言置信度及弱证据扩展。新增后续 Dev 的私有草稿与门控原因记录，历史 B2 草稿无法补回。未改业务提示、未降低引用或拒答门槛。

| 原四题 | B1 可见证据 | B2 可见证据 | B2 路由与证据检查 |
|---|---:|---:|---|
| C1 | 1/1 | 1/1 | 首位命中，快搜升级深搜，过门 |
| C2 | 0/2 | 2/2 | 深搜，第 8、14 位，过门 |
| C3 | 0/3 | 2/3 | 冲突审计，第 13、14 位，过门，仍缺一处实现证据 |
| C4 | 不适用 | 不适用 | 深搜，置信度为零，未过门 |

- **证据口径**。历史 B1、B2 可见片段按路径与符号均为 0/6。新回放加验标注行区间，分别为 1/6、5/6。结果仅代表检索。B1 仍漏掉多跳与冲突证据，B2 的 C1 额外深搜、C2/C3 命中位置靠后。真实拒答、有效引用与得分未知。原 3B 成本与用时预测依赖 B0 单轮及短回答，需要按新协议重估。
- **复核**。入口 `eval_suite/offline_canary.py`，回归 `tests/test_stage3a_offline.py`。私有目录 `.cache/stage3a_canary/offline-3a1/` 的 `retrieval.json` 与 `replay.json` 逐字节相同。历史回答、判词、账本、缓存及报告等 78 个文件 SHA-256 未变。测试 187 项通过，4 项因读取真实盲测数据而排除。卫生检查仅覆盖排除盲锁文件的快照，不作全量发版验收。无正式报表，未推送。
- **预算和下一步**。本轮生成与评审均无付费派发，新增 0 USD。累计 0.014511936 USD，Stage 3 余 4.985488064 USD。下一步由独立审核方复验上述离线命令，评审 B0 多轮上限与 B2 证据缺口。继续保持盲锁，新的付费试跑与 Stage 3B 均待另行授权。

### 2026-12-14 · codex · Stage 3A 已完成试跑，待复审 · LOCALLY_VERIFIED

- **产物**。分支 `kaiykk/s3a-canary-pilot-codex`，接线入口 `eval_suite/wiring.py`，共用护栏 `eval_suite/billing.py`，脱敏导出 `eval_suite/canary_summary.py`。报告和汇总见页首。若需重新生成摘要，在本工作树执行 `.cache/stage3a_canary/venv/bin/python -m eval_suite.canary_summary`，仅离线读取账单和已保存结果。原工作树、虚拟环境、模型、端口、索引及账本均保留。早期断点摘要对应恢复前状态，不能用于覆盖当前文件。
- **实测**。复用 B0 1,267 份文件，最终 4,168 份全部加载。图索引完成 97,739 块，共享缓存 127,859 条向量。四题、每档一次、无 B3。微额护栏持久化 `BUDGET_EXCEEDED`，零派发。主账本 21 条结算、零待核账，生成 0.006740136 USD、评审 0.007771800 USD，共 0.014511936 USD。Stage 3 剩余 4.985488064 USD。重启后两份计费 SQLite 均通过完整性检查，计算进程已退出。
- **工程修复**。原生 DSML 工具请求在单轮边界拦截。首条 B0 已结算文本通过本地 CLI 离线恢复，保留首次耗时和费用。修复 B1 正文引用遗漏，在禁止付费派发的环境下从原回答及判词复算。未调业务提示或检索策略。主测试 171 项和评委测试 2 项通过，4 项依赖真实盲测的测试仍未运行。卫生扫描限定为排除锁定 JSONL 的快照，不能视为全量发版验收。
- **下一步**。独立复核单次生成的 B0 全部停在计划、B1/B2 可答题全部拒答、计费模型与三轮进化预测。当前估算 3B 约 0.8550 USD、索引就绪后约 45 分钟，长答案和多轮调用需重估。Gate 3A 放行前保持盲锁，不启动 3B，不写 `reports/`，不推送。

### 2026-12-14 · codex · Stage 3A 恢复 · LOCALLY_VERIFIED
- 已核对原工作树、Dev SHA、11 个断点文件摘要、原端口、两份 SQLite 完整性与 48,053 条向量。微额熔断记录仍为零支出，未重复执行。私有日志为 `.cache/stage3a_canary/resume-local.log`。下一步核实两套索引续建和重新打开后的 B0 检索，再运行获准的 12 次回答与 9 次裁判。3B 未解锁。

### 2026-12-14 · codex · Stage 3A 关机断点 · LOCALLY_VERIFIED
- 工作树分支 `kaiykk/s3a-canary-pilot-codex`，接线提交 `0909686`。本地缓存不随 Git 迁移，务必原地继续。保留 `.cache/stage3a_canary/` 下的 `venv/`、`m3`（链接到 Stage 0 权重）、`snapshot/`、`native/`、`bge-m3.sqlite`、`micro.sqlite`、日志、`PAUSED` 标记、`pause-checkpoint.json`（11 个文件的 SHA-256）及 `data/cloned_repos/deer-flow/`。不清理、不另开树、不重建环境。
- Dev 版本 `ae80d6ad734a62b16a060129d7a9ad635390a698`。Stage 2B 允许 4,617 个文件，共同过滤后 4,168 个。B0 原生 LlamaIndex 512/50、K=5、Vector/BM25 RRF。暂停前已重启过一次以使用 CoreML。最新断点是 `native/data/knowledge_bases/phase1a/version-2/.embedding-checkpoint.json`，不要恢复旧 version-1。中断后运行日志为可恢复的 `failed`，后台线程在本批落盘后终止，日志进度 1,251 落后于实际检查点。检查点完成 **1,267/4,168**，4,168 份源文件 SHA-256 全部匹配，FAISS 9,544 × 1,024 与文档库 9,544 个节点、1,267 个文件相符。保留 `native/embedding-port`，端口参与签名，冲突时不要另换端口。
- 图谱 83,471 节点、184,670 条边、97,739 块，按 token 长度排序每 8 条提交。最后一次周期日志为 **42,496/97,739**，不是精确完成数。未发布最终图索引。重启会重走解析和排序，命中已有输入哈希时跳过向量推理。两套索引共用 48,053 条 4,096 字节向量，SQLite 完整性检查均为 ok。官方 BAAI/bge-m3 ONNX，CPU 4 线程，B0 加速批次 2 × 768，超长回 CPU。暂停前 B0 首次启动约 03:28、加速重启约 03:47、图索引启动约 03:48，停止约 04:26。后续统计需区分本段、重启和停机时间。
- **预算**。微额 0.0001 USD 已独立落盘 BUDGET_EXCEEDED，0 派发、0 费用，不重跑。主账本尚未创建，回答 0/12，裁判 0/9，3A 已花 0.00 USD，子上限 0.50 USD，Stage 3 余额 5.00 USD。没有在线结果或实测费用预测。仅 df-c1-001 至 df-c4-001，B0/B1/B2 各一次，deepseek-flash，temperature=0、top_p=1、seed=42，关闭 thinking。Holdout 及 reports 未使用。152 个既有测试、16 个新增测试通过，4 个直接访问盲锁数据的测试未运行，隐私检查仅覆盖排除该文件的快照。
- **下次开机的第一步**。待用户恢复时只在当前工作树根执行以下离线命令。不加载凭据，不重复微额验证。确认原生检查点复用和已有向量命中后继续等待。若签名、端口或摘要不符，暂停核对，保留全部缓存。付费运行另待用户恢复授权，届时按 `eval_suite/USAGE.md` 的 `--canary` 原账本入口继续；不得启动 3B 或推送。

```sh
export BGE_M3_DIR="$PWD/.cache/stage3a_canary/m3"
export PYTHON_DOTENV_DISABLED=1 DEEPEVAL_DISABLE_DOTENV=1 DEEPEVAL_TELEMETRY_OPT_OUT=1 RAGAS_DO_NOT_TRACK=true
.cache/stage3a_canary/venv/bin/python -c 'from pathlib import Path; import hashlib,json; p=Path(".cache/stage3a_canary"); assert all(hashlib.sha256((p/f).read_bytes()).hexdigest()==h for f,h in json.loads((p/"pause-checkpoint.json").read_text())["sha256"].items())' &&
.cache/stage3a_canary/venv/bin/python -u -m eval_suite.wiring --prepare-canary --coreml
```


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
