# D2 backend mapping

**Status:** Draft for Dev1 contract approval. Documentation only; no crawler or schema changes.

## Evidence and database discrepancy

`SafeCrawler.crawl_site(base_url)` returns a `CrawlBundle` containing page records and a manifest; it does not persist data. `CrawlBundle.to_dict()` recursively serializes dataclasses and enum values, and `to_json()` emits deterministic JSON. The local demo consumes the returned bundle; no production persistence handoff is present in this checkout. See `browser_automation/bundle.py` and `browser_automation/crawler.py`.

The reviewed file is `C:\Users\suman\OneDrive\Desktop\Projects\Dilithe file\store_research_tool_final_schema.sql`, outside the Git checkout. It is SQLite-based: it enables `PRAGMA foreign_keys`, uses `INTEGER PRIMARY KEY AUTOINCREMENT`, `datetime('now')`, and SQLite's `json_valid()`. The D1 backend plan instead specifies Supabase/PostgreSQL and migrations under `supabase/migrations/`; no separate D1 handoff file was found in the searched project locations. The supplied schema calls itself a final schema but also comments “SQLite MVP”. These sources conflict; **which database/schema is authoritative is Pending Dev1**. Do not treat the SQLite schema as a PostgreSQL migration or assume the two are interchangeable.

Labels: **Confirmed** means directly supported by source or schema; **Proposed** means a technically plausible mapping awaiting approval; **Pending Dev1** means a contract or product decision remains.

## Supplied schema facts

**Confirmed:** The schema defines `stores`, `crawl_runs`, `store_profiles`, `detected_technologies`, `social_links`, `fit_scores`, `reports`, and `research_pages`, plus `visited_research_pages` (`SELECT * FROM research_pages WHERE crawl_status = 'visited'`).

- `stores`: `id INTEGER PRIMARY KEY AUTOINCREMENT`; `domain TEXT NOT NULL UNIQUE`; nullable `name`, `category`, `country_code`; `input_url TEXT NOT NULL`; `platform TEXT NOT NULL DEFAULT 'unknown'` checked against `shopify`, `woocommerce`, `magento`, `other`, `unknown`; `platform_confidence TEXT NOT NULL DEFAULT 'low'` checked against `high`, `medium`, `low`; nullable `platform_evidence`; `created_at` / `updated_at TEXT NOT NULL DEFAULT (datetime('now'))`.
- `crawl_runs`: `id INTEGER PRIMARY KEY AUTOINCREMENT`; `store_id INTEGER NOT NULL` FK to `stores(id) ON DELETE CASCADE`; `status TEXT NOT NULL DEFAULT 'pending'` constrained to `pending`, `running`, `success`, `partial`, `blocked`, `failed`; `pages_visited INTEGER NOT NULL DEFAULT 0 CHECK (pages_visited >= 0)`; `started_at TEXT NOT NULL DEFAULT (datetime('now'))`; nullable `completed_at TEXT`, `duration_seconds INTEGER` (`NULL` or `duration_seconds >= 0`), `error_message TEXT`.
- `store_profiles`: `id INTEGER PRIMARY KEY AUTOINCREMENT`; unique, required `crawl_id INTEGER` FK to `crawl_runs(id) ON DELETE CASCADE` (at most one profile row per crawl); nullable `product_count_estimate INTEGER` (null or >= 0), `price_min REAL` / `price_max REAL` (null or >= 0), and `price_currency TEXT`; `has_email_popup`, `has_sms_optin`, `has_discount_offer TEXT NOT NULL DEFAULT 'not_checked'` constrained to `found`, `not_found`, `blocked`, `not_checked`; nullable `discount_text_sample`, `contact_email`, `contact_name`, `contact_phone`; `source_pages TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(source_pages))`.
- `research_pages`: `id INTEGER PRIMARY KEY AUTOINCREMENT`; `crawl_id INTEGER NOT NULL` FK to `crawl_runs(id) ON DELETE CASCADE`; `url TEXT NOT NULL`; nullable `canonical_url TEXT`, `title TEXT`, `http_status INTEGER` (null or 100–599), `content_type TEXT`, `discovered_from_url TEXT`, `relevance_reason TEXT`, `content_hash TEXT`, `extracted_text TEXT`, and `fetched_at TEXT`; `depth INTEGER NOT NULL DEFAULT 0 CHECK (depth >= 0)`; `crawl_status TEXT NOT NULL DEFAULT 'discovered'` constrained to `discovered`, `queued`, `visited`, `skipped`, `blocked`, `failed`; nullable `is_relevant INTEGER` constrained to 0/1; `page_type TEXT NOT NULL DEFAULT 'unknown'` constrained to `home`, `product`, `collection`, `about`, `contact`, `policy`, `blog`, `other`, `unknown`; `discovered_at TEXT NOT NULL DEFAULT (datetime('now'))`; unique `(crawl_id, url)`.

