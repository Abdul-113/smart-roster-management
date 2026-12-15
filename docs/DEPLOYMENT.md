# Render Deployment & Verification Guide

This deployment skeleton packages the React/Vite frontend and FastAPI backend into a single Docker image (`Dockerfile`) configured via `render.yaml` for Render Free compute (`512 MB` RAM, `0.1` CPU) and Neon PostgreSQL.

## 1. Environment Variables to Configure in Render

In the Render Dashboard for the `smart-roster` web service (`Environment` tab), set the following secret variables (all declared `sync: false` in `render.yaml`):

1. `DATABASE_URL`
   - Pooled Neon PostgreSQL URL (prefer `postgresql+psycopg://...sslmode=require`, though `postgres://` / `postgresql://` are automatically normalized at startup).
   - Used by FastAPI endpoints (`/health`, `/api/roster/summary`, `/api/benchmark`).
2. `DIRECT_URL`
   - Non-pooled (direct) Neon PostgreSQL URL for Alembic migrations (`alembic upgrade head`).
3. `BENCHMARK_TOKEN` (temporary)
   - Long random secret token used only during initial Free-tier solver benchmarking (`POST /api/benchmark`).
   - When unset or blank, `POST /api/benchmark` is completely disabled (`404 Not Found`).

Do not set `TEST_DATABASE_URL` in Render production.

## 2. Database Preparation (Before First Live Traffic)

Run migrations and idempotent data population from your workstation or CI against Neon before/after deploying:

```bash
alembic upgrade head
python -m app.seed
python backend/scripts/persist_january_roster.py
```

Running `backend/scripts/persist_january_roster.py` is idempotent: running it twice leaves a single January 2027 `v1` roster in PostgreSQL (`2` planted coverage gaps).

## 3. Verifying the Deployed Service

Replace `<SERVICE_URL>` with your Render URL (for example `https://smart-roster.onrender.com`):

### Frontend SPA (`/`)

Open `<SERVICE_URL>/` in a browser or verify HTML delivery:

```bash
curl -i <SERVICE_URL>/
```

Deep links (for example `<SERVICE_URL>/roster` or `<SERVICE_URL>/conflicts`) serve `index.html` via SPA fallback, while `/health` and `/api/*` are always handled by FastAPI first.

### Health Check (`/health`)

```bash
curl -fsS <SERVICE_URL>/health
```

Expected response (`200 OK`):

```json
{"status":"ok","database":"reachable"}
```

### Database-Backed January 2027 Summary (`/api/roster/summary`)

```bash
curl -fsS <SERVICE_URL>/api/roster/summary
```

Expected response (`200 OK`, dynamically queried from Neon `rosters`, `employees`, `brands`, and `violations`):

```json
{
  "roster_id": 2,
  "month": "2027-01",
  "version": 1,
  "status": "draft",
  "solver_status": "PARTIAL_WITH_GAPS",
  "employee_count": 34,
  "brand_count": 25,
  "coverage_gap_count": 2
}
```

### Temporary Protected Benchmark (`POST /api/benchmark`)

Render Free services do not include Dashboard Shell or one-off jobs. To measure 1-worker CP-SAT solve latency and memory on live Free compute (read-only, without modifying the saved January roster):

```bash
curl -X POST <SERVICE_URL>/api/benchmark \
  -H "Authorization: Bearer <YOUR_BENCHMARK_TOKEN>"
```

Expected behavior:
- Runs `solve_roster` with `num_search_workers=1` and `time_limit_seconds=15.0` inside FastAPI's worker thread (`def` endpoint), keeping `GET /health` responsive while running.
- Never writes to PostgreSQL (`db.rollback()` in `finally`).
- Returns `cp_sat_status`, `roster_outcome`, `elapsed_seconds`, `coverage_gap_count`, `total_shortfall`, `peak_memory_mb`, and `os_max_rss_mb` (Linux `ru_maxrss`).
- Rejects missing/wrong tokens with `401 Unauthorized` (compared in constant time via `hmac.compare_digest`, never logged).
- Rejects concurrent benchmark calls with `409 Conflict`.

## 4. Removing the Temporary Benchmark Endpoint After Testing

Once Free-tier solver timing and memory behavior are confirmed:

1. In Render Dashboard -> `Environment`, delete `BENCHMARK_TOKEN` (even before deploying new code, deleting the variable immediately disables `POST /api/benchmark` with `404`).
2. Remove the `# TEMPORARY BENCHMARK ENDPOINT` route (`benchmark_january_solver` and `_benchmark_lock` / `_extract_benchmark_token` imports) from `backend/app/main.py` and the `BENCHMARK_TOKEN` key from `render.yaml` and `.env.example`.
3. Remove or adjust the corresponding benchmark endpoint tests in `backend/tests/test_deployment.py` and redeploy.
