# Stage 2B 运行与接入

依赖 Python 3.11+、Pydantic 2、PyYAML、Git、POSIX 文件锁。运行目录为本地私有目录，保留整个目录供恢复。仅 `reports/batch.json` 是冻结契约报表。

## CLI

以下是 Phase 1 **零 API 预算的索引示例**，超时参数仅作示例。冻结清单中的四个空限额必须显式补齐。命令会通过 HTTPS 拉取固定版本，不会加载黄金题或调用模型。

```sh
python -m code_harness.batch run --manifest manifests/phase1a_2repos.yaml \
  --limit 2 --concurrency 4 --max-cost-usd 0 --repo-max-cost-usd 0 \
  --timeout-sec 1200 --repo-timeout-sec 600 --output-dir .cache/pilot
python -m code_harness.batch status --ledger .cache/pilot/ledger.sqlite
```

中断后在原命令末尾追加 `--resume`。同一账本只允许一个调度进程，恢复时保持清单顺序、版本、分组和选取范围一致，可调高预算。全局超时按本次进程运行计，单仓超时累计已持久化的耗时。全局预算不足时停止新派发并保留检查点。单仓超额或重试耗尽会隔离，隔离仓和已完成仓不再调度。SQLite 的 `run.stop_reason`、`repos.checkpoint`、`repos.last_error` 和 `repos.skipped` 可用于诊断。报表的恢复次数按批次恢复调用计，仓库恢复次数只计当次重新派发。

## 回调

```python
from code_harness.batch.runner import Steps, run_batch

steps = Steps(clone_fn=clone, index_fn=index, synth_fn=synth, eval_fn=evaluate,
              diagnose_fn=diagnose, gate_fn=blind_gate)
summary = run_batch(manifest, output_dir, steps=steps, concurrency=4, resume=True)
```

每个函数接收一个 `StepContext`。正常返回即提交该步，产物须在返回前原子写入 `ctx.work_dir`，下游和恢复进程通过文件取用。克隆回调负责把已核验 SHA 的源码放入 `ctx.checkout`。其他回调使用 `ctx.repo` 与过滤后的 `ctx.files`（相对路径到全文的映射），不要执行仓内代码或读取原始敏感文件。Git 使用硬超时，自定义回调须将 `ctx.remaining_sec` 传给阻塞 I/O，长循环主动检查剩余时间。线程池无法强制终止不合作的 Python 回调。可重试故障抛出 `RetryableError`、网络或超时异常，HTTP 错误使用 `status_code`。

- Dev 由独立 `eval_fn` 绑定真实题源。Holdout 仅允许 `gate_fn` 对接盲跑入口，不进入常规评测与归因。未接入对应回调时停在 INDEXED。两者都跳过合成器。
- 规模批次单独选择目录。默认索引使用 Python AST。接入 2A 时由 `index_fn` 把冻结的 `GraphSubgraph` 写入 `ctx.work_dir / "graph.json"`，可传入 TS/JS、Go、Rust 等解析器的定义和置信度为 1 的跨文件直接调用或导入边。内置合成器写入 `phase2_scale.json`，内置评测只校验合成题，诊断生成 `scan.json`。缺少证据时隔离，C4 非存在性针对整个允许扫描的文本集合，含文档和语法损坏文件。
- 冻结报表的 split 仅支持 dev/holdout。规模批次的 run_id 以 `phase2_scale-` 开头，只有报表的 split 映射为 dev。清单、账本与合成题保留 `batch_scale`。禁止将规模报表加入 Phase 1 质量统计。

## 计费

所有收费动作都应通过 `ctx.paid(operation, max_usd, invoke)` 发起。操作名包含样本、基线、重复序号等稳定标识，调用前原子预留硬上限。`invoke(key)` 应把幂等键传给可查回执的执行器，返回 `code_harness.batch.budget.Receipt(actual_usd, result)`，固定费用也可直接返回 JSON 可序列化结果。结果仅存脱敏引用，禁止记录凭据、Holdout 内容或原始模型响应。

请求与本地提交之间中断时，未结算的预留仍占用额度，报表只汇总已结算费用。恢复时已结算请求直接读缓存，未结算请求复用原键。跨服务的单次扣费依赖执行器幂等或可核对的外部回执。没有这种保证时，先核对未结算记录再接入收费调用。

## 200 仓清单

准备已核验版本的候选 YAML，顶层为 `max_cost_usd`、`timeout_sec`、`repos`。单仓字段见 `code_harness/batch/manifest.py` 的 `RepoSpec`。预算应来自先导实测。将 SHA 写为带引号的 40 位小写十六进制字符串。用 `python -m manifests.build_batch_200 inventory.yaml > manifests/batch_200.yaml` 生成。首语言配额为 Python 90、TS/JS 70、Go 20、Rust 20，体量配额为 medium 120、large 60、edge-dirty 20。每个分层内轮换领域，候选不足时失败。各级压测使用独立运行目录。
