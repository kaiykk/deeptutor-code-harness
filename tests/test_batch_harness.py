"""Offline fault injection. No credentials, model providers or live git remotes."""

import json
import os
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from code_harness.batch import cli, runner
from code_harness.batch.budget import BudgetGuard, GlobalBudgetExceeded, Receipt
from code_harness.batch.ledger import Ledger
from code_harness.batch.manifest import (
    Manifest,
    RepoSpec,
    build_batch_200,
    load_manifest,
)
from code_harness.batch.repository import MAX_FILE_BYTES, scan_repo, shallow_clone
from code_harness.batch.runner import Steps, run_batch
from code_harness.contracts import BatchSummary

ROOT = Path(__file__).resolve().parents[1]
PHASE1 = ROOT / "manifests/phase1a_2repos.yaml"
SCHEMA = Draft202012Validator(json.loads((ROOT / "contracts/schemas.json").read_text()))


def spec(i, **options):
    fields = dict(
        repo_id=f"org/r{i}",
        git_url=f"https://github.com/org/r{i}.git",
        split="dev",
        commit_sha="a" * 40,
        max_cost_usd=1,
        timeout_sec=10,
        target_questions=15,
    )
    return RepoSpec.model_validate({**fields, **options})


def manifest(n=2, cap=10, **options):
    return Manifest(max_cost_usd=cap, timeout_sec=30, repos=[spec(i, **options) for i in range(n)])


def clone(ctx):
    ctx.checkout.mkdir()
    (ctx.checkout / "code.py").write_text("def entry(): pass")


def noop(ctx):
    pass


def callbacks(**options):
    return Steps(**{"clone_fn": clone, "eval_fn": noop, **options})


def rows(path):
    with closing(sqlite3.connect(path / "ledger.sqlite")) as db:
        db.row_factory = sqlite3.Row
        return db.execute("SELECT * FROM repos ORDER BY rowid").fetchall()


def check_report(path):
    raw = json.loads((path / "reports/batch.json").read_text())
    SCHEMA.validate(raw)
    report = BatchSummary.model_validate(raw)
    assert report.mode == "real" and report.is_contract_preview is False
    assert sum(report.counts.model_dump().values()) == len(report.repos)
    assert report.budget_used_usd == pytest.approx(sum(r.cost_usd for r in report.repos))
    return report


def test_phase1_frozen_and_legacy(tmp_path):
    data = load_manifest(PHASE1)
    assert data.repos[0].git_url == "https://github.com/bytedance/deer-flow.git"
    assert data.repos[1].split == "holdout" and data.max_cost_usd is None
    with pytest.raises(ValueError, match="limits|timeout_sec"):
        run_batch(data, tmp_path)
    assert not (tmp_path / "ledger.sqlite").exists()
    third = tmp_path / "phase1b_3repos.yaml"
    third.write_text(yaml.safe_dump(manifest(3).model_dump()))
    assert len(load_manifest(third).repos) == 3
    third.write_text("repos: []\nrepos: []")
    with pytest.raises(ValueError, match="duplicate YAML"):
        load_manifest(third)


@pytest.mark.parametrize(
    "field,value",
    [
        ("commit_sha", ""),
        ("commit_sha", "main"),
        ("commit_sha", "0" * 40),
        ("repo_id", "../bad"),
        ("git_url", "file:repo"),
        ("split", "train"),
        ("max_cost_usd", -1),
        ("timeout_sec", True),
        ("target_questions", "10"),
        ("extra", 1),
    ],
)
def test_strict_manifest(field, value):
    with pytest.raises(ValidationError):
        spec(1, **{field: value})


def scale(i, language="Python", tier="medium"):
    return spec(
        i,
        split="batch_scale",
        target_questions=10,
        primary_languages=[language],
        size_tier=tier,
        domain=f"d{i % 3}",
    )


