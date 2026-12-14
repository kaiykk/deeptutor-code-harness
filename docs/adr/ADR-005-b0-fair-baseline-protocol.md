# ADR-005：B0 原版 DeepTutor 公平基线对齐协议

- **状态**：`ACCEPTED (Gate 0 Signed Off 2026-12-14 · 原版 LlamaIndex 512/50 + Vector/BM25 RRF 入口与公平口径已实勘锁定)`
- **日期**：2026-12-14
- **关联闸门**：Gate 0（确保后续 B0 对比绝对公平可辩护）

## 1. Context（防“稻草人假基线”风险）
面试官看消融实验最常追问的一句话是：“你的 B0 原版基线是不是自己随便写了个极弱脚本糊弄出来的？”  
原版 `HKUDS/DeepTutor` 默认面向 PDF/Markdown 教材与学习文档。若其默认文件导入器不支持直接吞吐包含大量 `.py / .ts / .tsx` 的代码仓库目录，必须提前定死**公平、透明、最小改动的 B0 接入口径**。

## 2. Decision（公平基线四条规则）
1. **严禁自造稻草人 B0**：B0 必须直接调用 `HKUDS/DeepTutor` 上游原装的知识库入库、默认分块器、默认检索器与默认问答链路（仅统一切换至本项目的 `DeepSeek API` 与 `ADR-003` 选定的同一本地 Embedding，确保与 B1/B2/B3 同模型、同 Embedding 控变量）。
2. **最小无损代码透传（仅当原版拒收代码后缀时启用）**：
   - Stage 0 实勘原版知识库支持的文件类型清单；
   - 若原版原生支持 `.py/.ts` → 直接原样入库；
   - 若原版仅支持 `.md/.txt` → 仅做**零语义改写的纯文件封装**（如将代码文件原文包装为带文件路径头的 `.md` 文本块）送入原版默认分块与检索管线，并在实验报告中明确披露此适配步骤。
3. **如实记录原版局限作为证据**：记录原版入库过程中的真实跳过文件数、超时/截断情况与入库耗时，不人为破坏、也不偷偷替原版加代码图谱优化。
4. **同分母统一裁判**：B0 与 B1/B2/B3 使用完全相同的 30 题黄金评测集、完全相同的提示词输出格式要求（要求尽量附带文件路径与行号引用）以及完全相同的确定性校验器 + RAGAS + DeepEval 裁判。

## 3. Stage 0 入口与证据（2026-12-14 · codex）

固定 DeepTutor `1961fbe95a16f03c9e0b79834c4b9344454e42a0`。精确文件和符号在[集成地图](../INTEGRATION_MAP.md)，[后缀清单及配置](../../artifacts/stage0/adr005_defaults.json) 来自空白运行设置下的原版 FileTypeRouter 和 LlamaIndex 配置函数。

1. **真实入口**。Web POST `/api/knowledge-bases` 支持 `files` 和 `rel_paths`。CLI `kb create` 调 `initialize_knowledge_base`，经 `KnowledgeBaseInitializer.process_documents`、`RAGService.initialize` 到 `LlamaIndexPipeline.initialize`。默认提供方是 llamaindex。CLI 按文件名暂存，同名可能改名。正式评测优先用 Web 原生相对路径传参，并记录从原始路径到入库路径的映射，校验路径可回溯，不私自改写文档内容。
2. **后缀**。`accepted_upload_extensions()` 在本机返回 110 项，`get_supported_extensions()` 返回目录枚举候选 309 项，仅表示被识别，具体解析仍依赖当前解析器。`.py .ts .tsx .js .jsx .go .rs .md .txt` 原生支持，原文直接入库。B0–B3 用同一已过滤快照，先排除凭据、配置密钥、构建产物、二进制和超限文件，禁止直接把未筛查的仓库根交给递归收集器。
3. **默认检索**。SentenceSplitter 使用 512 token 块长、50 重叠。CustomEmbedding 走原版 EmbeddingClient。FAISS 默认 flat，条件不满足时使用 SimpleVectorStore。`RAGService.search` 调原版检索，K=5，向量和 BM25 各 2×K，单查询 RRF，默认无重排模型。缺 BM25 时会回退，需记录并排查。原版已是混合检索，B1 对 B0 的差异不能归因于首次加入 BM25。
4. **微型目录实测**。项目根运行 `env -i PATH="$PATH" PYTHONPATH="$PWD/.cache/s0/source" .cache/s0/unified/bin/python scripts/probe_b0.py`。临时本地 HTTP 只提供真实 M3 的向量传输，不替换原版索引、分块或检索器。两个文件直接入库，13.133 秒，查询 `What does double(x) return?` 先后命中 `double.py`、`square.ts`，返回 `return x * 2`。两节点场景原版将 BM25 候选数收缩到实际节点数。[原始检索输出](../../artifacts/stage0/adr005_retrieval.json)。`_nodes_to_result` 的 answer 只是证据拼接。**原版生成回答尚待 DeepSeek 本地配置，未认定为问答通过。**
5. **后续无头复跑**。下列为原生 CLI 调用协议，需先在隔离的 DeepTutor 运行设置中绑定同款本地 Embedding 和 DeepSeek，确认统一采样参数。项目根模板不会自动配置上游。命令从快照根目录执行，`CLEAN_INPUT` 必须已按统一条件过滤并保证可逆路径映射。`PROMPTS` 是之后由授权流程提供的逐行统一提示，仅限 Dev，Holdout 仅在盲锁门控内调用。Stage 0 未执行批量评测。

```sh
python -m deeptutor_cli kb create "$KB" --docs-dir "$CLEAN_INPUT"
python -m deeptutor_cli kb search "$KB" "What does double(x) return?" --format json
while IFS= read -r prompt; do
  python -m deeptutor_cli run chat "$prompt" --kb "$KB" --format json
done < "$PROMPTS"
```

正式计分使用原生 chat，逐题独立会话，统一模型、题目、提示格式、重复次数、费用口径与外部裁判。报告接受数、跳过数、重名映射、超时、截断、耗时、检索降级和工具调用。缺少原生回答或引用时按实际情况判分，不用检索文本冒充回答。

## 4. Verification & Reversal Trigger
- **验证**：Stage 0 产出 `docs/INTEGRATION_MAP.md` 后回填上述 3 项，并验证原版对 1 个微型代码目录可成功建库与回答 1 题。
- **推翻触发条件**：若原版 DeepTutor 知识库完全无法在合理时间内索引 100MB 级代码仓（如 OOM 或硬编码上限阻断），须如实记录失败证据作为原版能力边界，并在新 ADR 中确立公平的“原版默认 LightRAG/文档分块管线（限制单仓标准过滤目录）”作为 B0。
- **Gate 0 补充备注**：鉴于原版已是 Vector + BM25 RRF 混合检索，后续 `B1` 消融归因必须聚焦于“代码感知分块与精确符号匹配（无图谱无路由）”，严禁误称为“首次引入 BM25”；原版 B0 1 题真实生成验证随 Stage 2C 评测管线联调闭环。
