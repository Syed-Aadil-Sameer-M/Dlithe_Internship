# Store Research Tool

The Store Research Tool collects evidence from bounded scans of publicly
accessible e-commerce pages, identifies store and marketing technologies, and
returns a structured store profile.

## Project layout

- `backend/` — FastAPI API, URL guard, orchestration, analysis, and Supabase
  repository.
- `browser_automation/` — bounded Playwright crawling and the `CrawlBundle`
  contract.
- `scraper_detection/` — store, product, technology, and observation extraction.
- `frontend/` — React dashboard and report views.
- `supabase/migrations/` — ordered PostgreSQL schema migrations.

Persistence is Supabase PostgreSQL only. Use the versioned SQL migrations and
keep the service-role key on the backend; do not introduce SQLite or expose
service credentials to the browser.

## Backend

From `backend/`, install the project and test dependencies:

```powershell
python -m pip install -e ".[test]"
```

Run the API:

```powershell
python -m uvicorn app.main:app --reload
```

`GET /health` and `GET /api/v1/version` are available in the base app. The
`POST /api/v1/research` and `GET /api/v1/jobs/{job_id}` contracts are present,
but return a structured HTTP 503 until the application is configured with the
integrated research pipeline.

Run backend tests from `backend/`:

```powershell
python -m pytest
```

## Frontend

From `frontend/`, install the locked dependencies and run the available checks:

```powershell
npm ci
npm test
npm run build
```

Set the frontend API base URL only to the backend's public API URL. Never put
Supabase service-role credentials in frontend configuration.

## Browser and evidence boundaries

The crawler uses bounded readiness waits and scroll checks rather than waiting
indefinitely for network activity or scrolling without limit. It records
`observed`, `not_observed`, or `unknown` observations; not observed is not proof
of absence. It does not submit forms, read visitor-entered form values, make
consent choices, or bypass robots, URL-guard, redirect, deadline, or response
size policies.

Evidence uses `found`, `not_observed`, `unavailable`, `unverified`, `blocked`,
and `error`. Factual profile values must retain their evidence source and
qualification. Scores are deterministic; optional AI output may only describe
validated facts and must fall back safely when unavailable.

## Database documentation

The authoritative schema is defined by `supabase/migrations/`; the root
`store_research_tool_final_schema.sql` is a PostgreSQL snapshot. See
[`docs/DB_SCHEMA_REFERENCE.md`](./docs/DB_SCHEMA_REFERENCE.md) for the current
tables and API-to-database status mapping.
