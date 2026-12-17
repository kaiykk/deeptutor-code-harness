# CodeTutor Harness 共享进度

## 当前状态

**2026-12-17 · agy · ARCHIVED_FROZEN · INDEPENDENTLY_VERIFIED**。本仓（`kaiykk/deeptutor-code-harness`）已完成 **Stage 0 → Stage 3.5** 全流程交付与学习仓封版收尾（重构高 Star 风格简洁 `README.md`、对齐 `AGENTS.md` / `PROGRESS.md`、全量 **272/272** 单测通过、全历史隐私扫描 0 命中、本地 9 个旧 worktree 清理并将不可再生实验证据 + MiniLM 权重打成零密钥精简包），**正式收官归档，不再在本仓开启新开发任务**。

- **开源学习与复现定位（用户已确认）**：作为已封版的学习与实验复现仓库，全量公开 30 题真实题库与最终报表供他人参考复现（后续新基准项目不再复用这 15 道 Holdout 题）；线上仓与离线归档包均严格 **零 DeepSeek API 密钥 / 零 `.env`**。
- **最终里程碑实测（Stage 3.5）**：Dev B2 `0.7056 ± 0.0160`（对 B0 `+0.1360`，`8W/2T/5L`）；Holdout B2 `0.6560 ± 0.0106`（对 B0 `+0.2210`，`10W/1T/4L`，多跳 C2 `5/5`、冲突 C3 `3/3`、拒答 C4 `3/3`）；1,881 笔全结 `$1.9224 / $3.50 USD`；3 轮自进化均诚实拦截（`REJECTED_GUARDRAIL: 3`、`PROMOTED: 0`）。
- **可供新项目复用的已验证核心模块**：`code_harness/graph/`（Tree-sitter 多语言图构建 + BM25/选择性向量）、`code_harness/verifier/`（固定 commit 行级引用校验）、`code_harness/router/tools.py`（有界源码检索原语）。
- **下一步**：本仓无待办事项；后续独立的本地代码理解与交互导览工具将在全新独立仓库中立项开发，与本仓完全隔离。

### Stage 3.5 Web 修复归档（2026-12-17 · codex · ab4c4f8）

- [AppShell](upstream/deeptutor/web/components/layout/AppShell.tsx) 移除唯一赞助卡挂载点和动态导入。`isEvalLab` 仅用于避免重复页眉。复核 `b2f0385` 后，侧栏按上游中英文词库翻译，资源导航修正中文标题，[评测页](upstream/deeptutor/web/app/%28workspace%29/eval-lab/page.tsx) 直接使用原生面包屑，删除重复的数据集标签映射。保留四视图中文、原始证据和模型及索引徽章。
- [启动脚本](scripts/dev_web.py) 为 Uvicorn 设置 75 秒保活。同一连接间隔 6 秒两次均返回 200。[报告请求](upstream/deeptutor/web/app/%28workspace%29/eval-lab/reports.tsx) 对网络故障与 500、502、503、504 退避 150 毫秒后仅重试一次。取消、422、来源不符及无效 JSON 不重试。
- [Playwright](tests/e2e/eval_lab.spec.ts) 生产构建下真实报告 13/13、隔离空目录 12/12。空闲 5.5 秒后切换正常，单次 502 和连接重置自动恢复，未闪现错误。评测台、任务看板、日历、聊天、设置均未出现赞助卡。[截图](artifacts/stage3p5_ui/) 中 01–05 重拍后字节一致，新增 [看板](artifacts/stage3p5_ui/06_kanban.png) 和 [日历](artifacts/stage3p5_ui/07_calendar.png)。18751、18752 已关闭。
- [启动参数单测](tests/test_dev_web.py) 覆盖开发与生产启动。非盲锁 Python 测试 268 项通过，4 项按 Step A 清单排除。禁推送期间，发布测试仅在临时仓校验推送参数并用本地拉取模拟写入，未验证实际推送。`npx tsc --noEmit`、`npm run build`、`npm run i18n:parity`、`ruff check code_harness eval_suite tests adapters scripts/dev_web.py`、Git 空白检查及排除锁定 JSONL 的历史与工作树隐私扫描均通过。

## Step B 交付记录

