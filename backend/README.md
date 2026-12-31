# Store Research Tool backend

## Requirements

- Python 3.15+
- Install the project and test dependencies with `python -m pip install -e ".[test]"`.

The backend uses environment variables for configuration. Copy `.env.example` to
`.env` for reference, then set values in the process environment or with a
local environment loader. Do not commit `.env` or real credentials. The
Supabase service-role key is backend-only and must never be exposed to a
browser. The API health/version endpoints start without database credentials. Database
access requires `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` in the process
environment.
The installed backend package includes the repository's browser automation and
extraction packages. Install the Playwright Chromium runtime once per host with
`python -m playwright install chromium` before enabling research jobs.

## Run

From this directory:

```powershell
python -m uvicorn app.main:app --reload
```

- Health check: `GET /health`
- API version: `GET /api/v1/version`
- Submit research: `POST /api/v1/research` with `store_url`; optional
  `force_refresh: true` bypasses a fresh cache entry. A cache hit still creates
  a separate persisted job/run.
- Job status: `GET /api/v1/jobs/{job_id}`
- Persisted JSON report: `GET /api/v1/jobs/{job_id}/export.json`
- OpenAPI UI: `/docs`

## Tests

```powershell
python -m pytest
```

URL-guard tests use injected DNS answers and do not make network requests.
The guard must run before every browser navigation, including redirect
destinations. It screens DNS answers but does not pin the browser connection
to those addresses; the crawler integration must enforce that boundary at
the network/browser layer to prevent DNS changes between validation and
connection.

## Contract and persistence status

The API models and JSON examples are contract v1.0 candidate pending review
with D2–D5. Field evidence uses the shared status vocabulary `found`,
`not_observed`, `unavailable`, `unverified`, `blocked`, and `error`.
`not_observed` means the fact was not seen in the scanned pages/window; it
does not assert that a feature is absent. Crawl, extraction, evidence
validation, and scoring are injected orchestration dependencies. Fixture
adapters test stage ordering and contract output; persistence is exercised
through a fake Supabase client.

See [the API integration note](docs/api-integration-v1.md) and
[the Week 1 candidate gate](docs/contract-v1-candidate.md) for handoff
boundaries and pending sign-off.

The v1 `POST /api/v1/research` and `GET /api/v1/jobs/{job_id}` routes are wired
to the bounded crawler, deterministic extraction, evidence validation,
optional grounded marketing note, and Supabase persistence when both database
credentials are configured. The endpoints return a structured HTTP 503 without
those credentials. Fit-score publication remains disabled until its dimensions,
weights, and minimum coverage are approved; the API does not invent a score.
Do not expose the research API publicly until DNS pinning is verified for the
D2 robots.txt request context or equivalent network-level egress controls are
in place; see the API integration note.
Accepted jobs are recorded in the canonical `crawl_runs` table, with stage,
progress, update time, and safe error fields added by the job-lifecycle
migration. The API reports progress only at actual stage boundaries.

The project uses Supabase PostgreSQL only. The root
`store_research_tool_final_schema.sql` is a PostgreSQL schema snapshot; the
versioned initial migration is under `supabase/migrations/`. They use identity
columns, `TIMESTAMPTZ`, `JSONB`, and Row Level Security. The migration has not
been applied to a Supabase project. RLS is enabled without client policies;
backend access must use the server-only service role and enforce authorization
in FastAPI. The migration is validated against a temporary local PostgreSQL 18 instance
with smoke inserts; it has not yet been applied to a Supabase project.

The profile status columns use the shared API vocabulary. The former SQLite
values `not_found` and `not_checked` are intentionally replaced with
`not_observed`, `unavailable`, `unverified`, and `error` as applicable.
`crawl_runs` is the canonical run-history table corresponding to the Day 5
plan's `research_runs` concept; the schema adds `field_evidence` and
`cache_entries`. The repository records 24-hour cache metadata by canonical
domain. A fresh-cache read path is not exposed until the research endpoint is
implemented. The Supabase repository uses idempotent upserts and bounded
network retries; live development-project integration still requires local
Supabase credentials.

## Local Supabase

Docker Desktop is required for the local Supabase stack. From the repository
root, run `supabase start` and then `supabase db reset` to apply the versioned
migration to the local PostgreSQL instance. The local stack does not load seed
data. Set `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` in the backend process
environment using the local values reported by the Supabase CLI; never put the
service-role key in frontend code or commit it.
