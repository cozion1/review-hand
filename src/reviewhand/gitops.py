"""The few git operations the agent is allowed to perform, and no others.

There is no push to a protected branch, no force, no merge and no branch
deletion in this file, so the agent cannot do them whatever it is told.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

_ID = ["-c", "user.name=reviewhand", "-c", "user.email=reviewhand@localhost", "-c", "commit.gpgsign=false",
       "-c", "core.autocrlf=false"]


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *_ID, *args], cwd=str(repo), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])} failed: {r.stderr.strip()[-300:]}")
    return r.stdout.strip()


def init_repo(repo: Path, message: str = "pull request branch as received") -> str:
    git(repo, "init", "-q", "-b", "pr-branch")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return head(repo)


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "--short", "HEAD")


def commit_file(repo: Path, path: str, message: str) -> str:
    git(repo, "add", "--", path)
    git(repo, "commit", "-q", "-m", message)
    return head(repo)


def discard_changes(repo: Path) -> None:
    git(repo, "checkout", "-q", "--", ".")


def revert(repo: Path, sha: str) -> str:
    git(repo, "revert", "--no-edit", sha)
    return head(repo)


def diff_stat(repo: Path, sha: str) -> str:
    return git(repo, "show", "--stat", "--format=%h %s", sha)
