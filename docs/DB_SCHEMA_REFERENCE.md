# Store Research Tool — PostgreSQL schema reference

## Authoritative schema

The project uses Supabase PostgreSQL exclusively. Versioned SQL files under
`supabase/migrations/` define the deployed schema; the root
`store_research_tool_final_schema.sql` is a reference snapshot. Do not treat
this document as a second schema definition or introduce SQLite-specific SQL.

The initial migration creates the store, crawl-history, profile, evidence,
technology, social-link, score, report, cache, and research-page tables, plus
the `visited_research_pages` view. `crawl_runs` is the canonical run-history
table; do not create a duplicate `research_runs` table.

The schema uses PostgreSQL identity columns, `TIMESTAMPTZ`, `JSONB`, foreign
keys, check constraints, and Row Level Security. The backend accesses protected
data through the server-only Supabase service-role key. Never expose that key
to the frontend.

## Job lifecycle

The job-lifecycle migration extends `crawl_runs` with `stage`, `progress`,
`updated_at`, and `error_code`, and permits the `unavailable` run status.
`started_at` is returned as the API job's `created_at`; `updated_at` is
maintained for status reads.

| API job status | `crawl_runs.status` |
|---|---|
| `queued` | `pending` |
| `crawling`, `processing` | `running` |
| `succeeded` | `success` |
| `blocked` | `blocked` |
| `unavailable` | `unavailable` |
| `failed` | `failed` |

`progress` remains nullable until meaningful measured progress is available.
Successful job reads combine the run with its related store, profile, evidence,
technology, social-link, and score rows. Errors store safe public messages and
codes, not stack traces or transport details.

## Extraction-to-persistence mapping

| Extracted data | PostgreSQL destination | Invariant |
|---|---|---|
| Store identity and platform | `stores` | Canonical domain is unique; platform and confidence use the shared API vocabulary. |
| Run state and page count | `crawl_runs` | One row per job; `crawl_runs` remains the only run-history table. |
| Profile fields, source pages, and grounded marketing note | `store_profiles` | One profile per run; source pages are a JSON array; note is bounded and may be absent. |
| Field observations | `field_evidence` | Values retain status, source URL, observation time, method, and confidence as required by the evidence contract. |
| Technology detections | `detected_technologies` | Preserve category, confidence, supporting evidence, and source URL. |
| Public social links | `social_links` | Preserve platform, URL, and source URL; follower counts remain optional. |
| Score and explanation | `fit_scores` | Scores are deterministic, versioned, and constrained to 0–100; publication is gated on approved weights and coverage. |
| Cache metadata | `cache_entries` | Cache expiry is explicit and tied to a crawl run and schema version. |
| Crawl page metadata | `research_pages` | Page and access states remain bounded to the schema's declared values. |
| Generated report metadata | `reports` | Store the approved format and report path for a crawl run. |

Evidence uses `found`, `not_observed`, `unavailable`, `unverified`, `blocked`,
and `error`. `not_observed` means the fact was not seen in the scanned
pages/window; it does not assert that the store lacks the feature. Unknown or
unsupported values must not be coerced into negative findings.

## Migration and environment notes

Apply schema changes through ordered Supabase migrations. The current backend
handoff notes whether the migration has been applied to a local or hosted
Supabase project; this reference alone is not evidence that it has been
deployed. Local development uses the Supabase CLI and PostgreSQL, never a
SQLite substitute.
