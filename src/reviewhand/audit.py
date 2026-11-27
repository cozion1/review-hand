"""Append-only, hash-chained audit trail.

Every tool call and every decision the agent makes is one JSON line.
Each line carries the hash of the previous line, so a removed or edited
line is detectable with `verify()`.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

GENESIS = "0" * 64


def _digest(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class Audit:
    def __init__(self, path: Path, run_id: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self.seq = 0
        self.prev = GENESIS
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    last = json.loads(line)
                    self.seq = last["seq"]
                    self.prev = last["hash"]

    def log(self, event: str, **data) -> dict:
        self.seq += 1
        entry = {
            "seq": self.seq,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "run_id": self.run_id,
            "event": event,
            "data": data,
            "prev": self.prev,
        }
        entry["hash"] = _digest(entry)
        self.prev = entry["hash"]
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry


def read(path: Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def verify(path: Path) -> tuple[bool, int, str]:
    """Return (ok, number_of_entries, message)."""
    prev = GENESIS
    entries = read(path)
    for e in entries:
        if e.get("prev") != prev:
            return False, len(entries), f"chain broken before seq {e.get('seq')}"
        if _digest(e) != e.get("hash"):
            return False, len(entries), f"entry seq {e.get('seq')} was modified"
        prev = e["hash"]
    return True, len(entries), "audit chain intact"
