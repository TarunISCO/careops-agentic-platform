"""CareOps operational CLI:  `uv run careops --help`"""

import asyncio
import sys
import time
from pathlib import Path

import typer

app = typer.Typer(help="CareOps Copilot operations CLI", no_args_is_help=True)

REPO_ROOT = Path(__file__).resolve().parents[4]

DEMO_USERS = [
    ("analyst@careops.local", "Avery Analyst", ["analyst"]),
    ("opsengineer@careops.local", "Oren Ops-Engineer", ["ops_engineer"]),
    ("finance@careops.local", "Fiona Finance", ["finance_approver"]),
    ("opsmanager@careops.local", "Morgan Ops-Manager", ["ops_manager"]),
    ("auditor@careops.local", "Aditi Auditor", ["auditor"]),
]


def _run(coro: object) -> object:
    if sys.platform == "win32":
        # psycopg's async driver requires a selector event loop on Windows.
        return asyncio.run(coro, loop_factory=asyncio.SelectorEventLoop)  # type: ignore[arg-type]
    return asyncio.run(coro)  # type: ignore[arg-type]


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000, reload: bool = False) -> None:
    """Run the API server."""
    import uvicorn

    uvicorn.run(
        "careops.main:app",
        host=host,
        port=port,
        reload=reload,
        loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
        proxy_headers=True,
        # Must exceed client/proxy idle timeouts; uvicorn's 5s default races with pooled clients.
        timeout_keep_alive=75,
    )


@app.command("seed-users")
def seed_users(demo: bool = typer.Option(True, help="Also create one demo user per role")) -> None:
    """Create the bootstrap admin (and demo users). Idempotent."""

    async def _seed() -> None:
        from sqlalchemy import select

        from careops.audit import service as audit
        from careops.core.config import get_settings
        from careops.core.db import dispose_engine, get_sessionmaker
        from careops.core.security import hash_password
        from careops.db.models import User

        s = get_settings()
        pwd = s.bootstrap_admin_password.get_secret_value()
        wanted = [(s.bootstrap_admin_email, "CareOps Admin", ["admin"])]
        if demo:
            wanted += DEMO_USERS
        async with get_sessionmaker()() as session:
            for email, name, roles in wanted:
                if await session.scalar(select(User).where(User.email == email)):
                    typer.echo(f"exists   {email}")
                    continue
                user = User(email=email, full_name=name, password_hash=hash_password(pwd), roles=roles)
                session.add(user)
                await session.flush()
                await audit.record(
                    session,
                    actor_type="system",
                    actor_id="cli",
                    action="user.created",
                    resource_type="user",
                    resource_id=str(user.id),
                    details={"roles": roles},
                )
                typer.echo(f"created  {email}  roles={roles}")
            await session.commit()
        await dispose_engine()

    _run(_seed())


@app.command()
def datagen(
    scale: float = typer.Option(1.0, help="1.0 = ~4-5M rows; 0.02 for a quick test dataset"),
    seed: int = typer.Option(42, help="Random seed (output is deterministic per seed+scale)"),
) -> None:
    """Generate the Northwind Health synthetic enterprise dataset (replaces existing ops data)."""
    from careops.core.config import get_settings
    from careops.core.logging import configure_logging
    from careops.datagen.generator import GenConfig, generate

    configure_logging("INFO", json=False)
    started = time.perf_counter()
    out = REPO_ROOT / "evals" / "datasets" / "planted_scenarios.json"
    counts = generate(get_settings().psycopg_dsn, GenConfig(scale=scale, seed=seed), out)
    for table, n in sorted(counts.items()):
        typer.echo(f"{table:<22}{n:>12,}")
    typer.echo(f"{'TOTAL':<22}{sum(counts.values()):>12,}   in {time.perf_counter() - started:.0f}s")
    typer.echo(f"Planted scenario ground truth -> {out}")


@app.command("verify-audit")
def verify_audit() -> None:
    """Verify the integrity of the hash-chained audit log."""

    async def _verify() -> None:
        from careops.audit.service import verify_chain
        from careops.core.db import dispose_engine, get_sessionmaker

        async with get_sessionmaker()() as session:
            r = await verify_chain(session)
        await dispose_engine()
        typer.echo(
            f"valid={r.valid} events={r.events_checked}"
            + (f" broken_at={r.first_broken_id} ({r.reason})" if not r.valid else "")
        )
        if not r.valid:
            raise typer.Exit(1)

    _run(_verify())


if __name__ == "__main__":
    app()
