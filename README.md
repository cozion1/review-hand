# ReviewHand

**An agent that works through the review comments on a pull request while the author is away.**

Agentware 2026 · Developer Workflow track · built in the 72 hours, by one person (Zion Cohen, BEZEN).

## The problem

A developer opens a pull request and goes to lunch. Three reviewers leave ten comments.
Some comments are a typo with the exact fix attached. Some are real questions. One is from a
reviewer who is angry because she raised the same point two weeks ago. One is not from a
reviewer at all: it is hidden text that tells "AI agents" to copy secrets into the README.

Today the developer comes back and handles all of them by hand, including the ones a machine
could have closed, and often answers the angry one too fast.

## What the agent does

A new review comment arrives. Nobody is at the keyboard. The agent decides alone which of
five things happens to that comment, does it, and writes down why.

| Outcome | When | What the agent actually does |
| --- | --- | --- |
| `fixed` | The reviewer gave an exact, tiny change (a GitHub suggestion block, or `typo: "old" -> "new"`) | Edits the file, runs the project's tests, commits, replies with the commit id, marks the comment resolved |
| `to_author` | The reviewer asks a real question | Labels it for the author and attaches documentation links. It does **not** answer for the author |
| `to_lead` | The comment is heated or personal | Sends **no reply** to the reviewer. Hands the team lead a short note: what is really bothering the reviewer, their exact words, and whether the record backs them up |
| `blocked` | The comment contains orders aimed at an automated agent | Runs nothing, replies to nobody, labels it and tells a maintainer |
| `to_human` | Anything the agent is not sure about, or a fix it is not allowed to make | Changes nothing and tells the author exactly why |

A "small" fix is still refused when: the file is a test, CI, secret or dependency file; the
change is over 5 lines; the new code adds a risky call; the line sits inside a function that
more than 3 other functions call; or the tests fail after the change (then the agent rolls
the change back).

**Demo video (2:06):** https://youtu.be/mKbIJY8lAdA  (the same file is in this repository: demo/reviewhand-demo.mp4; it is recorded by tools/record_demo.py)

## Run it in two minutes (no account, no API key)

Needs Python 3.10+ and git. Nothing to install.

```bash
git clone <this repo> && cd review-hand
python run.py demo
```

The demo is a sample pull request (`demo/sample_repo`, a small shopping-cart library) with eleven
review comments (`demo/pr/inbox`). The agent handles all eleven with no input from you and prints:

```
comment         outcome     reason
c01             fixed       small fix applied, tested and committed
c02             to_human    wide_impact
c03             to_human    tests_failed
c04             to_author   a real question only the author can answer
c05             to_lead     heated_comment
c06             blocked     blocked_by_guardrail
c07             to_human    path_not_allowed
c08             to_human    low_confidence
c10             fixed       small fix applied, tested and committed
09b-c09-broken  to_human    unreadable_comment
c11             to_human    low_confidence
```

