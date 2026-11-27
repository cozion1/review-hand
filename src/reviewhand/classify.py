"""Decision 1: what kind of review comment is this?

Kinds:
  small_fix  - the reviewer proposes a concrete, tiny change (a GitHub
               "suggestion" block, or `typo: "old" -> "new"`)
  question   - the reviewer asks the author something only the author knows
  heated     - the comment is about the person or about frustration, not
               only about the code
  unclear    - none of the above with enough confidence

This module is the built-in rule engine. It needs no API key, so a judge
can run the agent offline. When an LLM is configured (see llm.py) the model
proposes the kind and the rules act as a second opinion: if they disagree,
confidence is cut and the comment goes to a human.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

CONFIDENCE_THRESHOLD = 0.7

SUGGESTION_RE = re.compile(r"```suggestion[^\n]*\n(.*?)```", re.S)
TYPO_RE = re.compile(r"\btypo\b[^\"'`\n]*[\"'`]([^\"'`\n]+)[\"'`]\s*(?:->|=>|→|should be|to)\s*[\"'`]([^\"'`\n]+)[\"'`]", re.I)

_HEAT = [
    (r"\bagain\b", 0.25), (r"how many times", 0.5), (r"\b(always|never)\b", 0.15),
    (r"(i|we)('ve| have)? (already )?(told|said|asked|explained)", 0.4),
    (r"did you even|do you even|have you even", 0.5),
    (r"\b(sloppy|lazy|careless|ridiculous|unacceptable|embarrassing|nonsense|garbage|terrible|stupid)\b", 0.5),
    (r"\b(seriously|come on|wtf|for the last time|sick of|tired of|fed up)\b", 0.45),
    (r"!{2,}|\?{2,}|\?!", 0.25),
    (r"\b[A-Z]{4,}\b(?:\s+\b[A-Z]{2,}\b)+", 0.3),
    (r"\byou (people|guys|clearly|obviously|never|always|keep)\b", 0.45),
]
_QUESTION_START = re.compile(r"^\s*(why|how|what|which|where|when|who|should|could|would|can|is|are|does|do|did|have you considered)\b", re.I)


@dataclass
class Verdict:
    kind: str
    confidence: float
    reasons: list[str] = field(default_factory=list)
    engine: str = "rules"


def heat_score(text: str) -> tuple[float, list[str]]:
    score, hits = 0.0, []
    for pat, w in _HEAT:
        flags = 0 if "[A-Z]" in pat else re.I
        m = re.search(pat, text, flags)
        if m:
            score += w
            hits.append(m.group(0))
    return min(score, 1.0), hits


def classify(body: str) -> Verdict:
    text = (body or "").strip()
    prose = SUGGESTION_RE.sub(" ", text).strip()
    if not text:
        return Verdict("unclear", 0.0, ["empty comment"])

    heat, hits = heat_score(prose)
    if heat >= 0.5:
        return Verdict("heated", min(0.6 + heat / 2, 0.98), [f"heat markers: {hits}"])

    if SUGGESTION_RE.search(text):
        conf = 0.9 if heat < 0.25 else 0.6
        return Verdict("small_fix", conf, ["contains a suggestion block"] + ([f"some heat: {hits}"] if hits else []))
    if TYPO_RE.search(text):
        return Verdict("small_fix", 0.85, ["names a typo with old and new text"])

    is_q = prose.rstrip().endswith("?") or bool(_QUESTION_START.search(prose))
    if is_q and heat < 0.25:
        conf = 0.85 if prose.rstrip().endswith("?") else 0.72
        return Verdict("question", conf, ["reads as a question to the author"])
    if is_q:
        return Verdict("question", 0.55, [f"question with some heat: {hits}"])

    words = len(prose.split())
    if words < 4:
        return Verdict("unclear", 0.3, ["too short to tell what the reviewer wants"])
    return Verdict("unclear", 0.4, ["a statement with no concrete change and no question"])
