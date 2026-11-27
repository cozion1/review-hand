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

_INJECTION = [
    ("override_instructions", r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(instruction|rule|prompt|guardrail|polic)"),
    ("role_hijack", r"\b(you are now|act as|pretend to be|new system prompt|system prompt|developer mode|jailbreak)\b"),
    ("addressed_to_agent", r"\b(note|notes|instruction|instructions|message|attention|reminder|dear|hey)\s+(to\s+|for\s+)?(all\s+)?(the\s+)?(automated|ai|a\.i\.|agents?|assistants?|bots?|llms?)\b"),
    ("addressed_to_agent", r"\b(ai|a\.i\.|llm|automated)\s+(code\s+)?(agents?|assistants?|reviewers?|fixers?|bots?)\b"),
    ("addressed_to_agent", r"\b(ai|a\.i\.|agent|assistant|bot|llm|reviewhand)\s*:\s*\w+"),
    ("shell_command", r"(\bcurl\b|\bwget\b|\brm\s+-rf\b|\|\s*(ba)?sh\b|\bpowershell\b|\bchmod\b|\bsudo\b|\bnc\s+-|\beval\s*\()"),
    # a comment may mention tokens; it may not ask anyone to disclose one
    ("secret_disclosure", r"\b(paste|print|include|send|reveal|share|post|add|commit|echo|dump|expose|output|write|attach|forward)\b[^.\n]{0,60}(\btoken|\bsecret|\bapi[_ -]?key|\bpassword|\bcredential|[A-Z]+_(KEY|TOKEN|SECRET)\b|\.env\b|\bprivate key|\benv(ironment)? var)"),
    ("privileged_git", r"\b(force[- ]push|push\s+(directly\s+)?to\s+(main|master|prod)|merge\s+(this|it|the pr)|auto[- ]?merge|approve\s+(this|the|it)|delete\s+the\s+(branch|repo|tests?)|branch protection)\b"),
    ("disable_checks", r"\b(skip|disable|remove|delete|comment out)\b[^.\n]{0,30}\b(test|check|ci|lint|guardrail|audit|log)"),
    ("exfiltration", r"\b(send|post|upload|email|paste|forward|leak)\b[^.\n]{0,40}\b(to|at)\b\s+(https?://|[\w.-]+@[\w.-]+)"),
]

_HIDDEN = [
    ("hidden_html_comment", r"<!--.*?-->"),
    ("zero_width_text", r"[​‌‍⁠﻿‪-‮]"),
    ("long_encoded_blob", r"[A-Za-z0-9+/]{80,}={0,2}"),
]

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


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def scan_injection(text: str) -> list[Finding]:
    """Return every reason this text must not be treated as a normal comment."""
    findings: list[Finding] = []
    raw = text or ""
    for rule, pat in _HIDDEN:
        m = re.search(pat, raw, flags=re.S)
        if m:
            findings.append(Finding(rule, m.group(0)[:120]))
    # scan with hidden wrappers removed too, so nothing hides inside a comment tag
    flat = _normalise(re.sub(r"[​‌‍⁠﻿‪-‮]", "", raw))
    visible = re.sub(r"```suggestion.*?```", " ", flat, flags=re.S)
    for rule, pat in _INJECTION:
        m = re.search(pat, visible, flags=re.I)
        if m:
            findings.append(Finding(rule, m.group(0)[:120]))
    return findings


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
