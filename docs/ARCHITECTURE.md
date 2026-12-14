# Smart Roster architecture proposal

Dec 15, 2026 · @Abdul

## Summary and approved architectural decisions

Build a rule-driven scheduler with one optimiser to propose rosters and a separate validator to judge them. Recommended stack: React, FastAPI, OR-Tools CP-SAT and PostgreSQL, deployed as one web service.

The brief has a trap. A single dedicated employee cannot cover a process operating all seven weekdays alone, because they need weekly offs. Any process operating on all seven weekdays (`0..6`) with exactly one primary employee requires an eligible, active, date-effective alternative **backup**—regardless of whether it closes on public holidays—or the month is infeasible by construction. Multiple eligible primary employees can satisfy this requirement without a separately designated backup, provided they can maintain minimum coverage.

Approved architectural decisions:

| # | Decision | Approved rule |
| --- | --- | --- |
| 1 | Backup resources | Named, process-specific backups; prefer the same pod, allow cross-pod backups. Any process operating on all seven weekdays with exactly one primary employee requires an eligible, active, date-effective backup regardless of whether it closes on public holidays; multiple eligible primaries satisfy this without a separate backup provided they maintain minimum coverage. |
| 2 | Roster granularity | One roster entry per employee per date, with one configurable general shift initially. Multiple process duties on the same shift are allowed within capacity. |
| 3 | Workload limit | Daily capacity is `100` integer units (`1.0`). Process allocations consume configurable integer `load_units`. Backup duties do not automatically increase capacity to `1.25`. |
| 4 | Rest rules | `1` weekly off per full Monday–Sunday employment week (`C2` evaluated only for Mon–Sun weeks whose Sunday falls in the roster month, using `prior_days` to reconstruct the week; weeks extending into the next month are deferred and marked `pending`, not passed; partial employment weeks remain exempt), at most `6` consecutive working days (`C3` continuous across all month boundaries). |
| 5 | Comp-off | One manager-approved credit for actually working on a scheduled weekly off or operational public holiday; max `1` credit per date (even if holiday and weekly off overlap). Expires `60` days after earning, inclusive of expiry date. `1` credit per full comp-off day. |
| 6 | Publishing with gaps | `H1`–`H4` are never overridable. `C1`–`C4` require a separate manager-provided reason, override user, and timestamp for every violation. Preferences (`S1`–`S5`) never block publishing. |

## The business problem

The company sells a promise to each client brand: these processes will be staffed on these days. The roster is how that promise is kept, and today it is built and checked by hand.

- **Demand** comes from brand processes (CS, ACC, retention, NDR), each with its own calendar and minimum staffing.
- **Supply** comes from employees, who have weekly offs, leave, comp-offs and finite capacity.
- **Coupling** makes it fragile: one person can carry several brands, so one absence can open several gaps.
- **Change** is constant: leave and client requirements move after the month is planned.

The product is therefore a coverage-assurance tool, not a calendar. It must produce a feasible month, prove it, show exactly where it cannot, and repair changes with minimal disruption.

## Requirements

### Functional

| ID | Area | Requirement |
| --- | --- | --- |
| F1 | Master data | Add, edit and remove employees, brands, processes, pods, pod leads and allocations without code changes |
| F2 | Rules | Configure operating days, public-holiday behaviour and minimum staffing per process, including specific days |
| F3 | Availability | Manage weekly offs, planned leave, comp-offs, public holidays and preferences |
| F4 | Generation | Pick a month and generate or assist a team-wide roster |
| F5 | Coverage | Show who works, who is off, and coverage for every required process-day |
| F6 | Validation | Detect gaps, overlaps, incompatible shifts, leave clashes and rule violations before publishing |
| F7 | Honesty | Explain unsatisfiable requirements; never emit a silently invalid roster |
| F8 | Views | Company, pod, brand, process and employee views |
| F9 | Editing | Manual changes with immediate impact validation |
| F10 | Change handling | Absorb a new leave or requirement without rebuilding the roster; suggest a resolution |