Other schema tables do not provide direct D2 crawler-output columns: `detected_technologies` stores technology evidence, `social_links` stores social URLs, and `fit_scores` / `reports` store downstream outputs. The crawler bundle has no database `store_id`, `crawl_id`, or generated row IDs; the backend must supply and associate these foreign keys.

## Field mapping

Column names below are verified against the supplied SQLite schema. A matching-looking name is not, by itself, an approved contract.

| Actual D2 field | SQL destination | Transformation and type/nullability notes | Status |
|---|---|---|---|
| `CrawlBundle.base_url`, `CrawlManifest.base_url` | `stores.input_url` | Candidate for the submitted input URL (`TEXT NOT NULL`). It is the crawler argument, not a store ID or parsed domain; backend must resolve `stores.id` and `domain`. | **Proposed** |
| Backend store/run identity | `crawl_runs.store_id`; `research_pages.crawl_id`; `store_profiles.crawl_id` | D2 emits no IDs. Use generated SQLite integer IDs and the declared foreign keys; do not infer IDs from URLs. | **Pending Dev1** |
| `CrawlBundle.records[]` | One `research_pages` row per page record | Requires backend-generated `crawl_id`; URL identity, conflict/update behavior, and whether a record without a completed navigation counts as visited need agreement. | **Pending Dev1** |
| `CrawlRecord.source_url` | `research_pages.url` | Candidate for the normalized requested/navigation URL (`TEXT NOT NULL`, unique per crawl with `crawl_id`). Preserve separately from the final canonical URL. | **Proposed** |
| `CrawlRecord.canonical_url` | `research_pages.canonical_url` | Store the normalized final page URL in nullable `TEXT`; it can differ from `source_url` after redirects. | **Proposed** |
| `CrawlRecord.page_type` | `research_pages.page_type` | Serialize enum `.value`; translate `homepage` to schema value `home`. `collection`, `product`, `about`, `contact`, and `other` are allowed as-is. | **Proposed** |
| `CrawlRecord.http_status` | `research_pages.http_status` | Nullable integer matches D2's `int | None`; schema rejects non-null values outside 100–599. | **Proposed** |
| `CrawlRecord.content_type` | `research_pages.content_type` | Nullable text; preserve the captured header value, including any parameters. | **Proposed** |
| `CrawlRecord.visible_text` | `research_pages.extracted_text` | Candidate direct text-to-text mapping; the SQL column is nullable, while D2 supplies a string defaulting to `""`. Decide whether to preserve empty text or normalize it to `NULL`. | **Proposed** |
| `CrawlRecord.fetch_timestamp` | `research_pages.fetched_at` | D2 emits an ISO-8601 UTC string, but captures it at the start of page processing, before navigation. SQLite column is nullable `TEXT`; approve whether this attempt-start timestamp is acceptable as `fetched_at` and standardize stored text format. | **Pending Dev1** |
| `CrawlRecord.access_state` | `research_pages.crawl_status` | Not a direct enum match. Candidate transformation is described under Status mapping; `crawl_status` is a workflow state, not the D2 access classifier. | **Pending Dev1** |
| `CrawlRecord.error_message`, `access_reason` | No page-level error/reason column; `crawl_runs.error_message` is run-level | Do not put page diagnostics into `relevance_reason`. The run-level text column cannot represent all per-page errors and reasons without a separate contract. | **Pending Dev1** |
| `CrawlRecord.rendered_html` | No suitable column | `extracted_text` is not rendered HTML. Decide whether to discard, pass downstream, or persist elsewhere. | **Pending Dev1** |
| `CrawlRecord.script_urls` | No direct column | `detected_technologies.evidence` is not a raw script-URL list; D2 records URLs but does not detect technologies. Decide whether to pass to D3/downstream or discard. | **Pending Dev1** |
| `CrawlRecord.provisional_redirect_chain` | No suitable column | Ordered redirect list is explicitly provisional in the D2 contract. | **Pending Dev1** |
| `CrawlRecord.provisional_response_headers` | No suitable column | D2 captures a bounded header map; no schema column stores it. The field is provisional. | **Pending Dev1** |
| `CrawlRecord.title` | `research_pages.title` has no corresponding D2 field | D2 does not expose a title field. Parsing rendered HTML would be a separate transformation, not a direct mapping. | **Pending Dev1** |
| Page depth | `research_pages.depth` | D2 does not emit depth. Current discovery is one hop from the homepage, so deriving 0 for the base page and 1 for its discovered links is plausible; all pages defaulting to 0 would misstate this. | **Proposed** |
| Discovery parent | `research_pages.discovered_from_url` | D2 does not emit a per-page parent field. Current links are extracted from the homepage, so assigning its URL is derivable, but the exact source URL and persistence rule need approval. | **Proposed** |
| Page relevance | `research_pages.is_relevant`, `relevance_reason` | D2 page-type classification/selection is not a relevance score or reason. Leave nullable fields unset; do not equate selected with relevant. | **Confirmed** |
| Content hash | `research_pages.content_hash` | D2 does not compute a hash. Any hash requires an agreed input (HTML/text), normalization, and algorithm. | **Pending Dev1** |
| `CrawlManifest.crawl_start_time`, `crawl_end_time` | `crawl_runs.started_at`, `completed_at` | Candidate UTC ISO-8601 strings to SQLite `TEXT`; `completed_at` is nullable but the crawler normally supplies an end time. Agree format and run lifecycle. | **Proposed** |
| Elapsed run time | `crawl_runs.duration_seconds` | No D2 duration field; can derive from manifest end minus start and convert to nonnegative integer seconds. Rounding and definition are unapproved. | **Proposed** |
| `CrawlManifest.total_discovered` | No direct run count column | `crawl_runs.pages_visited` is not a discovered-page count. Do not substitute one for the other. | **Pending Dev1** |
| `CrawlBundle.records` / attempted pages | `crawl_runs.pages_visited` | Candidate count, but records include blocked/unavailable/error outcomes and may be created before navigation completes. Define whether this counts page records, navigations, or successful visits. | **Pending Dev1** |
| `CrawlBundle.crawler_user_agent` | No suitable column | No user-agent column exists in the supplied schema. | **Pending Dev1** |

