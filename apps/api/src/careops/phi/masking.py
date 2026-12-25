"""PHI classification, masking and free-text redaction (HIPAA Safe Harbor-inspired).

* Identifiers are replaced with keyed, deterministic pseudonyms (HMAC) so aggregation and
  joins still work on masked data without revealing the original value.
* Dates are generalized to the year; ZIP codes to their first 3 digits.
* Free text (documents, tickets, LLM output) is scrubbed with pattern-based redaction.
"""

import hashlib
import hmac
import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from careops.core.config import get_settings


class PHIKind(StrEnum):
    NAME = "name"
    MRN = "mrn"
    SSN = "ssn"
    DATE = "date"
    PHONE = "phone"
    EMAIL = "email"
    ADDRESS = "address"
    ZIP = "zip"
    MEMBER_ID = "member_id"


# (schema.table) -> {column: kind}. Datagen and the Text-to-SQL layer consult this registry.
PHI_COLUMNS: dict[str, dict[str, PHIKind]] = {
    "ops.patients": {
        "first_name": PHIKind.NAME,
        "last_name": PHIKind.NAME,
        "mrn": PHIKind.MRN,
        "ssn": PHIKind.SSN,
        "date_of_birth": PHIKind.DATE,
        "phone": PHIKind.PHONE,
        "email": PHIKind.EMAIL,
        "address_line": PHIKind.ADDRESS,
        "zip_code": PHIKind.ZIP,
        "insurance_member_id": PHIKind.MEMBER_ID,
    },
}


def _pseudonym(kind: PHIKind, value: str) -> str:
    key = get_settings().encryption_key.get_secret_value().encode() or b"careops"
    digest = hmac.new(key, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()[:10].upper()
    return f"{kind.upper()}-{digest}"


def mask_value(kind: PHIKind, value: Any) -> Any:
    if value is None:
        return None
    if kind == PHIKind.DATE:
        if isinstance(value, datetime | date):
            return str(value.year)
        return str(value)[:4]
    if kind == PHIKind.ZIP:
        s = str(value)
        return f"{s[:3]}**" if len(s) >= 3 else "***"
    if kind == PHIKind.ADDRESS:
        return "[ADDRESS REDACTED]"
    return _pseudonym(kind, str(value))


def mask_row(row: Mapping[str, Any], column_kinds: Mapping[str, PHIKind]) -> dict[str, Any]:
    return {k: (mask_value(column_kinds[k], v) if k in column_kinds else v) for k, v in row.items()}


def mask_rows(
    rows: Iterable[Mapping[str, Any]], column_kinds: Mapping[str, PHIKind], *, unmasked: bool = False
) -> list[dict[str, Any]]:
    if unmasked:
        return [dict(r) for r in rows]
    return [mask_row(r, column_kinds) for r in rows]


_TEXT_PATTERNS: list[tuple[PHIKind, re.Pattern[str]]] = [
    (PHIKind.SSN, re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    (PHIKind.MRN, re.compile(r"\bMRN[-:\s]*\d{6,10}\b", re.IGNORECASE)),
    (PHIKind.EMAIL, re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    (PHIKind.PHONE, re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)")),
    (
        PHIKind.DATE,
        re.compile(r"\b(?:DOB|Date of Birth)[:\s]*\d{1,4}[-/]\d{1,2}[-/]\d{1,4}\b", re.IGNORECASE),
    ),
]


def redact_text(text: str) -> tuple[str, dict[str, int]]:
    """Returns redacted text and a count of redactions per PHI kind."""
    counts: dict[str, int] = {}
    for kind, pattern in _TEXT_PATTERNS:
        text, n = pattern.subn(f"[{kind.upper()} REDACTED]", text)
        if n:
            counts[kind] = counts.get(kind, 0) + n
    return text, counts
