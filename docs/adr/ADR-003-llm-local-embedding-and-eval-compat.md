# ADR-003：模型后端、本地开源 Embedding 与 RAGAS/DeepEval 兼容方案

- **状态**：`ACCEPTED (Gate 0 Signed Off 2026-12-14 · Live DeepSeek + BAAI/bge-m3 + RAGAS + DeepEval Smoke PASSED)`
- **日期**：2026-12-14
- **关联闸门**：Gate 0（进入 Stage 1/2 前提前排雷）

## 1. Context（背景与识别出的盲区）
1. v1 首轮闭环已锁定统一走 **`DeepSeek API`**（保证 `B0→B3` 同模型控变量消融与精确 Token/USD 计量），v2 迭代增加 `codex cli` 异构智能分流。
2. **此前盲区**：DeepSeek 官方 API 不提供原生 `/v1/embeddings` 接口；而 `B0`、`B1`、`B2` 的向量检索以及 `RAGAS` 的语义相似度指标均依赖 Embedding。同时 `RAGAS` 在非 OpenAI 模型上常出现 JSON 结构化输出解析失败问题。

## 2. Decision（决策方案）
1. **LLM 推理与 Judge（v1）**：
   - 统一通过 OpenAI-Compatible 接口调用 `DeepSeek API`（环境变量配置 `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`），抽离可插拔 `QueryExecutor` 接口为 v2 `CodexCliExecutor` / `dsh` 留口。
2. **Embedding 提供方（用户已拍板选 A · 本地轻量开源）**：
   - 采用本地开源多语言/代码兼容 Embedding：**优先 `BAAI/bge-m3`**（或轻量等价的 `fastembed` ONNX 本地运行，如 `BAAI/bge-small-en-v1.5` / `intfloat/multilingual-e5-small` 作为超快降级备选），**0 API 费用、无网络限流、100% 本地可复现**。
   - **目标边界**：Embedding 不是本项目核心攻关点，只要能在 Mac Apple Silicon 上稳定快速跑通 2 个仓库索引与检索即可。
3. **凭据绝对安全红线**：
   - **严禁在任何聊天对话中发送、粘贴 API Key**；
   - Stage 0 仅提交 `.env.example` 并将 `.env` 加入 `.gitignore`；由用户本人在本地编辑 `.env` 或通过终端环境变量注入 `DEEPSEEK_API_KEY`；任何 Agent 严禁读取、打印、截图暴露或提交 `.env`。
4. **RAGAS / DeepEval 兼容兜底**：
   - 对接 `DeepSeek API` 时显式注入 JSON 模式 / 严格 Pydantic 输出包装与重试机制；若 `RAGAS` 某单个子指标在 DeepSeek 上存在框架级不兼容，记录精确报错并在 `ADR-003` 实测段登记替代实现（如用确定性指标 + DeepEval GEval/Faithfulness 接管），绝不在 Stage 3 临时暴雷。

## 3. Gate 0 强制最小冒烟测试（1 样本排雷）
在 Gate 0 合并前，必须实跑一条 **1 样本端到端最小冒烟测试**（仅消耗极微量 Token）：
1. 本地加载 `BAAI/bge-m3`（或实测选定的本地轻量权重）完成 10 段代码文本向量化并记录 Mac 本地耗时与内存；
2. 用本地环境变量 `DEEPSEEK_API_KEY` 完成 1 次问答调用并准确解析 `prompt_tokens / completion_tokens`；
3. 用同一对模型跑通 1 条 `RAGAS` + 1 条 `DeepEval` 判分，确认零格式崩溃。

## 4. Verification & Reversal Trigger
- **验证**：Gate 0 提交冒烟测试日志（脱敏，绝不含 Key）与 `bge-m3` 本地加载耗时/内存，更新本 ADR 为 `ACCEPTED`。
- **推翻触发条件**：若 `BAAI/bge-m3`（~2.2GB）在本地内存/冷启动耗时过高影响开发效率，立即切换至同族更轻量的本地 `fastembed` ONNX 模型（~100–400MB），并更新本 ADR。

## 5. Stage 0 本机实测（2026-12-14 · codex）

[脱敏证据](../../artifacts/stage0/adr003_smoke.json) · [向量化探针](../../scripts/stage0_embedding.py) · [单样本脚本](../../scripts/smoke_adr003.py)。Python 3.12.13，arm64，ONNX Runtime CPU 4 线程，每款模型一个新进程，使用同一批 10 段自写代码。冷加载从导入推理库至模型初始化完成，下载另计，操作系统文件缓存未清空。RSS 为进程高水位，时延为单次观察值。