def test_stratified_inventory_and_pins(tmp_path):
    # Skewed inventory requires rerouting the medium allocation to accommodate Go.
    inventory = [
        scale(i, lang, size)
        for i, (lang, size) in enumerate(
            [("Go", "medium")] * 20
            + [("Rust", "edge-dirty")] * 20
            + [("Python", "medium")] * 90
            + [("Python", "large")] * 60
            + [("JavaScript", "medium")] * 70
        )
    ]
    limits = dict(max_cost_usd=20, timeout_sec=300)
    result = build_batch_200(inventory, **limits)
    assert result == build_batch_200(inventory[::-1], **limits)
    assert Counter(x.language for x in result.repos) == {
        "python": 90,
        "ts-js": 70,
        "go": 20,
        "rust": 20,
    }
    assert Counter(x.size_tier for x in result.repos) == {
        "medium": 120,
        "large": 60,
        "edge-dirty": 20,
    }
    path = tmp_path / "batch_200.yaml"
    candidates = tmp_path / "inventory.yaml"
    candidates.write_text(yaml.safe_dump({**limits, "repos": [r.model_dump() for r in inventory]}))
    path.write_bytes(
        subprocess.check_output(
            [sys.executable, "-m", "manifests.build_batch_200", str(candidates)], cwd=ROOT
        )
    )
    assert load_manifest(path) == result
    with pytest.raises(ValueError, match="insufficient"):
        build_batch_200(inventory[1:], **limits)
    with pytest.raises(ValueError, match="duplicate repo_id"):
        Manifest(repos=[spec(0), spec(0)], **limits)
    with pytest.raises(ValueError, match="separate"):
        Manifest(repos=[spec(0), scale(1)], **limits)
    with pytest.raises(ValueError, match="language counts"):
        Manifest(repos=[scale(i) for i in range(200)], **limits)


def test_shallow_clone_pinned_non_head_offline(tmp_path, monkeypatch):
    """Route only the transport to an isolated local Git history, keeping clone flags."""
    real_run = subprocess.run
    src = tmp_path / "src"
    src.mkdir()

    def git(*args):
        return (
            real_run(
                ["git", *args],
                cwd=src,
                check=True,
                capture_output=True,
                env={
                    "PATH": os.defpath,
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1",
                },
            )
            .stdout.decode()
            .strip()
        )

    git("init", "-q")
    for version in ("first", "second"):
        (src / "version").write_text(version)
        git("add", "version")
        git(
            "-c",
            "user.name=kaiykk",
            "-c",
            "user.email=109161553+kaiykk@users.noreply.github.com",
            "commit",
            "-qm",
            version,
        )
        if version == "first":
            pinned = git("rev-parse", "HEAD")
    calls = []

    def local(args, **kwargs):
        calls.append(args.copy())
        assert 0 < kwargs["timeout"] <= 10
        assert kwargs["env"]["GIT_ALLOW_PROTOCOL"] == "https"
        kwargs["env"]["GIT_ALLOW_PROTOCOL"] = "file"
        if "clone" in args:
            args[-2] = src.as_uri()
        return real_run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", local)
    dest = tmp_path / "dest"
    repo = spec(0, commit_sha=pinned)
    shallow_clone(repo, dest, 10)
    shallow_clone(repo, dest, 10)
    assert (dest / "version").read_text() == "first"
    assert {"--depth=1", "--filter=blob:none", "--single-branch"} <= set(calls[0])
    assert sum("clone" in args for args in calls) == 1
    assert any("fetch" in args for args in calls)


