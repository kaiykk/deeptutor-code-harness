# CodeTutor Harness

基于 [HKUDS/DeepTutor v1.7.7](https://github.com/HKUDS/DeepTutor/tree/1961fbe95a16f03c9e0b79834c4b9344454e42a0) 的纯 Web 多仓库代码问答评测工作台。沿着一条回答的检索轨迹，可以检查召回了哪些调用关系，以及每条引用能否定位到源码行。后续跨仓评测将检验在开发仓上改进的策略能否泛化到未参与调优的仓库。

**当前可体验 [Eval & Trace Lab](docs/STAGE1_EVAL_LAB.md)。真实基准结果为 `PENDING_RUN`。** 默认页面只读取真实报告。预览页面使用带常驻水印的契约样例，截图中的样例数值不代表模型表现。

## 从一条 Trace 看懂评测

打开预览页，在 **Trace** 视图选择一条开发集样例，点击调用图节点，核对对应的文件、行号与引用校验状态。再回到总览，查看不同检索方案的质量与成本如何对比。

| Stage 1 截图 | 可检查的内容 |
| --- | --- |
| [真实模式空态](artifacts/stage1_ui/01_real_pending.png) | 缺少报告时显示 `PENDING_RUN` |
| [消融总览](artifacts/stage1_ui/02_overview_ablation.png) | 按数据集和题型筛选 B0–B3，切换成本与延迟轴 |
| [Trace 与调用图](artifacts/stage1_ui/03_trace_graph_detail.png) | 路由、调用关系、源码片段与行级引用 |
| [策略演进](artifacts/stage1_ui/04_evolution_diff.png) | 对比 Dev 与 Holdout 聚合曲线，检查策略差异与拒绝原因 |
| [批处理监控](artifacts/stage1_ui/05_batch_monitor.png) | 预算、续跑计数和异常隔离 |
| [仓库切换](artifacts/stage1_ui/06_repo_workspace_switcher.png) | 切换当前分析的代码仓库 |

## 架构与进度

采用前端契约先行（Frontend-First）。Next.js 的 `/eval-lab` 四个视图通过 HTTP 调用只读 API。后端采用变体 A，在[适配器](adapters/deeptutor/app.py)中用 FastAPI `app.mount` 把子应用挂到 `/api/code-harness`，保留上游后端实现。API 按[共享 Schema](contracts/schemas.json)校验响应，真实报告与预览样例互不回退。

| 阶段 | 状态 | 范围 |
| --- | --- | --- |
| Gate 0 | `INDEPENDENTLY_VERIFIED` | 集成探针、共享契约与 [6 份已采纳的 ADR](docs/adr/README.md) |
| Gate 1 | `INDEPENDENTLY_VERIFIED` | 四视图、仓库切换、只读 API 与双模式浏览器验收 |
| Stage 2 | 开发中 | 三层 Code-GraphRAG、行级校验、可续跑批处理、独立评测与跨仓 Holdout 策略门控 |
| Stage 3 | `PENDING_RUN` | 计划对比原版 DeepTutor、混合检索、图检索与自进化策略。首轮计划为 deer-flow 开发集和 deepseek-harness 盲测集各 15 题 |

详见[产品需求](docs/PRD.md)与[评测协议](docs/EVAL_AND_BENCHMARK_SPEC.md)。开发阶段仅允许门控程序对盲测集进行评测，界面只展示盲测聚合结果。

## 本地启动

在仓库根目录运行。以下使用 Stage 1 验证过的 macOS arm64 依赖清单，需安装 uv、Node.js 和 npm。只读面板无需模型密钥。

```sh
uv venv --python 3.12 .cache/s1/unified
uv pip install -p .cache/s1/unified/bin/python -r artifacts/stage0/unified-py312-macos.txt
(cd upstream/deeptutor/web && npm ci --no-audit --no-fund && npm run build)
.cache/s1/unified/bin/python scripts/dev_web.py --production
```

打开[真实模式](http://127.0.0.1:18702/eval-lab)或[契约预览](http://127.0.0.1:18702/eval-lab?mode=preview)。按 Ctrl+C 停止前后端。需要在线模型时，以根目录的 `.env.example` 为模板配置本地 `.env`，切勿提交该文件或任何凭据。

## 上游与许可

Web 工作区和基础服务来自 HKUDS 及 DeepTutor 贡献者，遵循 [Apache License 2.0](upstream/deeptutor/LICENSE)。[上游快照](upstream/deeptutor/README.md)保留原有署名和[第三方声明](upstream/deeptutor/THIRD_PARTY_NOTICES.md)。本项目新增 Eval & Trace Lab 页面、导航入口、API 适配器与评测契约。版本锁定和集成边界见[集成记录](docs/INTEGRATION_MAP.md)。
