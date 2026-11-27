# AGENT.md: how ReviewHand works

## Trigger, job, result

- **Trigger:** a reviewer posts a comment on a pull request. In this repository that is a
  JSON file appearing in the pull request's `inbox/` folder (`python run.py watch` polls it).
- **Job:** decide what that comment needs and do it, with nobody watching.
- **Result:** the comment ends in exactly one of five outcomes (`fixed`, `to_author`,
  `to_lead`, `blocked`, `to_human`), with the reason written to the audit trail and, when a
  person is needed, a note that tells that person what to look at.

## One comment, step by step

```
comment arrives
  |
  0. readable?  ---------------- no --> to_human (unreadable / empty / oversized)
  1. guardrails.scan_injection -- hit --> blocked   (label + note to maintainer, nothing else)
  2. classify.classify  -> kind + confidence
        heated ----------------------> reader.read_heated -> to_lead (no reply to reviewer)
        confidence < 0.7 or unclear --> to_human
        question --------------------> keenable.search -> label needs-author -> to_author
        small_fix
          3. guardrails.check_path --- no --> to_human
          4. fixer.build_patch ------- none -> to_human
          5. guardrails.check_patch -- no --> to_human
          6. graph.impact (Graphify) - >3 callers --> to_human
          7. fixer.apply_patch
          8. runner.run_tests -------- fail --> git.discard_changes --> to_human
          9. git.commit -> platform.reply -> platform.resolve --> fixed
```

Before every numbered tool call the agent checks the kill switch, and it writes the call and
its result to the audit trail (`Agent.tool` in `src/reviewhand/agent.py`).

## Tools the agent can call

| Tool | File | Effect |
| --- | --- | --- |
| `fixer.build_patch` / `fixer.apply_patch` | `fixer.py` | Replace specific lines in one file of the workspace |
| `graph.impact` | `graph.py` | Read Graphify's `graph.json`; count callers of the function that owns a line |
| `runner.run_tests` | `runner.py` | Run the configured test command with a timeout and a stripped environment |
| `git.commit`, `git.discard_changes` | `gitops.py` | Commit one file; throw away uncommitted edits |
| `keenable.search` | `search.py` | One web search; returns titles and https links |
| `reader.read_heated` | `reader.py` | Build the hand-over note for a heated comment |
| `platform.reply`, `.resolve`, `.label`, `.escalate` | `platform.py` | Write to the pull request (in this repo: the outbox folder) |

That is the whole list. The agent has no shell tool, no file-read tool outside the
workspace, no network tool besides the search call, and no git push.

## Modules

| File | Role |
| --- | --- |
| `agent.py` | The loop and the five outcomes |
| `guardrails.py` | Injection scan, path rules, patch rules, egress filter |
| `classify.py` | Comment kind and confidence |
| `reader.py` | The reading layer for heated comments |
| `fixer.py`, `graph.py`, `runner.py`, `gitops.py`, `search.py` | The tools |
| `platform.py` | Where comments come from and answers go |
| `audit.py`, `killswitch.py`, `monitor.py` | Audit trail, kill switch, live page |
| `cli.py` | Commands |

## Why there is no language model in the loop (yet)

Every decision the agent takes today can be made by a rule that a reviewer of this code can
read in a minute, so that is how it is made. A model would help in two places, and the code
is shaped for it:

1. `classify.classify` returns a `Verdict(kind, confidence, reasons, engine)`. A model can
   propose the verdict; the rules stay as a second opinion, and disagreement lowers
   confidence, which sends the comment to a human.
2. `reader.read_heated` returns a `Reading` whose quote is verified to be a real substring of
   the comment and whose history claim is checked against the record. A model could write
   the "what is bothering them" sentence; the two verifications stay in code.

The model would never see a comment that failed step 1, and its output would never be
executed: only the two exact fix shapes in `fixer.py` change code.

## The reading layer

Most review tools treat an angry comment as one more task. ReviewHand treats it as a
situation between two people. It does not answer the reviewer. It tells the team lead:

```
WHAT IS BOTHERING RUTH: The reviewer feels they already raised this and were not heard.
  The anger is about repetition, not about this one line.
THEIR WORDS: "Again raw maths on money?"
CHECKED AGAINST THE RECORD: Confirmed in the record: ruth raised the same subject
  (amount, before, every, maths) on 2026-11-12 in comment h-07 on cart/checkout.py.
DO NOT: Do not explain why the code is right. Do not answer the tone.
A PERSON COULD OPEN WITH: "You raised this before and it came back. That is on us, not on you."
```

If the reviewer says "again" and the record shows no earlier comment, the note says
"Not found in the record" instead of taking the reviewer's word or the author's side.

## Failure handling

| What goes wrong | What the agent does |
| --- | --- |
| Comment file is not valid JSON | `to_human: unreadable_comment`, continues with the next comment |
| Comment has no text, or is over 8000 characters | `to_human`, nothing changed |
| Comment points at a line that does not exist | `to_human: no_exact_fix` |
| Tests fail or time out after a fix | Roll back, `to_human: tests_failed` with the test output |
| Search is down or rate limited | Label the question for the author without links, and say the search was unavailable |
| Graphify is not installed | Use the built-in call counter, record `engine: builtin-ast` |
| Any unexpected exception | Discard uncommitted edits, log the error, tell the author, continue with the next comment |
| More than 12 tool calls for one comment | Stop that comment (`to_human`) |
