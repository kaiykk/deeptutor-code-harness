"""Publish an independently approved milestone after it has been merged into main."""

import argparse
from pathlib import Path
import subprocess
import sys


ORIGIN = "https://github.com/kaiykk/deeptutor-code-harness.git"
SCANNER = Path(__file__).with_name("check_publish_hygiene.py").resolve()


def git(*args: str) -> str:
    return subprocess.check_output(
        ["git", *args], text=True, stderr=subprocess.DEVNULL
    ).rstrip("\n")


def publish(dry_run: bool) -> int:
    if git("branch", "--show-current") != "main":
        raise ValueError("check out the approved local main branch")
    if git("remote", "get-url", "--push", "--all", "origin") != ORIGIN:
        raise ValueError("origin must have exactly one push URL for the project")
    sha = git("rev-parse", "--verify", "HEAD")
    result = subprocess.run([sys.executable, str(SCANNER), "--check-history"])
    if result.returncode:
        return result.returncode
    if git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("staged or unstaged changes to tracked files")
    if git("rev-parse", "--verify", "refs/heads/main") != sha:
        raise ValueError("main moved during verification")
    if dry_run:
        print(f"Dry run: verified {sha} for origin/main")
        return 0
    # Pin the reviewed object and prevent following unrelated annotated tags.
    git("push", "--no-follow-tags", "origin", f"{sha}:refs/heads/main")
    if git("ls-remote", "--exit-code", ORIGIN, "refs/heads/main") != f"{sha}\trefs/heads/main":
        raise ValueError("remote main does not match the verified commit")
    print(f"Published and verified origin/main at {sha}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="check locally without pushing")
    args = parser.parse_args()
    try:
        return publish(args.dry_run)
    except ValueError as exc:
        print(f"Publish check failed: {exc}", file=sys.stderr)
    except (OSError, subprocess.CalledProcessError):
        print("Git operation failed. Check branch, origin, access and remote status.",
              file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
