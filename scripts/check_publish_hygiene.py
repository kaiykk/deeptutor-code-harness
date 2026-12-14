"""Check tracked files, the index and HEAD before publication. Run inside a Git checkout."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys


VENDOR = b"upstream/deeptutor/"
LAB = VENDOR + b"web/app/(workspace)/eval-lab/"
# DeepTutor v1.7.7 has synthetic redaction and bearer-format assertions.
# Pin the exact test bytes, never a token pattern or a whole directory.
FIXTURES = {
    VENDOR + b"tests/services/fetch/test_fetch_providers.py":
        "ae02a0dba099750270198d4baeb7e7eff74b1a7397ddb7f74c17db44c88ae451",
    VENDOR + b"tests/services/mcp/test_catalog.py":
        "3ffdc2f33ddba234ec570e295cbbc5609b64ab7c61818c39a5b6a681a45bbe38",
}
SECRET_FILE = re.compile(
    rb"(?:id_(?:rsa|dsa|ed25519|ecdsa)|\.netrc|\.npmrc|\.git-credentials|"
    rb".*\.(?:pem|key|p12|pfx|keystore)|(?:secrets?|credentials?|service[-_]account)"
    rb"(?:\.(?:json|ya?ml|toml|ini|txt))?)", re.I
)
SECRET = re.compile(
    rb"sk-[A-Za-z0-9]{16,}|sk-(?:proj|svcacct)-[\w-]{16,}|"
    rb"gh[op]_[A-Za-z0-9]+|gh[usr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]+|"
    rb"AKIA[A-Z0-9]{16}|DEEPSEEK_API_KEY[ \t]*=[ \t]*\S+|"
    rb"-----BEGIN[ ][^\r\n]*PRIVATE KEY-----"
)
HOME_PATH = re.compile(
    rb"(?:/Users/|/home/|[a-z]:[\\/]+Users[\\/]+)"
    rb"(?!\.\.\.(?![a-z0-9._-]))[a-z0-9._-]+", re.I
)
HOST = re.compile(
    rb"Mac[-]mini-|MacBook-(?:Pro|Air)-|(?<![.\w-])[a-z0-9][a-z0-9-]{0,62}\.local\b", re.I
)
LOCAL_EMAIL = re.compile(rb"^(?:author|committer) .*<[^<>\n]+@[^.<> \n]+>", re.M)
GIT = ["git", "--no-replace-objects"]


def is_vendor(path: bytes) -> bool:
    return path.startswith(VENDOR) and not path.startswith(LAB)


def git(*args: str) -> bytes:
    return subprocess.check_output([*GIT, *args], stderr=subprocess.DEVNULL)


def local_identifiers() -> tuple[bytes, ...]:
    # Short machine names and generic service accounts are ambiguous in source code.
    names = (Path.home().name, socket.gethostname().split(".")[0])
    return tuple(os.fsencode(s.lower()) for s in names
                 if len(s) >= 5 and s.lower() not in {"runner", "localhost", "admin"})


def file_rule(path: bytes) -> str | None:
    for part in path.lower().split(b"/"):
        if part == b".env" or (part.startswith(b".env.") and part != b".env.example"):
            return "tracked .env"
        if SECRET_FILE.fullmatch(part):
            return "secret file"
    return None


def findings(data: bytes, identifiers: tuple[bytes, ...], vendor: bool = False):
    # Include binary metadata, escaped Windows paths and NUL-padded text.
    for label, pattern in (("secret", SECRET), ("home path", HOME_PATH), ("hostname", HOST)):
        if vendor and label != "secret":
            continue
        match = pattern.search(data)
        if match:
            yield label, 1 + data.count(b"\n", 0, match.start())
    if identifiers:
        lower = data.lower()
        for name in identifiers:
            pos = lower.find(name)
            if pos >= 0:
                yield "local identity", 1 + data.count(b"\n", 0, pos)
    if b"\0" in data:
        yield from findings(data.replace(b"\0", b""), identifiers, vendor)


class Scanner:
    def __init__(self):
        self.identifiers = local_identifiers()
        self.errors: set[str] = set()
        self.seen: set[tuple[bytes, bytes]] = set()

    def inspect(self, location: str, data: bytes, path: bytes = b""):
        if path in FIXTURES and hashlib.sha256(data).hexdigest() == FIXTURES[path]:
            return
        for rule, line in findings(data, self.identifiers, is_vendor(path)):
            self.errors.add(f"{location}:{line}: {rule}")

    def worktree(self, path: bytes) -> bytes | None:
        file = Path(os.fsdecode(path))
        try:
            if any(parent.is_symlink() for parent in file.parents):
                raise ValueError("unsafe parent")
            mode = file.lstat().st_mode
            if stat.S_ISLNK(mode):
                return os.readlink(path)  # Git stores the link, never follow its target.
            if not stat.S_ISREG(mode):
                raise ValueError("unexpected file type")
            return file.read_bytes()
        except FileNotFoundError:
            return None  # Unstaged deletion. Still check index and commit objects.

    def tree(self, source: str, entries: bytes, batch: subprocess.Popen):
        for entry in entries.split(b"\0"):
            if not entry:
                continue
            fields, path = entry.split(b"\t", 1)
            mode, second, third = fields.split()
            index = source == "index"
            oid = second if index else third
            if not index and (oid, path) in self.seen:
                continue
            self.seen.add((oid, path))
            # Never echo a path containing the offending value.
            problems = list(findings(path, self.identifiers, is_vendor(path)))
            if problems:
                ref = hashlib.sha256(path).hexdigest()[:12]
                self.errors.add(f"{source}: redacted filename {ref}: {problems[0][0]}")
                continue
            name = ascii(os.fsdecode(path))
            rule = file_rule(path)
            if rule:
                self.errors.add(f"{source} {name}: {rule}")
                continue  # Do not open forbidden files.
            if mode not in {b"100644", b"100755", b"120000"} or (index and third != b"0"):
                self.errors.add(f"{source} {name}: unsupported or unmerged entry")
                continue
            blob = read_blob(batch, oid)
            self.inspect(f"{source} {name}", blob, path)
            if index:
                current = self.worktree(path)
                if current is not None and current != blob:
                    self.inspect(f"worktree {name}", current, path)

    def scan(self, history: bool) -> int:
        if history and git("rev-parse", "--is-shallow-repository").strip() != b"false":
            raise ValueError("shallow history")
        head = git("rev-parse", "--verify", "HEAD").strip().decode("ascii")
        commits = git("rev-list", head).decode("ascii").splitlines() if history else [head]
        with subprocess.Popen(
            [*GIT, "cat-file", "--batch"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ) as batch:
            self.tree("index", git("ls-files", "--stage", "-z"), batch)
            for commit in commits:
                label = commit[:12]
                # Raw commit covers both identities, trailers and the entire message.
                metadata = git("cat-file", "commit", commit)
                self.inspect(f"{label} metadata", metadata)
                if LOCAL_EMAIL.search(metadata.partition(b"\n\n")[0]):
                    self.errors.add(f"{label} metadata: local email hostname")
                self.tree(label, git("ls-tree", "-rz", commit), batch)
        if batch.returncode:
            raise ValueError("blob reader failed")
        return len(commits)


def read_blob(batch: subprocess.Popen, oid: bytes) -> bytes:
    batch.stdin.write(oid + b"\n")
    batch.stdin.flush()
    actual, kind, size = batch.stdout.readline().split()
    if actual != oid or kind != b"blob":
        raise ValueError("unexpected Git object")
    data = batch.stdout.read(int(size))
    if len(data) != int(size) or batch.stdout.read(1) != b"\n":
        raise ValueError("incomplete Git object")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-history", action="store_true",
                        help="also check every ancestor reachable from HEAD")
    args = parser.parse_args()
    try:
        os.chdir(git("rev-parse", "--show-toplevel").removesuffix(b"\n"))
        scanner = Scanner()
        count = scanner.scan(args.check_history)
    except (OSError, ValueError, subprocess.CalledProcessError):
        print("FAIL: incomplete scan. Check checkout, full Git history and file access.",
              file=sys.stderr)
        return 2
    if scanner.errors:
        for error in sorted(scanner.errors):
            print(error, file=sys.stderr)
        return 1
    print(f"PASS: tracked worktree + index + {count} commit(s) | "
          "0 secrets, 0 forbidden .env files, 0 local paths or identities")
    return 0


if __name__ == "__main__":
    sys.exit(main())
