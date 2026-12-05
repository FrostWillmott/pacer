from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import jobs
from app.config import Settings
from app.main import app
from app.services.sync import LeetCodeResponseError


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("connection refused"),
        LeetCodeResponseError("GraphQL errors: [...]"),
    ],
)
async def test_sync_failure_returns_server_error(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, error: Exception
) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    monkeypatch.setattr(jobs, "get_settings", lambda: settings)
    monkeypatch.setattr(jobs, "get_session_factory", lambda: async_sessionmaker(engine))

    async def fail_fetch(
        username: str, *, client: httpx.AsyncClient
    ) -> list[dict[str, object]]:
        raise error

    monkeypatch.setattr(jobs, "fetch_recent_ac", fail_fetch)
    try:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            response = await client.post("/internal/daily-job")
        assert response.status_code == 500
    finally:
        await engine.dispose()
