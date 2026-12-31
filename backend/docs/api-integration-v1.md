# API integration note — contract v1.0 candidate

This is the D1 handoff note for D5. It is a candidate contract, not a production
release or team-approved freeze. D2–D5 should review the examples and field
statuses before depending on the exact payload.

## Available now

- `GET /health` returns `{"status":"ok"}`.
- `GET /api/v1/version` identifies API `v1` and schema `v1.0`.
- OpenAPI is available at `/openapi.json`; Swagger UI is at `/docs`.

The fixture payloads are in `backend/examples/` — including
`job-status-succeeded-populated.json`, a succeeded job with full evidence,
detected technologies, social links and a `fit_score` block, generated
directly from the live Pydantic models so it is guaranteed schema-valid. The
request body is `{"schema_version": "v1.0", "store_url": "<url>"}` — not
`{"target": "<url>"}`; the frontend should send the former. Optional
`force_refresh` defaults to `false`; a fresh cache hit skips crawling but
creates a distinct job/run and returns the persisted profile under that run.
Cache entries are keyed by canonical domain, API schema version, a
versioned research-rule identifier, and the scoring rules file fingerprint.
Increment the research-rule identifier when extraction/detection semantics
change. Expired or incompatible entries are ignored; `force_refresh: true`
bypasses a fresh cache entry.

The versioned Pydantic
response includes a `JobStatus` with an optional persisted `StoreProfile` and
structured `ErrorResponse`. A succeeded job must contain a profile with a
database `store_id`; terminal non-success states contain an error and no
result. Progress is nullable when no meaningful measured progress is known.

## API routes

The versioned API provides:

- `POST /api/v1/research` to accept a `ResearchRequest`.
- `GET /api/v1/jobs/{job_id}` to return `JobStatus`.
- `GET /api/v1/jobs/{job_id}/export.json` to download the exact persisted
  `StoreProfile` for a succeeded job. It returns 409 until the result is
  available and uses a sanitized filename.

When both Supabase credentials are configured, the application wires these
routes to URL validation, bounded D2 crawling, D3 deterministic extraction, D4
evidence validation and an optional grounded marketing note. A missing
credential leaves the routes disabled with a structured HTTP 503. Chromium
pins the primary browser hostname to the validated IP and rejects other
hostname resolutions. D2's `page.request` robots.txt fetch uses a separate
request context, however, so DNS pinning for that request path is not yet
verified; do not expose live research publicly until that path is pinned or
enforced by network-level egress controls. `StoreProfile.fit_score` is wired
end-to-end (D4's `score_evidence()` runs in the pipeline), but it will be
`null` on every response until the product owner approves the scoring rules
file (`backend/app/analysis/config/scoring_rules.json`, currently
`"approved": false`). A `null` `fit_score` right now is expected and correct,
not a sign the engine isn't wired. When present, `fit_score.total_score` is an
integer 0–100 and `fit_score.breakdown` holds `coverage_pct`,
`criteria_assessed`/`criteria_total`, and one
`<criterion>_weight`/`_points`/`_state`/`_status` set of keys per criterion —
see the populated fixture for a worked example. The endpoint and status
payload remain a contract candidate pending team sign-off.
D5 should use the fixtures and not import backend internals.

## Batch and observability

Batch research is deliberately deferred: there is no batch endpoint or enabled
batch UI. The supported path remains one validated store URL per job; do not
add clients against an assumed batch contract.

Normal handled HTTP responses include `X-Correlation-ID`. A safe
caller-provided identifier is echoed; invalid or missing values are replaced
with a generated identifier. Unexpected exceptions are logged with the
correlation ID, but the server-generated 500 response may omit that header.
Structured lifecycle events include the correlation ID, job ID, stage,
duration, and outcome, and do not include request URLs, query strings, cookies,
request bodies, or page content. D6 still needs to define log inspection and
retention expectations before staging; crawler/library log output requires
separate review before live research.

## Status and error semantics

- Field evidence statuses are `found`, `not_observed`, `unavailable`,
  `unverified`, `blocked`, and `error`.
- `not_observed` means the fact was not seen in the scanned pages/window; it
  does not mean the feature is absent.
- Request validation errors use HTTP 422 and `ErrorResponse`.
- Timeouts use HTTP 504 and a safe `ErrorResponse`; stack traces and transport
  details are not part of public responses.

## Persistence

The persistence owner is D1. The repository writes to Supabase PostgreSQL and
the browser must never receive the service-role key. `crawl_runs` is the
canonical run table; it fulfills the research-run role without creating a
duplicate `research_runs` table. Cache lookup uses only successful,
unexpired entries with matching schema/rule versions. XLSX/PDF exports still
require the D5 report-service contract; their UI controls must remain disabled
until that handoff and implementation are verified.