def test_filter_and_scan_quarantine(tmp_path, monkeypatch):
    for dirname in [".git", "node_modules", "vendor", "build", "dist", "config"]:
        (tmp_path / dirname).mkdir()
        (tmp_path / dirname / "fake.py").touch()
    for name in [
        ".env",
        ".env.local",
        "secrets.json",
        "private.key",
        "package-lock.json",
        "poetry.lock",
    ]:
        (tmp_path / name).touch()
    (tmp_path / "link").symlink_to(tmp_path / "private.key")
    (tmp_path / "binary").write_bytes(b"binary\x00")
    (tmp_path / "big").write_bytes(b"x" * (MAX_FILE_BYTES + 1))
    (tmp_path / "limit").write_bytes(b"x" * MAX_FILE_BYTES)
    (tmp_path / "dirty.py").write_text("def bad(\n")
    original = Path.open

    def checked(path, *args, **kwargs):
        assert path.name in {"dirty.py", "limit", "binary"}
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", checked)
        scan = scan_repo(tmp_path)
    assert sorted(scan.files) == ["dirty.py", "limit"]
    assert scan.skipped == {
        "directory": 6,
        "private": 4,
        "lockfile": 2,
        "non_regular": 1,
        "binary": 1,
        "oversized": 1,
    }
    report = run_batch(manifest(1), tmp_path, steps=callbacks(), max_repo_bytes=4)
    assert report.repos[0].quarantine_reason == "MAX_REPO_BYTES_EXCEEDED"
    assert json.loads(rows(tmp_path)[0]["skipped"]) == {"byte_limit": 1}


def test_hard_crash_resume_paid_no_reindex(tmp_path):
    script = """
import os, sys
from pathlib import Path
from code_harness.batch.runner import Steps, run_batch
from code_harness.batch.manifest import load_manifest

root = Path(sys.argv[1])
def clone(ctx):
    ctx.checkout.mkdir()
def record(ctx, name):
    with (root / name).open('a') as stream:
        print(ctx.repo.repo_id, file=stream)
def index(ctx):
    record(ctx, 'indexed')
def evaluate(ctx):
    ctx.paid('sample-1', 0.2, lambda key: record(ctx, 'paid'))
    if ctx.repo.repo_id == 'org/r1' and len(sys.argv) == 2:
        os._exit(77)
run_batch(load_manifest(root/'batch.yaml'), root, concurrency=1, resume=len(sys.argv)>2,
          steps=Steps(clone_fn=clone, index_fn=index, eval_fn=evaluate))
"""
    (tmp_path / "batch.yaml").write_text(yaml.safe_dump(manifest(3).model_dump()))
    cmd = [sys.executable, "-c", script, str(tmp_path)]
    assert subprocess.run(cmd, cwd=ROOT).returncode == 77
    assert [r["checkpoint"] for r in rows(tmp_path)] == ["DONE", "TASKS_READY", "PENDING"]
    subprocess.run(cmd + ["resume"], cwd=ROOT, check=True)
    result = check_report(tmp_path)
    assert result.counts.DONE == 3 and result.resume_count == 1 and result.budget_used_usd == 0.6
    for name in ["indexed", "paid"]:
        assert (tmp_path / name).read_text().splitlines() == ["org/r0", "org/r1", "org/r2"]
    assert [r["resume_count"] for r in rows(tmp_path)] == [0, 1, 1]
    with pytest.raises(ValueError, match="ledger exists"):
        run_batch(manifest(3, commit_sha="b" * 40), tmp_path, resume=True)


def test_cli_resume_index_only_status(tmp_path, monkeypatch, capsys):
    count = []

    def offline(repo, dest, timeout):
        count.append(repo.repo_id)
        dest.mkdir()
        (dest / "dirty.py").write_text("def !")
        (dest / "good.py").write_text("def example(): return True")

    monkeypatch.setattr(runner, "shallow_clone", offline)
    cmd = [
        "run",
        "--manifest",
        str(PHASE1),
        "--limit",
        "1",
        "--output-dir",
        str(tmp_path),
        "--concurrency",
        "1",
        "--timeout-sec",
        "20",
        "--repo-timeout-sec",
        "5",
        "--max-cost-usd",
        "0",
        "--repo-max-cost-usd",
        "0",
    ]
    cli.main(cmd)
    assert check_report(tmp_path).counts.INDEXED == 1
    cli.main(cmd + ["--resume"])
    assert count == ["bytedance/deer-flow"]
    result = check_report(tmp_path)
    assert result.resume_count == 1
    assert not list(tmp_path.rglob("phase2_scale.json"))
    status = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "code_harness.batch",
            "status",
            "--ledger",
            str(tmp_path / "ledger.sqlite"),
        ],
        cwd=ROOT,
    )
    assert BatchSummary.model_validate_json(status) == result


