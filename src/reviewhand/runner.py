"""Run the project's own test suite. The only command the agent executes.

The command comes from the agent's configuration, never from a comment.
It runs with a timeout and a stripped environment: no API keys, tokens or
other secrets from the host are visible to the code under test.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SAFE_ENV_KEYS = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "PATHEXT", "COMSPEC")
DEFAULT_TEST_CMD = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"]


def run_tests(repo: Path, cmd: list[str] | None = None, timeout: int = 120) -> dict:
    env = {k: os.environ[k] for k in SAFE_ENV_KEYS if k in os.environ}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        r = subprocess.run(cmd or DEFAULT_TEST_CMD, cwd=str(repo), capture_output=True, text=True,
                           timeout=timeout, env=env, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return {"passed": False, "exit_code": None, "tail": f"timed out after {timeout}s"}
    except OSError as e:
        return {"passed": False, "exit_code": None, "tail": f"could not start tests: {e}"}
    text = r.stdout + "\n" + r.stderr
    for p in (str(repo), str(repo).replace("\\", "/")):   # no local paths in traces
        text = text.replace(p, "<workspace>")
    tail = "\n".join(text.strip().splitlines()[-12:])
    return {"passed": r.returncode == 0, "exit_code": r.returncode, "tail": tail}
