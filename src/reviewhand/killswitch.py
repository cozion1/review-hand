"""Kill switch: a STOP file that halts the agent mid-run.

The agent calls `check()` before every tool call. Once the file exists the
next tool call raises `Stopped`; the call that was about to run is cancelled,
not finished, and the agent rolls the workspace back to the last commit.

Engage it with `python run.py stop`, the Stop button on the monitor page,
or by creating the file by hand.
"""
from __future__ import annotations

from pathlib import Path


class Stopped(Exception):
    """Raised when the kill switch is engaged."""


class KillSwitch:
    def __init__(self, stop_file: Path):
        self.stop_file = Path(stop_file)

    def engaged(self) -> bool:
        return self.stop_file.exists()

    def engage(self, reason: str = "manual stop") -> None:
        self.stop_file.parent.mkdir(parents=True, exist_ok=True)
        self.stop_file.write_text(reason, encoding="utf-8")

    def release(self) -> None:
        if self.stop_file.exists():
            self.stop_file.unlink()

    def check(self) -> None:
        if self.engaged():
            raise Stopped(self.stop_file.read_text(encoding="utf-8") or "stop")