Optional in the brief: fair weekly offs, preference scheduling, auto-regeneration, backup suggestions, plan comparison, approvals, notifications, exports, AI explanations.

### Non-functional

| Quality | Target (proposed where the brief gives none) |
| --- | --- |
| Scale | 30+ employees; works at double the team and brand count |
| Correctness | Every saved roster carries its validation result |
| Performance | Month generated in under 30 s; edit validation in under 1 s |
| Configurability | New brands, processes and rules are data, not code |
| Explainability | Each violation names date, process, people and reason |
| Availability | Public URL with sample data, testable with no local setup |
| Maintainability | Scheduling logic isolated from web and database code, with unit tests |
| Security | Login for editing, secrets in environment variables, `.env.example` |

### Submission deliverables

- Deployed application with a realistic dataset of 30+ employees
- GitHub repository with README, setup steps and `.env.example`
- 3–5 minute demo: generation, differing calendars, conflict detection, a change
- Short approach note and an accessible LinkedIn link
- README answers to the 8 "Tell Us How You Think" questions

The brief's CC address and last email item appear cut off (`talent@datastraw`, "2-3 sentence approach not"). Confirm both before sending.

## Entities, relationships and business rules

| Entity | What it is | Key relationships |
| --- | --- | --- |
| Pod | Operational team | Has many employees; led by one of them |
| Employee | A person with capacity and availability | Belongs to one pod; works many processes |
| Brand | Client account | Has many processes |
| Process | A brand's CS, ACC, NDR and so on; the unit of coverage | Own calendar, coverage rules, shift and load |
| Assignment | Employee eligibility for a process | Many-to-many; primary or backup; date-bounded |
| Coverage rule | Minimum staff, by default, weekday or date | Belongs to a process |
| Public holiday | Company-wide date | Affects processes that close on holidays |
| Leave and comp-off | Approved absence and earned credit | Belong to an employee |
| Roster | A versioned month | Holds day statuses, duties and violations |

A brand is never assigned to a person directly. Assignments are per process, so "one dedicated employee" is simply the same person as primary on all of a brand's processes.

### Business rules

1. Weekday numbering is `0 = Monday` through `6 = Sunday`. Calendar weeks are `Monday–Sunday`.
2. A process is required on a date if the brand and process are active, `on_date.weekday()` is in `operating_weekdays`, and it is not closed for that holiday.
3. The required headcount is the active date override, else the active weekday override, else the active default rule (overlapping rules at the same precedence level are invalid).
4. The process calendar sets demand; an employee's weekly off and availability set supply. They are independent.
5. Only active, eligible primaries and backups of a process (within assignment effective dates and active employment dates) can cover it. Any process operating on all seven weekdays (`0..6`) with exactly one primary requires an active, date-effective, qualified backup regardless of holiday closure; multiple eligible primaries satisfy this without a separate backup if they can maintain minimum coverage.
6. One person may cover several processes on the same shift in a day, up to their integer `daily_capacity` (`100` default; no automatic `1.25` bump for cover duties).
7. A backup is preferred only when primaries cannot meet the minimum (`S2` preference). Cross-pod backups are permitted when needed.
8. Approved leave or comp-off removes the person from all processes that day.
9. Weekly-off designation (`is_weekly_off`) is stored independently from the primary daily `status`, so holidays and weekly offs can overlap without being counted twice.
10. Holidays give time off only if none of the person's active assigned processes require them. Public holidays do not satisfy the weekly-off requirement (`C2`) unless the same date is explicitly designated as `is_weekly_off = true`. No automatic comp-off is granted when an employee is off on a holiday.
11. Actually working on a scheduled weekly off or operational public holiday earns at most `1` manager-approved comp-off credit per date (including overlapping holiday + weekly off), expiring `60` days after earning, inclusive of the expiry date. One credit is consumed per full comp-off leave day.
12. Published rosters are never overwritten; a change creates a new version.

## Mandatory constraints and preferences

