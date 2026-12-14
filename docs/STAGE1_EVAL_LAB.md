# Stage 1 · Eval & Trace Lab 复验

2026-12-14 · codex · LOCALLY_VERIFIED · Gate 1 待独立复验与用户确认

## 当前工作树启动

从项目根目录启动已构建的 Web 与 Variant A API。

```sh
.cache/s1/unified/bin/python scripts/dev_web.py --production
```

打开 [Chat](http://127.0.0.1:18702/chat)，从左侧 Workspace 点击 **Eval & Trace Lab**。可直接访问 [真实模式](http://127.0.0.1:18702/eval-lab) 与 [预览模式](http://127.0.0.1:18702/eval-lab?mode=preview)。首次访问可能看到上游推广卡，点击 Not now 关闭。按 Ctrl+C 同时停止两个服务。去掉 `--production` 使用 Next 开发模式。两个端口均绑定回环地址，使用 `--api-port` 和 `--port` 分别调整 18701 和 18702。

新工作树首次准备可复用 Gate 0 的 macOS arm64 依赖清单。本次使用 Python 3.12.13、Node 25.9.0、Next 16.4.5 与本机 Chrome。

```sh
uv venv --python 3.12 .cache/s1/unified
uv pip install -p .cache/s1/unified/bin/python -r artifacts/stage0/unified-py312-macos.txt
(cd upstream/deeptutor/web && npm ci --no-audit --no-fund && npm run build)
```

运行时使用工作树内的 `.cache/s1/home` 隔离 DeepTutor 用户数据。启动器传递显式的 `AUTH_ENABLED`。独立的 FastAPI 子应用注册上游 `require_learning_surface`，经 `require_auth` 绑定用户和工作区。默认本地模式可读。启用鉴权时缺失身份返回 401，学习策略未授权返回 403。本次未使用真实账号。报告属于整个本地 Harness 项目，未实现多租户存储。

## 只读 HTTP

浏览器通过 `apiFetch` 访问 `/api/code-harness/eval-lab` 下列 GET 路由。上游代理可附加 `dt_workspace`。数据源仅由显式 `mode=preview` 切换，省略或 `mode=real` 均读取 `reports/`。预览只读 `fixtures/contract_preview/`。两种模式互不回退。

| 路由 | 文件 | 200 有数据时的类型 | 可选筛选 |
|---|---|---|---|
| `/health` | 无 | `{"status":"ok"}` | 无 |
| `/summary` | `summary.json` | `EvalSummary` | `repo_id`、`split`、`category`。省略类别返回全部分组，`ALL` 仅返回该汇总组 |
| `/traces` | `traces.jsonl` | `TraceRecord[]`，逐行验证后返回 JSON 数组 | `repo_id`、`split`、`category`、`route_type`、`executor`、`passed`。只返回 Dev，空集为 `[]` |
| `/evolution` | `evolution.json` | `EvolutionHistory` | 整轮历史，Holdout 仅有聚合分数 |
| `/batch` | `batch.json` | `BatchSummary` | `status` 及仓库名子串 `q` 忽略大小写。只缩小 repos，全局状态、预算和续跑次数不变 |

- 四个数据路由的成功响应都包含 `Cache-Control: no-store`、`X-CodeTutor-Data-Mode: real|preview`。预览附带 `X-CodeTutor-Contract-Preview: true`。前端同时检查响应头、载荷 mode 和 is_contract_preview，切换模式清除旧数据，预览横幅常驻。
- 真实文件缺失时 HTTP 200，固定返回 `{"status":"PENDING_RUN","mode":"real","is_contract_preview":false,"data":null}`。预览文件缺失、格式错误或来源不匹配时 HTTP 500，错误正文不含报告内容。枚举参数非法时 HTTP 422。
- [冻结契约](../contracts/schemas.json) 要求 `EvalSummary.groups` 至少一项。报告存在但筛选无匹配时 HTTP 204，无正文，保留模式头。总览分仓显示，未对跨仓分数求平均。批次表在浏览器内每页 12 行，切换器使用完整批次。配对计数的对照组取自 `paired.against`。

## 验证与证据

先运行单测和构建，启动生产模式后在另一终端运行浏览器回归。禁用 pytest 自动发现第三方插件可避免加载评测库。

```sh
source .cache/s1/unified/bin/activate
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest tests/test_contracts.py tests/test_eval_lab_api.py -v
(cd upstream/deeptutor/web && npm exec --offline -- tsc --noEmit && npm run build)
```

```sh
(cd upstream/deeptutor/web && NODE_PATH="$(npm root)" npm exec --offline -- playwright test --config ../../../tests/e2e/playwright.config.ts --project=chromium --reporter=line)
```

- Python 29/29，含独立冷启动、鉴权策略与来源隔离。严格类型检查、生产构建均退出 0。Playwright 3/3，退出 0。主流程通过真实代理观察 25 个 200 与 1 个预期 204。另一个用例延迟真实响应并仅移除一次预览响应头，验证骨架屏、拒绝展示与重试恢复。静态检查覆盖页面目录。控制台错误和页面异常均为 0。
- Orca 内置浏览器 1440×900 另行复点 Chat 入口、预览、Holdout/C2、延迟轴与 B3 悬停、Trace 2 和 5 的 double 节点、轮次 3、REJECTED_OVERFIT、故事跳转、隔离仓筛选与 oak 搜索、CEDAR 切仓、返回 REAL。六个状态均调用 screenshot，`orca console --json` 返回 `entries=[]`、`truncated=false`。已关闭测试标签页。开发模式与生产模式均实测启停，`orca ports --json` 最终为 `ports=[]`。
- [浏览器记录](../artifacts/stage1_ui/browser_verification.json) 与以下六张 1440×900 PNG 由 Playwright 主流程生成。重跑会覆盖这些文件。

| 空态 | 消融 | Trace | 进化 | 批次 | 切仓 |
|---|---|---|---|---|---|
| [01](../artifacts/stage1_ui/01_real_pending.png) | [02](../artifacts/stage1_ui/02_overview_ablation.png) | [03](../artifacts/stage1_ui/03_trace_graph_detail.png) | [04](../artifacts/stage1_ui/04_evolution_diff.png) | [05](../artifacts/stage1_ui/05_batch_monitor.png) | [06](../artifacts/stage1_ui/06_repo_workspace_switcher.png) |

验收边界为冻结样例和真实模式空态。样例仅 3 个仓库、5 条 Dev Trace，未开展 200 仓压测、真实评测或 Stage 2 引擎开发。
