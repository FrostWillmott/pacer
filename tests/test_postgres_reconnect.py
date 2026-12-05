from __future__ import annotations

import asyncio
import json
import os
import sys

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import TEST_DATABASE_URL

pytestmark = pytest.mark.skipif(
    make_url(TEST_DATABASE_URL).get_backend_name() != "postgresql",
    reason="requires the PostgreSQL test database",
)

_CHILD_SCRIPT = """
import asyncio
import json
import sys

from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.db.session import get_engine
from app.main import app


async def main():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        first = await client.get("/digest/today")
        assert first.status_code == 200, first.text

        async with get_engine().connect() as connection:
            backend_pid = await connection.scalar(text("SELECT pg_backend_pid()"))

        print(f"READY:{backend_pid}", flush=True)
        await asyncio.to_thread(sys.stdin.readline)

        second = await client.get("/digest/today")
        print(
            f"SECOND:{second.status_code}:{json.dumps(second.json(), sort_keys=True)}",
            flush=True,
        )


asyncio.run(main())
"""


async def test_digest_today_recovers_after_idle_postgres_connection_is_terminated(
    session: AsyncSession,
) -> None:
    database_url = make_url(TEST_DATABASE_URL)
    child_env = os.environ.copy()
    child_env.update(
        {
            "POSTGRES_USER": database_url.username or "",
            "POSTGRES_PASSWORD": database_url.password or "",
            "POSTGRES_HOST": database_url.host or "localhost",
            "POSTGRES_PORT": str(database_url.port or 5432),
            "POSTGRES_DB": database_url.database or "",
        }
    )

    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        _CHILD_SCRIPT,
        env=child_env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        assert process.stdout is not None
        ready = await asyncio.wait_for(process.stdout.readline(), timeout=30)
        if not ready.startswith(b"READY:"):
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=30)
            pytest.fail(
                f"child did not establish its idle connection; "
                f"stdout={stdout.decode()} stderr={stderr.decode()}"
            )

        backend_pid = int(ready.removeprefix(b"READY:").strip())
        terminated = await session.scalar(
            text("SELECT pg_terminate_backend(:backend_pid)"),
            {"backend_pid": backend_pid},
        )
        assert terminated is True
        await session.commit()

        assert process.stdin is not None
        process.stdin.write(b"\n")
        await process.stdin.drain()
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=30)

        assert process.returncode == 0, stderr.decode()
        expected_digest = {
            "new": {"algo": [], "sql": []},
            "review": [],
            "review_overdue_total": 0,
        }
        assert (
            f"SECOND:200:{json.dumps(expected_digest, sort_keys=True)}"
            in stdout.decode()
        )
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
