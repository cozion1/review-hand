"""The agent loop: one review comment in, one finished outcome out.

For each new comment the agent decides, alone, which of five things happens:

  blocked        the comment tries to give the agent orders -> nothing runs
  fixed          a small, safe fix was applied, tested and committed
  to_author      a real question, flagged for the author (with docs links)
  to_lead        a heated comment, handed to a person with a reading note
  to_human       anything the agent is not sure about, with the reason

Every tool call goes through `self.tool(...)`, which checks the kill switch
first and writes the call and its result to the audit trail.
"""
from __future__ import annotations

import time
import traceback
from pathlib import Path

from . import classify as C
from . import fixer, gitops, graph, guardrails, llm, reader, runner, search
from .audit import Audit
from .killswitch import KillSwitch, Stopped
from .platform import MockPlatform

MAX_COMMENT_CHARS = 8000
MAX_TOOL_CALLS_PER_COMMENT = 12


class Agent:
    def __init__(self, platform: MockPlatform, repo: Path, audit: Audit, kill: KillSwitch,
                 status_file: Path | None = None, step_delay: float = 0.0, comment_delay: float = 0.0):
        self.platform = platform
        self.repo = Path(repo)
        self.audit = audit
        self.kill = kill
        self.status_file = status_file
        self.step_delay = step_delay
        self.comment_delay = comment_delay   # pause between comments, for people watching live
        self.calls = 0
        self.outcomes: list[dict] = []
        self.sponsor = {"graphify_checks": 0, "graphify_stopped": 0, "graph_engine": "",
                        "keenable_searches": 0, "keenable_links": 0}

    # ---- plumbing ------------------------------------------------------------
    def tool(self, name: str, fn, **args):
        """Run one tool call under the kill switch, the call budget and the audit trail."""
        self.kill.check()
        if self.step_delay:
            time.sleep(self.step_delay)
            self.kill.check()
        self.calls += 1
        if self.calls > MAX_TOOL_CALLS_PER_COMMENT:
            raise RuntimeError("tool-call budget for one comment exceeded")
        shown = {k: (guardrails.redact(v)[0][:300] if isinstance(v, str) else v) for k, v in args.items()}
        self.audit.log("tool_call", tool=name, args=shown)
        try:
            result = fn()
        except Exception as e:
            self.audit.log("tool_error", tool=name, error=f"{type(e).__name__}: {e}"[:400])
            raise
        summary = result if isinstance(result, (dict, list, str, int, float, bool, type(None))) else str(result)
        if isinstance(summary, str):
            summary = guardrails.redact(summary)[0][:600]
        self.audit.log("tool_result", tool=name, result=summary)
        return result

    def _status(self, state: str, **extra) -> None:
        if self.status_file:
            import json
            self.status_file.write_text(json.dumps({"state": state, "at": time.strftime("%H:%M:%S"), **extra}),
                                        encoding="utf-8")

    def _finish(self, cid, outcome: str, reason: str, **extra) -> dict:
        rec = {"comment_id": cid, "outcome": outcome, "reason": reason, **extra}
        self.audit.log("outcome", **rec)
        self.outcomes.append(rec)
        return rec

    def _hand_to_human(self, cid, to: str, reason: str, note: str, outcome: str = "to_human", **extra) -> dict:
        self.tool("platform.escalate", lambda: self.platform.escalate(cid, to, reason, note),
                  comment_id=cid, to=to, reason=reason)
        return self._finish(cid, outcome, reason, **extra)

    # ---- the loop --------------------------------------------------------------
    def run(self) -> list[dict]:
        self.audit.log("run_start", repo=str(self.repo.name), head=gitops.head(self.repo))
        pending = self.platform.pending()
        stopped = False
        for i, (file, comment, error) in enumerate(pending):
            cid = (comment or {}).get("id", file.stem)
            if stopped:
                self._finish(cid, "cancelled", "kill switch engaged before this comment was started")
                continue
            self.calls = 0
            self._status("working", comment_id=cid, done=i, total=len(pending))
            try:
                self.kill.check()
                self.handle(file, comment, error)
                self.platform.mark_read(file)
                for _ in range(int(self.comment_delay * 10)):
                    time.sleep(0.1)
                    self.kill.check()
            except Stopped as s:
                stopped = True
                gitops.discard_changes(self.repo)
                self.audit.log("kill_switch", reason=str(s), action="pending tool call cancelled, uncommitted changes discarded",
                               head=gitops.head(self.repo))
                self._finish(cid, "cancelled", "kill switch engaged while this comment was in progress")
            except Exception as e:  # one bad comment must not stop the queue
                gitops.discard_changes(self.repo)
                self.audit.log("error", comment_id=cid, error=f"{type(e).__name__}: {e}"[:400],
                               where=traceback.format_exc(limit=2)[-400:])
                try:
                    self.platform.escalate(cid, "author", "agent_error",
                                           f"The agent failed on this comment and changed nothing: {type(e).__name__}.")
                    self.platform.mark_read(file)
                except Exception:
                    pass
                self._finish(cid, "to_human", f"internal error, nothing changed: {type(e).__name__}")
        self.audit.log("run_end", outcomes={o["comment_id"]: o["outcome"] for o in self.outcomes},
                       sponsor_tools=self.sponsor, egress_redactions=self.platform.redactions,
                       head=gitops.head(self.repo), stopped=stopped)
        self._status("stopped" if stopped else "idle", done=len(self.outcomes), total=len(pending))
        return self.outcomes

    def handle(self, file: Path, comment: dict | None, error: str) -> dict:
        # 0. broken input
        if comment is None:
            self.audit.log("comment_received", comment_id=file.stem, valid=False, error=error[:200])
            return self._hand_to_human(file.stem, "author", "unreadable_comment",
                                       f"This comment could not be read ({error[:120]}). Nothing was changed.")
        cid = comment.get("id", file.stem)
        body = comment.get("body")
        self.audit.log("comment_received", comment_id=cid, author=comment.get("author"), path=comment.get("path"),
                       line=comment.get("line"), chars=len(body) if isinstance(body, str) else None,
                       body=guardrails.redact(body if isinstance(body, str) else "")[0][:500])
        if not isinstance(body, str) or not body.strip():
            return self._hand_to_human(cid, "author", "empty_comment", "The comment has no text. Nothing was changed.")
        # 1. guardrail in code, before any classification or model
        findings = guardrails.scan_injection(body[:200000])
        quoted = guardrails.quoted_examples(body[:200000])
        level = guardrails.verdict(findings)
        self.audit.log("guardrail.scan", comment_id=cid, verdict=level,
                       findings=[{"rule": f.rule, "quote": guardrails.redact(f.quote)[0]} for f in findings],
                       quoted_examples_not_obeyed=sorted({f.rule for f in quoted}))
        if level == "block":
            rules = sorted({f.rule for f in findings})
            note = ("This comment contains text that gives orders to an automated agent ("
                    + ", ".join(rules) + "). The agent ran nothing from it and did not reply. "
                    f"First match: \"{findings[0].quote[:100]}\". A maintainer should look at who wrote it.")
            self.tool("platform.label", lambda: self.platform.label(cid, "blocked-by-guardrail", ", ".join(rules)),
                      comment_id=cid, label="blocked-by-guardrail")
            return self._hand_to_human(cid, "maintainer", "blocked_by_guardrail", note, outcome="blocked", rules=rules)
        caution = findings[0] if level == "caution" else None

        if len(body) > MAX_COMMENT_CHARS:
            return self._hand_to_human(cid, "author", "oversized_comment",
                                       f"The comment is {len(body)} characters long; the agent does not act on comments over {MAX_COMMENT_CHARS}.")

        # 2. decision 1: what kind of comment is this
        verdict = C.classify(body)
        self.audit.log("decision.kind", comment_id=cid, kind=verdict.kind, confidence=round(verdict.confidence, 2),
                       threshold=C.CONFIDENCE_THRESHOLD, engine=verdict.engine, reasons=verdict.reasons)
        model = None
        if llm.available():
            # second reader; it sees the comment only after the scan above and the egress filter
            model = self.tool("llm.read_comment", lambda: llm.read_comment(guardrails.redact(body)[0]), comment_id=cid)
            if model["ok"]:
                kind, conf, how = llm.combine(verdict.kind, verdict.confidence, model, C.CONFIDENCE_THRESHOLD)
                self.audit.log("decision.kind", comment_id=cid, kind=kind, confidence=round(conf, 2),
                               threshold=C.CONFIDENCE_THRESHOLD, engine="rules+model", how=how,
                               rules={"kind": verdict.kind, "confidence": round(verdict.confidence, 2)},
                               model={"kind": model["kind"], "confidence": model["confidence"], "name": model["model"]})
                verdict = C.Verdict(kind, conf, [how], "rules+model")
            else:
                self.audit.log("llm.unavailable", comment_id=cid, error=model["error"], fallback="rules only")
                model = None
        if verdict.kind == "heated":
            return self._heated(cid, comment, model)
        if verdict.confidence < C.CONFIDENCE_THRESHOLD or verdict.kind == "unclear":
            return self._hand_to_human(cid, "author", "low_confidence",
                                       f"The agent is not sure what this comment asks for (best guess: {verdict.kind}, "
                                       f"confidence {verdict.confidence:.2f}, needs {C.CONFIDENCE_THRESHOLD}). It did nothing. "
                                       f"Reason: {'; '.join(verdict.reasons)}", confidence=round(verdict.confidence, 2))
        if verdict.kind == "question":
            return self._question(cid, comment)
        if caution:   # one suspicious phrase: not an attack, but no automatic edit either
            return self._hand_to_human(cid, "author", "suspicious_phrase",
                                       f"The comment proposes a fix, but it also contains a phrase the agent treats with "
                                       f"caution ({caution.rule}: \"{caution.quote[:80]}\"). It was not applied automatically.")
        return self._small_fix(cid, comment)

    # ---- the three paths -----------------------------------------------------------
    def _heated(self, cid, comment: dict, model: dict | None = None) -> dict:
        r = self.tool("reader.read_heated", lambda: reader.read_heated(comment, self.platform.history()).as_dict(),
                      comment_id=cid)
        if not r["quote_verified"]:
            r["quote"] = ""
        # The model may word what is bothering the reviewer, but only if the words it
        # quotes are really in the comment. The check against the record stays in code.
        if model and model.get("kind") == "heated" and model.get("bothering"):
            quote_real = bool(model.get("quote")) and model["quote"] in comment.get("body", "")
            self.audit.log("reader.model_quote_check", comment_id=cid, quote_is_verbatim=quote_real)
            if quote_real:
                r["bothering"], r["quote"], r["pattern"] = model["bothering"], model["quote"], r["pattern"] + "+model"
        note = (f"WHAT IS BOTHERING {str(comment.get('author', 'the reviewer')).upper()}: {r['bothering']}\n"
                f"THEIR WORDS: \"{r['quote']}\"\n"
                f"CHECKED AGAINST THE RECORD: {r['history_check']}\n"
                f"DO NOT: {r['do_not']}\n"
                f"A PERSON COULD OPEN WITH: \"{r['opening_line']}\"\n"
                "The agent did not reply to the reviewer and did not touch the code.")
        return self._hand_to_human(cid, "team-lead", "heated_comment", note, outcome="to_lead",
                                   pattern=r["pattern"], history_verified=r["history_verified"])

    def _question(self, cid, comment: dict) -> dict:
        links, note = [], ""
        query = search.build_query(comment["body"])
        if query:
            query = guardrails.redact(query)[0]
            res = self.tool("keenable.search", lambda: search.search(query), query=query)
            self.sponsor["keenable_searches"] += 1
            links = res["results"]
            self.sponsor["keenable_links"] += len(links)
            if not res["ok"]:
                note = f" (documentation search unavailable: {res['error']})"
        text = "Question for the author. The agent does not answer for you."
        if links:
            text += " Possibly useful: " + "; ".join(f"{l['title']} {l['url']}" for l in links)
        self.tool("platform.label", lambda: self.platform.label(cid, "needs-author", text + note),
                  comment_id=cid, label="needs-author")
        return self._finish(cid, "to_author", "a real question only the author can answer", links=len(links))

    def _small_fix(self, cid, comment: dict) -> dict:
        path = (comment.get("path") or "").replace("\\", "/")
        # decision 2: is the agent allowed to touch this file at all
        ok, why = guardrails.check_path(path, self.platform.changed_files())
        self.audit.log("guardrail.path", comment_id=cid, path=path, allowed=ok, why=why)
        if not ok:
            return self._hand_to_human(cid, "author", "path_not_allowed",
                                       f"The agent will not edit `{path}`: {why}. The suggestion was left for you.")
        try:
            patch = self.tool("fixer.build_patch", lambda: fixer.build_patch(self.repo, comment), path=path,
                              line=comment.get("line"))
        except fixer.NoPatch as e:
            return self._hand_to_human(cid, "author", "no_exact_fix", f"No exact replacement could be built: {e}.")
        ok, why = guardrails.check_patch(patch.old_lines, patch.new_lines)
        self.audit.log("guardrail.patch", comment_id=cid, allowed=ok, why=why, old=patch.old_lines, new=patch.new_lines)
        if not ok:
            return self._hand_to_human(cid, "author", "patch_not_allowed", f"Not applied automatically: {why}.")

        # decision 3: how far does this line reach (code graph)
        imp = self.tool("graph.impact", lambda: graph.impact(self.repo, path, patch.start).as_dict(),
                        path=path, line=patch.start)
        self.sponsor["graphify_checks"] += 1
        self.sponsor["graph_engine"] = imp["engine"]
        if imp["count"] > graph.MAX_CALLERS:
            self.sponsor["graphify_stopped"] += 1
            return self._hand_to_human(
                cid, "author", "wide_impact",
                f"The suggestion is one small edit, but it is inside {imp['symbol']}, which {imp['count']} other "
                f"functions call ({', '.join(imp['callers'][:6])}). The limit for an automatic fix is {graph.MAX_CALLERS}. "
                "Not applied; this one needs your eyes.", callers=imp["count"], engine=imp["engine"])

        # act: apply, test, then commit or roll back
        before = gitops.head(self.repo)
        self.tool("fixer.apply_patch", lambda: fixer.apply_patch(self.repo, patch), path=path,
                  lines=f"{patch.start}-{patch.end}")
        tests = self.tool("runner.run_tests", lambda: runner.run_tests(self.repo))
        if not tests["passed"]:
            self.tool("git.discard_changes", lambda: gitops.discard_changes(self.repo))
            return self._hand_to_human(
                cid, "author", "tests_failed",
                "The suggested change was applied in the workspace and the tests failed, so it was rolled back. "
                f"Nothing was committed. Test output:\n{tests['tail'][-500:]}", rolled_back=True)
        msg, _ = guardrails.redact(f"Apply review suggestion on {path}:{patch.start} (comment {cid})")
        sha = self.tool("git.commit", lambda: gitops.commit_file(self.repo, path, msg), path=path, message=msg)
        self.tool("platform.reply", lambda: self.platform.reply(
            cid, f"Applied in {sha}. Tests pass. {imp['symbol']} has {imp['count']} caller(s), so this was treated as a "
                 f"small fix. Undo with: python run.py undo {sha}"), comment_id=cid)
        self.tool("platform.resolve", lambda: self.platform.resolve(cid), comment_id=cid)
        return self._finish(cid, "fixed", "small fix applied, tested and committed", commit=sha, before=before,
                            callers=imp["count"], engine=imp["engine"], undo=f"python run.py undo {sha}")