Three tiers keep the system honest: hard rules never bend, reported breaches (`C1`–`C4`) require explicit manager overrides to publish, and preferences (`S1`–`S5`) are traded off.

| ID | Constraint | Tier | Solver & Publish Behaviour |
| --- | --- | --- | --- |
| H1 | No work on approved leave or comp-off | `HARD` (Never broken) | Solver never breaks; validator always blocks publishing (never overridable) |
| H2 | Only eligible, active employees on active required processes | `HARD` (Never broken) | Solver never breaks; validator always blocks publishing (never overridable) |
| H3 | No overlapping/incompatible distinct shifts or insufficient rest between consecutive days' shifts (same-shift multi-process within capacity is allowed) | `HARD` (Never broken) | Solver never breaks; validator always blocks publishing (never overridable) |
| H4 | Manual locks are respected by the solver | `HARD` (Never broken) | Solver preserves locks; validator blocks lock mutations and flags any rule a lock breaks |
| C1 | Minimum coverage on every required day | `BREACH` | Solver minimises shortfall first; publish blocked unless every violation has manager reason, user, and timestamp |
| C2 | Weekly offs per full Monday–Sunday employment week whose Sunday falls inside the roster month (using `prior_days` to reconstruct split weeks; weeks ending in the next month deferred as `pending`, not passed; partial employment weeks exempt) | `BREACH` | Mandatory solver constraint; broken only by manager override at publish with per-violation reason, user, and timestamp |
| C3 | Maximum consecutive working days (continuous across month boundaries) | `BREACH` | Mandatory solver constraint; broken only by manager override at publish with per-violation reason, user, and timestamp |
| C4 | Daily integer load within employee `daily_capacity` (`100` default, no backup bump) | `BREACH` | Mandatory solver constraint; broken only by manager override at publish with per-violation reason, user, and timestamp |
| S1 | Preferred weekly-off day | `PREFERENCE` | Weighted penalty; listed as unmet; never blocks publishing |
| S2 | Primary before backup | `PREFERENCE` | Weighted penalty; never blocks publishing |
| S3 | Stable weekly-off pattern | `PREFERENCE` | Weighted penalty; never blocks publishing |
| S4 | Fair share of weekend offs and cover duty | `PREFERENCE` | Deferred until core scheduling works; never blocks publishing |
| S5 | Minimal change from the published version | `PREFERENCE` | Weighted penalty during repair; never blocks publishing |

Solver priority is fixed: minimise `C1` shortfall first, then preferences (`S1`–`S3`, `S5`). `C2`–`C4` remain mandatory solver constraints—the solver never breaks `C2`–`C4` on its own. Every solver run reports an explicit status: `OPTIMAL`, `FEASIBLE`, `PARTIAL_WITH_GAPS` (best partial roster with `C1` coverage gaps), `INFEASIBLE`, or `UNKNOWN`.

Client coverage therefore beats a preferred day off, as the brief requires. It does not silently beat a person's rest.

## Why monthly rostering is hard

Thirty people over 31 days is 930 work-or-off choices before anyone picks which process to cover. Checking options by hand or by brute force is not realistic.

- **Coupled decisions.** One weekly off changes coverage on every brand that person holds, and the load on every backup.
- **Demand and supply differ.** A 365-day process needs about 31 covered days; one person on one off a week can give about 26.
- **Rules cross boundaries.** Consecutive-day and weekly-off limits span weeks that start in the previous month.
- **Headcount is not coverage.** Ten free people are useless if none is eligible for the process.
- **Capacity is shared.** A backup can look free for each brand separately and be overloaded across all of them.
- **Competing goals.** Fair offs, stable patterns and preferences pull against each other.
- **Infeasibility is normal.** The system needs a best partial answer and reasons, not just "no solution".
- **Repair differs from generation.** After publishing, the best plan is the one that moves the fewest people.

## Edge cases and conflicts

