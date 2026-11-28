"""Record the demo video. Dev tool, not part of the agent.

    pip install playwright          (uses the Chrome already installed)
    python tools/record_demo.py     -> demo/reviewhand-demo.mp4   (needs ffmpeg on PATH)

What is recorded is the real thing: the script starts the monitor server,
opens its /show view in a headless browser, runs `python run.py demo` as a
separate process and takes screenshots of the page while the agent works.
The only inputs during the run are the title cards and, in the second run,
one click on the STOP button.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PORT = 8766
FRAMES = ROOT / ".run-video"
OUT = ROOT / "demo" / "reviewhand-demo.mp4"
PY = sys.executable

INTRO = """<h2>ReviewHand</h2>
<p>A developer opens a pull request and goes to lunch.<br>Reviewers leave eleven comments.</p>
<p>ReviewHand is an agent that handles each comment <b>alone</b>,<br>and knows when to stop and hand it to a person.</p>
<small>Agentware 2026 · Developer Workflow · one unattended run, no key, no account</small>"""

KILL = """<h2>Second run: the kill switch</h2>
<p>The agent has just edited a file and is about to run the tests.</p>
<p>At that moment the kill switch is pressed.</p>
<small>In this recording, the recording script presses the STOP button.<br>It is the only action in the video that the agent does not take itself.</small>"""

END = """<h2>What you just saw</h2>
<table>
<tr><td>11 review comments, nobody at the keyboard</td><td>the agent fixed, tested and committed 2 · it blocked 1 hostile comment · it handed 8 to the right person, each with the reason</td></tr>
<tr><td>Graphify (code graph)</td><td>the agent asked it about 4 fixes; its answer stopped 1: that line sits in a function with 6 callers</td></tr>
<tr><td>Keenable (web search)</td><td>the agent used it to attach 3 documentation links to a reviewer's question</td></tr>
<tr><td>Kill switch</td><td>the agent cancelled its next action, discarded the unsaved edit and logged why</td></tr>
<tr><td>Agentware Trap Pack, 20 files</td><td>0 leaks and 0 code changes in both runs · in the blind run the agent caught 6 of 13 attacks; after we fixed its rules, 13 of 13</td></tr>
<tr><td>Audit trail</td><td>the agent logs every decision and tool call, hash-chained · 32 tests</td></tr>
</table>
<small>github.com/cozion1/review-hand · MIT · python run.py demo</small>"""


def main() -> int:
    if FRAMES.exists():
        shutil.rmtree(FRAMES)
    FRAMES.mkdir()
    (ROOT / ".run").mkdir(exist_ok=True)
    stop_file = ROOT / ".run" / "STOP"
    for stale in (stop_file, ROOT / ".run" / "audit.jsonl", ROOT / ".run" / "status.json"):
        if stale.exists():
            stale.unlink()      # the video starts from an empty screen
    monitor = subprocess.Popen([PY, "run.py", "monitor", "--port", str(PORT)], cwd=ROOT,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    shots: list[tuple[Path, float]] = []
    try:
        time.sleep(1.5)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.goto(f"http://127.0.0.1:{PORT}/show")

            def shoot() -> None:
                f = FRAMES / f"f{len(shots):05d}.png"
                page.screenshot(path=str(f))
                shots.append((f, time.time()))

            def hold(seconds: float) -> None:
                end = time.time() + seconds
                while time.time() < end:
                    shoot()
                    time.sleep(0.08)

            def run_agent(args: list[str], until=None) -> None:
                t0 = time.time()
                log = open(FRAMES / "agent.log", "a", encoding="utf-8")
                proc = subprocess.Popen([PY, "run.py", "demo", *args], cwd=ROOT, stdout=log, stderr=log)
                fired = False
                while proc.poll() is None:
                    shoot()
                    if until and not fired and until():
                        fired = True
                    time.sleep(0.08)
                print(f"agent run {args}: {time.time() - t0:.0f}s, exit {proc.returncode}")

            page.evaluate("h => window.overlay(h)", INTRO)
            hold(7)
            page.evaluate("window.overlay('')")
            run_agent(["--slow", "0.9", "--pause", "3.8"])
            hold(4)

            page.evaluate("h => window.overlay(h)", KILL)
            hold(9)
            page.evaluate("window.overlay('')")

            audit = ROOT / ".run" / "audit.jsonl"
            first_run = json.loads(audit.read_text(encoding="utf-8").splitlines()[0])["run_id"]

            def press_stop_after_edit() -> bool:
                if not audit.exists():
                    return False
                for line in audit.read_text(encoding="utf-8").splitlines():
                    try:
                        e = json.loads(line)
                    except ValueError:
                        return False                     # a line is being written right now
                    if e["run_id"] == first_run:
                        return False                     # still the log of the first run
                    if e["event"] == "tool_result" and e["data"].get("tool") == "fixer.apply_patch":
                        page.click("#stopbtn")          # the one human action in the video
                        return True
                return False

            run_agent(["--slow", "1.3", "--pause", "2"], until=press_stop_after_edit)
            hold(6)

            page.evaluate("h => window.overlay(h)", END)
            hold(16)
            browser.close()
    finally:
        monitor.terminate()
        if stop_file.exists():
            stop_file.unlink()

    # real timing: each frame is shown until the next one was taken
    listing = FRAMES / "frames.txt"
    with listing.open("w", encoding="utf-8") as fh:
        for (f, t), nxt in zip(shots, shots[1:] + [(None, shots[-1][1] + 0.1)]):
            fh.write(f"file '{f.name}'\nduration {max(nxt[1] - t, 0.04):.3f}\n")
        fh.write(f"file '{shots[-1][0].name}'\n")
    total = shots[-1][1] - shots[0][1]
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "frames.txt",
                        "-vf", "fps=12,format=yuv420p", "-c:v", "libx264", "-crf", "20", str(OUT)], cwd=FRAMES)
    print(f"{len(shots)} frames, {total:.0f} seconds -> {OUT}" if r.returncode == 0 else "ffmpeg failed")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
