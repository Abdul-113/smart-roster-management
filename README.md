# Smart Roster — Workforce Coverage & Roster Management System

> Coverage-assured monthly scheduling built on constraint optimization, independent rule verification, and human-in-the-loop publication.

Developed for the DataStraw internship assessment, Smart Roster converts workforce availability, pod structures, brand-process requirements, and operating calendars into auditable monthly rosters. Rather than treating staffing as an unstructured calendar, the system treats every brand process as a daily coverage commitment backed by OR-Tools CP-SAT solving and an independent validator.

## Project Links

- **GitHub Repository:** [Abdul-113/smart-roster-management](https://github.com/Abdul-113/smart-roster-management)
- **Live Application:** https://smart-roster-16z2.onrender.com/
- **Demo Walkthrough:** https://youtu.be/D_ceSxNuAH8
- **LinkedIn:** https://www.linkedin.com/in/abdul-rehman-khan-68130328b
- **Design & Approach:** [Approach Note](#approach-note)

## Key Capabilities

- **Five Roster Views:** Inspect schedules in **Company**, **Pod** (with pod lead & pod-level gaps), **Brand** (process staffing required vs. actual), **Process** (operational days, unavailable staff & eligible pool), and **Employee** (monthly breakdown, load utilization & allocations) modes, with week/month toggles and compact `+N` multi-process cells.
- **Conflict Center & Publishing Gate:** Prioritizes **Coverage Gaps (`C1`)**, followed by **Hard Rule (`H1`–`H4`)** and **Breach (`C2`–`C4`)** violations, with replacement candidates, "why others cannot cover" explanations, per-violation manager overrides (reason, user, timestamp), append-only override audit history, and collapsible soft preferences (`S1`–`S3`).
- **Asynchronous Roster Generation:** Persistent Neon-backed generation jobs (`PENDING` → `RUNNING` → `COMPLETED` / `FAILED`) advancing through **Generate → Optimise → Validate** without overwriting existing draft or published versions.
- **Minimal-Change Repair Preview:** Records approved leave requests (with comp-off expiry & credit checks), triggers background repair from the source roster's immutable input snapshot, freezes past dates and manual locks, and renders a **What changed** table, created/resolved/unchanged gap tables, and an **Original / Proposed** comparison grid.
- **Setup Management:** Full PostgreSQL CRUD across seven tabs (**Employees**, **Pods**, **Brands**, **Processes**, **Assignments**, **Coverage Rules**, **Holidays**) with pod-lead integrity, date-effective assignments, rule specificity precedence, snapshot-reference protection, and clear "generate new draft" change notices.

## Approach Note

Smart Roster separates **domain logic**, **optimization**, **independent verification**, and **web/database delivery** so scheduling correctness can be tested in pure Python without web or ORM dependencies:

1. **Two-Phase CP-SAT Solving (`backend/roster_core/solver.py`):** Phase 1 minimizes total coverage shortfall (`C1`) across required brand-process days while honoring employee availability (`H1`–`H4`), rest (`C2`–`C3`), and integer workload capacity (`C4` at `100` units/day). Phase 2 locks optimal coverage and minimizes soft preference penalties (`S1` preferred off day, `S2` primary before backup, `S3` stable weekly-off pattern; `S5` minimal change in repair mode).
2. **Independent M2 Validator (`backend/roster_core/validator.py`):** Every generated, repaired, or manually edited roster is re-evaluated from scratch against its authoritative input snapshot—never trusting solver statuses or cached flags—and accumulates every violation with deterministic keys.
3. **Strict Rule Tiers & Honesty:** `H1`–`H4` violations can never be overridden and always block publishing. `C1`–`C4` breaches allow explicit per-key manager overrides (`override_reason`, `override_by`, `override_at`). Unavoidable understaffing surfaces as `PARTIAL_WITH_GAPS` with per-day gap diagnostics rather than silently failing or breaking employee leave.
4. **Immutable Snapshots & Concurrency Safety:** Every persisted roster stores an `input_snapshot` and integer `revision` for optimistic concurrency control (`409 Conflict` on stale writes or edits to published versions), while active generation/repair jobs enforce a single-flight partial unique index in PostgreSQL.

## System Architecture

```text
React 19 + TypeScript + Vite + Tailwind CSS + TanStack Table
        │  (/api/* & SPA served by FastAPI in one Docker image)
        ▼
FastAPI + Pydantic + SQLAlchemy 2 + Alembic (backend/app/)
        │  (Persistent async job runner + optimistic locking + snapshot serializer)
        ▼
Pure Python Core (backend/roster_core/)
  ├── models.py       Typed domain models & enums (M1)
  ├── rules.py        Calendar weeks, comp-off expiry, precedence & eligibility (M1)
  ├── validator.py    Independent non-solver rule verifier (M2)
  ├── solver.py       Two-phase OR-Tools CP-SAT engine + repair mode (M3)
  └── sample_data.py  Deterministic 34-employee / 25-brand dataset
        │
        ▼
PostgreSQL (Neon — pooled runtime DATABASE_URL + direct DIRECT_URL)
```

### Repository Structure

```text
backend/
  alembic/versions/     0001–0004 schema migrations
  app/                  FastAPI app, SQLAlchemy models, job runner, services & Setup CRUD
  roster_core/          Pure-Python domain rules (M1), validator (M2), CP-SAT solver (M3)
  scripts/              Idempotent seed, January v1 persistence, snapshot backfill & benchmark
  tests/                9 pytest modules (64 test cases covering M1–M4 & APIs)
frontend/
  src/api/              Single API data-access client (rosterClient.ts)
  src/components/       AppShell, 5-view RosterGrid, ConflictCenter, Generate, Repair, Setup
  src/utils/            Date helpers and view/coverage aggregation utilities
  src/types/            TypeScript contracts aligned with FastAPI responses
docs/                   Architecture specification (ARCHITECTURE.md) & Render guide (DEPLOYMENT.md)
Dockerfile              Multi-stage Node 22 + Python 3.13.7 container build
render.yaml             Render Free Docker Blueprint
```

## Local Setup (Windows PowerShell)

**Prerequisites:** Python 3.13 (tested on `3.13.7`), Node.js `v22+`, and PostgreSQL / Neon connection URLs.

1. **Configure environment variables** in the repository root:

   ```powershell
   Copy-Item .env.example .env
   ```

   Populate `DATABASE_URL`, `DIRECT_URL` (for migrations), and an isolated `TEST_DATABASE_URL` (whose database name contains `test`).

2. **Install Python dependencies and apply migrations:**

   ```powershell
   python -m pip install -r requirements-dev.txt
   python -m alembic upgrade head
   ```

3. **Seed sample master data and persist January 2027 (`v1`):**

   ```powershell
   $env:PYTHONPATH="backend"
   python -m app.seed
   python backend/scripts/persist_january_roster.py
   ```

4. **Build frontend & run the combined server (or run Vite dev server separately):**

   ```powershell
   npm --prefix frontend ci
   npm --prefix frontend run build
   python -m uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port 10000
   ```

   Open `http://127.0.0.1:10000/` (for hot-reloading UI development, run `npm --prefix frontend run dev` on port `5173`, which proxies `/api` and `/health` to port `10000`).

## Environment Variables

| Variable | Where used | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Runtime (`FastAPI`, `seed`) | Pooled PostgreSQL URL (`postgresql+psycopg://...?sslmode=require`) |
| `DIRECT_URL` | Migrations (`alembic`) | Direct non-pooled PostgreSQL URL (falls back to `DATABASE_URL`) |
| `TEST_DATABASE_URL` | `pytest` DB tests | Isolated branch/database whose name must include `test` |
| `PORT` | Docker / Render | HTTP listen port inside container (defaults to `10000`) |

Secrets must remain in `.env` (git-ignored) or Render environment settings; never commit `.env`.

## Sample Dataset & Demonstration

The deterministic dataset in `backend/roster_core/sample_data.py` is shared by solver tests and database seeding (`app.seed`):

- **34 employees** across **4 operational pods**
- **25 brands** (`80%` single-primary brands; remaining brands multi-resource)
- **41 processes** across varying calendars (`7 days open on holidays`, `7 days closed on holidays`, and `Mon–Sat Sunday off`)
- **104 role assignments** (primary & process-specific backups), **42 coverage rules**, **3 January 2027 public holidays**, **4 leave requests**, **2 comp-off credits**, and **204 carry-in `prior_days`**
- **2 deliberately planted coverage gaps** (`infeasible_shortage`-style understaffing scenarios on single-primary processes when both primary and backup are unavailable) so partial roster diagnostics and conflict resolution can be demonstrated end-to-end.

## Mandatory Assessment Questions ("Tell Us How You Think")

### 1. How did you model employees, brands, processes, pods and their relationships?

Employees belong to a `Pod` (with a nullable `lead_employee_id` constrained to members of that pod) and hold integer `daily_capacity` (`100` units default), `weekly_offs` (`1`), `max_consecutive_days` (`6`), and employment bounds (`joined_on`, `left_on`). Each `Brand` owns `Process` records (`CS`, `ACC`, `NDR`, `Retention`, or custom types) carrying a `Shift`, `operating_weekdays`, `closed_on_holidays`, and integer `load_units`. Employees link to processes through date-effective `Assignment` rows with `primary`/`backup` roles and priority order. `CoverageRule` rows define minimum staff (`date` > `weekday` > `default`), while `Holiday`, `LeaveRequest`, and `CompOffCredit` govern daily availability.

### 2. How does the system generate a roster and determine whether constraints are satisfied?

An asynchronous background job loads the active snapshot, builds valid `(employee, date, process)` decision variables, and runs a two-phase OR-Tools CP-SAT model: Phase 1 minimizes coverage shortfall (`C1`) subject to `H1`–`H4` and `C2`–`C4`; Phase 2 fixes optimal coverage and minimizes preference penalties (`S1`–`S3`). Rather than trusting CP-SAT's status, the resulting schedule is passed to the independent M2 validator (`backend/roster_core/validator.py`), which recomputes every leave clash, comp-off expiry (`<= 60` days inclusive), shift overlap, Monday–Sunday weekly-off rule (`C2`, deferring month-end cross-over weeks as `pending`), cross-month consecutive streak (`C3`), integer workload limit (`C4`), and manual lock (`H4`). Publishing succeeds only when M2 reports `can_publish = true` (zero `HARD` errors and every `BREACH` individually overridden).

### 3. How are single-resource and multi-resource brands handled?

Demand and staffing are modeled at the **(brand, process, date)** grain rather than as a flat brand headcount. Within `100` integer daily workload units, one primary employee can hold compatible same-shift duties across multiple processes, whereas a backup duty never inflates capacity beyond `100` (`no 1.25x bump`). Any process running all `7` weekdays (`0..6`) with a single primary requires an active, date-effective, qualified backup (regardless of holiday closure), while multi-primary processes satisfy 7-day coverage natively as long as weekly offs rotate cleanly above minimum staffing.

### 4. What happens when the employee managing all processes for a brand is unavailable on a required working day?

Approved leave triggers `H1` exclusion on those dates—never silently skipped or overwritten. During scheduling or repair, the solver evaluates eligible active backups (same pod preferred, cross-pod permitted) with sufficient remaining capacity on compatible shifts. If no backup has capacity or is also absent, CP-SAT leaves only that process-date uncovered using a `C1` shortfall variable, keeps the rest of the month intact, marks the outcome `PARTIAL_WITH_GAPS`, and surfaces exact replacement candidates alongside why each ineligible backup could not cover.

### 5. How are conflicting requirements or insufficient staffing handled?

The model isolates understaffing into `C1` shortfall variables instead of failing globally, while manual edits/locks (`H4`) that inevitably conflict with `C2`–`C4` explicitly isolate only the lock-forced breach so the rest of the roster remains solvable. Hard constraints (`H1`–`H4`) always block publication and cannot be overridden. Breaches (`C1`–`C4`) block publication until a manager records a dedicated reason per canonical `violation_key` (append-only audit rows invalidated automatically if the violation changes on re-edit). Stale edits or writes to published versions are rejected with `409 Conflict`.

### 6. What was automated and what remains under human control? Why?

**Automated:** Monday–Sunday week reconstruction with `prior_days`, coverage-rule precedence resolution, eligibility & comp-off expiry checks, CP-SAT allocation & minimal-change repair, independent full-roster revalidation, and coverage gap candidate analysis.
**Human-controlled:** Master-data setup, leave and comp-off approval, manual cell locks/overrides, per-violation breach justification reasons, and final publishing. Workforce exceptions carry contractual and customer risk that optimization cannot unilaterally authorize, so accountability stays with the operations manager.

### 7. What would change if team and brand counts doubled?

Measure solver runtime and query latency first, then profile variable generation and serialization. Key architectural next steps at `2x` scale: prune `(employee, date, process)` decision variables even more tightly to active assignments with positive demand, enforce indexed pagination on Setup and Conflict tables, move background jobs from in-process threads to a dedicated worker queue (e.g., Redis/ARQ or Cloud Tasks), cache immutable snapshot summaries per roster version, and consider pod-partitioned decomposition if cross-pod coupling stays sparse.

### 8. What would you improve with one additional week?

1. **Authentication & RBAC:** Replace the fixed `"Operations Manager"` actor string with real authenticated accounts and role-based permissions for Setup vs. Publishing.
2. **End-to-End CI & Browser Suite:** Run automated Playwright/Vitest flows and containerized Postgres integration tests on every pull request.
3. **Interactive Gap Resolution Suggestions:** Surface one-click "assign backup candidate" or "propose swap" actions directly from Conflict Center rows into draft edits.
4. **Multi-Month Planning & Exports:** Support rolling multi-month generation queues and CSV/XLSX roster exports alongside `S4` fairness balancing once baseline adoption is verified.

## Tests & Verification

Backend automated test suite (`64` test cases across `9` files in `backend/tests/`):

```powershell
python -m pytest -v backend/tests/test_domain_rules.py backend/tests/test_validator.py
```

Full backend suite (requires `TEST_DATABASE_URL` pointing to an isolated test database containing `"test"` in its name):

```powershell
python -m pytest -v backend/tests
```

Frontend unit & component tests plus production build:

```powershell
npm --prefix frontend test
npm --prefix frontend run build
```

Verified in the latest session:
- `backend/tests/test_domain_rules.py` + `backend/tests/test_validator.py`: **29 passed** (`1.25s`).
- `npm --prefix frontend test` (`RosterGridViews.test.tsx`, `AppScreens.test.tsx`): **8 passed** (`2` test files).
- `npm --prefix frontend run build` (`tsc -b && vite build`): exited `0`.

## Deployment

Configured for one Docker web service (`Dockerfile` + `render.yaml`) on Render Free tier backed by Neon PostgreSQL:

- **Build:** Stage 1 (`node:22-alpine`) compiles `frontend/dist`; Stage 2 (`python:3.13.7-slim`) installs `requirements.txt` and copies `backend/` plus built frontend assets.
- **Start:** `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}` serves `/` (SPA with fallback) alongside `/health` and `/api/*`.
- **Migrations:** Run `alembic upgrade head` against `DIRECT_URL` before deploying schema changes (the container boot command does not run migrations automatically). See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for full details.

## Further Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — Authoritative domain rules, constraint tiers (`H1`–`H4`, `C1`–`C4`, `S1`–`S5`), schema design, and module roadmap.
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — Neon setup, Alembic migrations, seeding, and Render verification commands.
- [`AGENTS.md`](AGENTS.md) — Engineering invariants and rule defaults.
