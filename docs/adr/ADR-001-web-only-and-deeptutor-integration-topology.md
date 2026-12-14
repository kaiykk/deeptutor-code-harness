# ADR-001：纯 Web 应用边界与 DeepTutor 集成拓扑（实测对比决策）

- **状态**：`ACCEPTED (Gate 0 Signed Off 2026-12-14 · Variant A adopted, Variant C retained as fallback)`
- **日期**：2026-12-14
- **关联闸门**：Gate 0（解锁 Stage 1 前置条件）

## 1. Context（背景与约束）
1. **形态约束（已锁定）**：第一版交付形态为 **纯 Web 应用**（浏览器访问 `http://localhost:...`）。桌面端（Electron / Tauri / 原生壳）打包复杂度高、跨平台状态不可控，明确排除在第一版范围之外。
2. **核心集成问题**：如何在二次开发开源全栈仓库 `HKUDS/DeepTutor`（Python 后端 + Next.js 前端）时，安全接入新增的重量级 Python 能力（`tree-sitter`、`BAAI/bge-m3`/`fastembed`、`ragas`、`deepeval`、SQLite 批处理账本），同时兼顾：① Python 依赖不打架；② 对上游源码侵入最小（便于未来同步或提 PR）；③ 长耗时问答/流式输出不断流；④ 本地一键开发与演示体验简单。

## 2. 经典工程变体调研（基于一手官方文档与生产实证）
以下 4 种经典变体经一手官方文档核验（FastAPI Sub-Applications、Astral `uv` Workspaces、Azure Sidecar Pattern、Martin Fowler Strangler Fig、Next.js Rewrites 与 `vercel/next.js #62869`）：

| 候选变体 | 核心机制 | 优势（一手实证） | 已知局限与隐藏陷阱（一手实证） |
|---|---|---|---|
| **变体 A · 同进程模块化挂载**<br>(`FastAPI app.mount` + 统一环境) | 将 `code_harness` API 作为独立 FastAPI 子应用通过 `app.mount("/api/code-harness", subapp)` 挂入 DeepTutor 主后端 | 单进程、零网络延迟、天然共享配置/鉴权、自带独立 `/docs` OpenAPI，一键启动最简单 | Astral `uv` 文档明确指出：**统一 lockfile 无法解决成员包依赖冲突**；且单进程内重型推理或 C 扩展崩溃会拖垮主应用；父应用 `dependency_overrides` 不自动穿透挂载子应用 |
| **变体 B · Sidecar 独立服务 + Next.js Route Handler BFF** | `code_harness` + `eval_suite` 运行在独立 `.venv` 的轻量 FastAPI 进程；Next.js 通过 App Router Route Handler（`ReadableStream` BFF）转发请求 | 彻底隔离 Python 依赖与故障域；对 DeepTutor 后端几乎零改动（Strangler Fig 思想），上游可升级性最高 | ① 多进程启停编排复杂度（Azure Sidecar 文档重点警示生命周期管理）；② **严禁对长耗时 DeepSearch/SSE 接口直接用 `next.config.js` `rewrites()`**（存在 ~30s 默认代理超时及响应缓冲断流风险，长请求必须走 Route Handler BFF） |
| **变体 C · 混合架构（同进程薄路由 + 隔离 `.venv` Worker/CLI）** | DeepTutor 主后端仅挂载零重依赖的极薄只读 Router（读 `reports/*.json`、`traces/*.jsonl`、`fixtures/`）；重型建图/Embedding/评测/批处理留在独立 `.venv` 的 Worker/CLI 进程，通过文件产物、SQLite 或按需 subprocess 交互 | 兼顾单进程 Web 简洁性与重依赖彻底隔离：不增加常驻后端端口、不踩 Next.js 代理超时坑，同时 `ragas`/`deepeval`/`bge-m3` 绝不污染 DeepTutor 主环境 | 在线实时问答若需直接调用 Code-GraphRAG 且 `tree-sitter`/`bge-m3` 与 DeepTutor 冲突，仍需通过轻量本地 IPC/subprocess 或小型检索守护进程桥接 |
| **变体 D · 前置统一反向代理（Nginx / Caddy）** | 在浏览器与 Next.js + 多个 FastAPI 之间前置专用网关（配置 `proxy_buffering off` 与长超时） | 生产级最彻底解决 SSE 与多后端路由 | 引入 Nginx/Caddy/Docker 本地运维门槛，对个人开发与面试本地演示偏重（留作生产部署参考，不作为本地首版首选） |

