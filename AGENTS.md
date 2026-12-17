# AGENTS.md — CodeTutor Harness 项目局部规则

> **上级规则指针**：同时遵守本机全局 AI 协作总纲与工程工作区协作契约（`AGENTS.md` / `task-worktree` 协议，均保持仓库内相对路径，严禁将任何本机绝对路径或凭据写入 Git）。

## 1. 项目定位与当前状态
- **项目名称**：CodeTutor Harness（基于 `HKUDS/DeepTutor` 魔改的纯 Web 多仓库 Code-GraphRAG 与自进化评测工作台）
- **当前阶段**：`ARCHIVED_FROZEN (2026-12-17 · Stage 3.5 Independently Verified · 272/272 Tests Green · Private Baseline Milestone)`（本项目已完成 Stage 0–3.5 全链路验收并封存归档，不再在本仓继续开发新功能；严禁直接将本私有仓设为 Public，因其 Git 历史含 `eval_suite/datasets/phase1a_holdout.jsonl`。后续独立开源代码导览项目须另建干净新仓库，按需复用本仓 `code_harness/graph/`、`code_harness/verifier/` 与 `code_harness/router/tools.py`。）
- **核心规范文档**：
  - [docs/PRD.md](./docs/PRD.md)
  - [docs/EVAL_AND_BENCHMARK_SPEC.md](./docs/EVAL_AND_BENCHMARK_SPEC.md)
  - [docs/CODEX_ORCHESTRATION_PLAN.md](./docs/CODEX_ORCHESTRATION_PLAN.md)
  - [docs/adr/README.md](./docs/adr/README.md)（`ADR-001` ~ `ADR-006` 均已 `ACCEPTED`）

## 2. 本项目七条开发硬约束（所有 Agent 必须遵守）
1. **第一版纯 Web 应用**：仅开发与维护 Web 前后端（浏览器访问），严禁开发、适配或打包任何 Electron / Tauri / 原生桌面端。
2. **ADR 门控 + 前端契约先行 + 阶段审核闸门**：高影响架构选型已通过 `docs/adr/` 门控（`ADR-001` 采纳变体 A，变体 C 作退路）；严格按 `Stage 0 → Gate 0 → Stage 1 → Gate 1 → Stage 2 (2A/2B/2C 并行) → Gate 2 → Stage 3 (2 仓 30 题实跑) → Gate 3 → Stage 4 (v2 智能分流与扩仓)` 推进，未过 Gate 严禁跳阶段。
3. **严禁伪造实验数字（双模式严格隔离）**：默认 `DATA_MODE=REAL` 经真实 HTTP API 只读 `reports/`，未实跑前一律展示 `PENDING_RUN`；前端严禁静态 import 本地 JSON，预览态 `CONTRACT_PREVIEW` 必须带不可关闭的醒目非真实数据水印。
4. **防出题自证与 Holdout 物理盲锁（`ADR-002`）**：首轮 30 题黄金精标必须来自真实 Issues/PR/Docs（严禁 AST 合成题混充黄金集）；`deepseek-ai/deepseek-harness` Holdout 15 题在开发与进化期间物理盲锁，仅允许 `gate.py` 盲跑出聚合指标。
5. **模型与 Embedding 边界（`ADR-003`）**：v1 统一 `DeepSeek API` + 本地离线轻量 Embedding（`paraphrase-multilingual-MiniLM-L12-v2` 384 维纯 CPU ONNX，已于 Stage 3A.2 按 `ADR-003 §7` 从 `BAAI/bge-m3` 切换）；Codex Worker 默认使用 `gpt-6.3-astra / xhigh`。
6. **凭据与隐私零泄露（发版硬红线）**：严禁读取、打印、截图暴露或提交 `.env`、`DEEPSEEK_API_KEY`、任何 Token/私钥，**严禁在任何受 Git 跟踪的文件或提交信息中写入本机绝对路径（如 `/Users/...`、`C:\Users\...`）或本机主机名**。
7. **阶段验收合格后自动推送 GitHub（`kaiykk/deeptutor-code-harness`）**：每个阶段经独立验收与 Gate 放行合并至 `main` 后，由 Codex 先运行 `python3 scripts/check_publish_hygiene.py` 确认 **0 密钥泄露、0 本机绝对路径、0 隐私残留**，通过后自动 `git push origin main`。