| 模型 | 本地文件字节 | 冷加载 s | 10 段 s | 峰值 RSS MiB | 输出 |
|---|---:|---:|---:|---:|---|
| BAAI/bge-m3 官方 ONNX | 2284696739 | 1.6833 | 0.1692 | 1598.25 | 10 × 1024 |
| BAAI/bge-small-en-v1.5，FastEmbed 量化 ONNX | 67410671 | 0.2831 | 0.0268 | 228.09 | 10 × 384 |

M3 文件超过 2 GB，故补测小模型。两者向量维度、有限性和非零范数检查通过。建议保留 M3 供同模型对照，英文小模型仅作资源受限候选，尚无跨语言质量证据。上游权重按证据内 revision 下载到 Git 忽略目录。

## 6. Gate 0 在线冒烟实测验收（2026-12-14 · 用户本机注入 Key + Antigravity 独立核验）
- **实测结果**：`deepseek_live_smoke = PASSED`（详见 [adr003_smoke.json](../../artifacts/stage0/adr003_smoke.json)）。
- **端到端指标与用量**：`RAGAS 0.4.4 AnswerRelevancy = 0.6824`，`DeepEval 4.3.7 AnswerRelevancyMetric = 1.0`，4 次调用均精确返回 `prompt_tokens / completion_tokens`（合计 1,541 prompt + 82 completion tokens），零格式崩溃、零凭据泄露。
- **默认本地 Embedding 锁定**：`BAAI/bge-m3` 官方 ONNX（`10 × 1024`，冷载 `2.88s`、10 段 `0.156s`、峰值 `1602 MiB`），保留 `BAAI/bge-small-en-v1.5` 量化 ONNX 作为资源受限备选。

## 7. Stage 3A.2 触发第 4 节并切换默认模型（2026-12-15 · codex）

Stage 3A 的 `deer-flow` 单仓已使第 4 节推翻条件成立。M3 在两套索引上的累计工作时间约 7.45 h，包含停机前按日志重建的区间，部分计时重叠。自 3A.2 起，第 2、6 节中的 M3 默认选型由本节替代。B0–B3 统一采用 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`，保留 M3 显式调用。DeepSeek 和评委协议不变。

[Qdrant 量化 ONNX 固定版本](https://huggingface.co/Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q/tree/faf4aa4225822f3bc6376869cb1164e8e3feedd0) 为 `faf4aa4225822f3bc6376869cb1164e8e3feedd0`。本次核对了 `model_optimized.onnx` 的 LFS SHA-256，以及 `tokenizer.json`、`config.json`、`tokenizer_config.json`、`special_tokens_map.json` 的 Git 对象摘要。仅 [预备脚本](../../scripts/stage0_embedding.py) 下载文件。FastEmbed 0.9.1 指向指定目录，`local_files_only=True`、`HF_HUB_OFFLINE=1`、CPU 4 线程、批大小 64。缺权重即停止。Embedding API 支出为零。

| 独立进程，同一批自写片段 | 本地文件字节 | 冷加载 s | 10 段 s | 峰值 RSS MiB | 维度 |
|---|---:|---:|---:|---:|---:|
| M3，第 5 节历史基准 | 2,284,696,739 | 1.6833 | 0.1692 | 1,598.25 | 1,024 |
| MiniLM，本轮实测 | 252,138,706 | 0.6176 | 0.0287 | 787.84 | 384 |

10 段编码快约 5.90 倍，另测中文问句和英文代码各一条。两批维度、有限性与非零范数均通过。冷加载不含下载，未清空系统文件缓存。MiniLM 分词器上限 128 tokens，长块后部内容可能无法参与稠密相似度计算。B0 仍由上游使用原 512/50 分块，B1/B2 保留全量图和稀疏索引。此探针未衡量跨语言召回质量。

| deer-flow 冷建 | M3 累计估算 s | MiniLM 实测 s | 提速 | 块数 | 向量数变化 |
|---|---:|---:|---:|---:|---:|
| B0 原生 LlamaIndex | 11,639.03 | 1,151.59 | 10.11× | 34,449 | 34,449 → 34,449 |
| B1/B2 共用 Code-GraphRAG | 15,192.11 | 506.90 | 29.97× | 97,739 | 97,739 → 24,914 |

两条新任务各用独立空缓存，图冷建与 B0 部分并行。两项计时相加由 26,831.15 s 降至 1,658.49 s，约 16.18×，实际并行墙钟不能按和计算。B0 只换编码器。图索引提速还包含选择性编码，不能归因于模型一项。图与 BM25 两份文件逐字节未变。详见 [Dev 试跑报告](../STAGE3A_CANARY_REPORT.md) 与 [脱敏汇总](../../artifacts/stage3a/canary_summary.json)。
