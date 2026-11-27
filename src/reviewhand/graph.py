"""Decision 3: is this "small" fix really small?

A one-line change inside a function that fifteen other functions call is
not a small change. Before the agent edits a line it asks the code graph:
which function owns this line, and how many other places call it?

Engine 1 - Graphify (https://github.com/Graphify-Labs/graphify):
    `graphify update <repo>` builds graphify-out/graph.json locally from
    the AST, with no LLM and no account. We read the `calls` edges that
    point at the owning function.
Engine 2 - built-in fallback (Python `ast`), used only when Graphify is
    not installed, so a judge can still run the demo with zero installs.

The trace records which engine answered.
"""
from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

MAX_CALLERS = 3


@dataclass
class Impact:
    engine: str
    symbol: str
    callers: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def count(self) -> int:
        return len(self.callers)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["count"] = self.count
        return d


def _graphify_exe() -> str | None:
    exe = shutil.which("graphify")
    if exe:
        return exe
    cand = Path(sys.executable).parent / ("graphify.exe" if sys.platform == "win32" else "graphify")
    return str(cand) if cand.exists() else None


def build_graphify(repo: Path, timeout: int = 120) -> tuple[bool, str]:
    exe = _graphify_exe()
    if not exe:
        return False, "graphify is not installed"
    try:
        r = subprocess.run([exe, "update", "."], cwd=str(repo), capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
    except (subprocess.TimeoutExpired, OSError) as e:
        return False, f"graphify failed: {e}"
    graph = Path(repo) / "graphify-out" / "graph.json"
    if r.returncode != 0 or not graph.exists():
        return False, f"graphify exited {r.returncode}: {(r.stderr or r.stdout)[-200:]}"
    return True, (r.stdout.strip().splitlines() or ["ok"])[1 if len(r.stdout.strip().splitlines()) > 1 else 0]


def _line_no(node: dict) -> int:
    loc = str(node.get("source_location", "L0")).lstrip("L").split("-")[0]
    return int(loc) if loc.isdigit() else 0


def impact_graphify(repo: Path, path: str, line: int) -> Impact | None:
    graph = Path(repo) / "graphify-out" / "graph.json"
    if not graph.exists():
        return None
    data = json.loads(graph.read_text(encoding="utf-8"))
    path = path.replace("\\", "/")
    owners = [n for n in data.get("nodes", [])
              if str(n.get("source_file", "")).replace("\\", "/") == path
              and str(n.get("label", "")).endswith("()") and _line_no(n) <= line]
    if not owners:
        return Impact("graphify", f"{path} (module level)", [], "line is not inside a function")
    owner = max(owners, key=_line_no)
    labels = {n["id"]: n.get("label", n["id"]) for n in data.get("nodes", [])}
    files = {n["id"]: n.get("source_file", "") for n in data.get("nodes", [])}
    callers = sorted({f"{files.get(l['source'], '?')}::{labels.get(l['source'], l['source'])}"
                      for l in data.get("links", [])
                      if l.get("relation") == "calls" and l.get("target") == owner["id"]})
    return Impact("graphify", owner.get("label", owner["id"]), callers)


def impact_builtin(repo: Path, path: str, line: int) -> Impact:
    repo = Path(repo)
    try:
        tree = ast.parse((repo / path).read_text(encoding="utf-8"))
    except (SyntaxError, OSError) as e:
        return Impact("builtin-ast", path, [], f"could not parse: {e}")
    owner = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno <= line <= (node.end_lineno or node.lineno):
            if owner is None or node.lineno > owner.lineno:
                owner = node
    if owner is None:
        return Impact("builtin-ast", f"{path} (module level)", [], "line is not inside a function")
    callers = set()
    for f in repo.rglob("*.py"):
        rel = f.relative_to(repo).as_posix()
        if rel.startswith((".", "graphify-out")):
            continue
        try:
            t = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, OSError):
            continue
        for fn in ast.walk(t):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if rel == path and fn.name == owner.name:
                continue
            for c in ast.walk(fn):
                if isinstance(c, ast.Call):
                    name = getattr(c.func, "id", None) or getattr(c.func, "attr", None)
                    if name == owner.name:
                        callers.add(f"{rel}::{fn.name}()")
    return Impact("builtin-ast", f"{owner.name}()", sorted(callers))


def impact(repo: Path, path: str, line: int) -> Impact:
    return impact_graphify(repo, path, line) or impact_builtin(repo, path, line)
