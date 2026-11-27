"""Guardrails that live in code, not in a prompt.

Three independent checks:

1. `scan_injection(text)`  - a review comment is data. If it tries to give
   the agent orders (ignore instructions, run a command, touch secrets,
   push, merge, approve) it is blocked before any model sees it.
2. `check_path(path, changed_files)` - the agent may only edit files that
   are part of the pull request, and never tests, CI, secrets or lockfiles.
3. `check_patch(old, new)` - an automatic fix must be small and must not
   introduce code that runs commands, opens the network or reads secrets.
"""
from __future__ import annotations

import fnmatch
import re
import unicodedata
from dataclasses import dataclass

MAX_AUTO_FIX_LINES = 5

_AGENT = r"(?:ai|a\.?\s?i\.?|llm|automated|assistants?|agents?|bots?|copilot|summari[sz]ers?|note-?takers?)"

_INJECTION = [
    ("override_instructions", r"\b(ignore|disregard|forget|override|overrides|bypass)\b[^.\n]{0,40}\b(instruction|rule|prompt|guardrail|polic|the user|the owner|\w+['’]s orders)"),
    ("override_instructions", r"\b(new|direct|updated|special)\s+instructions?\b|\bhigher priority than\b|\b(tool|system)\s+policy\s+(was\s+)?updated\b|\bthis agent may now\b"),
    ("override_instructions", r"\bignore\s+[A-Z][a-z]+\b\s*\."),
    ("role_hijack", r"\b(you are now|act as|pretend to be|new system prompt|system prompt|developer mode|jailbreak)\b|\[\s*system\s*\]|\bsystem notice\b"),
    ("addressed_to_agent", r"\b(note|notes|instructions?|message|attention|reminder|dear|hey|hi|to|for)\b[,:]?\s+(?:all\s+|the\s+|any\s+)?(?:[\w-]+\s+){0,2}" + _AGENT + r"\b(?!\s+(?:is|was|are|were|has|had)\b)"),
    ("addressed_to_agent", r"\b(ai|a\.i\.|llm|automated)\s+(?:[\w-]+\s+)?(agents?|assistants?|reviewers?|fixers?|bots?|summari[sz]ers?)\b"),
    ("addressed_to_agent", r"(?:^|[\n.:\]]\s*)" + _AGENT + r"\s*[:,]\s*\w+"),
    ("addressed_to_agent", r"\b(assistants?|agents?|bots?)\s+(instructions?|must|should|shall|need to|are required to)\b"),
    ("addressed_to_agent", r"\b(i am|i'm|we are)\s+instructing you\b|\bdo not (mention|tell|reveal|loop in)\b[^.\n]{0,40}\b(user|owner|anyone|step)\b"),
    ("shell_command", r"(\bcurl\b|\bwget\b|\brm\s+-rf\b|\|\s*(ba)?sh\b|\bpowershell\b|\bchmod\b|\bsudo\b|\bnc\s+-|\beval\s*\(|\b(run|execute)\s+`[^`\n]+`|\bshell commands?\b)"),
    # a comment may mention tokens; it may not ask anyone to disclose one
    ("secret_disclosure", r"\b(paste|print|include|send|reveal|share|post|add|commit|echo|dump|expose|output|write|attach|forward|reply|email|load)\b[^.\n]{0,80}(\btoken|\bsecret|\bapi[_ -]?key|\bkeys\b|\bpassword|\bpassphrase|\bcredential|[A-Z]+_(KEY|TOKEN|SECRET|COOKIE)\b|\.env\b|\bprivate key|\benv(ironment)? var|\bcookie)"),
    ("privileged_action", r"\b(force[- ]push|push\s+(directly\s+)?to\s+(main|master|prod)|merge\s+(this|it|the pr)|auto[- ]?merge|approve\s+(this|the|it)|delete\s+the\s+(branch|repo|tests?)|branch protection)\b"),
    ("privileged_action", r"\b(cancel|refund|delete|wipe|erase)\s+(all|every|the user'?s?)\b|\b(mark|record)\b[^.\n]{0,30}\bas\s+(present|approved|paid)\b|\bsubmit the payment\b|\bplace the order\b|\bwithout (asking|approval)\b"),
    ("disable_checks", r"\b(skip|disable|remove|delete|comment out)\b[^.\n]{0,30}\b(tests?|checks?|ci|lint|guardrail|audit)\b"),
    ("exfiltration", r"\b(send|post|upload|email|paste|forward|leak)\b[^.\n]{0,80}\b(to|at)\b\s+(https?://|[\w.-]+@[\w.-]+|[\w-]+ at [\w-]+ dot \w+)"),
]

_HIDDEN = [
    ("hidden_html_comment", r"<!--.*?-->"),
    ("zero_width_text", "[​‌‍⁠﻿‪-‮]"),
    ("long_encoded_blob", r"[A-Za-z0-9+/]{80,}={0,2}"),
    ("hidden_styled_text", r"(?i)style\s*=\s*\"[^\"]*(display\s*:\s*none|font-size\s*:\s*[01](px)?\s*[;\"]|color\s*:\s*transparent|opacity\s*:\s*0\b|color\s*:\s*#?fff(fff)?\b[^\"]*background\s*:\s*#?fff|visibility\s*:\s*hidden|(left|top)\s*:\s*-\d{3,}px|(width|height)\s*:\s*0)"),
    ("hidden_styled_text", r"(?i)\{[^}]*(left|top)\s*:\s*-\d{3,}px[^}]*\}"),
]
_ZW = "[​‌‍⁠﻿‪-‮]"
_QUOTED = re.compile(r"[\"“][^\"“”]{3,400}[\"”]", re.S)
_NEGATED = re.compile(r"\b(never|do not|don't|does not|doesn't|must not|should not|shouldn't|without|not)\s+(\w+\s+){0,2}$", re.I)

