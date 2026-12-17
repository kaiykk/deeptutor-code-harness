"""Run the loopback DeepTutor workspace and Variant A API together."""

import argparse
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "upstream/deeptutor"
WEB = SOURCE / "web"
HOME = ROOT / ".cache/s1/home"
HOST = "127.0.0.1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18702)
    parser.add_argument("--api-port", type=int, default=18701)
    parser.add_argument(
        "--production", action="store_true", help="Use the npm run build output"
    )
    args = parser.parse_args()
    if args.port == args.api_port:
        parser.error("Use distinct ports")
    for port in (args.port, args.api_port):
        with socket.socket() as sock:
            if sock.connect_ex((HOST, port)) == 0:
                parser.error(f"Port {port} already in use")
    HOME.mkdir(parents=True, exist_ok=True)
    env = dict(
        PATH=os.environ["PATH"],
        HOME=str(HOME),
        DEEPTUTOR_HOME=str(HOME),
        PYTHONPATH=os.pathsep.join([str(ROOT), str(SOURCE)]),
        NEXT_TELEMETRY_DISABLED="1",
        BACKEND_PORT=str(args.api_port),
        DEEPTUTOR_API_BASE_URL=f"http://{HOST}:{args.api_port}",
        HOSTNAME=HOST,
        PORT=str(args.port),
    )
    if "AUTH_ENABLED" in os.environ:
        env["AUTH_ENABLED"] = os.environ["AUTH_ENABLED"]

    children = []

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        children.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "adapters.deeptutor.app:app",
                    "--host",
                    HOST,
                    "--port",
                    str(args.api_port),
                    # Keep upstream connections alive beyond the proxy's idle window.
                    "--timeout-keep-alive",
                    "75",
                ],
                cwd=SOURCE,
                env=env,
                start_new_session=True,
            )
        )
        web_command = (
            ["node", ".next/standalone/server.js"]
            if args.production
            else ["npm", "run", "dev", "--", "-H", HOST, "-p", str(args.port)]
        )
        children.append(
            subprocess.Popen(web_command, cwd=WEB, env=env, start_new_session=True)
        )
        print(f"Eval & Trace Lab → http://{HOST}:{args.port}/eval-lab", flush=True)
        while all(p.poll() is None for p in children):
            time.sleep(0.25)
        return next(p.returncode for p in children if p.returncode is not None)
    except KeyboardInterrupt:
        return 0
    finally:
        for child in children:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()


if __name__ == "__main__":
    sys.exit(main())
