# Phase 1A 评测交接

2026-12-15 · codex · Stage 3A.2。Gate 3A 待复审，正式看板保持 PENDING_RUN。复核仅运行下节离线命令。保留旧账本、索引与新目录，禁止重复付费。

## Stage 3A.2 离线复核

在本工作树根运行。模型、原生端口、历史和当前两套 Dev 缓存均需保留。第一条命令只重算脱敏汇总。第二条比较旧 M3 轨迹与当前 MiniLM 检索，不调用生成或评委。单测使用本地权重、模拟回复及临时目录。四项会加载真实盲测样本的测试必须排除。

```sh
(
  set -eu
  umask 077
  export PATH="$PWD/.cache/stage3a_canary/venv/bin:$PATH"
  export LOCAL_EMBEDDING_DIR="$PWD/.cache/s0/multilingual-minilm"
  export PYTHON_DOTENV_DISABLED=1 HF_HUB_OFFLINE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
  export DEEPEVAL_DISABLE_DOTENV=1 DEEPEVAL_TELEMETRY_OPT_OUT=1 RAGAS_DO_NOT_TRACK=true
  python -m eval_suite.canary_summary
  python -m eval_suite.offline_canary
  python -m pytest -q -p no:cacheprovider tests eval_suite/tests/test_judges.py \
    --deselect='tests/test_golden_dataset.py::test_locked_questions[holdout]' \
    --deselect=tests/test_golden_dataset.py::test_pinned_source_audit \
    --deselect=tests/test_eval_evolution.py::test_opaque_boundary \
    --deselect=tests/test_eval_evolution.py::test_real_contract_outputs_in_temporary_directory
)
```

- **B0** 原试跑每题仅一次生成。3A.2 允许最多三次生成，中间每轮只允许对当前知识库执行至多三次本地 `rag` 查询。上一轮已结算且新检索有内容，才允许预留下一轮费用。末轮不提供工具，拦截违规调用后抛出未完成异常。仅 Dev 试跑保留非空可见原文用于诊断，标记 `incomplete=true` 和 `passed=false`。正式评测仍中止。禁止会话标题额外调用。
- **B1 / B2** 以 BM25 和向量的名次融合，按同名定义数折减符号加分，区分测试与实现。B1 仍取前三块。B2 分开核对中英文线索和语义匹配，弱证据触发扩展，历史与现状比较走冲突审计。默认最多 12 个图节点和 3 步本地工具。原有证据阈值、逐行校验、冲突双侧引用要求和业务提示保持不变。
- **解读** `prior_path_symbol_hits` 只能在历史片段核对路径与符号。`current_span_symbol_hits` 还要求目标符号出现在实际可见片段与标注行区间的交集内。标注只用于检索后的核验。位置从 1 起算，缺失记 null。C4 无黄金节点。B2 的 `evidence_gate` 只表示检索证据是否过门，不能推断模型最终回答、引用有效性、拒答率或得分。
- **诊断** 本轮 Dev 生成在私有缓存 `drafts/` 单独保存模型拒答标记、门控原因及通过隐私检查的可见草稿，命中隐私检查的草稿仅保留诊断。拒绝的正文不进入评委或报告。旧 B2 没有保存门控前草稿，无法事后复原。

## Stage 2C 离线复验（含盲测数据校验，Stage 3A 期间禁止执行）

```sh
python3 eval_suite/datasets/validate_dataset.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest tests/test_contracts.py tests/test_golden_dataset.py tests/test_eval_evolution.py -v
# 以下两条用 Stage 0 统一环境和已缓存的官方 ONNX 文件
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest eval_suite/tests -v
python -m eval_suite.tests.native_probe .cache/s0/multilingual-minilm
```

数据集从固定版本的文档、使用说明与源码行为逐条整理。校验器对原始 JSONL 字节验 SHA-256，在 `data/cloned_repos/<仓库短名>` 核对 HEAD，直接读取 Git 提交中的行区间并执行不区分大小写的固定字符串反查。反查排除二进制和敏感文件范围。缺仓显示 SKIPPED，不能当作源码已核实。数据审计独立于运行期，仅 `evolution/gate.py` 在盲跑进程中加载 Holdout。

微型探针使用两个本地源码文件、上游原生入库和聊天、本机 MiniLM 与固定的离线响应桩。探针不会写入真实报告。

## Stage 3 接线

从受 `if __name__ == "__main__"` 保护的入口调用 `runner.run_suite(factory, run_id, directory)`。目录默认 `reports/`。提供可由 spawn 导入的顶层上下文管理器 `factory(split)`，在进程内构建并释放 `runner.Runtime`。Dev 与 Holdout 的索引、会话、日志、缓存及客户端分开。工厂只能接收切分名和公开配置，禁止捕获问题、答案、凭据或可用于回传样本的共享对象。盲锁隔离的是受信任的评测回调，不提供对恶意 Python 插件的系统级沙箱。