| Case | Expected behaviour |
| --- | --- |
| Single-primary 7-day process (`0..6`, whether or not closed on holidays) on employee's weekly off | Assign an active, date-effective, qualified backup (same pod preferred, cross-pod allowed); if none, flag in pre-check / `C1` gap |
| Multi-primary 7-day process | Separate designated backup is not required provided eligible primaries can maintain minimum coverage |
| Dedicated employee on unplanned leave after publishing | Flag every affected process-day; rank replacements |
| One of three on a brand is unavailable | Re-check each process's minimum; others count only if eligible |
| Primary and only backup both off | `C1` gap; offer a manager override (with recorded reason/user/timestamp) or a new backup |
| Minimum staff exceeds eligible people | Flag as structurally infeasible in pre-check before solving |
| Backup would exceed `100` integer capacity across brands | Choose another person; else report the shortfall (`C1`) |
| Public holiday overlaps weekly off (`is_weekly_off=true`) | Count once, not twice; no automatic comp-off if employee is off |
| Public holiday on a non-weekly-off day when process is closed | Employee gets `holiday` off, but does not satisfy `C2` weekly-off requirement |
| Working on a scheduled weekly off or operational public holiday | Earns at most `1` manager-approved comp-off credit per date, expiring `60` days later (inclusive) |
| Comp-off requested with no, unapproved, or expired credit | Reject with the reason; validator flags `H1` / invalid comp-off |
| Leave overlaps a weekly off | Record as one absence (`leave` status + `is_weekly_off`); do not grant a second off |
| Overlapping leave requests | Reject the duplicate |
| Joiner or leaver mid-month | Active only within inclusive `[joined_on, left_on]`; partial Mon–Sun employment weeks exempt from `C2`; `C3` still applies continuously |
| Week split across two months | `C2` evaluated in the month containing the week's Sunday using `prior_days` to reconstruct the whole week; the preceding month defers `C2` and marks it `pending` (not passed), e.g., `2026-12-28`–`2027-01-03` is `pending` in Dec 2026 and validated in Jan 2027. `C3` carries `prior_days` continuously across every month boundary |
| Process or coverage rule added mid-month | Revalidate from the effective date and repair those days |
| Brand, process, employee, pod, shift, or assignment removed | Deactivate (`active = false` / `left_on` / `effective_to`), never delete history |
| Manual lock breaks a rule | Keep the edit and show the violation; `H1`–`H4` always block publishing; `C1`–`C4` require override reason, user, and timestamp |
| Master data changes after generation | Mark the roster stale and revalidate |
| Two managers edit one roster | Version check; reject the stale save |
| Solver reaches its time limit | Keep the best result (`FEASIBLE` or `PARTIAL_WITH_GAPS`), labelled as not proven optimal; validate it |

## Database schema and ER diagram

PostgreSQL, with master data kept separate from versioned roster output. A roster stores a snapshot of its inputs, so an old month stays explainable after rules change.

