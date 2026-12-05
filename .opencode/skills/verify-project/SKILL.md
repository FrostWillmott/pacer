# verify-project: pacer

Recipe for driving pacer's runtime surfaces during `verify-runtime`.

## Surfaces

FastAPI backend (routers + services + async SQLAlchemy + PostgreSQL). The
app is normally already running via Docker; the backend listens on
`127.0.0.1:8000`, Postgres is **internal-only** (not published to the host).

Read-only endpoints (safe to hit on the live instance):

```bash
curl -sS http://127.0.0.1:8000/health
curl -sS http://127.0.0.1:8000/                     # static frontend
curl -sS http://127.0.0.1:8000/digest/today
curl -sS http://127.0.0.1:8000/progress/summary
```

`POST /internal/daily-job` is the **write path** (LeetCode sync + introduce).
Do NOT drive it on the live instance — it mutates the user's real study data
and performs a live LeetCode fetch. Use an isolated environment instead.

## Isolated write-path environment

```bash
# 1. throwaway Postgres on a published port (host-run backend needs it)
docker run -d --rm --name pacer-verify-db -p 55432:5432 \
  -e POSTGRES_USER=verify -e POSTGRES_PASSWORD=verifypass -e POSTGRES_DB=pacer_verify \
  postgres:16

# 2. schema
POSTGRES_HOST=localhost POSTGRES_PORT=55432 POSTGRES_USER=verify \
POSTGRES_PASSWORD=verifypass POSTGRES_DB=pacer_verify uv run alembic upgrade head

# 3. seed a few problems (slug, title, difficulty, track, pattern, order_index)
#    via app.db.models Problem insert — real slugs from app/problem_sets.py

# 4. backend (env vars override .env; pick a free port)
POSTGRES_HOST=localhost POSTGRES_PORT=55432 POSTGRES_USER=verify \
POSTGRES_PASSWORD=verifypass POSTGRES_DB=pacer_verify \
LEETCODE_USERNAME= TZ=UTC uv run uvicorn app.main:app --host 127.0.0.1 --port 8123

# 5. drive + observe
curl -sS -X POST http://127.0.0.1:8123/internal/daily-job   # 204
curl -sS http://127.0.0.1:8123/progress/summary
curl -sS http://127.0.0.1:8123/digest/today

# 6. teardown
pkill -f 'uvicorn app.main:app.*--port 8123'
docker rm -f pacer-verify-db
```

## Gotchas

- `LEETCODE_USERNAME=""` makes the LeetCode GraphQL fetch return an **empty
  list** (success), so the daily job's `introduce_if_needed` runs with no real
  account. Set a real public handle to exercise the full sync+recompute fold.
- The daily job's `logger.info("sync: …")` is dropped from default uvicorn
  logs (INFO < lastResort WARNING); errors still surface.
- Static mount at `/` means `GET` on a POST-only route returns **404** (not
  405) — StaticFiles intercepts GET and returns file-not-found.
- Notifier no-ops when `.pacer-notifier-last-run` == today's date; running it
  same-day is a safe no-op (`uv run python notifier/notify.py`).
