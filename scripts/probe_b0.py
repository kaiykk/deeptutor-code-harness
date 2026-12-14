"""Tiny upstream KB probe. Only the local embedding transport is supplied here."""
import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import time

from stage0_embedding import CACHE, load, prepare

MODEL = "BAAI/bge-m3"


async def probe(root, port):
    from deeptutor.knowledge.initializer import initialize_knowledge_base
    from deeptutor.services.embedding.config import EmbeddingConfig, embedding_config_scope
    from deeptutor.services.rag.service import RAGService
    from deeptutor.utils.file_types import FileTypeRouter

    url = f"http://127.0.0.1:{port}/v1"
    config = EmbeddingConfig(model=MODEL, dim=1024, api_key="", provider_mode="local",
                             base_url=url, effective_url=url + "/embeddings")
    docs = root / "code"
    docs.mkdir()
    (docs / "double.py").write_text("def double(x): return x * 2\n")
    (docs / "square.ts").write_text("export const square = (n: number) => n * n;\n")
    files = FileTypeRouter.collect_supported_files(docs, recursive=True)
    base = str(root / "kb")
    with embedding_config_scope(config):
        start = time.monotonic()
        ok = await initialize_knowledge_base("micro", list(map(str, files)), base_dir=base)
        elapsed = time.monotonic() - start
        result = await RAGService(kb_base_dir=base).search("What does double(x) return?", "micro")
    if not ok or "x * 2" not in result["content"] or len(files) != 2:
        raise RuntimeError("KB probe failed")
    print(json.dumps(dict(files=len(files), ingestion_s=round(elapsed, 3),
                          provider=result["provider"], hits=[s["title"] for s in result["sources"]],
                          evidence=result["content"], generation="PENDING_USER_LOCAL_ENV_KEY")))


def main():
    embed = load(MODEL, prepare(MODEL))

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            texts = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["input"]
            vectors = embed([texts] if isinstance(texts, str) else texts)
            payload = json.dumps({"data": [{"embedding": v.tolist(), "index": i}
                                           for i, v in enumerate(vectors)]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with TemporaryDirectory(dir=CACHE) as tmp, HTTPServer(("127.0.0.1", 0), Handler) as server:
        os.environ.update(HOME=tmp, DEEPTUTOR_HOME=tmp)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            asyncio.run(probe(Path(tmp), server.server_port))
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