def test_phase1_callback_boundaries(tmp_path):
    called = []

    def mark(label):
        return lambda ctx: called.append((ctx.repo.split, label))

    m = Manifest(repos=[spec(0), spec(1, split="holdout")], max_cost_usd=2, timeout_sec=10)
    result = run_batch(
        m,
        tmp_path,
        steps=callbacks(
            synth_fn=mark("synth"),
            eval_fn=mark("eval"),
            diagnose_fn=mark("diagnose"),
            gate_fn=mark("gate"),
        ),
    )
    assert result.counts.DONE == 2
    assert sorted(called) == [("dev", "diagnose"), ("dev", "eval"), ("holdout", "gate")]


def test_retry_backoff_recovery_timeout_and_exhaustion(tmp_path, monkeypatch):
    calls = Counter()
    bounds = []

    class TooManyRequests(Exception):
        status_code = 429

    def index(ctx):
        rid = ctx.repo.repo_id
        calls[rid] += 1
        if rid == "org/r0" and calls[rid] <= 2:
            raise TooManyRequests
        if rid == "org/r1":
            raise subprocess.TimeoutExpired("git", 1)
        if rid == "org/r2":
            raise ValueError("private details")

    monkeypatch.setattr(runner.random, "uniform", lambda low, high: bounds.append((low, high)) or 1)
    result = run_batch(
        manifest(4),
        tmp_path,
        steps=callbacks(index_fn=index),
        concurrency=1,
        max_retries=2,
        backoff=0.001,
    )
    assert bounds == [(0.5, 1)] * 4
    assert calls == {"org/r0": 3, "org/r1": 3, "org/r2": 1, "org/r3": 1}
    assert [r.quarantine_reason for r in result.repos] == [
        None,
        "RETRIES_EXHAUSTED",
        "STEP_FAILED",
        None,
    ]
    assert [r["attempt_count"] for r in rows(tmp_path)] == [3, 3, 1, 1]
    assert rows(tmp_path)[2]["last_error"] == "ValueError"
    run_batch(manifest(4), tmp_path, steps=callbacks(index_fn=index), resume=True)
    assert not any(r["resume_count"] for r in rows(tmp_path))


def test_deadlines(tmp_path):
    result = run_batch(
        manifest(1, timeout_sec=0.01),
        tmp_path,
        steps=callbacks(index_fn=lambda c: time.sleep(0.03)),
    )
    assert result.repos[0].quarantine_reason == "TIMEOUT_REPO"
    m = manifest(2)
    m.timeout_sec = 0.01
    root = tmp_path / "global"
    out = run_batch(m, root, concurrency=1, steps=callbacks(index_fn=lambda c: time.sleep(0.03)))
    assert out.counts.PENDING >= 1 and out.counts.DONE == 0
    assert run_batch(manifest(2), root, resume=True, steps=callbacks()).counts.DONE == 2


def test_budget_breakers_and_reopen(tmp_path):
    invoked = []

    def paid(ctx):
        price = 1.1 if ctx.repo.repo_id == "org/r0" else 0.6
        ctx.paid("eval", price, lambda key: invoked.append(key))

    steps = callbacks(eval_fn=paid)
    result = run_batch(manifest(4, cap=1), tmp_path, concurrency=1, steps=steps)
    assert result.repos[0].quarantine_reason == "BUDGET_EXCEEDED_REPO"
    assert result.budget_used_usd == 0.6 and len(invoked) == 1
    assert result.counts.DONE == 1 and result.repos[3].status == "PENDING"
    assert rows(tmp_path)[2]["last_error"] == "BUDGET_EXCEEDED_GLOBAL"
    resumed = run_batch(manifest(4, cap=2), tmp_path, resume=True, steps=steps)
    assert resumed.counts.DONE == 3 and resumed.budget_used_usd == 1.8 and len(set(invoked)) == 3
    assert check_report(tmp_path) == resumed


