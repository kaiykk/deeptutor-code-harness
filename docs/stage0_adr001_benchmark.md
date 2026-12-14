# ADR-001 · 四种 Web 集成拓扑实测

2026-12-14 · codex · LOCALLY_VERIFIED · Gate 0 待审。**建议 A，保留 C 作为隔离退路。** 依据是 ADR-001 预先约定的决策树。合并环境能安装并挂载，原版代理能传递 35 秒响应。此建议不代表真实索引或推理负载已经通过。

## 1 · 依赖求解

macOS arm64，CPython 3.12.13，uv 0.11.8，Node 25.9.0，npm 11.12.1，Next 16.4.5，Caddy 2.11.9。上游版本见 [集成地图](INTEGRATION_MAP.md)。三次从同一个空环境运行，使用源代码完整依赖清单。以下保留原始输出片段。[完整命令及逐包输出](../artifacts/stage0/adr001_solver.txt) 含所有版本。

```sh
mkdir -p .cache/s0/home
cd .cache/s0
uv venv --python 3.12 base
uv pip install -p base/bin/python --dry-run -r ../../upstream/deeptutor/requirements/full.txt tree-sitter fastembed
# Resolved 199 packages in 6.36s
# Would download 123 packages
# Would install 199 packages
uv pip install -p base/bin/python --dry-run -r ../../upstream/deeptutor/requirements/full.txt ragas deepeval
# Resolved 252 packages in 9.51s
# Would download 135 packages
# Would install 252 packages
uv pip install -p base/bin/python --dry-run -r ../../upstream/deeptutor/requirements/full.txt tree-sitter fastembed ragas deepeval
# Resolved 259 packages in 2.45s
# Would download 126 packages
# Would install 259 packages
```

三个退出码均为 0，无不可解冲突。第二次选取 deepeval 2.9.3，第三次选取 4.3.7。两者均选取 ragas 0.4.4。组合解包含 tree-sitter 0.27.0、fastembed 0.9.1 和 onnxruntime 1.32.0。只在组合解与独立 Worker 上检查过新版评测导入。BGE-M3 使用 ONNX Runtime 直载，FastEmbed 用于小模型。权重不属于求解器输入。

## 2 · 侵入范围

固定同一个入口前缀 `/api/code-harness` 做无业务探针。下面只计上游目录内的变更，不计项目外层启动器、探针、依赖清单及 Caddyfile。每个方案都实际启动原版应用。A/C 的组合入口先导入原版 app，因此可以不改原文件，若坚持用原版入口直接注册则另列。第二列是实测，最后两列是按同一挂载点推导的最小接入数，未实现业务接口或检索器。

| 方案 | 实测改旧 / 新增 | 在原启动入口内注册只读接口 | 接入自定义检索的增量 |
|---|---|---|---|
| A | 0 / 0 | 外层启动器 0，内联则改 1 个 `deeptutor/api/main.py` 调 app.mount | 同一子应用追加端点，0 |
| B | 1 / 1 | 改 `web/proxy.ts` 的 matcher，增 `web/app/api/code-harness/probe/route.ts`。后端 0 | 同一 BFF 改为通配路由时无需再改旧文件，Sidecar 独立提供服务 |
| C | 0 / 0 | 外层启动器 0，内联则改 1 个 `deeptutor/api/main.py` 调 include_router | 读离线结果 0，在线桥接需另测 IPC |
| D | 0 / 0 | 外置 Caddy 分流，0 | 复用独立服务，0 |

B 的首次探针放在 /api 之外可直接走 Route Handler；统一到 /api 后需避开原有转发。脚本只在临时副本插入例外，finally 恢复并移除新增路由，已用 cmp 确认。A 的挂载子应用必须显式绑定鉴权依赖。四组均未替换原生知识库检索器。

## 3 · 35 秒延迟、推流与启停

[逐行 HTTP 与进程输出](../artifacts/stage0/adr001_http.txt) 对应以下第二轮同路由复测。HTTP 客户端同时发两条 GET，第一条等 35 秒发送唯一事件，第二条立即发 begin，35 秒后发 end。时间为客户端逐行读到完整事件的秒数，四组共八次均 HTTP 200。A/C 经过上游 `web/proxy.ts`，上游 `web/next.config.js` 显式设置 `proxyTimeout: 30 * 60 * 1000`。B 透传 fetch 返回的 ReadableStream。D 经 Caddy，flush_interval 为 -1。

| 方案 | 延迟首条 s | SSE 首条 → 末条 s | 常驻服务 / 采样进程 | 启动 s | RSS MiB | 退出 s | 遗留端口 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 原版 | — | — | 2 / 4 | 1.968 | 1298.4 | 0.184 | 0 |
| A | 35.018 | 0.015 → 35.021 | 2 / 4 | 3.564 | 1497.4 | 0.131 | 0 |
| B | 35.102 | 0.101 → 35.104 | 3 / 6 | 3.293 | 1554.2 | 0.186 | 0 |
| C | 35.011 | 0.005 → 35.008 | 2 / 5 | 3.284 | 1642.5 | 0.129 | 0 |
| D | 35.023 | 0.022 → 35.023 | 4 / 7 | 3.323 | 1733.1 | 0.168 | 0 |

- 启动计至 /health、/、/chat 完成，复用编译与文件缓存。首轮原版耗时 18.028 秒，A 首轮含重依赖导入耗时 61.824 秒。C 的短进程单独导入四个包、落 JSON 再退出，首轮 42.425 秒，复测 1.765 秒，读回 `[200, '{"imports":4}']`。未测模型驻留或实际任务吞吐。A 建议按需导入，避免阻塞首次就绪。
- 进程数和 RSS 是响应结束后 psutil 递归统计子进程的瞬时总和，含 Next 子进程，可能重复计算共享页。各组串行、缓存与内存压力不同，不能据此作性能排序。A 启动时导入重库，B/D 的 Sidecar 只做 HTTP，C 采样时短进程已退出。
- 每组均由一条命令托管，按启动逆序发 SIGTERM。Uvicorn 父进程退出码 -15，Node 和 Caddy 为 0。无超时强杀或遗留监听。未覆盖生产反代、浏览器断线恢复、长时间空闲或模型崩溃。

## 4 · 复跑

接上面的空环境步骤，在 `.cache/s0` 中执行。使用空的 source 目录，避免混入历史用户设置。Caddy 只用于 D，实测使用其 macOS arm64 官方下载版。复验相同版本可将 2.11.9 的可执行文件置于该目录。

```sh
cp -R ../../upstream/deeptutor source
uv pip install -p base/bin/python -r source/requirements/full.txt
uv venv --python 3.12 unified
uv pip install -p unified/bin/python -r source/requirements/full.txt tree-sitter fastembed ragas deepeval
uv pip check -p unified/bin/python
# Checked 259 packages in 2ms
# All installed packages are compatible
uv venv --python 3.12 worker
uv pip install -p worker/bin/python fastembed ragas deepeval pytest jsonschema uvicorn fastapi tree-sitter psutil
(cd source/web && npm ci --no-audit --no-fund && node ./scripts/copy-pdfjs-assets.mjs)
cd ../..
.cache/s0/worker/bin/python scripts/probe_adr001.py base A B C D
```

可只传单个字母运行。复现 A 的确切版本可在空环境安装 [本机组合版本清单](../artifacts/stage0/unified-py312-macos.txt)。各组占用本机 18701 后端、18702 Next，B/D 另用 18703，D 另用 18704。脚本只提供临时探针，未实现 Stage 1 API。
