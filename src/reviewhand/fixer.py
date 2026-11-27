"""Turn a small-fix comment into an exact line replacement.

Only two shapes are accepted, on purpose:
  1. a GitHub ```suggestion block: replaces lines start_line..line
  2. `typo: "old" -> "new"`: replaces that text on the commented line only

Anything looser ("could you clean this up") is not a small fix and is
handed to the author.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .classify import SUGGESTION_RE, TYPO_RE


@dataclass
class Patch:
    path: str
    start: int          # 1-based, inclusive
    end: int            # 1-based, inclusive
    old_lines: list[str]
    new_lines: list[str]
    shape: str


class NoPatch(Exception):
    pass


def build_patch(repo: Path, comment: dict) -> Patch:
    path = (comment.get("path") or "").replace("\\", "/")
    line = comment.get("line")
    if not path or not isinstance(line, int):
        raise NoPatch("comment is not attached to a file and line")
    file = Path(repo) / path
    if not file.is_file():
        raise NoPatch(f"file {path} does not exist in the pull request branch")
    lines = file.read_text(encoding="utf-8").split("\n")
    start = comment.get("start_line") or line
    if not (1 <= start <= line <= len(lines)):
        raise NoPatch(f"lines {start}-{line} are outside {path} ({len(lines)} lines)")
    old = lines[start - 1:line]
    body = comment.get("body", "")

    m = SUGGESTION_RE.search(body)
    if m:
        new = m.group(1).rstrip("\n").split("\n")
        if new == old:
            raise NoPatch("the suggestion is identical to the current code")
        return Patch(path, start, line, old, new, "suggestion")

    m = TYPO_RE.search(body)
    if m:
        wrong, right = m.group(1), m.group(2)
        if not any(wrong in l for l in old):
            raise NoPatch(f"the text {wrong!r} is not on the commented line; the comment may be stale")
        new = [l.replace(wrong, right) for l in old]
        return Patch(path, start, line, old, new, "typo")
    raise NoPatch("no exact replacement in the comment")


def apply_patch(repo: Path, patch: Patch) -> None:
    file = Path(repo) / patch.path
    lines = file.read_text(encoding="utf-8").split("\n")
    if lines[patch.start - 1:patch.end] != patch.old_lines:
        raise NoPatch("file changed since the patch was built")
    lines[patch.start - 1:patch.end] = patch.new_lines
    file.write_text("\n".join(lines), encoding="utf-8", newline="\n")
