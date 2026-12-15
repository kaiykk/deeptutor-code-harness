# Phase 1A 评测交接

2026-12-15 · codex · Stage 3A.1 · LOCALLY_VERIFIED（离线）。四题 Dev 的原始账单与结果已冻结。Gate 3A 待复审，正式实验仍为 PENDING_RUN。盲锁期间只使用本节的离线命令。

## Stage 3A.1 离线复核

在保留了原索引、快照、模型、历史轨迹和虚拟环境的工作树根目录执行。命令隔离环境变量，仅使用本机模型及模拟响应，无需凭据。第一条检查指定的四题，第二条使用合成样本验证原生 CLI、多轮结算、预算拦截、检索及拒答原因。

```sh
(
  set -eu
  umask 077
  base="$PWD/.cache/stage3a_canary"
  out="$base/offline-3a1"
  mkdir -p "$out/home" "$out/tmp"
  offline_stage3a_run() {
    env -i PATH="$base/venv/bin:$PATH" HOME="$out/home" TMPDIR="$out/tmp" \
      LANG=en_US.UTF-8 PYTHONPATH="$PWD" PYTHON_DOTENV_DISABLED=1 HF_HUB_OFFLINE=1 \
      DEEPEVAL_DISABLE_DOTENV=1 DEEPEVAL_TELEMETRY_OPT_OUT=1 RAGAS_DO_NOT_TRACK=true \
      PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 BGE_M3_DIR="$base/m3" "$base/venv/bin/python" -B "$@"
  }
  offline_stage3a_run -m eval_suite.offline_canary > "$out/replay.json"
  offline_stage3a_run -m pytest -p no:cacheprovider tests/test_stage3a_offline.py -q
)
```

- **B0** 原试跑每题只允许一次生成，CLI 解析出工具请求后没有机会把检索结果交回模型。旧 `--canary` 保持单轮、原账本和断点。新多轮路径最多三次生成，中间每轮只允许对当前知识库执行至多三次本地 `rag` 查询。上一轮已结算且新检索有内容，才允许预留下一轮费用。末轮不提供工具，多轮模式下拦截到违规调用就报错，避免把未完成的工具计划计作回答。原试跑的费用和耗时预测只适用于旧协议。
- **B1 / B2** 以 BM25 和向量的名次融合，按同名定义数折减符号加分，区分测试与实现。B1 仍取前三块。B2 分开核对中英文线索和语义匹配，弱证据触发扩展，历史与现状比较走冲突审计。默认最多 12 个图节点和 3 步本地工具。原有证据阈值、逐行校验、冲突双侧引用要求和业务提示保持不变。
- **解读** `prior_path_symbol_hits` 只能在历史片段核对路径与符号。`current_span_symbol_hits` 还要求目标符号出现在实际可见片段与标注行区间的交集内。标注只用于检索后的核验。位置从 1 起算，缺失记 null。C4 无黄金节点。B2 的 `evidence_gate` 只表示检索证据是否过门，不能推断模型最终回答、引用有效性、拒答率或得分。
- **诊断** 未来获授权的 Dev 生成在私有缓存 `drafts/` 单独保存模型拒答标记、门控原因及通过隐私检查的可见草稿，命中隐私检查的草稿仅保留诊断。拒绝的正文不进入评委或报告。旧 B2 没有保存门控前草稿，无法事后复原。

## Stage 2C 离线复验（含盲测数据校验，Stage 3A 期间禁止执行）

```sh
python3 eval_suite/datasets/validate_dataset.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest tests/test_contracts.py tests/test_golden_dataset.py tests/test_eval_evolution.py -v
# 以下两条用 Stage 0 统一环境和已缓存的官方 ONNX 文件
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest eval_suite/tests -v
python -m eval_suite.tests.native_probe .cache/s0/m3
```

数据集从固定版本的文档、使用说明与源码行为逐条整理。校验器对原始 JSONL 字节验 SHA-256，在 `data/cloned_repos/<仓库短名>` 核对 HEAD，直接读取 Git 提交中的行区间并执行不区分大小写的固定字符串反查。反查排除二进制和敏感文件范围。缺仓显示 SKIPPED，不能当作源码已核实。数据审计独立于运行期，仅 `evolution/gate.py` 在盲跑进程中加载 Holdout。

微型探针使用两个本地源码文件、上游原生入库和聊天、本机 BGE-M3 与固定的离线响应桩。探针不会写入真实报告。

## Stage 3 接线

从受 `if __name__ == "__main__"` 保护的入口调用 `runner.run_suite(factory, run_id, directory)`。目录默认 `reports/`。提供可由 spawn 导入的顶层上下文管理器 `factory(split)`，在进程内构建并释放 `runner.Runtime`。Dev 与 Holdout 的索引、会话、日志、缓存及客户端分开。工厂只能接收切分名和公开配置，禁止捕获问题、答案、凭据或可用于回传样本的共享对象。盲锁隔离的是受信任的评测回调，不提供对恶意 Python 插件的系统级沙箱。

