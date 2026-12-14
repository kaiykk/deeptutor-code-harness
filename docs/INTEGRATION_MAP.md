# Stage 0 · DeepTutor Web 接入实勘

2026-12-14 · codex · LOCALLY_VERIFIED。只验证 Web 启动、源码入口和微型检索。Gate 0 尚未签字。

## 快照与复现

[HKUDS/DeepTutor](https://github.com/HKUDS/DeepTutor/tree/1961fbe95a16f03c9e0b79834c4b9344454e42a0) 1.7.7，commit_sha `1961fbe95a16f03c9e0b79834c4b9344454e42a0`。在本工作树用 `git clone --depth=1 https://github.com/HKUDS/DeepTutor.git upstream/deeptutor` 获取，核对 HEAD 后把临时克隆移至忽略区，用 `git checkout-index` 从其索引导出 5,991 个普通文件至 `upstream/deeptutor/`。排除桌面应用目录与上游环境模板，保留其他已跟踪文件和署名。逐条比对导出文件模式、blob SHA 和路径，差异为零。无嵌套仓库或 gitlink。其余上游材料仅随附，不参与构建。

下表所有源码路径相对 `upstream/deeptutor/`。第三列说明实测或源码行为。运行时文件在临时副本生成，不修改快照。

| 路径 | 符号或字面量 | 用途 |
|---|---|---|
| LICENSE | Apache License | Apache-2.0 许可 |
| CITATION.cff | DeepTutor | 上游引用信息 |
| CONTRIBUTORS.md | Contributors | 贡献者署名 |
| THIRD_PARTY_NOTICES.md | Third | 第三方声明 |
| deeptutor/__version__.py | __version__ | 1.7.7 |
| web/package.json | next | 安装得到 Next.js 16.4.5，App Router |
| web/next.config.js | redirects, NEXT_PUBLIC_API_BASE, BACKEND_PORT, proxyTimeout | 根路径临时重定向，公开基址可覆盖，代理超时设为 1,800,000 ms |
| web/app/(workspace)/layout.tsx | WorkspaceLayout | 工作区布局 |
| web/app/(workspace)/page.tsx | WorkspaceRootPage | 根路由回退到 /chat |
| web/app/(workspace)/chat/page.tsx | ChatPage, ChatWorkspace | /chat 首屏 |
| web/components/sidebar/ResourcesNavigation.tsx | ResourcesNavigation, Shelf | 侧栏按组生成导航 |
| web/components/space/dashboard-groups.ts | DASHBOARD_GROUPS, visibleGroups | 包含 /knowledge-bases，按能力过滤 |
| web/shared/api/client.ts | apiUrl, apiFetch, wsUrl | 浏览器 HTTP / WS 调用 |
| web/lib/workspace-scope.ts | scopedUrl | 为相对路径附加工作区作用域 |
| web/lib/backend-runtime-config.ts | resolveBackendApiBase, DEFAULT_BACKEND_API_BASE | 依次取 DEEPTUTOR_API_BASE_URL、数字端口、公开基址与本机 8001 |
| web/proxy.ts | proxy, isBackendPath, matcher, NextResponse.rewrite | /api 和 /ws 通常先改写到后端，知识库上传等例外 |
| web/app/api/knowledge-bases/route.ts | GET, POST | 直通上传 Route Handler |
| web/lib/streaming-upload-proxy.ts | forwardBackendUpload | 流式转发上传 |
| deeptutor/api/run_server.py | main, get_backend_port | 官方启动入口 |
| deeptutor/services/setup/init.py | get_backend_port, get_frontend_port | 从运行设置取端口，后端回退到 8001 |
| deeptutor/api/main.py | app, FastAPI, lifespan, health_live, health_ready | ASGI 应用，/health 与 /health/ready 校验就绪和协调器，/health/live 仅检测存活 |
| deeptutor/api/main.py | WorkspaceActivityMiddleware, json_error_boundary, install_security_guard, selective_access_log, _build_cors_settings, CORSMiddleware | 工作区、异常、可选防护、日志与跨域。未开启认证时允许 HTTP(S) 来源匹配，启用认证时要求显式来源 |
| deeptutor/api/module_routes.py | mount_module_routes | 根据已启用模块清单装配依赖与路由策略 |
| deeptutor/api/router_loader.py | RouterLoader, include, include_router | 注册到主应用 |
| deeptutor/api/routers/auth.py | require_auth, require_admin, require_learning_surface | 按路由施加权限，独立挂载需单独绑定 |
| deeptutor/modules/manifests/knowledge.json | learning, /api | 知识库 REST 前缀与学习权限 |
| deeptutor/api/routers/knowledge.py | create_knowledge_base, _create_knowledge_base_owned, upload_files | POST /api/knowledge-bases 接收 files 与 rel_paths，交后台建库 |
| deeptutor_cli/kb.py | _collect_documents, kb_create, kb_search | 递归选取支持文件，原生 CLI 建库及检索 |
| deeptutor/utils/file_types.py | FileTypeRouter, TEXT_EXTENSIONS, accepted_upload_extensions, collect_supported_files | 上传白名单与目录枚举分开处理 |
| deeptutor/knowledge/initializer.py | initialize_knowledge_base, KnowledgeBaseInitializer, copy_documents, process_documents | CLI 按 basename 暂存，同名可重命名，需保留原路径映射 |
| deeptutor/services/rag/service.py | RAGService, initialize, search | 按 KB 绑定派发到管线 |
| deeptutor/services/rag/factory.py | DEFAULT_PROVIDER, get_pipeline | 默认 llamaindex |
| deeptutor/services/rag/pipelines/llamaindex/pipeline.py | LlamaIndexPipeline, initialize, search, _nodes_to_result | 入库和查询。返回的 answer 是片段拼接，不能作为生成回答计分 |
| deeptutor/services/rag/pipelines/llamaindex/document_loader.py | LlamaIndexDocumentLoader, load | 加载文本和可解析文档 |
| deeptutor/services/rag/pipelines/llamaindex/config.py | chunk_geometry, default_top_k, retrieval_config_from_settings, vector_index_config_from_settings | 本机空白设置读取 512/50、5、hybrid、flat |
| deeptutor/services/rag/pipelines/llamaindex/ingestion.py | create_index_from_documents, documents_to_nodes, build_ingestion_pipeline, build_sentence_splitter, SentenceSplitter | 文本先切句分块，再嵌入、持久化 |
| deeptutor/services/rag/pipelines/llamaindex/embedding_adapter.py | configure_llamaindex_settings, CustomEmbedding, current_embedding | 将原版嵌入客户端绑定到 LlamaIndex |
| deeptutor/services/embedding/config.py | EmbeddingConfig, embedding_config_scope | 为单次操作指定本地模型端点 |
| deeptutor/services/embedding/client.py | EmbeddingClient, embed | 委派给提供方适配器 |
| deeptutor/services/embedding/adapters/openai_compatible.py | OpenAICompatibleEmbeddingAdapter, embed | 本机 HTTP 嵌入传输 |
| deeptutor/services/rag/pipelines/llamaindex/vector_store.py | storage_context_for_nodes, new_faiss_storage_context | 可用且维度一致时使用 FAISS，条件不满足则回退 |
| deeptutor/services/rag/pipelines/llamaindex/storage.py | retrieve_nodes | 加载索引并转交检索器 |
| deeptutor/services/rag/pipelines/llamaindex/retrievers.py | retrieve_nodes, build_retriever, QueryFusionRetriever, RECIPROCAL_RANK | 向量与 BM25 各请求 2×K，单查询倒数排名融合。BM25 不可用时警告后仅走向量 |
| deeptutor/tools/rag_tool.py | rag_search | 知识库检索工具 |
| deeptutor_cli/main.py | run_capability, DeepTutorApp | 用 chat 和 --kb 进入原版生成流程 |

## 启动记录

Apple Silicon，macOS arm64，Python 3.12.13，uv 0.11.8，Node v25.9.0，npm 11.12.1。上游建议 Node 22。实测 npm ci 成功，nanoevents 和 nanoid 对 Node 25 发出引擎警告。未做生产构建。以下从项目根在空的探针目录复现，先按 [探针报告](stage0_adr001_benchmark.md) 准备环境。首次运行在浅克隆的 Web 目录执行 npm ci 后将依赖目录移给同版快照副本，复跑可直接在副本安装。

```sh
(cd .cache/s0/source/web && npm ci --no-audit --no-fund && node ./scripts/copy-pdfjs-assets.mjs)
.cache/s0/worker/bin/python scripts/probe_adr001.py base
```

脚本隔离 HOME 与 DEEPTUTOR_HOME，后端从副本根目录启动 `../base/bin/python -m uvicorn deeptutor.api.main:app --host 127.0.0.1 --port 18701`，前端从其 Web 目录启动 `BACKEND_PORT=18701 DEEPTUTOR_API_BASE_URL=http://127.0.0.1:18701 node scripts/dev.mjs -H 127.0.0.1 -p 18702`。Python HTTPConnection 发出 GET。第二轮原版输出如下，末列数字为响应体字节数。

```text
18701 /health [200, '{"status":"ready"}']
18702 / [307, '/chat']
18702 /chat [200, 26887]
boot_s 1.968
services 2 processes 4 rss_MiB 1298.4
stop_s 0.184 exit [-15, 0] ports_left []
```

本地运行设置未配置活跃 LLM，启动有明确警告。健康检查只说明服务可用。微型代码库检索命令及生成边界见 [ADR-005](adr/ADR-005-b0-fair-baseline-protocol.md)。本项目根环境模板供 Harness 使用，上游使用自身的模型目录与运行设置。