`CrawlRecord` fields and `CrawlManifest` contents are serialized by `to_dict()` / `to_json()`; this confirms JSON serialization only, not a database write format. **Confirmed**.

## URL manifest and row lifecycle

`research_pages` can represent URL membership as rows rather than a JSON array, using its required `crawl_id` and `url` plus `crawl_status`. The manifest's arrays have no dedicated SQL columns.

| Manifest data | Possible representation | Limitation | Status |
|---|---|---|---|
| `discovered_urls` | Insert rows with `crawl_status='discovered'`; use normalized URL in `url`. | D2 supplies URLs but no per-URL timestamp or page type for all discoveries. | **Proposed** |
| `selected_urls` / records | Final records can update their matching row to `visited`, `blocked`, or `failed`; `queued` is not a final outcome emitted by D2. | Must use the same normalized URL and respect unique `(crawl_id, url)`. | **Proposed** |
| `skipped_urls` | Rows with `crawl_status='skipped'`. | `research_pages` has no `skip_reason`; preserve reasons elsewhere or accept loss only with Dev1 approval. | **Proposed** |
| `failed_urls` | Use the corresponding record's page state when a record exists; a URL-only row with `failed` is possible for a failure before a record exists. | Manifest errors have no per-page error column; `crawl_runs.error_message` is one run-level string, not an array. | **Proposed** |

`crawl_site()` returns records alongside manifest failures/skips and may return no records when setup or policy fails before page navigation. It records blocked, error, and unavailable page outcomes in `failed_urls` as well as page records when those records exist. Discovery skips include cross-origin links, quota limits, and overall page/time limits, so not every skipped URL means a failed crawl. **Confirmed**.

