"""Read untrusted source as data. No submodules, hooks, builds or code imports."""

import os
import re
import stat
import subprocess
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .manifest import RepoSpec

MAX_FILE_BYTES = 256 * 1024
MAX_REPO_BYTES = 64 * 1024 * 1024
SKIP_DIRS = {
    ".git",
    "node_modules",
    "dist",
    "build",
    "vendor",
    "target",
    ".venv",
    "__pycache__",
    ".next",
    ".cache",
    "config",
    ".ssh",
    ".aws",
    ".gnupg",
}
LOCKS = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "bun.lockb", "go.sum"}
PRIVATE = {
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".git-credentials",
    "id_rsa",
    "id_ed25519",
    "id_dsa",
    "id_ecdsa",
    "auth.json",
    "kubeconfig",
}
BINARY = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".zip",
    ".gz",
    ".tar",
    ".pdf",
    ".so",
    ".dll",
    ".exe",
    ".pyc",
    ".o",
    ".woff",
    ".woff2",
    ".bin",
    ".wasm",
}


def _private(name):
    return (
        re.search(r"(^|[._-])(tokens?|cookies?|passwd|keys?|private|auth)([._-]|$)", name)
        or name.startswith(".env")
        or ".env." in name
        or name.endswith(".env")
        or name in PRIVATE
        or name.endswith((".pem", ".key", ".p12", ".pfx", ".jks"))
        or any(
            part in name
            for part in (
                "secret",
                "credential",
                "password",
                "private_key",
                "api_key",
                "apikey",
                "cookies",
                "access_token",
            )
        )
    )


@dataclass
class Scan:
    files: dict[str, str] = field(default_factory=dict)
    skipped: Counter = field(default_factory=Counter)
    total_bytes: int = 0
    quarantine_reason: str | None = None


def scan_repo(root: Path, max_repo_bytes: int = MAX_REPO_BYTES) -> Scan:
    root = Path(root)
    if root.is_symlink() or not root.is_dir() or max_repo_bytes <= 0:
        raise ValueError("invalid checkout or byte limit")
    scan = Scan()

    def onerror(error):
        raise error

    for here, dirs, names in os.walk(root, onerror=onerror, followlinks=False):
        allowed = []
        for name in sorted(dirs):
            if (
                name.lower() in SKIP_DIRS
                or _private(name.lower())
                or (Path(here) / name).is_symlink()
            ):
                scan.skipped["directory"] += 1
            else:
                allowed.append(name)
        dirs[:] = allowed
        for name in sorted(names):
            path = Path(here) / name
            lower = name.lower()
            if lower in SKIP_DIRS or _private(lower):
                scan.skipped["private"] += 1
                continue
            if lower in LOCKS or lower.endswith(".lock"):
                scan.skipped["lockfile"] += 1
                continue
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
                scan.skipped["non_regular"] += 1
                continue
            if info.st_size > MAX_FILE_BYTES:
                scan.skipped["oversized"] += 1
                continue
            if path.suffix.lower() in BINARY:
                scan.skipped["binary"] += 1
                continue
            if scan.total_bytes + info.st_size > max_repo_bytes:
                scan.skipped["byte_limit"] += 1
                scan.quarantine_reason = "MAX_REPO_BYTES_EXCEEDED"
                scan.files.clear()
                return scan
            with path.open("rb") as stream:
                data = stream.read(info.st_size + 1)
            if len(data) != info.st_size:
                raise ValueError("checkout changed during scan")
            scan.total_bytes += len(data)
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                scan.skipped["binary"] += 1
                continue
            if re.search(rb"[\x00-\x08\x0e-\x1f]", data):
                scan.skipped["binary"] += 1
                continue
            scan.files[path.relative_to(root).as_posix()] = text
    return scan


class RetryableError(Exception):
    """Transient network or service failure. Messages are never persisted."""


def shallow_clone(repo: RepoSpec, dest: Path, timeout_sec: float) -> None:
    deadline = time.monotonic() + timeout_sec

    def git(*args, cwd=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        # Do not inherit credentials, URL rewrites, external filters or hooks.
        env = {
            "PATH": os.defpath,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": "https",
        }
        proc = subprocess.run(
            ["git", "-c", f"core.hooksPath={os.devnull}", *args],
            cwd=cwd,
            env=env,
            timeout=remaining,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        if proc.returncode:
            raise RetryableError
        return proc.stdout.strip().decode("ascii")

    def verify(directory):
        if git("rev-parse", "HEAD", cwd=directory) != repo.commit_sha:
            raise ValueError("checkout SHA mismatch")

    if dest.exists():
        # Crash after the atomic rename, before the CLONED checkpoint.
        if dest.is_symlink() or not (dest / ".git").is_dir():
            raise ValueError("unexpected checkout")
        verify(dest)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "checkout"
        git(
            "clone",
            "--depth=1",
            "--filter=blob:none",
            "--single-branch",
            "--no-checkout",
            "--no-tags",
            "--",
            repo.git_url,
            str(stage),
        )
        if git("rev-parse", "HEAD", cwd=stage) != repo.commit_sha:
            git(
                "fetch",
                "--depth=1",
                "--filter=blob:none",
                "--no-tags",
                "origin",
                repo.commit_sha,
                cwd=stage,
            )
        git("checkout", "--detach", repo.commit_sha, cwd=stage)
        verify(stage)
        stage.rename(dest)
