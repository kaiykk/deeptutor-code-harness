<div align="center">

# CodeTutor Harness

**基于 [HKUDS/DeepTutor v1.7.7](https://github.com/HKUDS/DeepTutor/tree/1961fbe95a16f03c9e0b79834c4b9344454e42a0) 的多仓库 Code-GraphRAG 与防幻觉评测实战学习仓**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](#快速开始)
[![Next.js](https://img.shields.io/badge/Web-Next.js%20%2B%20FastAPI-000000?logo=nextdotjs&logoColor=white)](#架构与演进路线)
[![Tests](https://img.shields.io/badge/Tests-272%20Passed-2ea44f)](#快速开始)
[![Holdout Gain](https://img.shields.io/badge/Holdout%20B2%20vs%20B0-%2B0.2210%20(10W%2F1T%2F4L)-6f42c1)](#双仓-30-题实测对照)
[![Cost Reduction](https://img.shields.io/badge/Cost-6.4%C3%97%20Lower-0969da)](#vs-原版-deeptutor-核心改进)

[核心对比](#vs-原版-deeptutor-核心改进) · [实测数据](#双仓-30-题实测对照) · [架构与学习路径](#架构与演进路线) · [快速开始](#快速开始) · [实验报告](docs/STAGE3B_BENCHMARK_REPORT.md)

</div>

---

<table>
  <tr>
    <td width="50%">
      <img src="artifacts/stage3p5_ui/01_overview.png" alt="消融与帕累托总览" />
      <p align="center"><sub><b>消融与帕累托总览</b> · Dev / Holdout 同模型 B0–B3 质量、成本与 P95 延迟对照</sub></p>
    </td>
    <td width="50%">
      <img src="artifacts/stage3p5_ui/03_trace_expanded.png" alt="展开调用图与行级源码锚点" />
      <p align="center"><sub><b>轨迹与有向调用图</b> · 节点类型、依赖路径与固定 Commit 行级引用校验</sub></p>
    </td>
  </tr>
</table>

> 本仓库完整记录了围绕「如何让代码问答 Agent 在大型陌生代码库上少幻觉、低成本、可复现评测」所做的全部架构选型、踩坑实录与 30 题真实双仓实验数据（无在线密钥，所有评测题库、聚合报表与 315 条 Dev 轨迹均已落盘供学习与复现）。

---

## vs 原版 DeepTutor 核心改进

| 对比维度 | 原版 DeepTutor（B0 基线） | 本仓 Code-GraphRAG Harness（B2） | 实测变化（未见 Holdout 18,024 文件仓） |
| --- | --- | --- | --- |
| **代码索引** | 512/50 平面文本切块 + FAISS | Tree-sitter 多语言 AST + 跨文件导入/事件边 + 选择性 MiniLM-384 向量 | 建图提速 **29.97×**（vs `bge-m3`） |
| **检索与问答** | 多轮通用 Agent 搜索，易停在检索计划 | 自适应路由 + 两跳图扩展 + 有界 L3 源码精读 + 冲突双侧补证 | 跨文件多跳 C2 **`5/5`** · 冲突审计 C3 **`3/3`** |
| **防幻觉控制** | 无确定性源码行号验证 | 固定 Commit SHA 行级引用校验器 + 证据不足强制拒答 | 诚实拒答 C4 **`1.000`（`3/3`）** |
| **综合表现** | `0.4349 ± 0.0698` · `$0.0048/题` · P95 `20.3s` | **`0.6560 ± 0.0106`** · **`$0.00075/题`** · P95 **`5.2s`** | 均分 **`+0.2210`（10 胜 1 平 4 负）** · 省费 **6.4×** · 提速 **3.9×** |

---

## 双仓 30 题实测对照

统一模型 `DeepSeek API`（`temp=0`，3 次重复，1,881 笔调用实耗 `$1.9224`），全部 30 道真实来源题目（源自 Issues/PR/Docs，含 54 处行级证据区间）已公开于 [`eval_suite/datasets/`](eval_suite/datasets/)：

| 数据分片（固定 Commit 仓库） | B0 原版 DeepTutor | B1 混合检索 | **B2 Code-GraphRAG + 校验** | B2 vs B0 胜/平/负 | B3 门控自进化复测 |
| --- | :---: | :---: | :---: | :---: | :---: |
| **Dev 15 题**（`bytedance/deer-flow`） | `0.5695 ± 0.0216` | `0.4533 ± 0.0111` | **`0.7056 ± 0.0160`** | **`+0.1360`（8 / 2 / 5）** | `0.6914 ± 0.0161` |
| **Holdout 15 题**（`deepseek-ai/deepseek-harness`） | `0.4349 ± 0.0698` | `0.4646 ± 0.0135` | **`0.6560 ± 0.0106`** | **`+0.2210`（10 / 1 / 4）** | `0.6363 ± 0.0417` |

详见 [完整实验卡](docs/EVAL_AND_BENCHMARK_SPEC.md#experiment-card) 与 [两轮全量对照及失例复盘](docs/STAGE3B_BENCHMARK_REPORT.md)。

---

## 架构与演进路线

```mermaid
flowchart LR
    A["多语言源码仓<br/>(Git Commit 固定)"] --> B["L1/L2 代码图谱<br/>Tree-sitter + BM25 + MiniLM-384"]
    B --> C["自适应路由 & L3 补证<br/>多跳扩展 / 冲突双侧精读"]
    C --> D["行级确定性校验器<br/>路径 · 行号 · 符号核验 / 诚实拒答"]
    D --> E["物理盲锁评测与 7 项门控<br/>B0–B3 消融 · 3 轮进化守门"]
    E --> F["/eval-lab 中文工作台<br/>FastAPI app.mount 零侵入集成"]
```

### 实战尝试与学习路径索引

| 实战主题 | 核心发现 / 产出 | 仓库直达路径 |
| --- | --- | --- |
| **架构选型 ADR** | 6 份工程决策（零侵入 `app.mount`、`MiniLM-384` 替代 `bge-m3` 提速 29.97×、盲锁评测红线） | [`docs/adr/`](docs/adr/README.md) |
| **三层代码图与校验引擎** | Tree-sitter 多语言图构建、选择性稠密向量、自适应路由、固定 Commit 行级校验器 | [`code_harness/`](code_harness/) |
| **防自证 30 题与物理盲锁** | 真实 Issue/Doc 双仓题库、RAGAS+DeepEval 联合打分、子进程盲锁与 7 项策略门控 | [`eval_suite/`](eval_suite/) |
| **排障与迭代实录** | Dev B2 从 `0.5021` 排障到 `0.7056`、方差红线根治、3 轮进化诚实拦截复盘 | [`docs/STAGE3B_BENCHMARK_REPORT.md`](docs/STAGE3B_BENCHMARK_REPORT.md) |
| **契约先行与零侵入 Web** | 共享 JSON Schema、FastAPI 外层挂载适配器、`/eval-lab` 四视图与浏览器实测截图 | [`contracts/schemas.json`](contracts/schemas.json) · [`adapters/deeptutor/`](adapters/deeptutor/) · [`artifacts/stage3p5_ui/`](artifacts/stage3p5_ui/) |
| **可续跑批处理与隐私质检** | SQLite 断点续跑与并发预算硬熔断、全历史密钥/路径发版扫描脚本 | [`code_harness/batch/`](code_harness/batch/) · [`scripts/check_publish_hygiene.py`](scripts/check_publish_hygiene.py) |

---

## 快速开始

> 浏览已落盘评测报告与运行离线测试无需配置任何 API Key；如需复跑在线实验，复制 [`.env.example`](.env.example) 为 `.env` 并填入自己的模型配置即可。

### 1. 启动本地评测看板

需本地安装 `uv`、Python 3.12 与 Node.js（依赖锁文件已针对 macOS arm64 验证）：

```bash
# 创建虚拟环境并安装依赖
uv venv --python 3.12 .venv
uv pip install -p .venv/bin/python -r artifacts/stage0/unified-py312-macos.txt

# 构建前端并启动 /eval-lab 看板
(cd upstream/deeptutor/web && npm ci && npm run build)
.venv/bin/python scripts/dev_web.py --production
```

启动后访问 [http://127.0.0.1:18702/eval-lab](http://127.0.0.1:18702/eval-lab) 查看 4 个中文评测视图。

### 2. 运行测试套件

```bash
.venv/bin/python -m pytest tests/ eval_suite/tests/test_judges.py
```

---

## 致谢与许可

Web 工作区与基础服务基于 [HKUDS/DeepTutor](https://github.com/HKUDS/DeepTutor)（[Apache License 2.0](upstream/deeptutor/LICENSE)），完整保留上游署名与[第三方声明](upstream/deeptutor/THIRD_PARTY_NOTICES.md)，集成边界详见 [`docs/INTEGRATION_MAP.md`](docs/INTEGRATION_MAP.md)。