## Status mapping

The D1 plan's general vocabulary (`Found`, `Not observed`, `Unavailable`, `Unverified`, `Blocked`, `Error`) differs in spelling and purpose from the SQLite status checks. In particular, `research_pages.crawl_status` has no `unavailable` or `error`, and `crawl_runs.status` has run-lifecycle values. **Confirmed**.

| D2 value / condition | Candidate SQLite value | Transformation / unresolved rule | Status |
|---|---|---|---|
| Page `Accessible` | `research_pages.crawl_status='visited'` | Indicates a rendered, publicly accessible page. This is a semantic translation, not enum equality. | **Proposed** |
| Page `Blocked` | `research_pages.crawl_status='blocked'` | Directly represents an access-blocked page; retain the reason if a destination is approved. | **Proposed** |
| Page `Unavailable` or `Error` | `research_pages.crawl_status='failed'` | The SQL page enum has no separate unavailable/error values; this collapses D2 distinctions. Preserve diagnostics if the approved data model permits. | **Proposed** |
| URL skipped before a page record | `research_pages.crawl_status='skipped'` | Needs a row with `crawl_id` and `url`; no `skip_reason` column exists. | **Proposed** |
| Run completed without material page failures | `crawl_runs.status='success'` | Intentional selection/quota/cross-origin skips should not automatically imply a partial run. Define what counts as material failure. | **Proposed** |
| Run has usable records and material failures | `crawl_runs.status='partial'` | The schema explicitly permits `partial`; aggregation thresholds and treatment of blocked/unavailable pages remain unresolved. | **Proposed** |
| Crawl is blocked before useful results | `crawl_runs.status='blocked'` | Decide whether this is only a blocked homepage or also other blocking patterns. | **Proposed** |
| Run fails without usable results | `crawl_runs.status='failed'` | Define precedence against `blocked` and treatment of setup/policy failures. | **Proposed** |
| Run `pending` / `running` | `crawl_runs.status` | These are schema lifecycle states; `crawl_site()` returns a finished bundle and does not emit them. Backend orchestration owns them. | **Confirmed** |

No exact run aggregation is specified by D2 or the D1 handoff. **Pending Dev1:** status precedence, whether blocked records plus accessible records yield `partial`, what constitutes a material skip/failure, and how to represent failures before any `research_pages` record exists. The schema supports `partial`; this document does not add a status value.

## Observation mapping to `store_profiles`

`ObservationMetadata` contains tri-state `newsletter_form`, `email_input`, `phone_input`, `promotional_popup`, `dialog_modal`, and `cookie_banner`, plus `observed_form_actions`, `observed_input_labels`, and `extra_signals`. Its observations are visible-DOM evidence; the inspector does not submit forms or read entered values.

The profile schema only has status summaries `has_email_popup`, `has_sms_optin`, and `has_discount_offer` with values `found`, `not_found`, `blocked`, `not_checked`; `discount_text_sample`; contact fields; and JSON-valid `source_pages`. It has no separate columns for the six D2 signals, form actions, labels, or extra signals.

| D2 observation | Candidate profile field | Assessment | Status |
|---|---|---|---|
| `newsletter_form`, `email_input` | `has_email_popup` | Not equivalent: a newsletter form/input does not prove a popup. A profile summary also loses page-level distinction and timing. | **Pending Dev1** |
| `phone_input` | `has_sms_optin` | Not equivalent: a visible phone input does not prove SMS opt-in or consent. | **Pending Dev1** |
| `promotional_popup` | `has_discount_offer`, `discount_text_sample` | Not equivalent: detecting a promotional popup does not prove a discount exists; D2 does not output a discount-text sample. | **Pending Dev1** |
| `dialog_modal`, `cookie_banner` | No corresponding profile field | No direct destination. | **Pending Dev1** |
| `observed_form_actions`, `observed_input_labels`, `extra_signals` | No detailed-observation column | `source_pages` can hold JSON text URLs, but not these observations without an unapproved encoding/contract. | **Pending Dev1** |
| `CrawlRecord` page URLs supporting a profile summary | `store_profiles.source_pages` | Possible JSON array of source-page URLs. Schema validates JSON but does not define the array's meaning or shape. | **Proposed** |