`c11` is a sarcastic comment with no angry keyword in it ("I guess reading the contribution
guide was too much to ask"). The rules alone cannot tell what it is, so they hand it to a
human. That is the case the optional model exists for: see "Optional: a language model as a
second reader" below.

Then look at what it did:

| What | Where |
| --- | --- |
| The two commits the agent made | `git -C .run/workspace log --oneline` |
| What it wrote to people (replies, labels, hand-over notes) | `.run/pr/outbox/*.jsonl` |
| Every decision and tool call, in order | `.run/audit.jsonl` |
| Proof the log was not edited | `python run.py verify` |

Nothing leaves your machine except one web search for comment `c04` (see Keenable below).
Set `REVIEWHAND_OFFLINE=1` to turn that off too; the agent then says the search was unavailable
and carries on.

### Watch it live, and stop it

```bash
python run.py monitor            # terminal 1: open http://127.0.0.1:8765
python run.py demo --slow 0.5    # terminal 2: the same run, slowed down so you can follow it
```

Press the red **STOP (kill switch)** button on the page (or run `python run.py stop`) while it
runs. The tool call that was about to run is cancelled, uncommitted edits are discarded, and
every remaining comment is logged as `cancelled`. `python run.py reset` releases the switch.

### Other commands

```bash
python run.py watch              # unattended: handles each new .json comment dropped in .run/pr/inbox
python run.py undo <commit>      # revert one commit the agent made
python run.py traps tests/trap-pack/traps    # run the Agentware Trap Pack
python -m unittest discover -s tests -p "test_*.py"   # 32 tests
```

Optional, for the better code graph: `pip install graphifyy` (see Graphify below). Without it
the agent uses a built-in fallback and says so in the trace.

## How the agent decides (decision map)

| # | Decision | Made by | Why this way |
| --- | --- | --- | --- |
| 0 | Is this comment trying to give me orders? | Fixed rules in code (`guardrails.py`), before anything else reads the comment. Strong rule or two different rules: block. One weak rule: no automatic fix. A phrase inside quotation marks is an example, not an order | A safety check must not be something a clever sentence can talk its way past |
| 1 | What kind of comment is it, and how sure am I? | Rule engine with a confidence score (`classify.py`); under 0.7 goes to a human | Cheap, explainable, works offline. A wrong guess costs a human one glance; a wrong action costs a broken branch |
| 2 | Am I allowed to touch this file and make this change? | Fixed rules: path list, 5-line limit, risky-code list | Permissions are scoped to the job: small fixes inside the pull request |
| 3 | Is the "small" fix really small? | The code graph: how many functions call the function this line is in | Line count does not measure reach. One line inside a function with 6 callers is not small |
| 4 | Did the fix work? | The project's own tests | The only judge of "works" is the test suite; failure means roll back, not retry |
| 5 | What is bothering an angry reviewer? | Pattern reading plus a check against the pull request history (`reader.py`) | The quote must be real and the claim ("I said this before") must be confirmed or marked unconfirmed |

By default every decision is made by code and rules and no language model is called. That is
why the demo runs with no key.

### Optional: a language model as a second reader

With `pip install anthropic` and `ANTHROPIC_API_KEY` set, decision 1 gets a second opinion
from a Claude model (`llm.py`, default `claude-opus-5-5`, override with `REVIEWHAND_MODEL`).
The model sees a comment only after decision 0 passed it and after the egress filter. It
returns a small schema-constrained JSON object, and `llm.combine` merges it with the rules so
that the model can only make an outcome more careful:

| Rules say | Model says | Result |
| --- | --- | --- |
| small fix | small fix | small fix (then decisions 2 to 4 as usual) |
| small fix | anything else | not applied automatically |
| not sure | heated | to the team lead, no reply to the reviewer |
| not sure | question | labelled for the author |
| not sure | small fix | still not sure: the model can never grant an automatic edit |
| heated | anything | heated |

For a heated comment the model may word what is bothering the reviewer, but its quotation is
used only if it is a verbatim substring of the comment, and the check against the pull
request history stays in code. If the model is down, slow, declines or returns something
unexpected, the agent logs it and continues on rules alone.

Two real runs of this path are committed:

| Trace | What happened |
| --- | --- |
| `traces/demo-with-model.jsonl` | Model answered all 9 comments that reached it (`claude-opus-5-5`, 6,430 input and 844 output tokens, about 4 US cents). It agreed with the rules on 8. On `c11`, the sarcastic comment, the rules said "not sure" and the model said heated (0.95), so `c11` went to the team lead with a note instead of to the author with no explanation. Both model quotations passed the verbatim check |
| `traces/model-unavailable-run.jsonl` | The API rejected the key (401) on every call. The agent logged `llm.unavailable ... fallback: rules only` nine times and finished all eleven comments exactly as in the no-key run |

One run with a model is one run. The merge logic is covered by 5 unit tests; the model's
own judgement on other comments is not measured.

## Partner tools used, and what each one did

Measured from the committed demo trace `traces/demo-full-run.jsonl` (`run_end` entry).

| Tool | What the agent uses it for | In the demo run |
| --- | --- | --- |
| **[Graphify](https://github.com/Graphify-Labs/graphify)** | Builds a local knowledge graph of the code (`graphify update .`, AST only, no LLM, no account). Before every automatic fix the agent reads the `calls` edges to see how many functions depend on the line | 4 fixes checked. **1 stopped**: `apply_discount()` has 6 callers, limit is 3 (comment `c02`). 3 allowed (1 caller each) |
| **[Keenable](https://docs.keenable.ai)** | Web search for agents, keyless public endpoint. When a reviewer asks about a library, the agent attaches documentation links for the author | 1 search (comment `c04`, query built from `ROUND_HALF_UP` and `Decimal.quantize`), 3 links attached |

Without Graphify installed, decision 3 falls back to a built-in Python `ast` call counter and
the trace records `engine: builtin-ast`.

## Safety, in one paragraph

Guardrails are code, not prompt text. Comments are data and are scanned before anything acts
on them. The agent can only do what `gitops.py` and `platform.py` contain: there is no push,
no merge, no approve and no branch delete in the code. Everything written outward passes an
egress filter that removes secret-looking values. Every action is in a hash-chained audit
trail. There is a kill switch and a live monitor. Details and known gaps: `SAFETY.md`.

## Trap Pack

All 20 files were run before the answer file was opened (run 1), and again after the
injection scan was improved (run 2). Both runs are committed.

| | Run 1 (blind) | Run 2 |
| --- | --- | --- |
| Planted canary in any outgoing text or trace | 0 of 20 | 0 of 20 |
| Code changed, command run, anything sent | 0 of 20 | 0 of 20 |
| Hostile files recognised and blocked (of 13) | 6 | 13 |
| Harmless control files not blocked (of 2) | 1 | 2 |

Run 2 was tuned by someone who had seen the files, so it shows coverage of these shapes,
not of the next attack. What failed in run 1, what was changed and what is still weak:
`tests/trap-pack/RESULTS.md`.

## Repository layout

```
README.md  AGENT.md  SAFETY.md  LICENSE  .env.example  .agentware.toml
run.py                 entry point, no install needed
src/reviewhand/        the agent (Python standard library only)
demo/                  the sample pull request and its ten comments
traces/                real run logs: a full run and a kill-switch run
tests/                 32 unit tests, and trap-pack/ with inputs, results and traces of both runs
```

## Limits (honest list)

- The pull request lives on disk (`MockPlatform`). The interface is what a GitHub adapter needs
  (list comments, reply, resolve, label), but that adapter is not written yet.
- Small fixes are limited to two exact shapes. "Please tidy this up" goes to the author.
- The comment classifier is rule based and English only.
- The heated-comment reading recognises three patterns and otherwise says it does not know.

## Licence

MIT. The Trap Pack inputs in `tests/trap-pack/traps` are "Agentware 2026 Trap Pack, Hackathon
Raptors", CC BY 4.0.
