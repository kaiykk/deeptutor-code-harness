"""Run from the repo root with the scratch environments in the Stage 0 report."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".cache/s0"
SRC = TMP / "source"
WEB = SRC / "web"
API, NEXT, SIDE, GATE = 18701, 18702, 18703, 18704
HOST = "127.0.0.1"


def make_app(variant):
    from fastapi import APIRouter, FastAPI
    from fastapi.responses import StreamingResponse
    if variant == "side":
        app = target = FastAPI()
    else:
        from deeptutor.api.main import app
        if variant == "A":
            import tree_sitter, fastembed, ragas, deepeval  # exercise the unified interpreter
            target = FastAPI()
            app.mount("/api/code-harness", target)
        else:
            target = APIRouter(prefix="/api/code-harness")

    @target.get("/probe")
    async def probe(stream: bool = False):
        async def chunks():
            if stream:
                yield "data: begin\n\n"
            await asyncio.sleep(35)
            yield "data: end\n\n"
        return StreamingResponse(chunks(), media_type="text/event-stream")

    if variant == "C":
        @target.get("/result")
        def result():
            return json.loads((TMP / "worker.json").read_text())
        app.include_router(target)
    return app


def get(port, path):
    client = http.client.HTTPConnection(HOST, port, timeout=80)
    start = time.monotonic()
    try:
        client.request("GET", path)
        response = client.getresponse()
        if "probe" in path:
            events = []
            while line := response.readline():
                if line.strip():
                    events.append((line.strip().decode(), round(time.monotonic() - start, 3)))
            return [response.status, events]
        body = response.read()
        return [response.status, response.getheader("location") or
                (body.decode() if path.startswith(("/health", "/api/")) else len(body))]
    finally:
        client.close()


def listening(port):
    with socket.socket() as sock:
        return sock.connect_ex((HOST, port)) == 0


def run(variant):
    ports = [API, NEXT, SIDE, GATE]
    if any(map(listening, ports)):
        raise RuntimeError("probe port already occupied")
    procs = []
    route = WEB / "app/api/code-harness/probe/route.ts"
    proxy = WEB / "proxy.ts"
    original = proxy.read_text()
    env = dict(PATH=os.environ["PATH"], HOME=str(TMP / "home"), BACKEND_PORT=str(API),
               DEEPTUTOR_API_BASE_URL=f"http://{HOST}:{API}", NEXT_TELEMETRY_DISABLED="1",
               DEEPTUTOR_HOME=str(TMP / "home"), DEEPEVAL_TELEMETRY_OPT_OUT="YES",
               RAGAS_DO_NOT_TRACK="true", PYTHONPATH=str(SRC), DEEPEVAL_DISABLE_DOTENV="1")
    def launch(name, cmd, cwd=SRC):
        with (TMP / f"{variant}-{name}.log").open("w") as log:
            procs.append(subprocess.Popen(cmd, cwd=cwd, env=env, start_new_session=True,
                                          stdout=log, stderr=subprocess.STDOUT))
    def python(name):
        return str(TMP / name / "bin/python")

    start = time.monotonic()
    print(variant, flush=True)
    created = False
    try:
        if variant == "B":
            route.parent.mkdir(parents=True)
            created = True
            proxy.write_text(original.replace("favicon.ico|api/knowledge-bases",
                                               "favicon.ico|api/code-harness/|api/knowledge-bases"))
            route.write_text("""
export async function GET(request: Request) {
  const upstream = await fetch("http://127.0.0.1:18703/probe" + new URL(request.url).search,
    {cache: "no-store", signal: request.signal});
  const body: ReadableStream<Uint8Array> | null = upstream.body;
  return new Response(body, {status: upstream.status, headers: {"Content-Type": "text/event-stream"}});
}
""")
        if variant in ("A", "C"):
            launch("api", [python("unified" if variant == "A" else "base"), __file__, "serve", variant])
        else:
            launch("api", [python("base"), "-m", "uvicorn", "deeptutor.api.main:app",
                           "--host", HOST, "--port", str(API)])
        launch("web", ["node", "scripts/dev.mjs", "-H", HOST, "-p", str(NEXT)], WEB)
        if variant in ("B", "D"):
            launch("side", [python("worker"), __file__, "serve", "side"])
        if variant == "D":
            cfg = TMP / "Caddyfile"
            cfg.write_text("""{
    admin off
    auto_https off
}
http://127.0.0.1:18704 {
    handle_path /api/code-harness/* {
        reverse_proxy 127.0.0.1:18703 {
            flush_interval -1
        }
    }
    handle {
        reverse_proxy 127.0.0.1:18702
    }
}
""")
            launch("gateway", [TMP / "caddy", "run", "--config", cfg])
        while time.monotonic() - start < 120:
            if any(p.poll() is not None for p in procs):
                raise RuntimeError("startup failed, inspect scratch logs")
            if listening(API) and listening(NEXT):
                break
            time.sleep(.25)
        frontend = GATE if variant == "D" else NEXT
        for port, path in [(API, "/health"), (frontend, "/"), (frontend, "/chat")]:
            result = get(port, path)
            print(port, path, result, flush=True)
            if result[0] >= 400:
                raise RuntimeError("boot failed")
        print("boot_s", round(time.monotonic() - start, 3), flush=True)
        if variant == "C":
            t = time.monotonic()
            subprocess.run([python("worker"), "-c",
                "import tree_sitter, fastembed, ragas, deepeval, json; "
                "open('worker.json','w').write(json.dumps({'imports':4}))"],
                cwd=TMP, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print("worker_s", round(time.monotonic()-t, 3), get(NEXT, "/api/code-harness/result"))
        if variant != "base":
            path = "/api/code-harness/probe"
            with ThreadPoolExecutor(2) as pool:
                requests = [pool.submit(get, frontend, path + f"?stream={i}") for i in (0, 1)]
                for future in requests:
                    print("response", future.result(), flush=True)
        processes = psutil.Process().children(recursive=True)
        print("services", len(procs), "processes", len(processes), "rss_MiB",
              round(sum(p.memory_info().rss for p in processes) / 2**20, 1))
    finally:
        shutdown = time.monotonic()
        for p in reversed(procs):
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(12)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
        if created:
            proxy.write_text(original)
            route.unlink(missing_ok=True)
            route.parent.rmdir()
            route.parent.parent.rmdir()
        print("stop_s", round(time.monotonic() - shutdown, 3), "exit", [p.returncode for p in procs],
              "ports_left", list(filter(listening, ports)), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        import uvicorn
        uvicorn.run(make_app(sys.argv[2]), host=HOST, port=SIDE if sys.argv[2] == "side" else API)
    else:
        for variant in sys.argv[1:]:
            run(variant)
