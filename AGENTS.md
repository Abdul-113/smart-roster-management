# Smart Roster Management System

DataStraw internship assessment. Source of truth: `docs/ARCHITECTURE.md`.
Original brief: `docs/ASSESSMENT.pdf`. If they conflict, the brief wins: stop and tell me.

## Stack
- Frontend: React, TypeScript, Vite, Tailwind, TanStack Table and Query
- Backend: FastAPI, Pydantic, SQLAlchemy, Alembic
- Solver: OR-Tools CP-SAT
- Database: PostgreSQL (Neon)
- Deploy: one Docker image on Render, FastAPI serving the built frontend

## Architecture rules
- Domain rules (`M1`), validator (`M2`) and solver (`M3`) live in `backend/roster_core/` as pure Python and import no web or database code.
- Repository layout: `docs/ARCHITECTURE.md`, `docs/ASSESSMENT.pdf`, root `AGENTS.md`, `backend/roster_core/`, and `backend/tests/`.
- The validator never reuses solver constraints. It checks every generated or edited roster.
- Never save or publish a roster without its validation result.
- Never silently produce an invalid roster. Report each gap with date, process, people and reason.
- `H1`–`H4` (`HARD`) are never overridable and always block publishing.
- Publishing with `C1`–`C4` (`BREACH`) requires a separate manager `override_reason`, `override_by` user, and `override_at` timestamp for every violation. Preferences (`S1`–`S5`) never block publishing.

## Constraints
- Never broken (`HARD`): approved leave and comp-off (`H1`), eligibility and active status (`H2`), no overlapping/incompatible distinct shifts or insufficient rest while same-shift multi-process within capacity is allowed (`H3`), manual locks (`H4`).
- Reported breaches (`BREACH`, mandatory in solver, manager-overridable at publish): minimum coverage (`C1`, shortfall minimised first by solver), weekly offs per full Mon–Sun employment week (`C2`, evaluated only for Mon–Sun weeks whose Sunday falls inside the roster month using `prior_days` to reconstruct the week; weeks extending into the next month are deferred and marked `pending`, not passed; partial joiner/leaver weeks exempt), max consecutive working days (`C3`, continuous across month boundaries), daily integer capacity (`C4`).
- Solver statuses: `OPTIMAL`, `FEASIBLE`, `PARTIAL_WITH_GAPS`, `INFEASIBLE`, `UNKNOWN`.
- Preferences (weighted, never block publishing): preferred off day (`S1`), primary before backup (`S2`), stable pattern (`S3`), minimal change (`S5`). Advanced fairness (`S4`) deferred until core scheduling works.

## Defaults (keep configurable)
- Weekday numbering `0 = Monday .. 6 = Sunday`; calendar weeks are Monday–Sunday.
- One roster entry per employee per date, one general shift initially; multiple process duties on the same shift allowed within capacity.
- Daily capacity `100` integer units (`1.0`); process allocations use integer `load_units`; backup duties do not increase capacity to `1.25`.
- `1` weekly off per full Mon–Sun employment week whose Sunday falls in the roster month (deferred as `pending` if Sunday is in the next month; partial employment weeks exempt), at most `6` consecutive working days across all month boundaries.
- Weekly-off designation (`is_weekly_off`) is independent from primary daily `status`; public holidays do not satisfy `C2` unless `is_weekly_off = true` (counted once, no automatic comp-off when off).
- Comp-off: `1` manager-approved credit for actually working a scheduled weekly off or operational public holiday; max `1` credit per date; expires `60` days after earning, inclusive; `1` credit per full comp-off day.
- Backup resources: named, process-specific backups (same pod preferred, cross-pod allowed). Any process operating on all seven weekdays (`0..6`) with exactly one primary requires an active, date-effective, qualified backup regardless of holiday closure; multiple eligible primaries satisfy this without a separate backup provided they maintain minimum coverage.

## Way of working
- Build one module at a time, in the order of the roadmap. Do not start the next one unasked.
- Show a short plan before writing code.
- Write tests for every mandatory rule (pytest). Run them and show the output before saying done.
- Do not change the schema, stack or constraint tiers without asking.
- No secrets in code. Keep `.env.example` current.
