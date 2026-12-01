# Week 1 integration gate — contract v1.0 candidate

## Local gate

- Health, version, request validation, structured HTTP errors, timeout mapping,
  and OpenAPI response examples are covered by API tests.
- URL validation, mocked crawl/extraction/evidence/scoring, Supabase repository
  writes, and final `JobStatus` validation are exercised without live browsing
  or a remote Supabase project.
- The PostgreSQL migration has been applied to a temporary PostgreSQL 18
  instance and smoke-tested with related store, run, profile, and score rows.

## Contract boundaries

- D1 owns `ResearchRequest`, `JobStatus`, `StoreProfile`, `ErrorResponse`, and
  the persistence mapping.
- D2 owns the typed crawl bundle; D3 owns extracted evidence; D4 owns evidence
  validation and score/narrative semantics.
- Current orchestration tests use fixture adapters at those seams; they do not
  define or replace D2–D4 production interfaces.
- `crawl_runs` is used as the single run-history table rather than adding a
  duplicate `research_runs`.

## Sign-off still required

This candidate is not frozen until D2, D3, D4, D5, and D6 review the sample
payloads, status glossary, run-table mapping, and Supabase migration. Live
Supabase integration and the browser's connection-pinning enforcement are
also outside this local fixture gate.
