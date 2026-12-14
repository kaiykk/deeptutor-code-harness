# ADR-004：Code-GraphRAG 三层边抽取策略（应对动态语言与插件 DI 断链）

- **状态**：`ACCEPTED (Principles Frozen 2026-12-14; Gate 1/2 Verified)`（已随 v3 需求包冻结原则，Stage 2A 按此三层策略实现）
- **日期**：2026-12-14
- **关联闸门**：Stage 2A 启动前置门控

## 1. Context（真实代码智能痛点）
本项目首轮 2 个锚点仓具有高度动态性：
- `bytedance/deer-flow`（Dev）：Python LangGraph 动态节点注册（`add_node / add_edge`）、多子包配置与前后端跨界调用；
- `deepseek-ai/deepseek-harness`（Holdout）：TypeScript Cordis 全插件无特权内核（`ctx.plugin(...)`、`ctx.inject(...)`、`ctx.on('event')` 事件总线解耦）。

**客观工程事实**：纯 Tree-sitter 静态语法树无法解析动态依赖注入、运行时事件总线和无类型注释的动态方法分派；若假设“纯 AST 就能抽出完整调用图”，在插件化仓库上会退化为大量孤岛节点。

## 2. Decision（通用三层架构，严禁针对单仓硬编码）
采用**框架无关的通用三层图谱与补证机制**：

1. **L1 · 强确定性语法边（Tree-sitter 直接抽取，置信度 = 1.0）**
   - 节点：`File / Module / Class / Function / Interface / ConfigKey / DocSection`
   - 强边：`DEFINES`、`EXPORTS`、`IMPORTS`、`INHERITS`、`DIRECT_CALLS`、`DOC_MENTIONS`
   - 单文件解析异常自动降级为词法行分块并打标 `parse_degraded: true`，绝不中断整仓索引。
2. **L2 · 通用启发式补边（置信度 = 0.6–0.8，跨语言通用，绝不针对特定仓库写死规则）**
   - **Import 作用域消歧（Import-Scoped Resolution）**：解析 `obj.method()` 或跨文件调用时，优先基于当前文件的 `import / from ... import` 映射定位目标文件符号，显著减少同名函数误连；
   - **字符串注册 / 事件共现边（`REGISTRY_EVENT_LINK`）**：抽取形如注册/监听/配置读取调用中的字面量键（非泛用停用词字符串），将同一键的声明/注册点与触发/消费点建立带权弱边，打通插件总线与状态机节点之间的静态断链。
3. **L3 · DeepSearch 受限动态补证（Agentic Fallback）**
   - 当图谱扩展发现关键节点出度为 0 或证据不完整时，DeepSearch 路径允许执行受步数上限约束（默认最多 3 轮）的确定性工具补查：`grep_symbol(repo, pattern)` 与 `read_file_range(repo, path, start, end)`；
   - 图谱负责把搜索空间从全仓数千文件缩小到高相关候选子图，动态补证负责兜底静态分析覆盖不到的最后一跳，且全部工具调用记入 `TraceRecord`。

## 3. Alternatives Considered（被否决方案）
- **纯 LLM 全仓抽实体图谱（原版文档 GraphRAG 思路）**：Token 成本爆炸、实体幻觉严重、无法随 200 仓规模化。
- **引入全量语言服务器 LSP（Pyright / tsserver）**：精度最高，但为 200 个异构仓库安装各自完整依赖以跑通类型检查在批处理 Harness 下不可行（维护与环境失败率极高）。

## 4. Verification & Reversal Trigger
- **验证**：Stage 2A 单元测试需同时覆盖 Python 与 TypeScript 样例（含跨文件 `import` 消歧与字符串事件注册/消费弱边连通性），并记录 L1/L2/L3 各自召回贡献。
- **推翻触发条件**：若 L2 字符串共现边引入过高噪音（图谱边数膨胀导致子图召回精度下降），须在 Gate 2 调高字符串熵/最小频次过滤阈值或对 L2 边降权。
