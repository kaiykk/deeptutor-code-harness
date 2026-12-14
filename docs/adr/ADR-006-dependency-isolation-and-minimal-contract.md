# ADR-006：依赖隔离落地与 Stage 1 最小完备真实 HTTP 契约

- **状态**：`ACCEPTED (Gate 0 Signed Off 2026-12-14 · Variant A 统一 259 包组合清单 + 最小完备真实 HTTP 契约生效)`
- **日期**：2026-12-14
- **关联闸门**：Gate 0（依赖边界）· Gate 1（前后端最小完备契约冻结）

## 1. Context（Frontend-First 与多 Worker 并行的两大工程隐患）
1. **前端“假联通”隐患**：如果 Stage 1 前端为了省事直接静态 `import` 本地 Fixture JSON，虽能出好看截图，但到了 Stage 3 接入真实后端时仍会暴露 CORS、异步 Loading/Error 态、空数据边界、大 Trace 渲染卡顿等全套联调 Bug。
2. **前端“过度画饼”与多 Worker 依赖打架隐患**：
   - 前端若画了过多后端难以稳定产出的装饰字段，Stage 2 后端将被迫返工或造假；
   - Stage 2 三个 Codex Worker 在隔离 Worktree 并行开发，若未在 Stage 0 锁定依赖管理边界，合并时极易出现依赖地狱。

## 2. Decision（三条工程硬约束）

### 约束 1：Stage 1 必须走真实本地 HTTP 薄 API（严禁前端直接 import 本地 JSON）
- Stage 0/1 必须提供极薄的本地只读 HTTP API（路径按 `ADR-001` 选定拓扑挂载，如 `/api/eval-lab/summary`、`/api/eval-lab/traces`、`/api/eval-lab/evolution`、`/api/eval-lab/batch`）；
- 该薄 API 根据环境变量或请求参数 `mode=real|preview`：
  - `real`（默认）：只读取本地 `reports/` 真实文件；文件不存在时返回标准结构 `{ "status": "PENDING_RUN", "data": null }`；
  - `preview`（仅 Stage 1 前端验收态）：读取 `fixtures/contract_preview/*.json`，并在响应头与载荷中携带 `"is_contract_preview": true`，驱动前端常驻不可关闭的醒目水印横幅；
- 由此确保 **Stage 1 就已经把真实 HTTP 链路、Loading 骨架屏、Error 降级态、`PENDING_RUN` 空态与完整渲染态 100% 验实**。

### 约束 2：最小完备契约原则（Minimal Viable Contract）
- `contracts/schemas.json` 中定义的每一个展示字段，**必须在契约注释里标明对应的 Stage 2 后端数据源**（哪张表 / 哪个校验器 / 哪个 JSONL 字段产生）；
- 凡说不清后端真实来源或计算成本过高的装饰字段，**禁止加入 Stage 1 前端**。

### 约束 3：依赖隔离按 `ADR-001` Stage 0 实测落地
- 由 Stage 0 实测 `uv` 依赖求解结果决定：
  - 若无冲突（`ADR-001` 变体 A）：统一锁死单份依赖清单，Stage 2 各 Worker 严禁私自升级/降级核心锁版本；
  - 若存在冲突（`ADR-001` 变体 B 或 C）：明确拆分独立 `pyproject.toml` 与 `.venv`（按 Astral `uv` 官方建议，冲突包绝不强塞入同一个 `uv workspace`），各环境间仅通过 `contracts/schemas.json` 定义的 JSON/HTTP/文件产物通信。

## 3. Verification & Reversal Trigger
- **验证**：Gate 1 浏览器验收必须检查 Network 面板确认前端全部数据来自真实 HTTP API 请求（无静态 import fixture），且 `mode=real` 与 `mode=preview` 两种模式均 0 Console Error。
- **推翻触发条件**：若 Stage 2 发现某已冻结契约字段后端无法稳定采集，须通过 `orca orchestration ask` 报 Coordinator 发起契约变更评审，同步更新 `contracts/schemas.json` 与前端类型，禁止后端静默填 `null` 或假值。

## 4. Stage 0 证据与建议（2026-12-14 · codex）

- [三组依赖及四种拓扑](../stage0_adr001_benchmark.md) 均完成本机探针。建议与 ADR-001 同审 A，在 CPython 3.12 / macOS arm64 复用 [259 包组合环境清单](../../artifacts/stage0/unified-py312-macos.txt)。单测评测依赖时解析到了更旧的 DeepEval，不能用该组版本替代组合环境。该清单记录当前平台的完整解析结果，尚未批准为跨平台锁文件。
- [Draft 2020-12](../../contracts/schemas.json) 是唯一字段定义。执行 `python3 scripts/generate_contracts.py` 更新 [Pydantic](../../code_harness/contracts.py) 与 [TypeScript](../../contracts/eval.types.ts)，`--check` 校验同步。所有字段描述列明计划的 Stage 2 生产者，未实现生产管线。BatchSummary.repos 为仓库切换来源。TraceRecord 一行一条，GraphSubgraph 嵌在 Trace 中。Holdout 开发期间只暴露聚合，故事卡和示例 Trace 仅含 Dev。
- `mode=preview` 与 `is_contract_preview=true` 同时成立时所有 ID 都必须以 `FIXTURE_` 开头。真实载荷禁止此前缀。空态固定为 `{"status":"PENDING_RUN","mode":"real","is_contract_preview":false,"data":null}`。`pytest tests/test_contracts.py` 通过 12 项，覆盖样本、嵌套 ID、来源交叉污染、空态、故事引用与类型同步。Stage 1 再依签字后的拓扑实现 HTTP、预览响应头和水印。
