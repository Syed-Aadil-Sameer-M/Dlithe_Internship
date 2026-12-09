# API integration note — contract v1.0 candidate

This is the D1 handoff note for D5. It is a candidate contract, not a production
release or team-approved freeze. D2–D5 should review the examples and field
statuses before depending on the exact payload.

## Available now

- `GET /health` returns `{"status":"ok"}`.
- `GET /api/v1/version` identifies API `v1` and schema `v1.0`.
- OpenAPI is available at `/openapi.json`; Swagger UI is at `/docs`.

The fixture payloads are in `backend/examples/`. The versioned Pydantic
response includes a `JobStatus` with an optional persisted `StoreProfile` and
structured `ErrorResponse`. A succeeded job must contain a profile with a
database `store_id`; terminal non-success states contain an error and no
result. Progress is nullable when no meaningful measured progress is known.

## Next planned routes

The route contracts are implemented as of the Day 8–9 backend work:

- `POST /api/v1/research` to accept a `ResearchRequest`.
- `GET /api/v1/jobs/{job_id}` to return `JobStatus`.

When both Supabase credentials are configured, the application wires these
routes to URL validation, bounded D2 crawling, D3 deterministic extraction, D4
evidence validation and an optional grounded marketing note. A missing
credential leaves the routes disabled with a structured HTTP 503. Chromium
pins the primary browser hostname to the validated IP and rejects other
hostname resolutions. D2's `page.request` robots.txt fetch uses a separate
request context, however, so DNS pinning for that request path is not yet
verified; do not expose live research publicly until that path is pinned or
enforced by network-level egress controls. Fit-score publication is
intentionally omitted until the scoring dimensions, weights and minimum
coverage policy are approved; the API does not manufacture a score. The
endpoint and status payload remain a contract candidate pending team sign-off.
D5 should use the fixtures and not import backend internals.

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
duplicate `research_runs` table. Fresh-cache reads and a live crawl endpoint
remain later-sprint work.
