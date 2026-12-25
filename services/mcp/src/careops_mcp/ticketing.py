"""Ticketing MCP server: a ServiceNow/Jira-like mock backed by `ops.tickets`."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from anyio import to_thread
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from careops_mcp.common import Actor, get_pool, get_settings

TicketType = Literal["incident", "service_request", "problem", "change"]
Priority = Literal["P1", "P2", "P3", "P4"]
Status = Literal["new", "in_progress", "on_hold", "resolved", "closed"]

_SELECT = """
SELECT t.number, t.ticket_type, t.priority, t.status, t.title, t.description, t.assignment_group,
       t.requester, t.created_by, t.created_at, t.updated_at, t.resolved_at,
       f.code AS facility_code, f.name AS facility_name, s.code AS service_code, i.number AS incident_number
FROM ops.tickets t
LEFT JOIN ops.facilities f ON f.id = t.facility_id
LEFT JOIN ops.it_services s ON s.id = t.service_id
LEFT JOIN ops.incidents i ON i.id = t.incident_id
"""


def _jsonable(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, datetime | date):
            out[k] = v.isoformat()
        elif isinstance(v, Decimal):
            out[k] = float(v)
        else:
            out[k] = v
    return out


def _evidence(t: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_type": "ticket",
        "source_id": t["number"],
        "title": f"{t['number']}: {t['title']}",
        "snippet": (t.get("description") or "")[:280] or None,
        "uri": f"careops://tickets/{t['number']}",
    }


def build(**kwargs: Any) -> FastMCP:
    mcp = FastMCP(
        "ticketing",
        instructions="Northwind Health IT/operations ticketing system (mock ServiceNow).",
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=get_settings().mcp_allowed_hosts
        ),
        **kwargs,
    )

    @mcp.tool()
    async def search_tickets(
        query: Annotated[str | None, Field(description="Free text matched against title/description")] = None,
        status: Status | None = None,
        priority: Priority | None = None,
        ticket_type: TicketType | None = None,
        facility_code: Annotated[str | None, Field(description="e.g. AZ-HOS01")] = None,
        assignment_group: str | None = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
    ) -> dict[str, Any]:
        """Search tickets, newest first. Returns matching tickets plus the total match count."""
        where, params = [], []
        if query:
            where.append("(t.title ILIKE %s OR t.description ILIKE %s)")
            params += [f"%{query}%", f"%{query}%"]
        for col, val in (
            ("t.status", status),
            ("t.priority", priority),
            ("t.ticket_type", ticket_type),
            ("f.code", facility_code),
            ("t.assignment_group", assignment_group),
        ):
            if val:
                where.append(f"{col} = %s")
                params.append(val)
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        # Column names come from the fixed list above; all values are bound parameters.
        list_sql = f"{_SELECT}{clause} ORDER BY t.created_at DESC LIMIT %s"
        count_sql = f"SELECT count(*) AS n FROM ops.tickets t LEFT JOIN ops.facilities f ON f.id = t.facility_id{clause}"  # noqa: E501, S608

        def run() -> tuple[list[dict[str, Any]], int]:
            with get_pool().connection() as conn:
                rows = conn.execute(list_sql, [*params, limit]).fetchall()
                total = conn.execute(count_sql, params).fetchone()
            return rows, int(total["n"]) if total else 0

        rows, total = await to_thread.run_sync(run)
        tickets = [_jsonable(r) for r in rows]
        return {
            "total": total,
            "returned": len(tickets),
            "tickets": tickets,
            "evidence": [_evidence(t) for t in tickets],
        }

    @mcp.tool()
    async def get_ticket(
        number: Annotated[str, Field(description="Ticket number, e.g. TKT0000123")],
    ) -> dict[str, Any]:
        """Get one ticket with its work notes."""

        def run() -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
            with get_pool().connection() as conn:
                t = conn.execute(f"{_SELECT} WHERE t.number = %s", [number]).fetchone()
                notes = conn.execute(
                    "SELECT c.author, c.body, c.created_at FROM ops.ticket_comments c "
                    "JOIN ops.tickets t ON t.id = c.ticket_id WHERE t.number = %s ORDER BY c.created_at",
                    [number],
                ).fetchall()
            return t, notes

        t, notes = await to_thread.run_sync(run)
        if t is None:
            raise ValueError(f"Ticket {number} not found")
        ticket = _jsonable(t)
        ticket["work_notes"] = [_jsonable(n) for n in notes]
        return {"ticket": ticket, "evidence": [_evidence(ticket)]}

    @mcp.tool()
    async def create_ticket(
        title: Annotated[str, Field(min_length=5, max_length=200)],
        description: Annotated[str, Field(min_length=10, max_length=8000)],
        ticket_type: TicketType = "incident",
        priority: Priority = "P3",
        assignment_group: str = "Service Desk",
        facility_code: str | None = None,
        service_code: Annotated[str | None, Field(description="IT service code, e.g. HL7-ENGINE")] = None,
        incident_number: str | None = None,
        actor: Actor | None = None,
    ) -> dict[str, Any]:
        """Create a new ticket. Consequential: requires human approval in CareOps."""
        who = (actor or Actor()).label

        def run() -> dict[str, Any]:
            now = datetime.now(UTC)
            with get_pool().connection() as conn, conn.transaction():
                ref = (
                    conn.execute(
                        "SELECT (SELECT id FROM ops.facilities WHERE code = %s) AS facility_id,"
                        " (SELECT id FROM ops.it_services WHERE code = %s) AS service_id,"
                        " (SELECT id FROM ops.incidents WHERE number = %s) AS incident_id",
                        [facility_code, service_code, incident_number],
                    ).fetchone()
                    or {}
                )
                for name, val, key in (
                    ("facility", facility_code, "facility_id"),
                    ("service", service_code, "service_id"),
                    ("incident", incident_number, "incident_id"),
                ):
                    if val and ref.get(key) is None:
                        raise ValueError(f"Unknown {name}: {val}")
                new_id = conn.execute(
                    "SELECT nextval(pg_get_serial_sequence('ops.tickets', 'id')) AS id"
                ).fetchone()
                assert new_id is not None
                number = f"TKT{new_id['id']:07d}"
                conn.execute(
                    "INSERT INTO ops.tickets (id, number, ticket_type, priority, status, title, description,"
                    " facility_id, service_id, incident_id, assignment_group, requester, created_by,"
                    " created_at, updated_at) VALUES (%s, %s, %s, %s, 'new', %s, %s, %s, %s, %s, %s, %s, %s,"
                    " %s, %s)",
                    [
                        new_id["id"],
                        number,
                        ticket_type,
                        priority,
                        title,
                        description,
                        ref.get("facility_id"),
                        ref.get("service_id"),
                        ref.get("incident_id"),
                        assignment_group,
                        who,
                        who,
                        now,
                        now,
                    ],
                )
                row = conn.execute(f"{_SELECT} WHERE t.id = %s", [new_id["id"]]).fetchone()
            assert row is not None
            return _jsonable(row)

        ticket = await to_thread.run_sync(run)
        return {"created": True, "ticket": ticket, "evidence": [_evidence(ticket)]}

    @mcp.tool()
    async def update_ticket(
        number: str,
        status: Status | None = None,
        priority: Priority | None = None,
        assignment_group: str | None = None,
        work_note: Annotated[str | None, Field(max_length=8000)] = None,
        actor: Actor | None = None,
    ) -> dict[str, Any]:
        """Update status/priority/assignment and/or append a work note. Consequential: requires approval."""
        if not any((status, priority, assignment_group, work_note)):
            raise ValueError("Nothing to update")
        who = (actor or Actor()).label

        def run() -> dict[str, Any]:
            now = datetime.now(UTC)
            with get_pool().connection() as conn, conn.transaction():
                cur = conn.execute(
                    "SELECT id, status FROM ops.tickets WHERE number = %s FOR UPDATE", [number]
                ).fetchone()
                if cur is None:
                    raise ValueError(f"Ticket {number} not found")
                sets, params = ["updated_at = %s"], [now]
                for col, val in (
                    ("status", status),
                    ("priority", priority),
                    ("assignment_group", assignment_group),
                ):
                    if val:
                        sets.append(f"{col} = %s")
                        params.append(val)
                if status in ("resolved", "closed") and cur["status"] not in ("resolved", "closed"):
                    sets.append("resolved_at = %s")
                    params.append(now)
                elif status and status not in ("resolved", "closed"):
                    sets.append("resolved_at = NULL")
                conn.execute(
                    f"UPDATE ops.tickets SET {', '.join(sets)} WHERE id = %s",  # noqa: S608
                    [*params, cur["id"]],
                )
                if work_note:
                    conn.execute(
                        "INSERT INTO ops.ticket_comments (ticket_id, author, body, created_at)"
                        " VALUES (%s, %s, %s, %s)",
                        [cur["id"], who, work_note, now],
                    )
                row = conn.execute(f"{_SELECT} WHERE t.id = %s", [cur["id"]]).fetchone()
            assert row is not None
            return _jsonable(row)

        ticket = await to_thread.run_sync(run)
        return {"updated": True, "ticket": ticket, "evidence": [_evidence(ticket)]}

    return mcp