## 3. Stage 0 实测对比协议（Decision Rubric · 用实测决定，不拍脑袋）
Stage 0 完成 `HKUDS/DeepTutor` 克隆与源码勘测后，Codex 必须执行以下 **4 项可观测对比测试** 并产出实测对比表，由 Antigravity 与用户在 Gate 0 共同拍板：

1. **依赖兼容性 Dry-Run（决定能否走变体 A）**：
   - 在隔离测试环境执行 `uv pip compile` / 依赖求解 dry-run，分别验证：
     - `DeepTutor 原依赖 + tree-sitter + fastembed/bge-m3` 是否无冲突？
     - `DeepTutor 原依赖 + ragas + deepeval` 是否无冲突？
2. **上游后端侵入度实勘**：
   - 记录挂载只读 `/api/eval-lab/*` 与挂载自定义代码检索器分别需要修改 DeepTutor 多少个上游文件。
3. **长请求 / 流式超时探针（针对变体 B）**：
   - 检查 DeepTutor 现有 Next.js 如何代理 FastAPI（是 `rewrites`、Route Handler 还是直连 CORS），验证 35 秒模拟响应是否会被截断。
4. **本地启停 DX 成本**：
   - 比较单命令一键启动复杂度、内存占用与优雅退出可靠性。

### 客观决策树（Gate 0 照表拍板）
- 若全部依赖求解 **0 冲突** 且 DeepTutor 后端具备清晰 `mount`/插件扩展点 → **首选变体 A**（极简零运维）；
- 若仅 `ragas / deepeval / bge-m3` 冲突，而主后端可零冲突挂载薄 API → **首选变体 C**（混合隔离，Web 侧最稳）；
- 若 DeepTutor 后端本身依赖老化/紧耦合或与核心图谱库直接冲突 → **首选变体 B**（Sidecar 独立 `.venv` + Next.js Route Handler BFF + 统一启动脚本，严禁用 `rewrites()` 承接长流式请求）。

## 4. Verification & Reversal Trigger（验证与推翻条件）
- **验证**：Gate 0 必须附上上述 4 项实测输出日志与最终选定变体，更新本 ADR 状态为 `ACCEPTED`。
- **推翻触发条件**：若 Stage 1/2 实施过程中发现选定拓扑导致上游合并冲突失控、频繁 30s 断流或环境安装失败率 > 0，须立即暂停并提新 ADR 切换拓扑。

## 5. Stage 0 证据与待审建议（2026-12-14 · codex）

建议 Gate 0 审议 **A**。按第 3 节决策树，三组求解均成功（199 / 252 / 259 包），组合环境实际安装、依赖检查、重库导入和原版 FastAPI 挂载均成功。A 可由外层启动器挂载，改原文件 0 个，常驻 2 服务。四组均通过延迟 35 秒及 SSE 探针，原版代理显式允许 30 分钟。B 需排除默认转发并增加 Route Handler，D 多维护网关。C 也只需 2 个常驻服务，若重库影响稳定性或启动时延，优先复审 C。A 仍需显式绑定授权，不得从挂载成功推断权限继承。

[实测表、命令、侵入清单与限制](../stage0_adr001_benchmark.md) · [求解器输出](../../artifacts/stage0/adr001_solver.txt) · [HTTP 与退出证据](../../artifacts/stage0/adr001_http.txt)。

## 6. Gate 0 正式裁决（2026-12-14 · 用户签字 + Antigravity 独立复验）
- **正式采纳方案**：**变体 A（外层启动器同进程 `FastAPI app.mount("/api/code-harness", ...)`，0 改上游后端旧文件、按需懒导入重库、挂载子应用显式绑定权限）**。
- **保留退路**：**变体 C（同进程薄路由 + 隔离 `.venv` Worker）**，若 Stage 2 重库影响稳定性或启动延迟时按本 ADR 推翻条件平滑切换。
- **形态铁律**：第一版严格纯 Web 应用，严禁触碰任何桌面端构建/打包。
