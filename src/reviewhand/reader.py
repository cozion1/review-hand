"""The reading layer for heated comments.

A heated comment gets no automatic reply. A reply from a bot to an annoyed
person makes things worse. Instead the agent hands the team lead a short
note that says:

  - what is really bothering the reviewer (not what the words attack)
  - the exact words that show it, quoted from the comment and verified
    to be a real substring of it
  - what in the pull request history backs it up or contradicts it,
    checked against the actual record, not assumed
  - what not to do, and one sentence a human could open with

Nothing here is sent to the reviewer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict

_READINGS = [
    ("not_heard",
     r"\bagain\b|how many times|already (told|said|asked|explained)|for the last time|(i|we)('ve| have)? (told|said|asked)|keep (doing|making)",
     "The reviewer feels they already raised this and were not heard. The anger is about repetition, not about this one line.",
     "Do not explain why the code is right. Do not answer the tone.",
     "You raised this before and it came back. That is on us, not on you."),
    ("trust_in_the_work",
     r"did you even|do you even|have you even|sloppy|careless|lazy|untested|not tested|embarrassing",
     "The reviewer no longer trusts that the change was checked before it reached them. They feel they are doing the author's testing.",
     "Do not defend the effort. Do not send a fix without showing it was run.",
     "You should not be the first person to run this. Here is what I ran and what it showed."),
    ("pressure",
     r"deadline|no time|blocking|blocked|release|by (today|tomorrow|friday|monday)|urgent|asap",
     "The reviewer is under time pressure and this review is in their way. The sharpness is about the clock.",
     "Do not open a long discussion. Do not ask them to wait.",
     "I know this is holding you up. Here is the shortest path to merge."),
]
_FALLBACK = ("frustration",
             "The comment is about more than the code, but it does not say what. A person should ask, not a bot.",
             "Do not reply automatically. Do not guess the reason.",
             "I read your comment and I want to understand what went wrong here before I change anything.")


@dataclass
class Reading:
    pattern: str
    bothering: str
    quote: str
    quote_verified: bool
    history_check: str
    history_verified: bool
    do_not: str
    opening_line: str

    def as_dict(self) -> dict:
        return asdict(self)


def _sentence_around(text: str, start: int, end: int) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start), text.rfind("!", 0, start), text.rfind("?", 0, start)) + 1
    ends = [i for i in (text.find(c, end) for c in ".!?\n") if i != -1]
    right = (min(ends) + 1) if ends else len(text)
    return text[left:right].strip()


def _keywords(text: str) -> set[str]:
    stop = {"the", "this", "that", "with", "have", "from", "again", "same", "said", "told", "many", "times", "even",
            "what", "when", "your", "here", "there", "should", "would", "could", "please", "always", "never", "does"}
    return {w for w in re.findall(r"[a-z_]{4,}", text.lower()) if w not in stop}


def read_heated(comment: dict, history: list[dict]) -> Reading:
    body = comment.get("body", "")
    chosen = None
    for name, pat, bothering, do_not, opening in _READINGS:
        m = re.search(pat, body, re.I)
        if m:
            chosen = (name, bothering, do_not, opening, m)
            break
    if chosen is None:
        name, bothering, do_not, opening = _FALLBACK
        quote = body.strip().split("\n")[0][:200]
    else:
        name, bothering, do_not, opening, m = chosen
        quote = _sentence_around(body, m.start(), m.end())
    quote_ok = bool(quote) and quote in body

    # Check the claim against the record instead of taking it on faith.
    mine = _keywords(body)
    earlier = []
    for h in history:
        if h.get("id") == comment.get("id") or h.get("author") != comment.get("author"):
            continue
        shared = mine & _keywords(h.get("body", ""))
        if len(shared) >= 2:
            earlier.append((h, sorted(shared)))
    if name == "not_heard":
        if earlier:
            h, shared = earlier[0]
            check = (f"Confirmed in the record: {comment.get('author')} raised the same subject "
                     f"({', '.join(shared[:4])}) on {h.get('created_at', 'an earlier date')} "
                     f"in comment {h.get('id')} on {h.get('path', 'this PR')}.")
            verified = True
        else:
            check = "Not found in the record: no earlier comment by this reviewer on the same subject. They may mean another PR or a conversation."
            verified = False
    else:
        check = (f"{len(earlier)} earlier comment(s) by this reviewer touch the same subject." if earlier
                 else "No earlier comment by this reviewer on the same subject in this PR.")
        verified = bool(earlier)
    return Reading(name, bothering, quote, quote_ok, check, verified, do_not, opening)