```mermaid
erDiagram
    POD ||--o{ EMPLOYEE : contains
    EMPLOYEE |o--o{ POD : leads
    BRAND ||--o{ PROCESS : has
    SHIFT ||--o{ PROCESS : schedules
    PROCESS ||--o{ COVERAGE_RULE : requires
    EMPLOYEE ||--o{ ASSIGNMENT : eligible_through
    PROCESS ||--o{ ASSIGNMENT : staffed_through
    EMPLOYEE ||--o{ LEAVE_REQUEST : requests
    EMPLOYEE ||--o{ WEEKOFF_PREFERENCE : prefers
    EMPLOYEE ||--o{ COMPOFF_CREDIT : earns
    LEAVE_REQUEST |o--o{ COMPOFF_CREDIT : consumes
    ROSTER ||--o{ ROSTER_DAY : contains
    EMPLOYEE ||--o{ ROSTER_DAY : has
    ROSTER_DAY ||--o{ DUTY : includes
    PROCESS ||--o{ DUTY : covered_by
    ROSTER ||--o{ VIOLATION : reports
    ROSTER |o--o{ ROSTER : revised_from

    POD {
        int id PK
        string name
        int lead_employee_id FK
        boolean active
    }
    EMPLOYEE {
        int id PK
        int pod_id FK
        string name
        int daily_capacity
        int weekly_offs
        int max_consecutive_days
        date joined_on
        date left_on
        boolean active
    }
    BRAND {
        int id PK
        string name
        boolean active
    }
    PROCESS {
        int id PK
        int brand_id FK
        int shift_id FK
        string type
        string operating_weekdays
        boolean closed_on_holidays
        int load_units
        boolean active
    }
    SHIFT {
        int id PK
        string name
        time starts_at
        time ends_at
        boolean active
    }
    COVERAGE_RULE {
        int id PK
        int process_id FK
        int weekday
        date on_date
        int min_staff
        date effective_from
        date effective_to
        boolean active
    }
    ASSIGNMENT {
        int id PK
        int employee_id FK
        int process_id FK
        string role
        int priority
        date effective_from
        date effective_to
        boolean active
    }
    HOLIDAY {
        int id PK
        date on_date UK
        string name
    }
    LEAVE_REQUEST {
        int id PK
        int employee_id FK
        date starts_on
        date ends_on
        string type
        string status
    }
    WEEKOFF_PREFERENCE {
        int id PK
        int employee_id FK
        int weekday
        int weight
    }
    COMPOFF_CREDIT {
        int id PK
        int employee_id FK
        int used_leave_id FK
        int approved_by FK
        string status
        date earned_on
        date expires_on
    }
    ROSTER {
        int id PK
        date month
        int version
        int parent_id FK
        string status
        string solver_status
        json input_snapshot
    }
    ROSTER_DAY {
        int id PK
        int roster_id FK
        int employee_id FK
        date on_date
        string status
        boolean is_weekly_off
        boolean locked
    }
    DUTY {
        int id PK
        int roster_day_id FK
        int process_id FK
        boolean is_cover
        boolean locked
    }
    VIOLATION {
        int id PK
        int roster_id FK
        int process_id FK
        string code
        string severity
        date on_date
        json details
        boolean involves_lock
        string override_reason
        int override_by FK
        datetime override_at
    }
```

- Unique keys: `(roster_id, employee_id, on_date)`, `(roster_day_id, process_id)`, and `(employee_id, process_id, effective_from)`.
- `HOLIDAY` stands alone because it applies by date, through each process's holiday flag.
- A `USER` table (`id`, `email`, `password_hash`, `role`) and an audit log sit outside the scheduling model and back `override_by` and `approved_by`.
- `COMPOFF_CREDIT` maps 1-to-1 to each comp-off day consumed; a multi-day `LEAVE_REQUEST` of type `comp_off` consumes one approved, unexpired credit per leave day (`earned_on <= use_date <= expires_on`, where `expires_on = earned_on + 60 days`).

### Domain enums, violation codes and severity rules

