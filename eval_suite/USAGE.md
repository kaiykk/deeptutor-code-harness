# Phase 1A 评测交接

当前 `reports/` 为 Stage 3.5 Step B 真实结果。复核现有结果无需任何模型请求。下文付费入口仅供追溯，复跑需新的授权和预算。

## Stage 3.5 只读复核

1. 用 `shasum -a 256 reports/{summary.json,traces.jsonl,evolution.json,batch.json}` 比对 [核账记录](../artifacts/stage3p5/pilot_verification.json) 的 `snapshot_sha256`。核对 [三轮判决、配对计数与告警](../docs/STAGE3B_BENCHMARK_REPORT.md) 和 [实验卡](../docs/EVAL_AND_BENCHMARK_SPEC.md#experiment-card)。账本仅在运行工作树可用。Stage 3B 历史版本从 `798a937:reports/` 取出，与[旧核账记录](../artifacts/stage3b/pilot_verification.json) 比对。
2. 按下方离线命令验证引擎。单独验证 API 和契约可运行 `python -m pytest -q tests/test_eval_lab_api.py tests/test_contracts.py`。
3. 按 [本地生产模式启动说明](../docs/STAGE1_EVAL_LAB.md) 运行 Web 与 Playwright。当前工作树存在四份报表时，`tests/e2e/eval_lab.spec.ts` 直接访问 `/eval-lab`，比对两仓均值、标准差、配对、315 条 Dev Trace、展开引用、三轮判决及两仓预算。重新运行会更新 [Stage 3.5 截图](../artifacts/stage3p5_ui/) 和浏览器记录。预览截图另写入私有缓存。四份报表均缺失时仍严格检查空态，部分缺失会失败。

本次授权入口为 `python -m eval_suite.wiring --stage3p5-pilot-approved --max-cost-usd 3.50`，已执行完毕。该模式的上限为 3.50 USD，仅接受 `.cache/stage3p5/{dev,holdout}/embeddings-minilm-l12.sqlite` 两份预置向量库，重建图、BM25 和原生库。已有账本或其他运行产物会阻止启动。此模式显式采用 [ADR-002 §5 与 §5.1](../docs/adr/ADR-002-eval-independence-and-small-sample-gating.md) 的方差披露和成本安全垫，其他六项晋升条件不变。运行完成后独立从四份报表、Dev 格、聚合检查点与只读账本复算核账记录。不得删除旧账本、重放或用 Stage 3B 恢复参数续接。

## 离线复核

在仓库根目录启用 Python 3.12 统一环境，需含 FastEmbed、上游 LlamaIndex、RAGAS、DeepEval、Tree-sitter 及对应语法包。将 `LOCAL_EMBEDDING_DIR` 指向已备好的 [MiniLM ONNX 权重](../docs/adr/ADR-003-llm-local-embedding-and-eval-compat.md)。原生测试走本机回环和模拟回复。以下命令排除四项读取真实 Holdout 的测试，无需凭据。

```sh
(
  set -eu
  umask 077
  export LOCAL_EMBEDDING_DIR="${LOCAL_EMBEDDING_DIR:-$PWD/.cache/s0/multilingual-minilm}"
  export PYTHON_DOTENV_DISABLED=1 HF_HUB_OFFLINE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
  export DEEPEVAL_DISABLE_DOTENV=1 DEEPEVAL_TELEMETRY_OPT_OUT=1 RAGAS_DO_NOT_TRACK=true
  python -m pytest -q -p no:cacheprovider tests eval_suite/tests/test_judges.py \
    --deselect='tests/test_golden_dataset.py::test_locked_questions[holdout]' \
    --deselect=tests/test_golden_dataset.py::test_pinned_source_audit \
    --deselect=tests/test_eval_evolution.py::test_opaque_boundary \
    --deselect=tests/test_eval_evolution.py::test_real_contract_outputs_in_temporary_directory
)
```

可另用 `python -m eval_suite.wiring --micro` 验证预留失败。该命令只在 `.cache/stage3b/` 创建独立的 `micro.sqlite` 和 `micro.json`，以 0.0001 USD 上限触发 `BUDGET_EXCEEDED`。应看到派发、费用、账单数均为零。已有微额账本时会拒绝重复创建。正式入口无需这份证明。

## Stage 3B 正式入口

仅在 Gate 3A 通过、实跑和预算均获明确授权后使用。新工作树需要上述依赖和模型、可用的固定版本仓库或拉取权限，以及由运行环境安全注入的 DeepSeek 凭据。索引和查询不会下载模型。无需复制任何试跑缓存、账本或摘要。

```sh
python -m eval_suite.wiring --stage3b-approved --max-cost-usd "${APPROVED_CAP_USD:?需指定已批准的本次预算}"
```

- 预算按美元计，须满足 `0 < cap <= 5.0`。调用方负责核对历史支出并传入本次可用额度。程序不自动扣除试跑费用。两个仓库和所有进程共用新建的 `.cache/stage3b/ledger.sqlite`。每次先按 1,048,576 个输入和 4,096 个输出的峰时费率预留，再按服务端时间和用量结算。余额不足时停止派发。已有正式账本会阻止重跑，出现未结算账单时保留现场并先核账。
- `run_full` 调用 `runner.run_suite(Factory(FULL), "phase1a", directory=ROOT / "reports")`。`Factory` 只携带公开配置。Dev 和 Holdout 在各自子目录构建快照、图索引、原生知识库和向量缓存，分别创建客户端。保留各自的 `native/embedding-port`，端口参与原生索引签名。盲测仅由 `evolution/gate.py` 在隔离子进程加载，只回传校验过的聚合指标。
- `prepare_tree` 将实际文件与锁定版本逐一核对。两仓 Phase 1A 使用 192 MiB 仓库扫描容量，覆盖最大的固定 Git 树 195,565,883 字节。单文件仍限 256 KiB，通用批处理默认值 64 MiB 不变。B0 和图索引共用过滤后的文件清单。MiniLM 为 384 维，入库缓存按输入哈希复用，查询绕过缓存。图索引 v2 通过 `dense_ids.npy` 将稠密向量映射回 BM25 块。
- 所有档位使用同一问题模板和 `deepseek-flash`，关闭 thinking，temperature 0、top_p 1、seed 42。B0 使用原生 LlamaIndex 512/50 分块、K=5 和向量/BM25 单查询 RRF。每题独立启动 CLI，最多三轮生成。中间每轮最多三次当前知识库的只读 `rag` 查询，结算且检索命中后才能开启下一轮。末轮去掉工具并追加直接作答或拒答提示。拦截时剥离工具标签，保留正文交由原协议计分。仅工具且无正文时显式标记缺答，不算 ABSTAIN。
- B1 融合稀疏和稠密名次，按同名定义数折减符号加分，校验时合并正文和结构化引用。B2 加入图检索、路由、证据门和行级引用校验。B3 应用候选策略。Dev 在私有 `drafts/` 保留门控诊断，草稿通过隐私检查才留存。被拒绝的正文不交评委、不写正式报告。
- 可回答题通过 `single_call_judge` 用一份结构化判词计算要点覆盖、RAGAS 忠实度和 DeepEval 任务完成度，C4 不请求评委。评审与生成分开记账。缺失计量或判词无效时中止，禁止自动重试。

仅在 Dev B0–B2 全部 135 格已完成、首次盲测准备失败且从未产生盲测预留时，可对同一工作树、原上限和原账本追加一次 `--resume-after-dev`。入口核对仓库状态、完整性、Dev 身份、分数和结算，恢复已完成格并跳过对应付费请求。熔断、存在未结算、已尝试恢复或已开始盲测计费时拒绝继续。

### 关机断点与 Dev 修复验证

仅在已明确批准方案 A 的原工作树，使用同一上限和原账本，追加 `--resume-after-dev --repair-dev`。入口只接受已登记 SHA-256 的关机清单，核对其全部缓存摘要、原 135 格、计费和状态（一次恢复、Dev TASKS_READY、盲测 CLONED 且零预留），随后消耗一次性恢复机会。严禁删除文件、重置账本或自动重试。

保留原 `dev/cells/`，仅复用其中的 B0。两组新格单独保存在 `dev/repair/cells/`。B1 只做混合检索，B2/B3 可对中文或首轮低置信度问题规划一次，最多 160 输出 token，使用独立 plan 操作键，解析失败仍纳入 trace 和账本。正式初始快路阈值为 0.70，证据阈值为 0.45。文件锚点必须与路径或文件 stem 精确一致。冗余标签或与证据有重叠、两端偏差至多 5 行的附加引用可剔除，保留的每条引用仍要求完全位于证据内。

90 格及新增费用核对完毕后，`dev-gate.json` 记录判断。上轮该文件中的 `passed` 只覆盖均分和 C4 条件。标准差由 runner 另行拦截，未派发盲测。保留这份历史结果。

### 选项 1 的一次性 Dev B2 重测

仅限获批的同一工作树、上限 4.94 USD、原账本，在正式入口追加 `--resume-after-dev --retest-b2`。与 `--repair-dev` 互斥。启动前验证上轮门控和 225 格的 SHA-256、两次恢复、532 笔结算、两仓状态和零盲测预留。复用原 B0 与上轮修复后的 B1。仅 B2 新跑 45 格，使用独立操作键并写入 `dev/retest/cells/`。规划只在深搜或冲突审计发生，每格至多一次，并按 trace 核对新增账单。

`dev-retest-gate.json` 中的 `passed` 要求 B2 均分严格高于 B0 和 0.6031、三遍均分样本标准差不超过 0.03、C4 全对且零硬幻觉和误答。失败即停。通过则自动进入原 runner，盲测在隔离子进程从 CLONED 补齐入库。账本保留历史诊断开销，正式比较只用选定的格。禁止重放、重置账本或提高上限。

### 方案 2 · Phase 1A 首轮一次性盲测续跑

仅限 2026-12-16 用户授权、已安全注入凭据的原工作树。入口为 `python -m eval_suite.wiring --stage3b-approved --max-cost-usd 4.94 --resume-pilot`，与旧恢复选项互斥。事务内核对原 775 笔结算、两仓 TASKS_READY、原生入库标记、端口、图索引、历史 Dev 格及重测门控的组合 SHA-256。只装载原 B0、修复 B1、重测 B2 各 45 格。启动前将原账本恢复计数从 3 改为 4，禁止重复执行。上次盲测没有有效聚合，重新测量 B2 锚点，保留原费用。

本入口按 [ADR-002 §5](../docs/adr/ADR-002-eval-independence-and-small-sample-gating.md) 披露波动。`.cache/stage3b/metric-*.json` 保存各阶段均值、标准差和 `pilot_variance_warning`。最终五个盲测切片的告警由 ALL 计算，冻结的四份报表契约不变。失败只回传 `BLIND_STD_EXCEEDED`、`BLIND_BUDGET_EXCEEDED`、`BLIND_JUDGE_PARSE_ERROR`、`BLIND_VALIDATION_ERROR` 或 `BLIND_INTERNAL_ERROR`。计费后格式校验仍失败即停，不自动重试。

## 结果与门控

每档重复三次，标准差取三次整轮均分的样本标准差。先将每题的三次得分取均值，再逐题与基线配对，绝对差不超过 1e-12 计平。单题费用和耗时汇总执行器各步，P95 使用最近秩。C4 违规按每次执行计。Dev 的 `passed` 仅供展示，要求主分至少 0.7、拒答符合预期、无无效引用和确定性失败标签。

三轮候选仅用身份核对过的 Dev 证据生成。按 ADR-002 七项硬条件决定晋升，仅 `PROMOTED` 更新当前策略。最终 B3 独立复测。缺少可归因失败或凑不齐三个不同真实失败案例时中止并复审契约。已计分的 Dev 格和盲测聚合门控记录分别保存在本次私有缓存的 `dev/cells/`、`gate-*.json`，供中断复核，禁止自动重放。报告整组通过 Pydantic 和 JSON Schema 后才写入 `reports/`，其中 `traces.jsonl` 含 Dev 候选和最终运行，`summary.json` 只统计最终对照，`evolution.json` 记录三轮提案与判决，`batch.json` 来自同一 run_id 的 SQLite 结算，包含评审、进化和独立复测。仓库计时为运行上下文墙钟，Dev 扣除嵌套盲测上下文，预先建好的离线缓存耗时另计。

## Stage 2C 数据审计

`eval_suite/datasets/validate_dataset.py` 独立检查 JSONL 字节摘要、固定仓库版本、证据行及负例。该审计会加载真实 Holdout，盲锁期间禁止运行。缺仓显示 SKIPPED，不能视为已核实源码。
