# Phase 1A 评测交接

2026-12-14 · codex · Stage 2C · LOCALLY_VERIFIED（离线）。真实实验仍为 PENDING_RUN。Gate 2 需由独立审核方逐题复核价值与来源。Stage 3 才接入已合并的 2A、2B 运行环境、实际费率及预算。

## 离线复验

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