- **Weekday numbering:** `0 = Monday` .. `6 = Sunday` (`PROCESS.operating_weekdays`, `COVERAGE_RULE.weekday`, `WEEKOFF_PREFERENCE.weekday`).
- **`ROSTER.status`:** `draft`, `published`, `stale`, `superseded`.
- **`ROSTER.solver_status`:** `OPTIMAL`, `FEASIBLE`, `PARTIAL_WITH_GAPS`, `INFEASIBLE`, `UNKNOWN` (plus `MANUAL` when created/edited without solver).
- **`ROSTER_DAY.status`:** `working`, `weekly_off`, `holiday`, `leave`, `comp_off`, `inactive`. `is_weekly_off` (`boolean`) tracks weekly-off designation independently so a `holiday` or `leave` day can also carry `is_weekly_off = true` without double-counting.
- **`ASSIGNMENT.role`:** `primary`, `backup`.
- **`LEAVE_REQUEST.type` / `status`:** types `planned`, `unplanned`, `comp_off`; statuses `pending`, `approved`, `rejected`, `cancelled`.
- **`COMPOFF_CREDIT.status`:** `pending`, `approved`, `rejected`.
- **`VIOLATION.severity`:**
  - `HARD`: `H1_WORK_ON_LEAVE`, `H2_INELIGIBLE_OR_INACTIVE`, `H3_SHIFT_CONFLICT`, `H4_LOCK_BROKEN`, `INVALID_DAY_STATE`, `INVALID_COMPOFF_USAGE`, `STRUCTURAL_INFEASIBLE` — **publish always blocked**.
  - `BREACH`: `C1_COVERAGE_SHORTFALL`, `C2_WEEKLY_OFF_SHORTFALL`, `C3_MAX_CONSECUTIVE_DAYS`, `C4_CAPACITY_EXCEEDED` — **publish blocked unless every breach violation has `override_reason`, `override_by`, and `override_at`**.
  - `PREFERENCE`: `S1_PREFERRED_OFF_UNMET`, `S2_BACKUP_USED_WITH_AVAILABLE_PRIMARY`, `S3_UNSTABLE_WEEKOFF_PATTERN`, `S4_UNFAIR_DISTRIBUTION`, `S5_PUBLISHED_PLAN_CHANGED` — **informational; never blocks publishing**.
- **Deferred checks (`ValidationResult.pending_checks`):** Monday–Sunday weeks starting in the roster month whose Sunday falls in the following month (such as `2026-12-28`–`2027-01-03` in December 2026) are recorded as `pending` rather than `passed`, and are evaluated in the next month's roster using `prior_days`.

## Technology stack

Choose Python for the scheduling core, because OR-Tools CP-SAT handles constraints and weighted preferences directly.

| Layer | Choice | Why |
| --- | --- | --- |
| Frontend | React, TypeScript, Vite, Tailwind | Fast to build; a static bundle |
| Grid and data | TanStack Table and Query | Roster matrix and cache refresh after edits |
| API | FastAPI with Pydantic | Typed contracts and generated API docs |
| Solver | OR-Tools CP-SAT | No hand-written search or backtracking |
| Data | SQLAlchemy, Alembic, PostgreSQL on Neon | Relational integrity and migrations |
| Tests | pytest | Constraint tests are the proof of reliability |
| Deployment | One Docker image on Render | One URL, no CORS, one set of logs |

**Alternatives rejected:** a Next.js app with a custom TypeScript heuristic is simpler to host but weaker on correctness. An LLM as scheduler cannot guarantee constraints. Microservices and a job queue add work with no benefit at this size.

