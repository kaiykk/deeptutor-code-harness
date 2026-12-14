"""One run per SQLite file. The checkpoint always names the last committed stage."""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from uuid import uuid4

from code_harness.contracts import BatchSummary, RepoStatus, StateCounts

from .manifest import Manifest

STATES = ("PENDING", "CLONED", "INDEXED", "TASKS_READY", "EVALUATED", "DIAGNOSED", "DONE")
TERMINAL = {"DONE", "QUARANTINED"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS run(
    run_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, cap REAL NOT NULL,
    used REAL NOT NULL DEFAULT 0, resume_count INTEGER NOT NULL DEFAULT 0,
    stop_reason TEXT
);
CREATE TABLE IF NOT EXISTS repos(
    repo_id TEXT NOT NULL UNIQUE, commit_sha TEXT NOT NULL, split TEXT NOT NULL,
    max_cost_usd REAL NOT NULL, cost_usd REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'PENDING', checkpoint TEXT NOT NULL DEFAULT 'PENDING',
    attempt_count INTEGER NOT NULL DEFAULT 0, resume_count INTEGER NOT NULL DEFAULT 0,
    retries INTEGER NOT NULL DEFAULT 0, elapsed_ms REAL NOT NULL DEFAULT 0,
    last_error TEXT, quarantine_reason TEXT, skipped TEXT NOT NULL DEFAULT '{}',
    scanned_bytes INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(repo_id, commit_sha)
);
CREATE TABLE IF NOT EXISTS charges(
    repo_id TEXT NOT NULL REFERENCES repos(repo_id), operation TEXT NOT NULL,
    price REAL NOT NULL, actual REAL, result TEXT, PRIMARY KEY(repo_id, operation)
);
CREATE INDEX IF NOT EXISTS outstanding ON charges(repo_id,price) WHERE result IS NULL;
"""


class Ledger:
    def __init__(self, path: Path, *, readonly=False):
        uri = Path(path).resolve().as_uri() + ("?mode=ro" if readonly else "?mode=rwc")
        self.db = sqlite3.connect(uri, uri=True, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = RLock()
        if not readonly:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        with self.lock, self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield self.db

    def start(self, manifest: Manifest, resume: bool):
        manifest.require_limits()
        # Limits may increase after a breaker trips. A new pin/split requires a new run.
        identity = [r.model_dump(exclude={"max_cost_usd", "timeout_sec"}) for r in manifest.repos]
        fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        with self.transaction() as db:
            run = db.execute("SELECT * FROM run").fetchone()
            if run:
                if not resume or run["fingerprint"] != fingerprint:
                    raise ValueError(
                        "ledger exists; resume the same manifest or use a new output dir"
                    )
                if run["cap"] > manifest.max_cost_usd:
                    raise ValueError("cannot lower cap on resume")
                db.execute(
                    "UPDATE run SET resume_count=resume_count+1, cap=?, stop_reason=NULL",
                    (manifest.max_cost_usd,),
                )
                for r in manifest.repos:
                    if not db.execute(
                        "UPDATE repos SET max_cost_usd=? WHERE repo_id=? AND max_cost_usd<=?",
                        (r.max_cost_usd, r.repo_id, r.max_cost_usd),
                    ).rowcount:
                        raise ValueError("cannot lower repo cap on resume")
                return run["run_id"]
            phase = "phase2_scale" if manifest.repos[0].split == "batch_scale" else "golden"
            run_id = f"{phase}-{uuid4().hex}"
            db.execute(
                "INSERT INTO run(run_id,fingerprint,cap) VALUES(?,?,?)",
                (run_id, fingerprint, manifest.max_cost_usd),
            )
            db.executemany(
                "INSERT INTO repos(repo_id,commit_sha,split,max_cost_usd) VALUES(?,?,?,?)",
                [(r.repo_id, r.commit_sha, r.split, r.max_cost_usd) for r in manifest.repos],
            )
            return run_id

    def get(self, repo_id):
        with self.lock:
            return self.db.execute("SELECT * FROM repos WHERE repo_id=?", (repo_id,)).fetchone()

    def update(self, repo_id, **values):
        with self.transaction() as db:
            row = self.get(repo_id)
            if row["status"] in TERMINAL:
                raise ValueError("terminal repository")
            if "checkpoint" in values:
                if STATES.index(values["checkpoint"]) != STATES.index(row["checkpoint"]) + 1:
                    raise ValueError("illegal checkpoint transition")
                values.update(status=values["checkpoint"], last_error=None, retries=0)
            if not values.keys() <= set(row.keys()):
                raise ValueError("unknown column")
            assignments = ", ".join(f"{k}=?" for k in values)
            db.execute(
                f"UPDATE repos SET {assignments}, updated_at=CURRENT_TIMESTAMP WHERE repo_id=?",
                (*values.values(), repo_id),
            )

    def stop(self, reason):
        with self.transaction() as db:
            db.execute("UPDATE run SET stop_reason=?", (reason,))

    def summary(self) -> BatchSummary:
        with self.lock, self.db:
            self.db.execute("BEGIN")
            run = self.db.execute("SELECT * FROM run").fetchone()
            rows = self.db.execute("SELECT * FROM repos ORDER BY rowid").fetchall()
        if not run:
            raise ValueError("empty ledger")
        counts = dict.fromkeys(StateCounts.model_fields, 0)
        repos = []
        for row in rows:
            state = row["status"]
            if state == "FAILED_RETRYABLE":
                state = row["checkpoint"]
            if state not in counts:
                state = "RUNNING"
            counts[state] += 1
            fields = {k: row[k] for k in ("repo_id", "commit_sha", "elapsed_ms", "cost_usd")}
            if row["quarantine_reason"]:
                fields["quarantine_reason"] = row["quarantine_reason"]
            # Frozen v1 telemetry only has dev/holdout. Keep true split in SQL and
            # tasks, segregate scale reports with run_id and a separate output dir.
            split = "dev" if row["split"] == "batch_scale" else row["split"]
            repos.append(RepoStatus(**fields, split=split, status=state))
        return BatchSummary(
            mode="real",
            is_contract_preview=False,
            run_id=run["run_id"],
            counts=StateCounts(**counts),
            repos=repos,
            resume_count=run["resume_count"],
            budget_used_usd=run["used"],
            budget_cap_usd=run["cap"],
        )
