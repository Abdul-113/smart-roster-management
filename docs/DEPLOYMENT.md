# Render Deployment & Database Migration Guide

This deployment skeleton packages the React/Vite frontend and FastAPI backend into a single Docker image (`Dockerfile`) configured via `render.yaml` for Render Free compute (`512 MB` RAM, `0.1` CPU) and Neon PostgreSQL.

## 1. Environment Variables to Configure in Render

In the Render Dashboard for the `smart-roster` web service (`Environment` tab), set the following secret variables (all declared `sync: false` in `render.yaml`):

1. `DATABASE_URL`
   - Pooled Neon PostgreSQL URL (prefer `postgresql+psycopg://...sslmode=require`, though `postgres://` / `postgresql://` are automatically normalized at startup).
   - Used by FastAPI endpoints (`/health`, `/api/meta`, `/api/rosters`, `/api/rosters/{id}`, `/api/rosters/{id}/violations`, `/api/rosters/generate`, `/api/jobs/{id}`, `/api/roster/summary`).
2. `DIRECT_URL`
   - Non-pooled (direct) Neon PostgreSQL URL for Alembic migrations (`alembic upgrade head`).

`BENCHMARK_TOKEN` is no longer required; the temporary benchmark HTTP endpoint has been removed (use `backend/scripts/benchmark_solver.py` for standalone local read-only benchmarks). Do not set `TEST_DATABASE_URL` in Render production.

## 2. Database Migrations & Seed / Backfill

The Docker start command (`uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}`) does **not** run Alembic migrations automatically on container boot. Apply migrations manually against Neon before deploying new releases:

```bash
alembic upgrade head
```

For a fresh database, seed master data and persist January 2027 `v1`:

```bash
python -m app.seed
python backend/scripts/persist_january_roster.py
```

If an existing January 2027 `v1` roster was persisted without a domain `input_snapshot`, populate it idempotently with:

```bash
python backend/scripts/backfill_roster_snapshots.py
```

## 3. Verifying the Deployed Service

Replace `<SERVICE_URL>` with your Render URL:

- Frontend SPA: `curl -i <SERVICE_URL>/`
- Health check: `curl -fsS <SERVICE_URL>/health` -> `{"status":"ok","database":"reachable"}`
- Roster versions: `curl -fsS <SERVICE_URL>/api/rosters`
- Metadata filters: `curl -fsS <SERVICE_URL>/api/meta`
- Live roster & recomputed validation: `curl -fsS <SERVICE_URL>/api/rosters/<ID>` and `curl -fsS <SERVICE_URL>/api/rosters/<ID>/violations`
- Persistent async generation: `curl -X POST <SERVICE_URL>/api/rosters/generate -H "Content-Type: application/json" -d '{"month":"2027-01"}'` and poll `GET <SERVICE_URL>/api/jobs/<JOB_ID>`.
