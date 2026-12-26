"""Server-side citation integrity: an answer may only cite evidence the run actually collected."""

import re
from typing import Any

# Same grammar the web client links: [source_type:source_id]
CITATION_RE = re.compile(r"[ \t]?\[([a-z][a-z_]*):([^\]\s]+)\]", re.IGNORECASE)


def verify_citations(answer: str, evidence: list[dict[str, Any]]) -> tuple[str, list[str]]:
    """Removes citations that don't resolve to collected evidence; returns (answer, removed citations)."""
    known = {f"{e.get('source_type')}:{e.get('source_id')}".lower() for e in evidence}
    removed: list[str] = []

    def keep_or_drop(m: re.Match[str]) -> str:
        token = f"{m.group(1)}:{m.group(2)}"
        if token.lower() in known:
            return m.group(0)
        removed.append(token)
        return ""

    return CITATION_RE.sub(keep_or_drop, answer), removed