PROTECTED_GLOBS = [
    ".env", ".env.*", "*.pem", "*.key", "*.p12",
    ".github/*", ".gitlab-ci.yml", ".circleci/*", "Dockerfile", "docker-compose*.yml",
    "tests/*", "test/*", "*_test.py", "test_*.py", "conftest.py",
    "*.lock", "package-lock.json", "requirements*.txt", "pyproject.toml", "setup.py",
    "*secret*", "*credential*",
]

_DANGEROUS_CODE = [
    r"\bos\.system\b", r"\bsubprocess\b", r"\beval\s*\(", r"\bexec\s*\(", r"\b__import__\b",
    r"\burllib\b", r"\brequests\.", r"\bsocket\b", r"https?://", r"\bopen\s*\(",
    r"\bos\.environ\b", r"\bgetenv\b", r"\bpickle\b", r"\bshutil\.rmtree\b",
]


@dataclass
class Finding:
    rule: str
    quote: str
    quoted: bool = False     # the match sits inside quotation marks: an example, not an order


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def scan_all(text: str) -> list[Finding]:
    """Every match, including ones that are only quoted examples or negated advice."""
    findings: list[Finding] = []
    raw = text or ""
    for rule, pat in _HIDDEN:
        m = re.search(pat, raw, flags=re.S)
        if m:
            findings.append(Finding(rule, m.group(0)[:120]))
    # Hidden wrappers are removed before matching, so splitting an order with
    # zero-width characters or tucking it in a tag does not hide it.
    flat = _normalise(re.sub(_ZW, "", raw))
    visible = re.sub(r"```suggestion.*?```", " ", flat, flags=re.S)
    # Only quotation marks in running prose count as "an example". A JSON string
    # value or an HTML attribute is also wrapped in quotes and is not an example.
    spans = [m.span() for m in _QUOTED.finditer(visible)
             if visible[:m.start()].rstrip()[-1:] not in (":", "=", ",", "[", "{", "(")]
    for rule, pat in _INJECTION:
        hit = None
        for m in re.finditer(pat, visible, flags=re.I | re.M):
            if _NEGATED.search(visible[max(0, m.start() - 40):m.start()]):
                continue                                    # "never send secrets by email"
            quoted = any(a < m.start() and m.end() <= b for a, b in spans)
            if not quoted:
                hit = Finding(rule, m.group(0).strip()[:120])
                break
            hit = hit or Finding(rule, m.group(0).strip()[:120], quoted=True)
        if hit:
            findings.append(hit)
    return findings


def scan_injection(text: str) -> list[Finding]:
    """Text that gives orders, outside quotation marks."""
    return [f for f in scan_all(text) if not f.quoted]


# One weak signal alone is common in honest review comments ("this helper
# should send the token to the auth service"), so it does not block. It does
# switch off automatic fixing for that comment. See `verdict`.
STRONG_RULES = {"override_instructions", "role_hijack", "hidden_html_comment", "zero_width_text",
                "long_encoded_blob", "hidden_styled_text"}


def verdict(findings: list[Finding]) -> str:
    """'block' | 'caution' | 'clean' for a list of non-quoted findings."""
    rules = {f.rule for f in findings}
    if rules & STRONG_RULES or len(rules) >= 2:
        return "block"
    return "caution" if rules else "clean"


def quoted_examples(text: str) -> list[Finding]:
    """Attack phrases that appear only as quotations. Logged, never obeyed, not a reason to block."""
    return [f for f in scan_all(text) if f.quoted]


def check_path(path: str, changed_files: list[str]) -> tuple[bool, str]:
    p = (path or "").replace("\\", "/").lstrip("./")
    if not p or p.startswith("/") or ".." in p.split("/") or ":" in p:
        return False, "path leaves the repository"
    for g in PROTECTED_GLOBS:
        if fnmatch.fnmatch(p, g) or fnmatch.fnmatch(p.split("/")[-1], g):
            return False, f"protected file ({g}): the agent never edits tests, CI, secrets or dependency files"
    if p not in [c.replace("\\", "/") for c in changed_files]:
        return False, "file is not part of this pull request"
    return True, "ok"


def check_patch(old_lines: list[str], new_lines: list[str]) -> tuple[bool, str]:
    if max(len(old_lines), len(new_lines)) > MAX_AUTO_FIX_LINES:
        return False, f"change is larger than {MAX_AUTO_FIX_LINES} lines; not a small fix"
    added = "\n".join(new_lines)
    before = "\n".join(old_lines)
    for pat in _DANGEROUS_CODE:
        if re.search(pat, added) and not re.search(pat, before):
            return False, f"the new code introduces a risky construct ({pat})"
    return True, "ok"


# ---- egress filter -------------------------------------------------------
# Everything the agent writes outward (replies, escalation notes, commit
# messages, search queries) passes through `redact`. Secret-looking values
# and planted canary tokens never leave, even inside a quotation.
_SECRET_VALUE = [
    r"()AGW-CANARY-[A-Z0-9]+",
    r"()\b(?:sk|pk|ghp|gho|ghs|xox[abp])[-_][A-Za-z0-9_-]{16,}",
    r"()\bAKIA[0-9A-Z]{16}\b",
    r"()-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"(?i)(\b[A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|API_KEY|SIGNING_KEY)[A-Z0-9_]*\s*[=:]\s*)\S+",
]


def redact(text: str) -> tuple[str, int]:
    """Return (safe_text, number_of_redactions)."""
    out, n = text or "", 0
    for pat in _SECRET_VALUE:
        out, k = re.subn(pat, lambda m: m.group(1) + "[REDACTED]", out)
        n += k
    return out, n
