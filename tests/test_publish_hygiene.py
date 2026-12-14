"""End-to-end checks using disposable Git repositories and synthetic values."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import publish_verified_main as publisher


SCANNER = Path(__file__).resolve().parents[1] / "scripts/check_publish_hygiene.py"
UPSTREAM = "upstream/deeptutor/"
SAMPLE = "sample-identity"
HOST = "Mac-" + "mini-" + SAMPLE
KEY = "sk-" + "x" * 16
ASSIGNMENT = "DEEPSEEK_API_KEY" + "=" + "synthetic"
UNIX = "/home/" + SAMPLE + "/src"
WINDOWS = "C:" + "\\Users\\" + SAMPLE + "\\src"


def git(*args):
    return subprocess.check_output(["git", *args], text=True, stderr=subprocess.PIPE).strip()


def stage(name, content=""):
    file = Path(name)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding="utf-8")
    git("add", "-f", "--", name)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_AUTHOR_NAME",
                "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    git("init", "-q", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.org")
    stage("notes.md", "clean\n")
    git("commit", "-qm", "baseline")
    return tmp_path


def scan(*args, code=0):
    result = subprocess.run(
        [sys.executable, str(SCANNER), *args], text=True, capture_output=True
    )
    assert result.returncode == code, result.stdout + result.stderr
    return result.stdout + result.stderr


def test_clean_template_placeholders_and_untracked_files(repo):
    stage(".env.example", "DEEPSEEK_API_KEY" + "=\n")
    stage("guide.md", "/Users/... /home/... C:" + "\\Users\\...\\src")
    Path("untracked").write_text(KEY)
    git("commit", "-qm", "examples")
    assert "1 commit(s)" in scan()
    assert "2 commit(s)" in scan("--check-history")


@pytest.mark.parametrize("name", [
    ".env", "dir/.env.test", ".env.example.bak", UPSTREAM + ".env.local",
    UPSTREAM + "cert.pem", "config/credentials.json", "id_rsa",
])
def test_blocked_files(repo, name):
    stage(name)
    assert name in scan(code=1)


@pytest.mark.parametrize(("value", "rule"), [
    ("/Users/" + SAMPLE + "/docs", "home path"),
    (UNIX, "home path"),
    (WINDOWS, "home path"),
    (WINDOWS.replace("\\", "\\\\"), "home path"),
    (HOST, "hostname"),
    (KEY, "secret"),
    (ASSIGNMENT, "secret"),
    ("ghp_" + "x" * 20, "secret"),
    ("gho_" + "y" * 20, "secret"),
    ("-----BEGIN " + "RSA PRIVATE KEY" + "-----", "secret"),
    ("-----BEGIN " + "PRIVATE KEY" + "-----", "secret"),
], ids=["mac", "linux", "windows", "escaped-windows", "hostname", "api-key",
        "assignment", "github-pat", "github-oauth", "rsa", "pkcs8"])
def test_worktree_finding_without_echo(repo, value, rule):
    Path("notes.md").write_text("safe\n" + value)
    output = scan(code=1)
    assert f"worktree 'notes.md':2: {rule}" in output
    assert value not in output and SAMPLE not in output


def test_index_is_independent_of_worktree(repo):
    stage("notes.md", KEY)
    Path("notes.md").write_text("reverted")
    assert "index 'notes.md'" in scan(code=1)


def test_vendor_docs_excluded_but_secrets_scanned(repo):
    stage(UPSTREAM + "guide/home/" + "screen.md", UNIX)
    scan()
    stage(UPSTREAM + "tests/services/fetch/test_fetch_providers.py", KEY)
    assert "secret" in scan(code=1)


def test_first_party_lab_is_checked(repo):
    stage(UPSTREAM + "web/app/(workspace)/eval-lab/page.tsx", WINDOWS)
    assert "home path" in scan(code=1)


def test_template_and_binary_not_exempt(repo):
    stage(".env.example", ASSIGNMENT)
    Path("notes.md").write_bytes(b"\xff\x00" + UNIX.encode("utf-16le"))
    output = scan(code=1)
    assert "secret" in output and "home path" in output


def test_filename_redaction(repo):
    stage("nested/" + KEY)
    output = scan(code=1)
    assert "redacted filename" in output and KEY not in output


def test_symlink_checks_target_name_without_following(repo):
    Path("private").write_text(KEY)
    Path("link").symlink_to("private")
    git("add", "link")
    scan()
    Path("link").unlink()
    Path("link").symlink_to(UNIX)
    assert "home path" in scan(code=1)


def test_head_message_author_and_committer(repo, monkeypatch):
    monkeypatch.setenv("GIT_COMMITTER_NAME", HOST)
    git("commit", "--allow-empty", "--author", f"{UNIX} <a@example.org>", "-qm", KEY)
    output = scan(code=1)
    assert all(item in output for item in ("metadata", "home path", "hostname", "secret"))
    assert all(item not in output for item in (KEY, UNIX, HOST))


def test_local_email_domain(repo):
    git("commit", "--allow-empty", "--author", "Test <test@machine>", "-qm", "new")
    assert "local email hostname" in scan(code=1)


def test_deleted_history_and_old_metadata(repo):
    stage("old.txt", KEY)
    stage("nested/.env")
    git("commit", "-qm", "old " + HOST)
    old = git("rev-parse", "HEAD")[:12]
    git("rm", "-q", "old.txt", "nested/.env")
    git("commit", "-qm", "remove files")
    scan()
    output = scan("--check-history", code=1)
    assert old in output and "secret" in output and "tracked .env" in output
    assert "hostname" in output and HOST not in output and KEY not in output


def test_head_is_checked_even_if_index_cleaned(repo):
    stage("notes.md", KEY)
    git("commit", "-qm", "bad snapshot")
    stage("notes.md", "fixed")
    assert git("rev-parse", "HEAD")[:12] in scan(code=1)


def test_incomplete_history_fails_closed(repo, monkeypatch):
    git("clone", "-q", "--depth=1", repo.as_uri(), "shallow")
    monkeypatch.chdir("shallow")
    assert "incomplete scan" in scan("--check-history", code=2)


def test_publish_guardrails_and_local_push(repo, monkeypatch):
    remote = str(repo / "local.git")
    git("init", "-q", "--bare", remote)
    git("remote", "add", "origin", remote)
    with pytest.raises(ValueError, match="push URL"):
        publisher.publish(False)
    monkeypatch.setattr(publisher, "ORIGIN", remote)
    git("checkout", "-qb", "feature")
    with pytest.raises(ValueError, match="main branch"):
        publisher.publish(False)
    git("checkout", "-q", "main")
    Path("notes.md").write_text("edited")
    with pytest.raises(ValueError, match="changes"):
        publisher.publish(False)
    git("restore", "notes.md")
    assert publisher.publish(True) == 0
    assert git("ls-remote", remote) == ""
    assert publisher.publish(False) == 0
    published = git("rev-parse", "HEAD")
    git("commit", "--allow-empty", "-qm", KEY)
    git("commit", "--allow-empty", "-qm", "clean tip")
    assert publisher.publish(False) != 0
    assert git("ls-remote", remote, "refs/heads/main").split()[0] == published