If Dev1 confirms that a profile status represents a specific D2 signal, a possible value translation is `observed` → `found`, completed `not_observed` → `not_found`, and `unknown` → `not_checked`. This is **Proposed**, not approved. `ObservationMetadata` defaults to `not_observed`, including an early pre-navigation return that does not run inspection; inspection failures and timeouts use `unknown`. A `not_observed` value alone therefore cannot safely become `not_found` without an inspection-completeness rule. Never convert `unknown` to false. The schema's `blocked` summary value must not be assigned to every signal merely because a page has `AccessState.BLOCKED`.

Aggregation across pages/runs is **Pending Dev1**. Reducing page-level signals to one profile status loses which page showed the signal, per-page tri-state/timing, and differences between pages; `source_pages` may preserve URLs but not that evidence detail. Existing field meanings and aggregation must be confirmed before writing summary values.

## Data without a direct destination

| D2 data | Schema fit | Storage implication | Status |
|---|---|---|---|
| Rendered HTML | No suitable column. | Decide discard, downstream handoff, or external evidence storage; do not put HTML in `extracted_text`. | **Pending Dev1** |
| Visible text | `research_pages.extracted_text` (`TEXT`, nullable). | Possible direct mapping; preserve empty-vs-null semantics. | **Proposed** |
| Script URLs | No raw-list column. `detected_technologies` is not a raw script store. | Pass to D3/downstream or decide to discard. | **Pending Dev1** |
| Redirect chain / response headers | No suitable columns. | Decide whether provisional diagnostics are retained or discarded. | **Pending Dev1** |
| `error_message` / `access_reason` | `crawl_runs.error_message` is run-level only; no page-level diagnostic column. | A single summary may fit, but multiple per-page entries and reasons do not. Agree storage/retention. | **Pending Dev1** |
| Discovered/selected/skipped/failed URL lists | Possible normalized `research_pages` rows. | The schema has URL/status columns, but no manifest arrays, skip reason, or per-page failure detail columns. | **Proposed** |
| Detailed observations | Summary profile statuses and `source_pages` URLs only. | Full tri-state records, actions, labels, scroll-window states, and readiness metadata have no direct destination. | **Pending Dev1** |
| Crawler user-agent | No suitable column. | Decide discard or downstream handoff. | **Pending Dev1** |
| Page provenance/timing | `url`, `canonical_url`, `discovered_from_url`, `depth`, `discovered_at`, `fetched_at`; run timestamps in `crawl_runs`. | Some values can be mapped/derived, but per-URL discovery timestamps are not emitted; `discovered_at` default is persistence time, not crawl discovery time. | **Proposed** |
| Title / content hash | Columns exist, but D2 does not emit either. | Parsing title or computing a content hash requires an agreed downstream transformation; no algorithm is defined here. | **Pending Dev1** |
| Relevance fields | Nullable `is_relevant` / `relevance_reason` exist, but D2 emits neither. | Leave unset; do not infer relevance from selection or page type. | **Confirmed** |

## Pending Dev1 decisions

1. Which database is authoritative: SQLite or Supabase/PostgreSQL?
2. Is the supplied schema the final production schema or an SQLite MVP reference?
3. What is the approved field mapping, including URL identity, `fetched_at` meaning, foreign-key assignment, and any derived depth/discovery parent?
4. How are page and run statuses mapped, including the distinction between page access state and workflow status?
5. What exact aggregation/precedence represents partial results, blocked runs, intentional skips, and failures before a page record exists?
6. Which D2 observations, if any, populate the three profile status fields, and how are they aggregated across pages/runs without collapsing `unknown`?
7. Where should detailed evidence, per-page diagnostics, manifest reasons, and provenance be stored or handed downstream?
8. What are the retention rules for rendered HTML, text, headers, redirect chains, and diagnostics?

## Integration readiness

**D2 is not ready for backend integration.** The supplied SQLite schema grounds several candidate destinations, but the D1 backend plan specifies PostgreSQL/Supabase, and the field/status/aggregation contracts remain unapproved. Confirm the authoritative database and the pending decisions above before implementing persistence.
