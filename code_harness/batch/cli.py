"""Batch command line. Never echo untrusted manifest data or Git stderr."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

import yaml
from pydantic import ValidationError

from .ledger import Ledger
from .manifest import Manifest, load_manifest
from .repository import MAX_REPO_BYTES
from .runner import run_batch


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m code_harness.batch")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Phase 1 indexing or Phase 2 offline evidence checks")
    run.add_argument("--manifest", type=Path, required=True)
    run.add_argument("--limit", type=int)
    run.add_argument("--concurrency", type=int, default=4)
    run.add_argument("--max-retries", type=int, default=3)
    run.add_argument("--max-repo-bytes", type=int, default=MAX_REPO_BYTES)
    run.add_argument("--resume", action="store_true")
    run.add_argument("--output-dir", type=Path, default=Path("."))
    for prefix in ("", "repo-"):
        run.add_argument(f"--{prefix}max-cost-usd", type=float, help="fill unset Phase 1 limits")
        run.add_argument(f"--{prefix}timeout-sec", type=float, help="fill unset Phase 1 limits")
    status = commands.add_parser("status")
    status.add_argument("--ledger", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            with closing(Ledger(args.ledger, readonly=True)) as ledger:
                summary = ledger.summary()
        else:
            data = load_manifest(args.manifest).model_dump()
            for key in ("max_cost_usd", "timeout_sec"):
                if data[key] is None:
                    data[key] = getattr(args, key)
                for repo in data["repos"]:
                    if repo[key] is None:
                        repo[key] = getattr(args, "repo_" + key)
            summary = run_batch(
                Manifest.model_validate(data),
                args.output_dir,
                limit=args.limit,
                concurrency=args.concurrency,
                resume=args.resume,
                max_retries=args.max_retries,
                max_repo_bytes=args.max_repo_bytes,
            )
    except ValidationError as exc:
        parser.error(f"invalid manifest/report field at {exc.errors()[0]['loc']}")
    except ValueError as exc:
        parser.error(str(exc))
    except (OSError, sqlite3.Error, yaml.YAMLError) as exc:
        parser.error(f"cannot load manifest or open run: {type(exc).__name__}")
    print(summary.model_dump_json(indent=2))