def test_budget_thread_contention(tmp_path):
    with closing(Ledger(tmp_path / "test.sqlite")) as ledger:
        ledger.start(manifest(8, cap=0.3), False)
        guard = BudgetGuard(ledger)

        def charge(n):
            try:
                guard.reserve(f"org/r{n % 8}", str(n), 0.01)
                guard.settle(f"org/r{n % 8}", str(n), Receipt(0.01, None))
            except GlobalBudgetExceeded:
                return 0
            return 1

        with ThreadPoolExecutor(8) as pool:
            assert sum(pool.map(charge, range(100))) == 30
        assert guard.halted.is_set() and ledger.summary().budget_used_usd == 0.3
        with pytest.raises(ValueError):
            guard.reserve("org/r0", "bad", -1)


def test_inflight_reservation_restart_and_actual_charge(tmp_path):
    remote = {}
    keys = []

    def invoke(key):
        keys.append(key)
        if key not in remote:
            remote[key] = Receipt(0.17, {"receipt": 1})
            raise KeyboardInterrupt
        return remote[key]

    def evaluate(ctx):
        assert ctx.paid("sample", 0.3, invoke) == {"receipt": 1}
        assert ctx.paid("sample", 0.3, invoke) == {"receipt": 1}
        ctx.paid("second", 0.13, lambda key: None)

    m = manifest(1, cap=0.3)
    with pytest.raises(KeyboardInterrupt):
        run_batch(m, tmp_path, steps=callbacks(eval_fn=evaluate))
    assert check_report(tmp_path).budget_used_usd == 0
    result = run_batch(m, tmp_path, steps=callbacks(eval_fn=evaluate), resume=True)
    assert result.counts.DONE == 1 and result.budget_used_usd == 0.3
    assert len(keys) == 2 and len(set(keys)) == len(remote) == 1


def test_failed_retryable_checkpoint_resume(tmp_path, monkeypatch):
    calls = []

    def evaluate(ctx):
        calls.append(ctx.repo.repo_id)
        if len(calls) == 1:
            raise ConnectionError

    def interrupt(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(runner.random, "uniform", interrupt)
        with pytest.raises(KeyboardInterrupt):
            run_batch(manifest(1), tmp_path, steps=callbacks(eval_fn=evaluate))
    row = rows(tmp_path)[0]
    assert row["status"] == "FAILED_RETRYABLE" and row["checkpoint"] == "TASKS_READY"
    partial = run_batch(manifest(1), tmp_path, resume=True)
    assert partial.counts.DONE == 0
    resumed = run_batch(manifest(1), tmp_path, steps=callbacks(eval_fn=evaluate), resume=True)
    assert resumed.counts.DONE == 1 and len(calls) == 2


def test_offline_200_slot_dispatch_and_terminal_resume(tmp_path):
    # Exercise scheduler capacity with local stubs, never a benchmark or language accuracy test.
    langs = ["Python"] * 90 + ["TS"] * 70 + ["Go"] * 20 + ["Rust"] * 20
    tiers = ["medium"] * 120 + ["large"] * 60 + ["edge-dirty"] * 20
    m = build_batch_200(
        [scale(i, lang, tier) for i, (lang, tier) in enumerate(zip(langs, tiers))],
        max_cost_usd=2,
        timeout_sec=120,
    )
    steps = callbacks(
        index_fn=noop,
        synth_fn=noop,
        diagnose_fn=noop,
        eval_fn=lambda ctx: ctx.paid("stub", 0.01, lambda key: None),
    )
    first = run_batch(m, tmp_path, steps=steps)
    assert first.counts.DONE == 200 and first.budget_used_usd == 2
    assert first == check_report(tmp_path)
    second = run_batch(m, tmp_path, steps=steps, resume=True)
    assert second.resume_count == 1 and first.repos == second.repos
    assert all(
        row["split"] == "batch_scale" and row["attempt_count"] == 1 for row in rows(tmp_path)
    )
