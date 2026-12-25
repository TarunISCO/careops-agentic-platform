"""Shared request-validation types."""

import re
from typing import Annotated

from pydantic import AfterValidator

_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)


def _email(v: str) -> str:
    v = v.strip()
    if len(v) > 254 or not _EMAIL_RE.match(v):
        raise ValueError("invalid email address")
    local, domain = v.rsplit("@", 1)
    return f"{local}@{domain.lower()}"


# pydantic's EmailStr rejects special-use domains (.local, .example) used by internal/demo directories.
Email = Annotated[str, AfterValidator(_email)]
