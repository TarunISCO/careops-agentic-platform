"""Notifications MCP server: sends email through SMTP (Mailpit locally)."""

import smtplib
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Annotated, Any

from anyio import to_thread
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from careops_mcp.common import Actor, Email, get_settings


def build(**kwargs: Any) -> FastMCP:
    mcp = FastMCP(
        "notifications",
        instructions="Northwind Health internal email notifications.",
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=get_settings().mcp_allowed_hosts
        ),
        **kwargs,
    )

    @mcp.tool()
    async def send_email(
        to: Annotated[list[Email], Field(min_length=1, max_length=20)],
        subject: Annotated[str, Field(min_length=3, max_length=200)],
        body: Annotated[str, Field(min_length=1, max_length=20000, description="Plain-text body")],
        cc: Annotated[list[Email], Field(max_length=20)] = [],  # noqa: B006
        actor: Actor | None = None,
    ) -> dict[str, Any]:
        """Send an internal email. Consequential: requires human approval in CareOps.
        Only internal recipient domains are permitted."""
        s = get_settings()
        recipients = [*to, *cc]
        blocked = [r for r in recipients if r.rsplit("@", 1)[-1].lower() not in s.mail_allowed_domains]
        if blocked:
            raise ValueError(f"Recipients outside allowed domains {s.mail_allowed_domains}: {blocked}")
        who = (actor or Actor()).label
        msg = EmailMessage()
        msg["From"] = s.mail_from
        msg["To"] = ", ".join(to)
        if cc:
            msg["Cc"] = ", ".join(cc)
        msg["Subject"] = subject
        msg["Message-ID"] = message_id = make_msgid(domain="careops.local")
        msg["X-CareOps-Actor"] = who
        msg.set_content(body)

        def run() -> None:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10) as smtp:
                smtp.send_message(msg)

        await to_thread.run_sync(run)
        sent_at = datetime.now(UTC).isoformat()
        return {
            "sent": True,
            "message_id": message_id,
            "recipients": recipients,
            "sent_at": sent_at,
            "evidence": [
                {
                    "source_type": "api",
                    "source_id": message_id,
                    "title": f"Email sent: {subject}",
                    "snippet": f"To {', '.join(recipients)} at {sent_at}",
                    "uri": None,
                }
            ],
        }

    return mcp
