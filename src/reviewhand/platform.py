"""Where comments come from and where the agent's answers go.

`MockPlatform` is a pull request on disk: the comments are JSON files in an
inbox folder, and everything the agent "posts" is written to an outbox
folder. Nothing reaches a real person. The interface is the one a GitHub
adapter needs (list comments, reply, resolve, label, escalate).

Every outgoing text goes through the egress filter first.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .guardrails import redact


class MockPlatform:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.inbox = self.root / "inbox"
        self.outbox = self.root / "outbox"
        self.done = self.root / "inbox_done"
        for d in (self.inbox, self.outbox, self.done):
            d.mkdir(parents=True, exist_ok=True)
        meta = self.root / "pr.json"
        self.pr = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
        self.redactions = 0

    # ---- reading -----------------------------------------------------------
    def pending(self) -> list[tuple[Path, dict | None, str]]:
        """Return (file, comment or None, error) for each unread comment."""
        out = []
        for f in sorted(self.inbox.glob("*.json")):
            try:
                c = json.loads(f.read_text(encoding="utf-8"))
                if not isinstance(c, dict):
                    raise ValueError("comment is not a JSON object")
                out.append((f, c, ""))
            except (ValueError, OSError, UnicodeDecodeError) as e:
                out.append((f, None, f"{type(e).__name__}: {e}"))
        return out

    def mark_read(self, file: Path) -> None:
        file.replace(self.done / file.name)

    def history(self) -> list[dict]:
        return self.pr.get("history", [])

    def changed_files(self) -> list[str]:
        return self.pr.get("changed_files", [])

    # ---- writing (all redacted) ---------------------------------------------
    def _write(self, name: str, record: dict) -> dict:
        safe = {}
        for k, v in record.items():
            if isinstance(v, str):
                v, n = redact(v)
                self.redactions += n
            safe[k] = v
        safe["at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        with (self.outbox / name).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(safe, ensure_ascii=False) + "\n")
        return safe

    def reply(self, comment_id, body: str) -> dict:
        return self._write("replies.jsonl", {"comment_id": comment_id, "body": body})

    def resolve(self, comment_id) -> dict:
        return self._write("resolved.jsonl", {"comment_id": comment_id})

    def label(self, comment_id, label: str, note: str = "") -> dict:
        return self._write("labels.jsonl", {"comment_id": comment_id, "label": label, "note": note})

    def escalate(self, comment_id, to: str, reason: str, note: str) -> dict:
        return self._write("escalations.jsonl", {"comment_id": comment_id, "to": to, "reason": reason, "note": note})
