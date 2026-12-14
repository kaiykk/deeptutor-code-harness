# ADR 索引与门控规则（Architecture Decision Records）

> **治理原则**：凡涉及**高影响、高返工成本或不可逆**的架构与评测决策，必须先落盘 ADR 并经过 **`PROPOSED → ACCEPTED`** 门控审批后，才允许 Codex 按此编写实现代码。若后续实测触发某份 ADR 的“推翻条件”，必须通过 `orca orchestration ask` 暂停并新增 `SUPERSEDED` 替代 ADR，严禁私自绕过。

## ADR 门控清单

| ADR 编号 | 决策主题 | 当前状态 | 绑定的解锁闸门 | 核心决定 / 待实测项 |
|---|---|---|---|---|
| [ADR-001](./ADR-001-web-only-and-deeptutor-integration-topology.md) | 纯 Web 应用边界与 DeepTutor 集成拓扑（4 变体实测对比） | `ACCEPTED` | **Gate 0 已签字** | 纯 Web 形态锁定；采纳 **变体 A（外层 `FastAPI app.mount`，0 改上游旧文件 + 按需懒导入）**，保留变体 C 作隔离退路 |
| [ADR-002](./ADR-002-eval-independence-and-small-sample-gating.md) | 评测集独立性、防出题自证陷阱与小样本统计门控 | `ACCEPTED (Principles)` | **已随冻结生效 + Gate 2 校验** | 真实 Issues/Docs 独立出题、Holdout 物理盲锁、AST 合成仅限 Phase 2、连续细粒度复合主分 + `temp=0` + 3 次重复方差 + 修正小样本门控公式 |
| [ADR-003](./ADR-003-llm-local-embedding-and-eval-compat.md) | 模型、本地开源 Embedding 与 RAGAS/DeepEval 兼容验证 | `ACCEPTED` | **Gate 0 已签字** | v1 统一 `DeepSeek API` + 本地 `BAAI/bge-m3` ONNX；1 样本在线冒烟 `PASSED`（RAGAS `0.6824` / DeepEval `1.0`） |
| [ADR-004](./ADR-004-code-graphrag-three-layer-edges.md) | Code-GraphRAG 三层边抽取策略（应对动态语言/插件 DI） | `ACCEPTED (Principles)` | **已随冻结生效 + Stage 2A 实现** | L1 强 AST 语法边 + L2 通用导入消歧与事件/注册键弱边 + L3 受限动态补证 |
| [ADR-005](./ADR-005-b0-fair-baseline-protocol.md) | B0 原版 DeepTutor 公平基线对齐协议 | `ACCEPTED` | **Gate 0 已签字** | 实勘确认原版已原生支持 `.py/.ts` 与 LlamaIndex 512/50 + Vector/BM25 RRF；严禁稻草人基线，校准 B1 归因口径 |
| [ADR-006](./ADR-006-dependency-isolation-and-minimal-contract.md) | 依赖隔离落地与 Stage 1 最小完备真实 HTTP 契约 | `ACCEPTED` | **Gate 0 已签字 · Gate 1 复核** | 变体 A 统一 259 包清单零冲突；`contracts/schemas.json` 唯一真源 12/12 单测通过；Stage 1 强制走真实薄 HTTP API |
