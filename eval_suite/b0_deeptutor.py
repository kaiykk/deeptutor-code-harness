"""ADR-005: native LlamaIndex (512/50, vector + BM25 RRF) and CLI chat.

B1 isolates code-aware chunks and precise symbol matching. B0 already uses BM25.
"""

from contextlib import contextmanager, nullcontext
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic

from code_harness.contracts import Usage
from code_harness.embeddings import LocalMultilingualEmbedder
from .datasets.validate_dataset import Evidence, ROOT
from .runner import Answer


def parse_events(output):
    answer, tools = None, []
    for line in output.splitlines():
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        metadata = event.get("metadata") or {}
        if event.get("type") == "error":
            raise RuntimeError("native chat reported an error")
        tool = metadata.get("tool") or metadata.get("tool_name")
        if event.get("type") == "tool_call" and tool:
            tools.append(tool)
        if event.get("type") == "result":
            answer = metadata.get("response")
    if not answer or not answer.strip():
        raise RuntimeError("native chat missing final response")
    return answer, tuple(tools)


def parse_claims(text):
    claims, malformed = [], 0
    for match in re.finditer(r"([\w./-]+\.[\w]+):L?(\d+)(?:-L?(\d+))?(?:#([\w.$-]+))?", text):
        path, start, end, symbol = match.groups()
        try:
            if not symbol:
                raise ValueError("missing symbol")
            claims.append(
                Evidence(
                    file_path=path,
                    start_line=int(start),
                    end_line=int(end or start),
                    symbol=symbol.rstrip("."),
                )
            )
        except ValueError:
            malformed += 1
    return tuple(claims), malformed


def supported_path(name):
    rel = Path(name)
    parts = {p.lower() for p in rel.parts}
    return not (
        rel.is_absolute()
        or ".." in parts
        or name != rel.as_posix()
        or any(p.startswith(".") for p in parts)
        or parts & {"config", "dist", "build", "node_modules", "target", "vendor", "__pycache__"}
        or re.search(r"secret|credential|private[_-]?key|password|cookie|token", name, re.I)
        or rel.suffix.lower()
        not in {
            ".ts",
            ".tsx",
            ".py",
            ".js",
            ".jsx",
            ".md",
            ".txt",
            ".go",
            ".rs",
            ".json",
            ".yaml",
            ".yml",
            ".toml",
        }
    )


def stage_snapshot(root, files, raw):
    """Only accept the caller's pre-filtered manifest. Never recurse a checkout."""
    admitted = set()
    for name in files:
        rel = Path(name)
        if not supported_path(name):
            raise ValueError("expected a filtered snapshot")
        source = root / rel
        if (
            source.resolve() != source
            or not source.is_file()
            or source.stat().st_size > 256 * 1024
            or b"\0" in source.read_bytes()
        ):
            raise ValueError("unsafe snapshot entry")
        dest = raw / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        admitted.add(name)
    if not admitted:
        raise ValueError("empty snapshot")
    return admitted


class IncompleteNativeTurn(RuntimeError):
    """A blocked operation is a failure. Preserve paid output for Dev diagnostics."""

    def __init__(self, answer, blocked):
        super().__init__("native tool request blocked, incomplete turn")
        self.answer = answer
        self.blocked = blocked


