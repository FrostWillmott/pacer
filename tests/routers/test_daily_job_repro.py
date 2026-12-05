from __future__ import annotations

import json

import httpx
import pytest

from app.config import get_settings
from app.main import app


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("transport_error", "expected_error"),
    [
        (httpx.ConnectError("connection refused"), "connection refused"),
        (None, "GraphQL errors"),
    ],
)
async def test_sync_failure_returns_server_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    transport_error: httpx.ConnectError | None,
    expected_error: str,
) -> None:
    monkeypatch.setenv("LEETCODE_USERNAME", "test")
    monkeypatch.setenv("TZ", "UTC")
    get_settings.cache_clear()
    requests: list[httpx.Request] = []

    class LeetCodeTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if transport_error is not None:
                raise transport_error
            return httpx.Response(
                200,
                json={"errors": [{"message": "test GraphQL error"}]},
                request=request,
            )

    monkeypatch.setattr(
        httpx._client,
        "AsyncHTTPTransport",
        lambda **_: LeetCodeTransport(),
    )
    try:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            response = await client.post("/internal/daily-job")
        assert response.status_code == 500
        assert len(requests) == 1
        request = requests[0]
        assert request.method == "POST"
        assert str(request.url) == "https://leetcode.com/graphql"
        assert json.loads(request.content)["variables"]["username"] == "test"
        assert expected_error in caplog.text
    finally:
        get_settings.cache_clear()