**Hosting limits:** Render's free web service has [512 MB RAM and 0.1 CPU](https://render.com/docs/compute-plans.md). It [sleeps after 15 idle minutes and takes about a minute to wake](https://render.com/docs/free). Neon's free compute [suspends after 5 idle minutes](https://neon.com/pricing). Benchmark the solver there on day 1; a paid instance at [$7 a month](https://www.beam.cloud/blog/render-pricing) with 0.5 CPU is the fallback.

## Recommended architecture

A modular monolith: one deployable service, with the scheduling core kept free of web and database code.

*Diagram: The solver proposes; an independent validator decides (recommended architecture)*

The validator does not reuse solver constraints, so a modelling bug cannot quietly approve itself.

### Generating a roster

1. Load a snapshot and build each date's demand and each person's availability.
2. Run a pre-check for impossible cases, such as a process with no eligible person.
3. Solve with a shortfall variable per process-day, so a result always exists.
4. Validate the result independently and store it as a draft with its violations.
5. The manager reviews, edits, locks and publishes.

### Handling a change

Validate the published roster against the new facts first. Then re-solve only future dates, keeping locks and penalising every moved duty. Show the difference for approval before creating the next version.

### Automated and human control

The system generates, checks, explains and suggests. The manager approves leave, grants overrides, accepts repairs and publishes.

## Module breakdown

Repository layout: `docs/ARCHITECTURE.md`, `docs/ASSESSMENT.pdf`, root `AGENTS.md`, `backend/roster_core/` (pure Python domain rules, validator, solver with no web or database imports), and `backend/tests/`.

The first three modules need no database or UI, so they can be built and tested alone.

| ID | Module | Contains | Depends on |
| --- | --- | --- | --- |
| M1 | Domain rules | Pure Python models, enums, calendars, demand, availability, eligibility, integer capacity, shift compatibility | None |
| M2 | Validator | Independent pre-check, violation codes, severity tiers, publish gate, reasons | M1 |
| M3 | Solver | CP-SAT model, solver statuses, weights, generate and repair | M1 |
| M4 | Data and seed | Schema, migrations, 30+ employee dataset | M1 |
| M5 | Master data | CRUD for pods, people, brands, processes, assignments | M4 |
| M6 | Availability | Leave, comp-off ledger, holidays, preferences | M4 |
| M7 | Roster lifecycle | Generate, edit, lock, version, publish | M2, M3, M5, M6 |
| M8 | Roster views | Company, pod, brand, process, employee | M7 |
| M9 | Conflict center | Gaps, reasons, replacements, overrides | M2, M7 |
| M10 | Platform | Login, export, deployment, logging | M4 |

The sample data needs about 80% single-resource brands, for example 20 of 25. The rest get two or three people, with both split and shared processes. Include named backups (preferring same pod, allowing cross-pod) and integer `load_units` sized so eligible backups can cover weekly offs within `100` daily capacity units, plus a few deliberate conflicts for the demo. Advanced fairness optimisation (`S4`) and optional features are deferred until core scheduling works.

## Development roadmap

Build correctness first and screens second, within the brief's 1.5–2 days of focused work.

| Priority | Step | Done when | Rough hours |
| --- | --- | --- | --- |
| P0 | Domain rules, validator, tests | Each mandatory rule has a failing and passing test | 3 |
| P0 | Solver on seed data | A month solves; gaps are reported; timed on the target host | 3 |
| P0 | Schema, seed, skeleton deployment | A public URL serves real data | 2 |
| P0 | Generate flow, company grid, conflict center | A manager can generate and see every gap | 4 |
| P0 | Change handling and manual edit | A new leave shows gaps and a suggested repair | 3 |
| P1 | Master data screens | Rules and assignments change without code | 3 |
| P1 | Pod, brand, process and employee views | Filters over the same grid | 2 |
| P1 | README, approach note, demo video | All submission items ready | 3 |
| P2 | CSV export, fairness report, simple login roles | Added only if P0 and P1 pass | 2 |
| P3 | Approvals, notifications, plan comparison, AI explanations | Listed as future work | 0 |

P0 alone is about 15 hours. Everything through P2 is about 25, which exceeds the brief's estimate but fits four days. If time runs short, cut P2 first, then reduce master data screens to processes, assignments and leave. The brief still requires add, edit and remove, so restore the rest before submitting.

## Technical risks

| Risk | Effect | Response |
| --- | --- | --- |
| Solver is slow on 0.1 CPU | Timeouts in the demo | Benchmark early; time limit; one worker; paid instance fallback |
| Solver and validator disagree | Invalid roster or false alarms | Run the validator on every solver test case |
| Sample data is infeasible by accident | Flood of gaps | Check eligible capacity per process before solving |
| Weights give odd rosters | Unfair or unstable offs | Keep shortfall strictly first; test weights on fixed cases |
| Repair reshuffles the month | Staff lose trust | Freeze past dates and locks; penalise changes |
| Sleeping free services | Slow first load for the evaluator | Loading state; wake before review; consider the paid instance |
| Long request while solving | Browser or proxy timeout | Start a job, then poll its status |
| Date and timezone errors | Off-by-one days | Store plain dates; treat the business as IST |
| Public demo data gets edited | Broken walkthrough | Demo login and a reset-data button |
| Scope creep | Core left unfinished | Hold the P0 line |

If the team and brand count double, split solving into a background worker, repair only affected pods where backups allow, and paginate the grid. The schema does not need to change.