class NativeB0:
    def __init__(self, home, url, sampling, price, timeout, python, max_rounds=1, *, embedder=None):
        if type(max_rounds) is not int or not 1 <= max_rounds <= 3:
            raise ValueError("invalid native round limit")
        self.embedder = embedder or LocalMultilingualEmbedder()
        self.max_rounds = max_rounds
        self.home, self.url, self.sampling = home, url, sampling
        self.price, self.timeout, self.python = price, timeout, python
        self.meter = []
        self.costs = []
        self.audit = dict(
            timeouts=0,
            truncated_seeds=0,
            truncated_generations=0,
            tool_calls=0,
            blocked_tool_calls=0,
            bm25_fallback=False,
            retrieval_calls=0,
        )

    def _invoke(self, operation, **kwargs):
        payload = dict(
            operation=operation,
            url=self.url,
            kb="phase1a",
            model=self.sampling.model,
            embedding_model=self.embedder.model_id,
            embedding_dim=self.embedder.dim,
            **kwargs,
        )
        env = dict(
            PATH=os.environ["PATH"],
            PYTHONPATH=str(ROOT / "upstream/deeptutor"),
            DEEPTUTOR_HOME=str(self.home),
            HOME=str(self.home),
            PYTHON_DOTENV_DISABLED="1",
            NO_COLOR="1",
            HF_HUB_OFFLINE="1",
            NO_PROXY="127.0.0.1,localhost",
        )
        try:
            proc = subprocess.run(
                [self.python, str(Path(__file__).with_name("_native.py"))],
                cwd=self.home,
                env=env,
                text=True,
                input=json.dumps(payload),
                capture_output=True,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            self.audit["timeouts"] += 1
            raise TimeoutError("native DeepTutor timeout") from None
        if "vector-only" in proc.stderr:
            self.audit["bm25_fallback"] = True
        if proc.returncode or "NATIVE_RESULT=" not in proc.stdout:
            raise RuntimeError(f"native {operation} failed (exit {proc.returncode})")
        return json.loads(proc.stdout.rsplit("NATIVE_RESULT=", 1)[1])

    def ingest(self, root, files):
        raw = self.home / "data/knowledge_bases/phase1a/raw"
        admitted = stage_snapshot(root.resolve(), files, raw)
        start = monotonic()
        result = self._invoke("ingest")
        loaded = set(result["loaded"])
        self.audit.update(
            ingestion_s=monotonic() - start,
            submitted=len(admitted),
            loaded=len(loaded),
            skipped=sorted(admitted - loaded),
            bm25_available=result["bm25_available"],
            path_mapping="identity",
        )
        if not result["bm25_available"]:
            self.audit["bm25_fallback"] = True
        if not loaded or not loaded <= admitted:
            raise RuntimeError("unverifiable native ingestion")

    def __call__(self, request):
        if request.sampling != self.sampling:
            raise ValueError("B0 sampling drift")
        self.meter.clear()
        (self.home / "retrieved").unlink(missing_ok=True)
        start = monotonic()
        self.costs.clear()
        result = self._invoke("chat", prompt=request.prompt, max_rounds=self.max_rounds)
        elapsed = (monotonic() - start) * 1000
        self.audit["blocked_tool_calls"] += result.get("blocked_tool_calls", 0)
        text, tools = parse_events(result["events"])
        if not self.meter or any(
            type(u.prompt_tokens) is not int or type(u.completion_tokens) is not int
            for u in self.meter
        ):
            raise RuntimeError("missing DeepSeek usage")
        usage = Usage(
            step="native_chat",
            prompt_tokens=sum(u.prompt_tokens for u in self.meter),
            completion_tokens=sum(u.completion_tokens for u in self.meter),
            cost_usd=sum(self.costs),
            latency_ms=elapsed,
        )
        self.audit["tool_calls"] += len(tools)
        self.audit["retrieval_calls"] += len(result["hits"])
        retrieved = []
        for i, hits in enumerate(result["hits"]):
            # Track the upstream KB seed cap, not the 200-character UI preview.
            remaining = 4000 if i == 0 else None
            for path, content in hits:
                if remaining is not None:
                    if len(content) > remaining:
                        self.audit["truncated_seeds"] += 1
                        if remaining > 0:
                            retrieved.append((path, content[:remaining]))
                        break
                    remaining -= len(content) + 2
                retrieved.append((path, content))
        claims, malformed = parse_claims(text)
        answer = Answer(
            text=text,
            abstained=text.strip().startswith("ABSTAIN"),
            route_type="FAST_SINGLE_HOP",
            claims=claims,
            malformed_citations=malformed,
            usage=[usage],
            tools=tools,
            contexts=tuple(t for _, t in retrieved),
            retrieved=tuple(retrieved),
        )
        if self.max_rounds > 1 and result.get("blocked_tool_calls"):
            raise IncompleteNativeTurn(answer, result["blocked_tool_calls"])
        return answer


@contextmanager
def native_b0(
    snapshot,
    files,
    sampling,
    client,
    onnx_dir,
    price,
    *,
    timeout=1800,
    python=sys.executable,
    home=None,
    embedder=None,
    max_rounds=1,
):
    """Serve only provider transport. CLI processes receive no credentials or shared home."""

    if str(client.base_url).rstrip("/") not in {
        "https://api.deepseek.com",
        "https://api.deepseek.com/v1",
    }:
        raise ValueError("unexpected B0 provider")
    embedder = embedder or LocalMultilingualEmbedder(onnx_dir)

    class Transport(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            try:
                self._serve()
            except Exception:
                # Do not let provider errors reach HTTPServer's traceback logger.
                self.send_error(502, "provider unavailable")

        def _serve(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/v1/embeddings":
                inputs = body["input"]
                vectors = embedder.embed([inputs] if isinstance(inputs, str) else inputs)
                data = [{"embedding": v.tolist(), "index": i} for i, v in enumerate(vectors)]
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"data": data}).encode())
            elif self.path == "/v1/chat/completions":
                marker = backend.home / "retrieved"
                if not marker.is_file() or len(backend.meter) >= backend.max_rounds:
                    raise RuntimeError("refuse ungrounded native dispatch")
                # A retry or a UI request cannot reuse an earlier search result.
                marker.unlink()
                streaming = body.get("stream", False)
                if streaming:
                    body["stream_options"] = {"include_usage": True}
                # Do not forward arbitrary SDK transport overrides.
                fields = {
                    "messages",
                    "max_tokens",
                    "max_completion_tokens",
                    "stream",
                    "stream_options",
                    "tools",
                    "tool_choice",
                    "response_format",
                    "stop",
                    "frequency_penalty",
                    "presence_penalty",
                    "parallel_tool_calls",
                }
                options = {k: v for k, v in body.items() if k in fields}
                # Native metadata can contain absolute paths to the temporary KB.
                raw = backend.home / "data/knowledge_bases/phase1a/raw"
                options = json.loads(
                    json.dumps(options, ensure_ascii=False)
                    .replace(str(raw) + "/", "")
                    .replace(str(backend.home), "<KB>")
                )
                if backend.meter:
                    client.after_retrieval()
                result = client.chat.completions.create(**(options | sampling.options()))
                self.send_response(200)
                self.send_header(
                    "Content-Type", "text/event-stream" if streaming else "application/json"
                )
                self.end_headers()
                for frame in result if streaming else [result]:
                    if frame.usage:
                        backend.meter.append(frame.usage)
                        # Price each turn at its own timestamp, even across tariff changes.
                        backend.costs.append(backend.price(frame.usage))
                    if any(c.finish_reason == "length" for c in frame.choices):
                        backend.audit["truncated_generations"] += 1
                    text = frame.model_dump_json()
                    self.wfile.write((f"data: {text}\n\n" if streaming else text).encode())
                if streaming:
                    self.wfile.write(b"data: [DONE]\n\n")
            else:
                self.send_error(404)

    # DeepTutor hashes the effective embedding URL into the native index signature.
    # Reusing a different ephemeral port silently loses all retrieval on restart.
    endpoint = Path(home) / "embedding-port" if home is not None else None
    port = int(endpoint.read_text()) if endpoint and endpoint.exists() else 0
    if port and not 1024 <= port <= 65535:
        raise ValueError("invalid native embedding port")
    with (
        TemporaryDirectory() if home is None else nullcontext(home) as temp,
        HTTPServer(("127.0.0.1", port), Transport) as server,
    ):
        if endpoint and not port:
            endpoint.parent.mkdir(parents=True, exist_ok=True)
            endpoint.write_text(str(server.server_port))
        backend = NativeB0(
            Path(temp).resolve(),
            f"http://127.0.0.1:{server.server_port}/v1",
            sampling,
            price,
            timeout,
            python,
            max_rounds,
            embedder=embedder,
        )
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            if home is None:
                backend.ingest(snapshot, files)
            else:
                # Only reuse a successful native ingestion of the identical admitted corpus.
                files = sorted(files)
                if not all(supported_path(name) for name in files):
                    raise ValueError("unsafe snapshot")
                marker = backend.home / "ingested.json"
                digest = sha256(f"{embedder.model_id}:{embedder.dim}\0".encode())
                for name in files:
                    source = snapshot / name
                    if (
                        source.resolve() != source
                        or not source.is_file()
                        or source.stat().st_size > 256 * 1024
                    ):
                        raise ValueError("unsafe snapshot entry")
                    digest.update(name.encode() + b"\0" + sha256(source.read_bytes()).digest())
                if marker.exists():
                    cached = json.loads(marker.read_text())
                    if cached["digest"] != digest.hexdigest():
                        raise ValueError("B0 corpus changed")
                    backend.audit.update(cached["audit"])
                else:
                    backend.ingest(snapshot, files)
                    marker.write_text(
                        json.dumps(dict(digest=digest.hexdigest(), audit=backend.audit))
                    )
            yield backend
        finally:
            server.shutdown()
            worker.join()