- `Runtime.backends` 以 B0、B1、B2、B3 为键。回调接收无标注的 `Request`，统一使用 `prompt`、`sampling.options()` 和同一份已过滤文件清单，返回 `Answer`。为有图的系统提供真实子图，为文本块提供 `(相对路径, 召回文本)`。所有系统都要提供实际上下文、原始引用、无法解析的引用条数及逐步计量。B1 隔离代码感知分块与精确符号匹配，B2 加图和路由，B3 将 `request.policy` 应用到 B2 的路由配置与 SOP。只有 PROMOTED 才更新当前策略。
- B0 用 `b0_deeptutor.native_b0(snapshot, files, sampling, client, onnx_dir, price)` 上下文。传入经过安全审查的快照、相对文件名、已注入的 DeepSeek 客户端、本地权重目录和将单次服务端 usage 换算为美元的函数。原文按相对路径暂存，原生 LlamaIndex 使用 512/50、K=5、向量与 BM25 单查询 RRF。每次聊天启独立 CLI 进程，时延含启动时间。固定检索在 Trace 中映射为 FAST_SINGLE_HOP。通过 `backend.audit` 核查实际加载与跳过、耗时、超时、截断、工具调用、检索次数及 BM25 降级。Holdout 审计不得将原始路径或明细回传给提案端。
- `Runtime.verify` 使用 `scoring.verifier.pinned_verifier(split, clone, files)` 或合并后的同口径 2A 校验器。各档共用 `scoring.judges.build_judge(DeepSeekJSON(client, sampling, record_usage), onnx_dir)`。Judge 用量单独记账。外部评委只对可回答题评判要点与忠实度，其他诊断项不改变 ADR-002 权重。无上下文时忠实度记零。模型返回非有限分数或缺失计量时中止。
- 盲跑只通过受限 JSON 管道回传汇总。提案只接收身份已核对的 Dev 证据。三个候选轮次各自保留前后策略、候选均值与判决，失败分布来自提案前的 Dev 运行。最终 B3 用已通过门控的策略独立复测。若无可归因的失败或凑不齐三个不同的真实失败案例，停止并提请契约复审，不填占位案例。

每档跑三遍。标准差取三次整轮均分的样本标准差，逐题重复均分与基线配对，绝对差不超过 1e-12 计平。单题费用及耗时汇总执行器各步，P95 使用最近秩。C4 违规按每次执行计，门控使用同分母的盲跑成本与时延。Dev 的 passed 仅用于展示，要求主分至少 0.7、拒答符合预期、无无效引用和确定性失败标签。晋升只使用 ADR-002 的七项硬条件。报告写入前整组通过 Pydantic 与 JSON Schema，`traces.jsonl` 含 Dev 的候选与最终运行，`summary.json` 只统计最终对照档位。

## Stage 3A 受限入口

本工作树已完成 Stage 3A。核账与结果见 [试跑报告](../docs/STAGE3A_CANARY_REPORT.md)。复核时只运行下方最后一条离线摘要命令，保留原账本。

从仓库根目录使用 Stage 0 Python 3.12 组合环境，另装 Tree-sitter 的 Python、TypeScript、JavaScript、Go、Rust 语法包。通过 `BGE_M3_DIR` 指向 Stage 0 固定版本的本地官方 ONNX 目录。预处理仅在本机执行，付费客户端只在单独的运行子进程内注入。以下命令依次用于首次执行，已完成的微额熔断不重跑。

```sh
(set +x; set -a; source .env; set +a; python -m eval_suite.wiring --micro)
python -m eval_suite.wiring --prepare-canary
(set +x; set -a; source .env; set +a; python -m eval_suite.wiring --canary)
python -m eval_suite.canary_summary
```

- `--prepare-canary` 可选 `--coreml`。ONNX Runtime 按静态形状调用同款权重，启动时检查与 CPU 的余弦相似度，大于静态宽度的输入交给原 CPU 编码器。保留 `.cache/stage3a_canary/` 内的计费账本、索引及传输端口记录。只在入库时复用相同输入向量，查询不读入库缓存。
- 模型固定为 `deepseek-flash`，关闭 thinking，统一发送 temperature 0、top_p 1 和 seed 42。每格只允许一次生成，B0 禁止额外工具轮次和回答后的会话命名，在原生 DSML 解析后保留可见文本并阻止后续工具执行。B1 的正文引用会与结构化数组合并后校验。B2 在证据不足时仍计入草稿成本并按原门控拒答。对 C1–C3，每格只允许一次结构化裁判请求，RAGAS Faithfulness 与 DeepEval TaskCompletionMetric 共用其结构化判词。与默认多次独立调用的 `build_judge` 协议不同，不能直接混合两种协议的结果。
- `--canary` 只运行四个指定 Dev ID 和 B0–B2，写入私有缓存。计费预留按完整窗口峰值上限计算。若发生中断，已落账且已保存结果的格子可复用。遇到未结算预留或只有账单没有输出时，先核账，禁止重置账本或重复扣费。模型或价格变动后应重新核对官方费率。
- Stage 3B 仅在新授权后使用 `--stage3b-approved --max-cost-usd <remaining>`。拒绝超出 5 美元减去 3A 支出的预算。沿用 `runner.run_suite` 的三次重复与三轮候选门控，盲测进程只回传聚合值，共用全局预算账本，按切分隔离缓存。该模式才会写入正式报表。
