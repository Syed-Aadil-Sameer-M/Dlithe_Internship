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

The Developer 1 sprint schedules these after the Week 1 contract gate:

- `POST /api/v1/research` to accept a `ResearchRequest`.
- `GET /api/v1/jobs/{job_id}` to return `JobStatus`.

They are not implemented by the Day 4–7 work; the current version and health
routes do not start a crawl. D5 should use the fixtures and not import backend
internals.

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