**2026-12-16 · codex · STAGE_3P5_READY_FOR_REVIEW · LOCALLY_VERIFIED**。分支 `kaiykk/s3p5-fullstack-fix-zh-ui-codex` 已完成 Step B。运行 `golden-a55d7e0b5854462bb966e9716f42fbe8`，两仓 30 题，B0–B3 各三遍，三轮候选均走物理盲锁。待协调者独立复验，未合并、未推送。

- `b30d19d` [专用入口](eval_suite/wiring.py) · `d189a1e` [四份真实报表](reports/)和[核账记录](artifacts/stage3p5/pilot_verification.json) · `4ff18d6` [五张 1440×900 中文截图及浏览器记录](artifacts/stage3p5_ui/) · [实验卡](docs/EVAL_AND_BENCHMARK_SPEC.md#experiment-card) · [两轮对照、门控与失例](docs/STAGE3B_BENCHMARK_REPORT.md)。
- Dev B2 为 0.705565 ± 0.016033，对 B0 高 0.136028，8 胜 2 平 5 负。Holdout B2 为 0.655963 ± 0.010624，对 B0 高 0.221040，10 胜 1 平 4 负。相较旧 B2，分别提高 0.097009、0.073606。三轮均为 REJECTED_GUARDRAIL，Dev 增益不足，盲测实测成本超限。晋升和过拟合拦截均为 0。B3 独立复测原策略，Dev 与 Holdout 分别低于 B2 0.014157、0.019685。按 ADR-002 §5 披露五项波动告警。
- 两仓 DONE，恢复 0 次。私有 `.cache/stage3p5/ledger.sqlite` 的 1,881 笔全部结算，实耗 1.922430360 USD，3.50 USD 上限余 1.577569640 USD。SQLite 完整、无外键错误和逐笔复价差异。保留私有缓存与账本，余额不授权重跑。
- 318 个报表对象均通过 Pydantic 与 JSON Schema，315 条唯一 Dev 轨迹，无 Holdout 轨迹或 FIXTURE 泄露。非盲锁测试 266 项通过，4 项按盲锁排除，契约及 API 单独复验 29 项通过。Playwright 6 项通过，5 张截图已目检，控制台、页面、HTTP、请求失败和 ModelGo 卡片均为 0，18751/18752 已关闭。Ruff、Git 空白检查及排除锁定 JSONL 的隐私与路径扫描通过。
- 下一步由协调者对照 [只读复核说明](eval_suite/USAGE.md) 核验四份摘要、账本、判决、实验卡与中文截图。当前无执行阻塞。

## Step B 过程记录

**2026-12-16 · codex · STAGE_3P5_STEP_B_IN_PROGRESS · LOCALLY_VERIFIED**。在 `kaiykk/s3p5-fullstack-fix-zh-ui-codex` 认领 Step B。已核对两仓 SHA、独立向量缓存完整性及无旧账本、索引和原生库。协调者已独立复验 Step A 并放行本轮 30 题 Pilot。下一步离线验证专用入口，使用新账本 `.cache/stage3p5/ledger.sqlite`、3.50 USD 上限与 ADR-002 §5 / §5.1 执行一次全量复跑。禁止推送。

- **2026-12-16 · codex · LOCALLY_VERIFIED**。`b30d19d` 的 `--stage3p5-pilot-approved` 仅接受两仓预置向量，拒绝旧索引、旧账本和旧恢复参数。266 项离线测试通过，4 项真实盲锁测试排除。Dev、Holdout 图索引分别重建 31.35、72.22 秒，原生 B0 分别入库 4,168、18,024 个文件。Dev B2 为 0.705565 ± 0.016033，对 B0 为 8 胜 2 平 5 负。`.cache/stage3p5/gate-{1,2,3}.json` 均记录 REJECTED_GUARDRAIL。315 格 Dev 已完成，原进程正在隔离子进程内做最终盲测。下一步等待退出并核对四报表和新账本，禁止重派。

## Step A 记录

**2026-12-16 · codex · STAGE_3P5_STEP_A · LOCALLY_VERIFIED**。分支 `kaiykk/s3p5-fullstack-fix-zh-ui-codex` 基于 Gate 3 的 `798a937`。七项修复完成，等待协调者独立复验。未启动 Step B、合并或推送。

- `7b68715` · [检索与路由](code_harness/router/retrieval.py)和[索引](code_harness/graph/store.py)。切分功能词后再生成中文二元词，社区文档和有具体命中时的根说明文档分别按 0.3 和 0.65 降权。补齐双问句、生命周期路由。L3 在步数预算内以原问句和规划词精读 50 行，受剩余行区间和字符上限约束。按 BM25 复查长文件的非重叠片段，反查跨文件调用、导入和文档关系，冲突审计分别选取文档与源码证据。
- `50927ed` · [提案](eval_suite/evolution/proposer.py)、[参数透传](eval_suite/wiring.py)与 [ADR-002 §5.1](docs/adr/ADR-002-eval-independence-and-small-sample-gating.md)。默认 2 跳，四类 Dev 归因对应结构化策略调整。平均成本上限取原价 1.15 倍和原价加 $0.0003 的较大值，其余六项条件保持不变。
- `b2f0385` · [中文评测台](upstream/deeptutor/web/app/%28workspace%29/eval-lab/page.tsx)和[浏览器验收](artifacts/stage3p5_ui/browser_verification.json)。路由内不挂载 ModelGo，真实报告的徽章按当前评测配置标明 DeepSeek API、deepseek-flash 与本地 MiniLM-384。四视图支持中文筛选、格式化指标、短轨迹标题、类型化锚点和有向依赖。保留原始回答、源码和配置供核对。
- 离线验证使用本地 MiniLM 与已缓存的 Web 字体。`tests/` 和 `eval_suite/tests/test_judges.py` 通过 256 项，显式排除 `test_locked_questions[holdout]`、`test_pinned_source_audit`、`test_opaque_boundary`、`test_real_contract_outputs_in_temporary_directory`。`ruff check code_harness eval_suite tests adapters`、`npx tsc --noEmit`、`npm run build`、`git diff --check` 通过。使用项目卫生扫描器，在索引与提交树的条目层排除盲锁 JSONL 后扫描，隐私和路径命中均为 0。
- Playwright 真实报告环境 6/6、隔离空目录环境 5/5，均含两项展示函数测试。Chrome 实测 315 条 Dev 轨迹、3 个提案、2 个仓库，四视图与展开子图共 [5 张 1440×900 截图](artifacts/stage3p5_ui/)。控制台、页面、HTTP、请求失败和赞助卡各 0。端口 18751、18752 均已关闭。四份 `reports/` 与 `798a937` 逐字节一致。未读取真实盲测题，在线 API 调用 0，新增费用 $0。
- 下一步由协调者独立核验上述提交和截图，再决定是否放行 Step B。历史报表只用于显示验收，修复后的质量、成本与延迟变化仍待实跑。

## Gate 3 验收记录

**2026-12-16 · agy & codex · STAGE_3B_GATE_3_PASSED · INDEPENDENTLY_VERIFIED**。Gate 3 独立复验与用户放行均已通过，分支 `kaiykk/s3b-full-benchmark-codex` 已零冲突合入 `main`（全量 243/243 单测绿灯、5 张 `1440×900` `REAL DATA` 截图目视验收、315 条纯 Dev Trace 零 Holdout/FIXTURE 泄露、全历史隐私扫描 0 命中）并自动推送至 `kaiykk/deeptutor-code-harness`。

- [实验卡](docs/EVAL_AND_BENCHMARK_SPEC.md#experiment-card) · [报告与三个真实 Dev 失例](docs/STAGE3B_BENCHMARK_REPORT.md) · [正式报表](reports/) · [门控与核账](artifacts/stage3b/pilot_verification.json) · [五张 REAL DATA 截图及验证记录](artifacts/stage3_ui/browser_verification.json)。
- Holdout B2 为 0.582357 ± 0.003978，对 B0 高 0.249180（+74.8%），10 胜 0 平 5 负，单次执行成本仅为 B0 的 1/10.6，P95 延迟快 4.3×。Dev B2 对 B0 高 0.005500，7 胜 2 平 6 负。三轮均 REJECTED_GUARDRAIL，过拟合拦截和晋升均为 0。B3 复测保留策略，Holdout 对 B2 低 0.012861，5 胜 5 平 5 负。按 ADR-002 §5 透明披露五项 Holdout 方差告警。
- 原账本两仓 DONE，resume_count=4。2,244 笔全部结算，累计 0.974819040 USD，剩余 3.965180960 USD，零待结。保留工作树私有 `.cache/stage3b/` 索引与账本备查，禁止重放、重置或覆盖。
- 下一步待用户拍板开启：Phase 1B（扩标至 40–60 题并补入第 3 仓 `browser-use`）、Stage 4 v2 `B4` 异构智能分流或 Phase 2 `2→200` 仓批处理压测。

## 方案 2 过程记录

**2026-12-16 · codex · STAGE_3B_PILOT_IN_PROGRESS · LOCALLY_VERIFIED**。在 `kaiykk/s3b-full-benchmark-codex` 认领方案 2。已只读核实原账本 775 笔全结、累计 0.389308650 USD、上限 4.94 USD、恢复计数 3 和两仓索引标记。下一步离线验证五项盲锁错误码、ADR-002 §5 和一次性恢复，再续跑盲测与进化。禁止重派 Dev B0–B2，禁止推送。

**2026-12-16 · codex · LOCALLY_VERIFIED**。已实现 `eval_suite/evolution/blind_lock.py` 五码白名单、计费后 JSON 外壳清洗、ADR-002 §5 与 `eval_suite/wiring.py --resume-pilot`。原账本只读备份到临时副本，实测还原 45 + 45 + 45 格，摘要变更和重复恢复均拒绝。非盲锁套件 239 项通过，4 项排除。Ruff 与 Git 空白检查通过。Playwright 空态及预览 3 项通过，端口已关闭。下一步按方案 2 在原账本执行一次性授权续跑。

**2026-12-16 · codex · LOCALLY_VERIFIED**。按 `13fa7ef` 在原账本完成全量续跑。两仓 DONE，2,244 笔全结，共 0.974819040 USD。三轮均为 REJECTED_GUARDRAIL，5 项方差告警。四份真实 [reports](reports/) 已通过契约和 [核账复算](artifacts/stage3b/pilot_verification.json)。[REAL DATA 四视图和展开图](artifacts/stage3_ui/browser_verification.json) 已验收，Playwright 有报表 4 项及独立空态 3 项通过，API 与契约 29 项通过，临时端口关闭。下一步回填实验卡并整理 Gate 3 复核材料。

## 上次盲测停止记录

**2026-12-16 · codex · STAGE_3B_BLOCKED_BLIND_AGGREGATE · LOCALLY_VERIFIED**。选项 1 的 Dev B2 为 0.608556 ± 0.009576，较 B0 高 0.005500，7 胜 2 平 6 负，C4 9/9。三项通过后自动续接原生入库，首轮 Holdout B2 在 `eval_suite/runner.py:195` 未取得有效聚合，进程退出码 1。错误为 `blind evaluation failed or timed out`。盲锁不回传内部异常，未证实标准差超限。未进入提案、三轮进化、B3、最终全档位对照和 REAL DATA 验收。无正式报表，未回填实验卡，Gate 3 未就绪。

- [报告与三个 Dev 失例](docs/STAGE3B_BENCHMARK_REPORT.md) · [停机核账](artifacts/stage3b/settlement_at_blind_stop.json) · [逐题诊断](artifacts/stage3b/dev_retest_diagnostics.json)。检索修复 `249563f`，恢复入口 `1c07b5f`，Dev 证据 `c4b8dd9`。原 ADR-002、runner、盲锁和晋升公式未改。
- 保留 `.cache/stage3b/ledger.sqlite`、`dev/retest/cells/`、`dev-retest-gate.json` 及两仓索引和原生缓存。两仓 TASKS_READY，resume_count=3。Dev 649 笔、Holdout 126 笔，775 笔全结，累计 0.389308650 USD，4.94 USD 上限剩余 4.550691350 USD。整组评测进程已退出。禁止用历史关机备份覆盖，禁止重放。
- 非盲锁测试 222 通过、4 排除，另复跑 API 和契约 29 通过。空态和预览 E2E 3 通过，临时端口关闭。本任务 Ruff、Git 空白与排除盲锁 JSONL 的卫生扫描通过。额外全 scripts 扫描发现原有 `scripts/probe_adr001.py:32` 五项导入告警，未修改该探针。
- 下一步由协调者复核盲锁故障的可观测性，优先离线验证固定失败类别能否在不泄露题目和异常内容的条件下区分超限与其他错误。本次未授权重复付费运行，未推送。

## Dev 门控记录

**2026-12-16 · codex · STAGE_3B_BLIND_RUN_IN_PROGRESS · LOCALLY_VERIFIED**。Dev B2 45 格已完结，0.608556 ± 0.009576 对 B0 0.603056 ± 0.016777，7 胜 2 平 6 负。C4 9/9，零硬幻觉和误答。三项通过，优势未超过两倍标准差。[诊断与费用](docs/STAGE3B_BENCHMARK_REPORT.md)、[核账汇总](artifacts/stage3b/dev_retest_diagnostics.json)和[45 格审计记录](artifacts/stage3b/dev_retest_b2_audit.jsonl)均已生成。至 Dev 门控累计 649 笔、0.337835388 USD，已消耗一次性重测机会。原 runner 正通过隔离子进程续接盲测入库。空态与预览 Playwright 3/3 通过，临时端口已关闭。等待盲测门控，未生成正式报表，禁止重复派发。

## 选项 1 过程记录

**2026-12-16 · codex · STAGE_3B_B2_IN_PROGRESS · LOCALLY_VERIFIED**。在 `kaiykk/s3b-full-benchmark-codex` 按选项 1 续接。已只读核验原账本完整、532 笔全结、累计 0.294685671 USD、盲测零预留。下一步修复 `code_harness/router/retrieval.py` 并离线复核一次性恢复入口。仅重测 Dev B2 45 格，均分、标准差与 C4 全过才进入原盲锁流程，预算上限 4.94 USD。

**2026-12-16 · codex · LOCALLY_VERIFIED**。完成 `249563f` 的深搜增量融合、L3 选词和置信度修复。新增 `eval_suite/wiring.py` 的一次性 B2 重测与前置标准差检查。账本副本离线验证 225 格，复原 B0、B1、上轮 B2，全数与历史门控一致，二次恢复被拒绝。非盲锁用例 222 通过、4 排除，Ruff 在 code_harness、eval_suite、tests、adapters 通过。下一步按 [入口说明](eval_suite/USAGE.md) 使用原账本重测并核账。

## 上轮诊断

**2026-12-15 · codex · STAGE_3B_BLOCKED_ADR_002 · LOCALLY_VERIFIED**。当前任务按协调者要求停在 Dev 诊断。已提交 `e3ec1a2`（通用修复）和 `2cd07f5`（断点与双条件检查）。复用 B0，重测 90 格。B2 0.629593 ± 0.041378 对 B0 0.603056 ± 0.016777，6 胜 2 平 7 负，C4 全对，零硬幻觉。均分和 C4 通过，标准差超过 ADR-002 的 0.03 上限，原程序在盲测前退出。未运行进化、B3 和真数据页面验收，未写正式四报表或实验卡，Gate 3 未就绪。

- [Dev 诊断与波动分解](docs/STAGE3B_BENCHMARK_REPORT.md) · [汇总](artifacts/stage3b/dev_diagnostics.json) · [45 条脱敏审计记录](artifacts/stage3b/dev_b2_audit.jsonl)。非盲锁单测 216 通过、4 排除。两题共同贡献本轮方差的 81.94%，可答题 B2 均分仍低于 B0。
- 私有 `.cache/stage3b/ledger.sqlite` 的 resume_count 已为 2，Dev TASKS_READY，Holdout CLONED 零预留。532/532 已结，新费 0.068610030 USD，累计 0.294685671 USD，剩余 4.645314329 USD。原始格保留在 `dev/cells/`，新 90 格在 `dev/repair/cells/`。保留原模型、图索引、向量缓存、端口记录和源码缓存链接。历史关机清单不再对应当前账本，禁止重放或恢复覆盖。
- 下一步由协调者上报用户，按 ADR-002 第 4 节决定独立扩充精标至 40–60 题的安排。未授权不得付费续跑、启动盲测或推送。

## 本轮过程记录

**2026-12-15 · codex · STAGE_3B_REPAIR_IN_PROGRESS · LOCALLY_VERIFIED**。在 `kaiykk/s3b-full-benchmark-codex` 续接方案 A。已只读复核暂停清单和 149 项摘要，账本与备份均为 325 笔已结、无盲测预留。先修复引用门、跨语言置信度与计费检索，离线验收后仅重测 Dev B1/B2。复用 B0，保留原账本与 4.94 USD 上限。未通过 Dev 均分与 C4 门槛不得启动盲测。

**2026-12-15 · codex · LOCALLY_VERIFIED**。完成 `code_harness/{executor,router,verifier}/`、`eval_suite/{billing,wiring}.py` 与初始快路阈值修复。规划请求独立预留结算，错误 JSON 仍计费。非盲锁用例 211 通过，4 项按盲锁要求排除。下一步在原账本上校验并接续关机断点，未派发新请求。

**2026-12-15 · codex · LOCALLY_VERIFIED**。补齐一次性恢复入口（`eval_suite/wiring.py` 和 `eval_suite/USAGE.md`），离线副本重建 135 格，复核 B0 为 0.60305556 ± 0.01677741，重复恢复拒绝。全量非盲锁测试 216 通过，4 排除。下一步按方案 A 在原账本验证 90 格，结果以 `.cache/stage3b/dev-gate.json` 为准。

## 关机断点

**2026-12-15 · codex · STAGE_3B_PAUSED_BY_USER · LOCALLY_VERIFIED**。用户要求关机暂停。已终止隔离子进程的原生入库，父进程按盲锁协议退出，已核对整组进程退出。未经用户明确续跑不得启动或付费。保留本工作树及依赖的 Stage 3A 环境、模型和 Stage 2C 固定源码缓存，禁止清理。

- 原账本 `.cache/stage3b/ledger.sqlite`、备份 `pause-ledger.sqlite` 与 `pause-checkpoint.json` 均在该私有缓存内。清单 SHA-256 为 `33fc27d3dd1e580d8e8c74b9f813db97c06b64572fbfdb60bfb8c320d2cae477`。325/325 已结算，零待结，Dev 0.226075641 USD，Holdout 零派发，4.94 USD 上限剩余 4.713924359 USD。两份账本和两仓向量缓存 SQLite 完整性均为 ok。
- Dev B0/B1/B2 各 45 格已保存于 `dev/cells/`；两仓图索引已完成。Holdout 图冷建 1165.83 秒，原生知识库入库中断，保留原目录、embedding-port 和向量缓存，无 ingested.json。尚未出盲测指标、三轮进化、B3、正式四报表、真实页面验收和实验卡。Gate 3 未就绪。中断时 Dev 账本 elapsed_ms 含等待盲测建库的时间，复盘时须单列。
- **用户授权继续后**，先离线校验清单及原账本。当前 `--resume-after-dev` 仅接受 resume_count=0、Holdout PENDING，本次已经是 1、CLONED，直接调用会安全拒绝。先为本次已验哈希、零盲测预留、无待核账的关机断点补充一次性恢复及测试，使 runtime 从 CLONED 走到 INDEXED/TASKS_READY，复用图索引、同端口和原生入库缓存。不得重置数据库、提高上限或重派 Dev 135 格。继续只经 gate.py 盲跑，未授权不得启动。

## 暂停前记录

**2026-12-15 · codex · STAGE_3B_IN_PROGRESS**。Gate 3A 已放行，分支 `kaiykk/s3b-full-benchmark-codex` 认领 B0 末轮修复、两仓真跑、四视图验收及实验卡。预算上限 4.94 USD，盲测只经隔离门控。B0 末轮终止提示、工具拦截审计与非致命返回已在 `eval_suite/` 和 `tests/test_phase1a_wiring.py` 落地，203 项通过、4 项真实盲测依赖排除（LOCALLY_VERIFIED）。补齐 `eval_suite/wiring.py` 与 `runner.py` 批次结算、四份输出和私有断点。扩展后离线 205 项通过、4 项排除，原空态与预览 E2E 3 项通过，端口已关闭（LOCALLY_VERIFIED）。未推送。

**2026-12-15 · codex · LOCALLY_VERIFIED**。Dev 原生入库 4168/4168，图索引按固定 SHA 复用。已完成 Dev B0–B2 135 格，325 笔结算 0.226075641 USD，首次盲测准备时触发通用扫描默认 64 MiB 容量限制，无盲测派发。两仓统一改用 192 MiB 扫描容量，文件和隐私约束不变。离线账本副本已验证 135 格恢复及重复恢复拒绝。下一步以同一 `.cache/stage3b/ledger.sqlite` 继续隔离门控。

## 上一阶段

**2026-12-15 · codex · STAGE_3A2_READY_FOR_GATE_3A_REVIEW**。Gate 3A 待独立复审。B0 四题均未完成，多轮工具请求被拦截时正式评测仍会中止。Stage 3B 未放行，两仓 30 题全量评测和三轮进化尚未执行，正式看板保持 `PENDING_RUN`。

- [Stage 3A.2 试跑报告](docs/STAGE3A_CANARY_REPORT.md) · [脱敏汇总](artifacts/stage3a/canary_summary.json) · [ADR-003 第 7 节](docs/adr/ADR-003-llm-local-embedding-and-eval-compat.md) · [离线复核与 Stage 3B 入口](eval_suite/USAGE.md)
- 两轮试跑累计结算 0.056808504 USD，无待核账，按原 5 USD 总预算剩余 4.943191496 USD。该余额不代表新授权。
- 下一步由独立审核方复核 B0 未完成的处理和费用外推，再决定 Gate 3A。保持 Holdout 盲锁，不启动付费运行、不写正式报表、不推送。

## 合并前清理 · 2026-12-15 · codex · LOCALLY_VERIFIED

分支 `kaiykk/s3a-canary-pilot-codex`。删除一次性回放、汇总导出和试跑专用断点恢复代码，保留上述审计产物。`eval_suite/wiring.py`、`billing.py`、`indexing.py`、`b0_deeptutor.py` 保留正式接线。`eval_suite/runner.py` 恢复 Stage 2C 固定三次重复。正式预算由调用方显式指定，新工作树可独立建账，不读取历史缓存。

回归合入 `tests/test_phase1a_wiring.py` 和 `tests/test_graph_router.py`。离线验证 **202 项通过，4 项真实盲测依赖显式排除**。另在无历史缓存、无数据集和模型的临时副本中以真实 SQLite 建账，模拟正式评测调用。`--micro` 触发熔断，零派发、零费用。Ruff、Git 空白检查和排除盲锁 JSONL 的隐私扫描通过。本次零在线调用，未执行正式评测，B0 末轮终止行为留待 Stage 3B 处理。

## 阶段里程碑

| 日期 | 阶段与工具 | 结果 | 证据等级 |
|---|---|---|---|
| 2026-12-14 | Stage 0 · agy / codex | 固定 DeepTutor v1.7.7 及两仓版本，采纳变体 A，ADR-001 至 ADR-006 通过，冻结契约与样板。 | INDEPENDENTLY_VERIFIED |
| 2026-12-14 | Stage 1 · agy / codex | 纯 Web `/eval-lab` 四视图和只读 HTTP API 通过 Gate 1，见 [验收记录](docs/STAGE1_EVAL_LAB.md)。 | INDEPENDENTLY_VERIFIED |
| 2026-12-14 | Stage 1.5 · agy / codex | 建立发版隐私扫描及私有仓库发布流程，完成首次推送。 | INDEPENDENTLY_VERIFIED |
| 2026-12-14 | Stage 2A / 2B / 2C · agy / codex | 图检索与路由、批处理与预算护栏、黄金集与盲锁进化合入 `main`，联合复验 156 项通过。Gate 2 仅放行受限 Dev 试跑。 | INDEPENDENTLY_VERIFIED |
| 2026-12-14 | Stage 3A · codex | 四题 Dev 首跑，12 次生成和 9 次评审，结算 0.014511936 USD。B0 停在计划，B1/B2 可答题全部拒答。 | LOCALLY_VERIFIED |
| 2026-12-15 | Stage 3A.1 · codex | 离线验证 B0 多轮工具守卫和分轮结算，修正同名符号、混合语言置信度与弱证据扩展。 | LOCALLY_VERIFIED |
| 2026-12-15 | Stage 3A.2 · codex | MiniLM 冷建 B0 1,151.59 秒、图索引 506.90 秒。四题复测 19 次生成、9 次评审，结算 0.042296568 USD。B1 答出 C1，B2 答出 C1/C2，两者 C4 均正确拒答。B0 未通过作答检查。 | LOCALLY_VERIFIED |