- `Runtime.backends` 以 B0、B1、B2、B3 为键。回调接收无标注的 `Request`，统一使用 `prompt`、`sampling.options()` 和同一份已过滤文件清单，返回 `Answer`。为有图的系统提供真实子图，为文本块提供 `(相对路径, 召回文本)`。所有系统都要提供实际上下文、原始引用、无法解析的引用条数及逐步计量。B1 隔离代码感知分块与精确符号匹配，B2 加图和路由，B3 将 `request.policy` 应用到 B2 的路由配置与 SOP。只有 PROMOTED 才更新当前策略。
- B0 用 `b0_deeptutor.native_b0(snapshot, files, sampling, client, onnx_dir, price)` 上下文。传入经过安全审查的快照、相对文件名、已注入的 DeepSeek 客户端、本地权重目录和将单次服务端 usage 换算为美元的函数。原文按相对路径暂存，原生 LlamaIndex 使用 512/50、K=5、向量与 BM25 单查询 RRF。每次聊天启独立 CLI 进程，时延含启动时间。固定检索在 Trace 中映射为 FAST_SINGLE_HOP。通过 `backend.audit` 核查实际加载与跳过、耗时、超时、截断、工具调用、检索次数及 BM25 降级。Holdout 审计不得将原始路径或明细回传给提案端。
- `Runtime.verify` 使用 `scoring.verifier.pinned_verifier(split, clone, files)` 或合并后的同口径 2A 校验器。各档共用 `scoring.judges.build_judge(DeepSeekJSON(client, sampling, record_usage), onnx_dir)`。Judge 用量单独记账。外部评委只对可回答题评判要点与忠实度，其他诊断项不改变 ADR-002 权重。无上下文时忠实度记零。模型返回非有限分数或缺失计量时中止。
- 盲跑只通过受限 JSON 管道回传汇总。提案只接收身份已核对的 Dev 证据。三个候选轮次各自保留前后策略、候选均值与判决，失败分布来自提案前的 Dev 运行。最终 B3 用已通过门控的策略独立复测。若无可归因的失败或凑不齐三个不同的真实失败案例，停止并提请契约复审，不填占位案例。

每档跑三遍。标准差取三次整轮均分的样本标准差，逐题重复均分与基线配对，绝对差不超过 1e-12 计平。单题费用及耗时汇总执行器各步，P95 使用最近秩。C4 违规按每次执行计，门控使用同分母的盲跑成本与时延。Dev 的 passed 仅用于展示，要求主分至少 0.7、拒答符合预期、无无效引用和确定性失败标签。晋升只使用 ADR-002 的七项硬条件。报告写入前整组通过 Pydantic 与 JSON Schema，`traces.jsonl` 含 Dev 的候选与最终运行，`summary.json` 只统计最终对照档位。

## Stage 3A.2 首次执行记录

以下步骤仅供核对 [试跑报告](../docs/STAGE3A_CANARY_REPORT.md)，本轮结束后不再派发。Python 3.12 环境含 FastEmbed 0.9.1、上游 LlamaIndex、RAGAS、DeepEval 和五种 Tree-sitter 语法包。

1. 仅预备模型时允许下载。运行 `python scripts/stage0_embedding.py sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`，将独立进程的 JSON 保存为 `.cache/stage3a_v2/benchmark.json`。默认权重目录 `.cache/s0/multilingual-minilm`，仅用 CPU、批大小 64。索引与查询禁用网络下载，缺权重即报错。量化模型输入截断为 128 tokens，B0 原生 512/50 分块、K=5 和单查询 RRF 保持不变。
2. 新工作目录 `.cache/stage3a_v2/`。离线入口 `python -m eval_suite.wiring --prepare-canary` 顺序调用同一套 B0 和图索引函数。本次计时分两进程，分别从空的 `embeddings-minilm-l12.sqlite` 和 `graph-embeddings-minilm-l12.sqlite` 开始。查询跳过入库缓存。图索引 v2 使用 `dense_ids.npy` 映射回原始 BM25 块。保留 `native/embedding-port`，端口参与原生索引签名。
3. `python -m eval_suite.wiring --micro` 在无凭据、无传输的进程中验证熔断。四题入口 `--canary` 只在授权子进程内注入客户端，子上限 0.25 USD。完整请求 UTF-8 序列化最多 128 KiB，超过即拦截。每次按 524,288 个峰时未命中输入及 4,096 输出预留 0.1622016 USD。按服务端时间和用量逐次结算，未完成账单或缺失输出时禁止重发。基础 21 笔以外仅允许 B0 连续的第二、三轮。
4. 仅四个 Dev ID、B0–B2、一次重复。模型固定为 `deepseek-flash`，关闭 thinking，temperature 0、top_p 1、seed 42。B1 正文引用与结构化数组合并后校验。B2 证据不足仍计草稿成本。C1–C3 每格一次联合结构化判词，RAGAS Faithfulness 与 DeepEval TaskCompletionMetric 共用，C4 不请求评委。
5. 3B 需另行批准，扣除两轮 3A 开销后才能设置新上限。全量入口保留整窗口峰值预留、三次重复、三轮候选门控和按切分隔离的缓存。仅全量入口可写正式报表。
