import httpx
import pytest
from fastapi import FastAPI

pytestmark = pytest.mark.integration


async def test_unhandled_exception_returns_safe_error_envelope(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    app.add_api_route("/api/v1/__test_boom", boom)
    r = await client.get("/__test_boom", headers={"x-request-id": "req-123"})

    assert r.status_code == 500
    assert r.json() == {
        "error": {
            "code": "internal_error",
            "message": "An unexpected error occurred.",
            "details": {},
            "request_id": "req-123",
        }
    }
    assert r.headers["x-request-id"] == "req-123"
