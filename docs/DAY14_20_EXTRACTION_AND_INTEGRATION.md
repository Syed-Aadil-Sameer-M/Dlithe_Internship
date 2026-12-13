# Developer 3 (D3) Days 14–20 Extraction, Status Semantics & Integration Guide

- **Branch:** `feature/dev3-scraper-detection`
- **Target Production Database:** PostgreSQL with Supabase (`origin/feature/dev1-backend-core`)
- **Scope:** Deterministic scraping, store profile extraction, technology detection, and D1/D4 alignment.

---

## 1. Day 14–20 Summary & Rule Changes

### Day 14 — Expanded Profile Integration (`scraper_detection/db_adapter.py`)
- Dedicated adapter layer (`D1DatabaseMapper`, `map_extraction_result_to_db`, `D1DatabasePayload`) maps `StoreExtractionResult` to exact D1 PostgreSQL table columns (`stores`, `store_profiles`, `detected_technologies`, `social_links`, `evidence_records`).
- Rejects empty, malformed, or hostless `base_url` values with `ValueError` via `_validate_base_url()` and `parse_http_url()`.
- Guarantees non-empty HTTP/HTTPS `source_url` provenance on `evidence_records`, `detected_technologies`, and `social_links`.

### Day 15 — Country & Category Evidence Rules (`scraper_detection/extraction/store_extractor.py`)
- **Country hierarchy (`country_code`):**
  1. JSON-LD store/organization `addressCountry` (`0.95`, `FOUND`; Product/Brand/Offer subtrees excluded)
  2. Geo / business country meta tags (`0.90`, `FOUND`)
  3. Explicit DOM `<address>` / footer / contact-info address text including `, USA`, `, UK`, `, U.S.A.`, `, U.K.`, `, UAE` after explicit separators or location phrases (`0.85`, `FOUND`)
  4. Unambiguous ccTLD (`0.70`, `FOUND`); ambiguous domain-hack ccTLDs (`.it`, `.be`, `.at`, `.es`, `.no`, `.se`) stay `UNVERIFIED` (`0.50`) without page corroboration
  5. **Weak currency clue:** structured single-country currency metadata (`meta[itemprop="priceCurrency"]`, `og:price:currency`, JSON-LD `priceCurrency` for single-country currencies such as `INR`, `JPY`, `GBP`, `CAD`, `AUD`, etc.) emits `UNVERIFIED` (`0.35`, `value=None`), **never** `FOUND`, and never overrides an explicit `FOUND` country on another page. Multi-country `USD`/`EUR` and `<html lang>` / `og:locale` language tags never infer operating country.
- **Category hierarchy (`category`):**
  1. JSON-LD `Store` specialized `@type` or store `category`/`industry` (`0.95`, `FOUND`)
  2. Explicit `<meta name="category">` / `og:category` / `store:category` (`0.90`, `FOUND`)
  3. Consensus across JSON-LD `Product.category` (`0.80`, `FOUND`)
  4. Visible DOM category / breadcrumb elements excluding generic roots (`home`, `shop`, `all`, `products`, etc.) (`0.75`, `FOUND`)
  5. Corroborated `<title>` + `<meta name="description">` / `about_text` taxonomy match (store name stripped before matching): >= 2 agreeing sources -> `FOUND` (`0.70`); single uncorroborated clue or multi-category conflict -> `UNVERIFIED` (`0.45`, `value=None`). Never inferred from `store_name` alone.

### Day 16 — Signup & Offer Refinements (`scraper_detection/extraction/observation_extractor.py`)
- Added `ObservationScope` (`ObservationScope.to_dict()`) on `ExtractedObservations.scope` and serialized in `StoreExtractionResult.to_dict()["observation_scope"]`.
- Preserves `scope_type` (`current_page` vs `observed_pages`), `inspected_page_urls`, `inaccessible_page_urls`, per-page `observation_windows`, `coverage_complete`, and `exhaustive_absence_claimed=False`.
- Diagnostic keys in `DIAGNOSTIC_EXTRA_KEYS`: `scroll_observation`, `inspection_error`, `page_readiness`, `deadline_timeout`, `crawl_error`.
- Incomplete scroll windows (`window_complete: False`) or diagnostic inspection/timeout errors map non-observed signals to `UNVERIFIED` rather than false-negative `NOT_OBSERVED`.

### Day 17 — Technology Dictionary & Test Matrix (`tests/test_d3_day17_tech_matrix.py`)
- Verified positive + negative matrix across all 10 supported MVP technologies:
  - **E-commerce:** `Shopify`, `WooCommerce`, `Magento`
  - **Marketing:** `Klaviyo`, `Mailchimp`
  - **SMS:** `SMSBump`
  - **Reviews:** `Yotpo`, `Okendo`, `Stamped`, `Judge.me`
- Preserves host-boundary and cross-category isolation (`sms-bump.yotpo.com` stays `SMSBump`/`sms`, never `Yotpo`/`review`), prose resistance, and canonical aliases (`CANONICAL_TECHNOLOGY_ALIASES`). `active_usage_proved` remains `False`.

### Day 18 — Canonical Status Mapping for D1 & D4

