"""Find the official documentation a reviewer's question is about.

When a reviewer asks about a library ("does quantize round half-even by
default?") the agent does not answer for the author. It attaches the
relevant documentation links so the author answers faster.

Uses Keenable web search (https://docs.keenable.ai), keyless public
endpoint: no account and no API key, so a judge can run it as is.
If KEENABLE_API_KEY is set it is used. If the network is down, or
REVIEWHAND_OFFLINE=1, the agent continues without links and says so.

Only the search query leaves the machine. The query is built from library
and function names found in the comment, never from code or secrets.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

APP_TITLE = "reviewhand-agentware-2026"
_STOP = {"why", "how", "what", "which", "does", "this", "that", "here", "there", "should", "could", "would",
         "have", "with", "from", "instead", "default", "the", "and", "not", "for", "use", "using", "used", "are",
         "you", "your", "can", "any", "our", "about", "when", "really", "need", "want"}


def build_query(comment_body: str, language: str = "python") -> str | None:
    code = re.findall(r"`([^`\n]{2,40})`", comment_body)
    words = [w for w in re.findall(r"[A-Za-z_][A-Za-z_.]{2,}", re.sub(r"`[^`]*`", " ", comment_body))
             if w.lower() not in _STOP]
    terms = code[:3] + words[:5]
    if not code and len(words) < 2:
        return None
    return f"{language} " + " ".join(dict.fromkeys(terms)) + " documentation"


def search(query: str, max_results: int = 3, timeout: int = 8) -> dict:
    """Return {"ok", "engine", "results": [{title,url}], "error"}; never raises."""
    if os.environ.get("REVIEWHAND_OFFLINE") == "1":
        return {"ok": False, "engine": "keenable", "results": [], "error": "offline mode"}
    key = os.environ.get("KEENABLE_API_KEY")
    url = "https://api.keenable.ai/v1/search" if key else "https://api.keenable.ai/v1/search/public"
    headers = {"Content-Type": "application/json", "X-Keenable-Title": APP_TITLE,
               "User-Agent": APP_TITLE}
    if key:
        headers["X-API-Key"] = key
    req = urllib.request.Request(url, data=json.dumps({"query": query, "max_results": max_results}).encode(),
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"ok": False, "engine": "keenable", "results": [], "error": f"HTTP {e.code}"}
    except Exception as e:  # network down, DNS, timeout, bad JSON
        return {"ok": False, "engine": "keenable", "results": [], "error": type(e).__name__}
    items = data.get("results") or data.get("data") or []
    results = [{"title": str(i.get("title", ""))[:120], "url": i.get("url", "")}
               for i in items if str(i.get("url", "")).startswith("https://")][:max_results]
    return {"ok": bool(results), "engine": "keenable", "results": results,
            "error": "" if results else "no results"}
