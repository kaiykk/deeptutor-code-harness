# CodeTutor Harness（已封存归档 · 私有里程碑）

> **仓库状态**：`ARCHIVED_FROZEN`（Stage 3.5 已通过独立复验并封版，不再在本仓新增功能）。
>
> **隐私与可见性红线**：本仓 Git 历史包含评测盲测集 `eval_suite/datasets/phase1a_holdout.jsonl`，**必须长期保持 Private 作为私有评测与历史真源，严禁直接切换为 Public**。后续独立开源项目（纯本地代码图谱与交互式导览工具）将在全新独立仓库中建设，按需复用本仓已验证的图构建与行级校验核心模块。

基于 [HKUDS/DeepTutor v1.7.7](https://github.com/HKUDS/DeepTutor/tree/1961fbe95a16f03c9e0b79834c4b9344454e42a0) 集成的纯 Web 多仓库代码问答与盲锁评测工作台。通过三层 Code-GraphRAG、自适应检索路由与固定 commit 行级确定性引用校验，在真实双仓 30 题（开发集 + 物理盲锁留出集）上完成了 B0–B3 同模型消融、3 轮盲锁自进化门控验证与 `/eval-lab` 中文可视化闭环。

## 最终实测结果（Stage 3.5 · `golden-a55d7e0b5854462bb966e9716f42fbe8`）

统一采用 `DeepSeek API`（`temp=0`，3 次重复）与本地离线 `paraphrase-multilingual-MiniLM-L12-v2`（384 维 CPU ONNX，详见 [ADR-003](docs/adr/ADR-003-llm-local-embedding-and-eval-compat.md)），1,881 笔在线调用全部结算，总实耗 **$1.9224 USD**（预算上限 $3.50 USD）。

| 数据分片（仓库） | B0 原版 DeepTutor | B1 混合检索 | B2 Code-GraphRAG + 校验 | B2 vs B0 增益 / 配对胜平负 | B3 自进化复测 |
| --- | --- | --- | --- | --- | --- |
| **Dev 15 题**（`bytedance/deer-flow`） | `0.5695 ± 0.0216` | `0.4533 ± 0.0111` | **`0.7056 ± 0.0160`** | **`+0.1360`（8 胜 / 2 平 / 5 负）** | `0.6914 ± 0.0161` |
| **Holdout 15 题（物理盲锁）**（`deepseek-ai/deepseek-harness`） | `0.4349 ± 0.0698` | `0.4646 ± 0.0135` | **`0.6560 ± 0.0106`** | **`+0.2210`（10 胜 / 1 平 / 4 负）** | `0.6363 ± 0.0417` |

- **Holdout 分题型实证**：B2 在跨文件多跳（C2 `5/5`）、文档-源码冲突（C3 `3/3`）和诚实拒答（C4 `3/3`）上全面胜出，单次执行成本较 B0 下降约 **6.4×**，P95 延迟快约 **3.9×**。
- **诚实门控与已知边界**：3 轮自进化候选均因 Dev 增益未过线及盲测成本超限被 7 项门控诚实拦截（`REJECTED_GUARDRAIL: 3`、`PROMOTED: 0`、`REJECTED_OVERFIT: 0`）；本轮按 [ADR-002 §5](docs/adr/ADR-002-eval-independence-and-small-sample-gating.md) 披露 5 项小样本波动告警；详见[《面试实验卡》](docs/EVAL_AND_BENCHMARK_SPEC.md#experiment-card)与[对照分析报告](docs/STAGE3B_BENCHMARK_REPORT.md)。

## 最终界面验收（Stage 3.5 中文真实数据）

| 验收截图 | 覆盖范围 |
| --- | --- |
| [消融与帕累托总览](artifacts/stage3p5_ui/01_overview.png) | Dev/Holdout 分片切换、B0–B3 质量-成本-延迟对比 |
| [Trace 轨迹检验器](artifacts/stage3p5_ui/02_trace_inspector.png) | 315 条纯 Dev 轨迹（零 Holdout 泄露）、模型与索引配置徽章 |
| [展开调用图与源码锚点](artifacts/stage3p5_ui/03_trace_expanded.png) | 有向子图、分类型锚点与固定 commit 行级引用核验 |
| [策略演进与门控记录](artifacts/stage3p5_ui/04_evolution.png) | Dev/Holdout 聚合对比、3 轮候选差异与 `REJECTED_GUARDRAIL` 原因 |
| [批处理与预算监控](artifacts/stage3p5_ui/05_batch.png) | 双仓状态、账本结算与续跑记录 |
| [任务看板（无赞助弹窗）](artifacts/stage3p5_ui/06_kanban.png) | 全站移除第三方赞助弹窗后的侧栏与工作区联动 |
| [日历视图（无赞助弹窗）](artifacts/stage3p5_ui/07_calendar.png) | 跨路由零控制台/网络错误验收 |

## 架构与可复用核心资产

本仓采用前端契约先行与外层 FastAPI `app.mount`（[adapters/deeptutor/app.py](adapters/deeptutor/app.py)）零侵入集成策略，全量 272 项自动化测试通过。以下独立模块可作为下一代独立项目的可复用底座：

- **三层多语言代码图引擎**：`code_harness/graph/`（Tree-sitter AST 解析、跨文件导入与事件注册边、BM25 + 选择性稠密向量、Git blob SHA 锚定）
- **确定性源码行级引用校验器**：`code_harness/verifier/`（校验路径存在性、行号合法性与符号命中，拦截硬幻觉）
- **有界只读源码检索原语**：`code_harness/router/tools.py`（符号检索、窗口精读与预算上限控制）
- **可续跑批处理与预算熔断闸**：`code_harness/batch/`（SQLite 状态机与并发预算硬熔断）

## 里程碑归档记录

| 阶段 | 状态 | 摘要 |
| --- | --- | --- |
| Gate 0 | `INDEPENDENTLY_VERIFIED` | 集成探针、共享契约与 [6 份已采纳 ADR](docs/adr/README.md) |
| Gate 1 & 1.5 | `INDEPENDENTLY_VERIFIED` | `/eval-lab` 四视图、只读 API、发版隐私扫描与私有仓首推 |
| Gate 2 | `INDEPENDENTLY_VERIFIED` | Stage 2A/2B/2C 三大后端引擎与 30 题独立真源集（156/156 单测） |
| Gate 3 | `INDEPENDENTLY_VERIFIED` | Stage 3B 首轮双仓 30 题真跑闭环、浏览器验收与实验卡（243/243 单测） |
| Stage 3.5（封版） | `INDEPENDENTLY_VERIFIED` | 7 项检索与门控根治、双仓 30 题复跑、中文界面与全站无广告修复（272/272 单测） |

## 本地只读复查启动

仅用于本地回看本仓历史报告与界面（无需模型密钥）：

```sh
uv venv --python 3.12 .cache/s1/unified
uv pip install -p .cache/s1/unified/bin/python -r artifacts/stage0/unified-py312-macos.txt
(cd upstream/deeptutor/web && npm ci --no-audit --no-fund && npm run build)
.cache/s1/unified/bin/python scripts/dev_web.py --production
```

打开 [http://127.0.0.1:18702/eval-lab](http://127.0.0.1:18702/eval-lab) 浏览已落盘的真实报告，按 `Ctrl+C` 停止。

## 上游与许可

Web 工作区和基础服务来自 HKUDS 及 DeepTutor 贡献者，遵循 [Apache License 2.0](upstream/deeptutor/LICENSE)。[上游快照](upstream/deeptutor/README.md)保留原有署名和[第三方声明](upstream/deeptutor/THIRD_PARTY_NOTICES.md)。版本锁定和集成边界见[集成记录](docs/INTEGRATION_MAP.md)。