| `EvidenceStatus` Enum | DB / API String (`status_to_db_value`) | Meaning & D1/D4 Handling |
|---|---|---|
| `EvidenceStatus.FOUND` | `"found"` | Deterministic positive evidence verified in accessible crawl output. Value populated. |
| `EvidenceStatus.NOT_OBSERVED` | `"not_observed"` | Accessible page(s) parsed cleanly with valid HTML/text/window, and the target signal was absent on inspected pages. Never claims store-wide absence (`exhaustive_absence_claimed=False`). |
| `EvidenceStatus.UNVERIFIED` | `"unverified"` | Ambiguous, weak, conflicting, sampled-only, or incomplete-window evidence (`value=None` or preserved weak indicator). Must NOT be treated as confirmed `found`. |
| `EvidenceStatus.UNAVAILABLE` | `"unavailable"` | Target crawl returned HTTP 5xx/timeout/unavailable OR `Accessible` record had empty/missing HTML & empty visible text (`missing_html`). Never downgraded to `"not_observed"`. |
| `EvidenceStatus.BLOCKED` | `"blocked"` | WAF / CAPTCHA / HTTP 401 / 403 / 429 challenge prevented page capture. Preserved separately from `"not_observed"` and `"unavailable"`. |
| `EvidenceStatus.ERROR` | `"error"` | Crawl error or structured-data/JSON-LD parse failure preventing extraction (e.g., broken product JSON-LD with zero recovered products). |

- Empty/missing `rendered_html` + empty `visible_text` (and empty `script_urls` / `observed_form_actions` for detectors) on an `Accessible` `CrawlRecord` yields `UNAVAILABLE` (not `NOT_OBSERVED`) across all extractors and technology detectors.
- Broken JSON-LD with zero recovered products yields `ERROR` on catalog statistics and appends to `coverage.parse_errors`.

### Day 19 — Coverage & Quality Instrumentation (`scraper_detection/pipeline.py`)
- Added `ExtractionCoverage` dataclass (`StoreExtractionResult.coverage`, serialized at `StoreExtractionResult.to_dict()["coverage"]`):
  - `pages_seen`, `pages_accessible`, `pages_blocked`, `pages_unavailable`, `pages_error`, `pages_missing_html`
  - `manifest_total_discovered`, `manifest_selected_count`, `manifest_skipped_count`, `manifest_failed_count`
  - `products_sampled`, `priced_products_sampled`
  - `fields_found`, `fields_not_observed`, `fields_unverified`, `fields_unavailable`, `fields_blocked`, `fields_error`, `field_status_counts`
  - `field_names_found`, `field_names_not_observed`
  - `parse_errors`, `parse_error_count`
- Intentionally avoids collapsing extraction quality into a single misleading success percentage.

### Day 20 — Hardening, Unsupported Structures & Known Limitations
- **Timestamp normalization:** `JSONLDProductExtractor` and `DOMProductExtractor` now use `parse_iso_timestamp()` consistently (naive ISO timestamps normalized to UTC).
- **Case-insensitive `page_type`:** `DOMProductExtractor` normalizes `page_type` before single-product fallback routing.
- **Unsupported structures & known limitations:**
  - Client-rendered Shadow DOM / canvas-only content or image-only price banners without DOM text or JSON-LD cannot be extracted deterministically.
  - Non-JSON-LD microdata without standard product card markup relies conservatively on CSS selectors and single-product routes.
  - Authoritative catalog product count is only emitted (`FOUND`) when full collection pagination/JSON-LD `numberOfItems` metadata agrees and crawl `manifest` confirms no commerce collection pages were skipped/failed.
  - Dynamic popup/newsletter observation scope applies strictly to D2's recorded crawl pages and scroll/wait windows (`observation_scope`).

---

## 2. Remaining D1 / D4 / D5 Integration Dependencies (Non-D3 Files)

1. **D1 `backend/app/services/pipeline_factory.py` & `supabase_repository.py`:** Must call `map_extraction_result_to_db(result)` instead of reading `result.to_dict()` directly (currently `pipeline_factory.py` passes `platform_confidence=1.0` from `NOT_OBSERVED` through `to_confidence_bucket()` -> `"high"` instead of `"low"`, drops `stores.platform_evidence`, ignores `coverage.pages_seen` for `pages_visited`, and short-circuits non-accessible crawls before D3 records `blocked`/`unavailable`/`error` evidence).
2. **D1 / D4 Confidence threshold alignment:** Align D3 `confidence_to_tier()` (`0.65` medium / `0.80` high in `schemas/evidence.py`) with D4 `evidence_validator.py` thresholds (`0.60` medium / `0.85` high, which D1 imports in `pipeline_factory.py`; `0.80` `Found` values currently map to `"high"` in D3 vs `"medium"` in D4/D1).
3. **D1 / D4 Field & Category naming alignment:** Confirm `detected_technologies` `ecommerce` inclusion vs exclusion (`StoreExtractionResult.detected_technologies` includes `ecommerce`, whereas `map_extraction_result_to_db()` omits it unless `include_ecommerce_in_technologies=True`), `review` vs `reviews` category literal across D1/D5, and whether `has_email_popup` keeps all observed email signup forms (`email_popup_semantics: "all_email_signup_forms"`) or modal-only popups (`signup.popup`). Note: D4 `narrative_input.py` (`FIELD_POLICY`) already covers D3's Day 12 keys while intentionally excluding `store.about_text`, `discount_text_sample`, `promotion.discount_code`, `signup.popup`, and `product.*`.
