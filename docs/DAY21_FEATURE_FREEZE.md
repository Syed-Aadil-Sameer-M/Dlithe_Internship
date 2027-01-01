# Developer 3 (D3) — Day 21 Feature Freeze Specification

- **Branch:** `feature/dev3-scraper-detection`
- **Owner:** Developer 3 (Deterministic Scraping, Store Profile & Technology Detection)
- **Target Production Database:** PostgreSQL with Supabase (`origin/feature/dev1-backend-core`, versioned `supabase/migrations/`)
- **Verification Baseline:** `327 passed, 0 failed, 0 skipped, 0 xfailed` across all 25 `tests/test_d3_*.py` modules
- **Release Status:** Code & tests freeze-ready at candidate level on `feature/dev3-scraper-detection` (**not formally team-approved or Git-tagged as a release candidate**; pending D1/D4/D5/D6 sign-offs)

---

## 0. Latest Pre-Freeze Hardening Commits (`feature/dev3-scraper-detection`)

- **`e3a7532`** (`fix(dev3): align database field map with emitted evidence fields`): Updated `D3_TO_D1_FIELD_MAP` in `scraper_detection/db_adapter.py` to match the 15 actual emitted `EvidenceRecord.field` keys + D1 PostgreSQL table columns, removed derived `platform_confidence`/`platform_evidence` pseudo-fields from the field map while preserving `D1DatabaseMapper.map_result()` behavior, confirmed `store.about_text` as evidence-only, and added regression tests in `tests/test_d3_db_adapter.py`.
- **`c7002ad`** (`fix(dev3): improve product deduplication and offer enrichment`): Fixed single-card `product`/`product_detail` URL recovery in `DOMProductExtractor`, implemented atomic offer bundle enrichment (`_merge_product_offer`) and URL-only cross-page identity (`_normalize_product_url` preserving case-sensitive path/query distinctions) in `D3ExtractionPipeline`, added currency-aware intra-page deduplication, and added provenance/edge-case tests in `tests/test_d3_dom_product_extractor.py` and `tests/test_d3_pre_pr_audit_regressions.py`.

---

## 1. Frozen Extraction Schema

### 1.1 Store Profile & Aggregate Fields (`StoreExtractionResult.evidence_records`)

- **Platform (`PlatformDetector`):**
  - `platform` -> mapped to `stores.platform`, `stores.platform_confidence`, `stores.platform_evidence` (`db_adapter.py`).
- **Store Metadata (`StoreExtractor` — `SUPPORTED_STORE_FIELDS`):**
  - `store.name`
  - `store.about_text`
  - `country_code` -> `stores.country_code` (ISO 3166-1 alpha-2 when `FOUND`, `None` otherwise)
  - `category` -> `stores.category`
- **Contact (`ContactSocialExtractor` — `SUPPORTED_CONTACT_FIELDS`):**
  - `contact_email` -> `store_profiles.contact_email`
  - `contact_name` -> `store_profiles.contact_name`
  - `contact_phone` -> `store_profiles.contact_phone`
  - `social_links` (`list[SocialLinkRecord]`: `platform`, `url`, `follower_count`, `source_url`) -> `social_links` table
- **Dynamic DOM Observations (`ObservationExtractor` — `SUPPORTED_OBSERVATION_FIELDS`):**
  - `has_email_popup` -> `store_profiles.has_email_popup` (currently reflects all observed email/newsletter signup forms via `email_popup_semantics: "all_email_signup_forms"`)
  - `has_sms_optin` -> `store_profiles.has_sms_optin`
  - `has_discount_offer` -> `store_profiles.has_discount_offer`
  - `discount_text_sample` -> `store_profiles.discount_text_sample`
  - Internal-only records (`INTERNAL_OBSERVATION_FIELDS`): `signup.popup`, `promotion.discount_code`
- **Catalog Statistics (`ProductStatisticsExtractor` — `SUPPORTED_STATISTICS_FIELDS`):**
  - `product_count_estimate` -> `store_profiles.product_count_estimate` (`authoritative_product_count` when authoritative, `None` when sampled)
  - `price_min` -> `store_profiles.price_min`
  - `price_max` -> `store_profiles.price_max`
  - `price_currency` -> `store_profiles.price_currency`
- **Internal Product Samples (`JSONLDProductExtractor` / `DOMProductExtractor` — `SUPPORTED_PRODUCT_FIELDS`):**
  - `product.title`, `product.url`, `product.price`, `product.currency`, `product.description`, `product.availability`, `product.original_price`, `product.discount_price`

### 1.2 `EvidenceRecord` & Provenance Contract (`scraper_detection/schemas/evidence.py`)

- **Fields:** `field: str`, `value: Any`, `status: EvidenceStatus`, `source_url: str`, `observed_at: datetime`, `method: EvidenceMethod`, `confidence: float` (validated `[0.0, 1.0]`).
- **`EvidenceMethod` Enum:** `json_ld`, `dom`, `regex`, `meta`, `url`.
- **Confidence Tiers (`confidence_to_tier()`):**
  - `>= 0.80` -> `"high"`
  - `>= 0.65` -> `"medium"`
  - `< 0.65` -> `"low"`
- **URL & Timestamp Provenance:**
  - `parse_http_url()` validates HTTP/HTTPS scheme, non-empty ASCII/IDNA host, port bounds, and absence of credentials, control characters, or embedded whitespace.
  - `parse_iso_timestamp()` normalizes ISO-8601 strings and naive `datetime` values cleanly into UTC-aware `datetime` instances. Earliest accessible record timestamp is preserved on multi-page aggregation.
  - `status_to_db_value()` maps all six `EvidenceStatus` values (plus legacy `"not_found"` -> `"not_observed"`) to PostgreSQL-compatible lowercase strings.

### 1.3 D1 Database Adapter Payload (`scraper_detection/db_adapter.py`)

- Entry point: `map_extraction_result_to_db(result, crawl_bundle=..., source_pages=..., include_ecommerce_in_technologies=False) -> D1DatabasePayload`
- **`D1DatabasePayload` structure:**
  - `stores: D1StoreRow` (`domain`, `input_url`, `name`, `category`, `country_code`, `platform`, `platform_confidence`, `platform_evidence`)
  - `store_profiles: D1StoreProfileRow` (`product_count_estimate`, `price_min`, `price_max`, `price_currency`, `has_email_popup`, `has_sms_optin`, `has_discount_offer`, `discount_text_sample`, `contact_email`, `contact_name`, `contact_phone`, `source_pages`)
  - `detected_technologies: list[D1DetectedTechnologyRow]` (`category`, `name`, `confidence`, `evidence`, `source_url`)
  - `social_links: list[D1SocialLinkRow]` (`platform`, `url`, `follower_count`, `source_url`)
  - `evidence_records: list[EvidenceRecord]` (HTTP/HTTPS `source_url` validated, original statuses/timestamps preserved)
  - `metadata: dict[str, Any]` (`platform_numeric_confidence`, `platform_status`, `platform_source_url`, `active_usage_proved`, `email_popup_semantics`)
- Validation guarantees:
  - `_validate_base_url()` raises `ValueError` on empty, malformed, or hostless `base_url` values (never fabricates empty `domain` or `input_url`).
  - `_resolve_required_source_url()` and `_resolve_evidence_record_source_url()` retain valid per-record HTTP/HTTPS `source_url`s and fall back only when empty and `base_url` is valid.

---

## 2. Frozen MVP Technology Detector Dictionary (10 Technologies, 72 Rules)

| Category | Canonical Name | Rule Set & Count | Positive & Negative Fixtures / Tests |
|---|---|---|---|
| `ecommerce` | **Shopify** | `PLATFORM_RULES` (`10` rules) | `tests/fixtures/reference_shopify/`, `fp_platform_misleading.html`, `positive_multi_tech_real.html`, `test_d3_platform_detector.py`, `test_d3_day17_tech_matrix.py` |
| `ecommerce` | **WooCommerce** | `PLATFORM_RULES` (`9` rules) | `tests/fixtures/reference_woocommerce/`, `fp_platform_misleading.html`, `test_d3_platform_detector.py`, `test_d3_day17_tech_matrix.py` |
| `ecommerce` | **Magento** | `PLATFORM_RULES` (`7` rules) | `tests/fixtures/reference_magento/`, `fp_platform_misleading.html`, `test_d3_platform_detector.py`, `test_d3_day17_tech_matrix.py` |
| `marketing` | **Klaviyo** | `MARKETING_RULES` (`8` rules) | `positive_multi_tech_real.html`, `fp_marketing_sms_reviews_misleading.html`, `test_d3_marketing_detector.py`, `test_d3_day17_tech_matrix.py` |
| `marketing` | **Mailchimp** | `MARKETING_RULES` (`9` rules) | `positive_multi_tech_real.html`, `fp_marketing_sms_reviews_misleading.html`, `test_d3_marketing_detector.py`, `test_d3_day17_tech_matrix.py` |
| `sms` | **SMSBump** | `SMS_RULES` (`7` rules) | `positive_multi_tech_real.html`, `fp_smsbump_only_yotpo_boundary.html`, `test_d3_day9_indicators.py`, `test_d3_day17_tech_matrix.py` |
| `review` | **Yotpo** | `REVIEW_RULES` (`6` rules) | `positive_multi_tech_real.html`, `fp_smsbump_only_yotpo_boundary.html`, `fp_marketing_sms_reviews_misleading.html`, `test_d3_day17_tech_matrix.py` |
| `review` | **Okendo** | `REVIEW_RULES` (`5` rules) | `positive_multi_tech_real.html`, `fp_marketing_sms_reviews_misleading.html`, `test_d3_day9_indicators.py`, `test_d3_day17_tech_matrix.py` |
| `review` | **Stamped** | `REVIEW_RULES` (`6` rules) | `positive_multi_tech_real.html`, `fp_marketing_sms_reviews_misleading.html`, `test_d3_day9_indicators.py`, `test_d3_day17_tech_matrix.py` |
| `review` | **Judge.me** | `REVIEW_RULES` (`5` rules) | `positive_multi_tech_real.html`, `fp_marketing_sms_reviews_misleading.html`, `test_d3_day9_indicators.py`, `test_d3_day17_tech_matrix.py` |

- **Total MVP Fingerprint Coverage:** `26` platform rules (`PLATFORM_RULES`) + `17` marketing rules (`MARKETING_RULES`) + `7` SMS rules (`SMS_RULES`) + `22` review rules (`REVIEW_RULES`) = **`72` active rules** across **`10` MVP technologies**, paired with `20` canonical entries in `CANONICAL_TECHNOLOGY_ALIASES`.
- **Canonical Alias Map (`CANONICAL_TECHNOLOGY_ALIASES`, 20 entries):** Maps vendor/domain variants (`cdn.shopify.com`, `adobe commerce`, `smsbump.yotpo.com`, `sms-bump.yotpo.com`, `yotpo smsbump`, `smsbump by yotpo`, `stamped.io`, `stampedio`, `judgeme`, etc.) via `normalize_technology_name()` and merges multi-page observations cleanly inside `NormalizedTechnologyProfile` (`StoreExtractionResult.technology_profile`).
- **False-Positive Boundaries Preserved:**
  - Public script/widget detection sets `active_usage_proved = False`.
  - `sms-bump.yotpo.com` and `smsbump.yotpo.com` are isolated strictly to `SMSBump` (`sms`) and never trigger `Yotpo` (`review`).
  - HTML comments/prose mentions, wrong third-party CDN hosts, and disabled scripts do not produce `FOUND` technology detections; weak single signals stay `UNVERIFIED`.
  - `Okendo` script detection covers both `cdn.okendo.io` and `cdn-static.okendo.io`.

### 2.1 Post-v1 Stretch Detector & Feature Backlog (Deferred Beyond Feature Freeze)

In accordance with the Day 21 scope lock (no speculative new platform additions during Week 4 unless resolving a release-blocking defect), the following items are recorded strictly as post-v1 backlog:

- **Stretch Technology Detectors (Post-v1):**
  - **Subscriptions:** `Recharge`
  - **Customer Support / Helpdesk:** `Gorgias`
  - **Additional Email / Marketing:** `Omnisend`
  - **Additional SMS Marketing:** `Attentive`, `Postscript`
  - **Loyalty & Retention:** `Loyalty applications` (e.g., Smile.io, LoyaltyLion, Yotpo Loyalty)
- **Stretch Extraction / QA Scope (Post-v1):**
  - `50-store batch validation` (load/scale exercise beyond the 20-store release benchmark)
  - `Social follower-count enrichment` (`social_links.follower_count` remains `None` in v1; avoids unauthenticated scraping of social APIs/profiles)

---

## 3. Evidence Status Definitions (`EvidenceStatus` -> `status_to_db_value()`)

| `EvidenceStatus` | DB / API Value | Frozen Semantics |
|---|---|---|
| `FOUND` | `"found"` | Deterministic positive evidence verified in accessible page content or explicit structured metadata. |
| `NOT_OBSERVED` | `"not_observed"` | Accessible page(s) parsed with valid HTML/text and complete observation window, and the signal was absent on inspected pages. |
| `UNVERIFIED` | `"unverified"` | Ambiguous, weak, conflicting, sampled-only, or incomplete-window evidence (`scroll_observation.window_complete == False` or inspection/timeout errors); must not be stored as confirmed `"found"`. |
| `UNAVAILABLE` | `"unavailable"` | Crawl returned HTTP 5xx/timeout/unavailable OR an `Accessible` record had missing/empty `rendered_html` and empty `visible_text` (missing capture must not collapse to `"not_observed"`). |
| `BLOCKED` | `"blocked"` | Access blocked (WAF, CAPTCHA, HTTP 401/403/429); preserved above `Unavailable` and `Error` in all-inaccessible bundles. |
| `ERROR` | `"error"` | Crawl error OR structured-data/JSON-LD parse failure preventing extraction (e.g. broken product JSON-LD with zero recovered products). |

---

## 4. Coverage & Observation-Scope Behavior

- **`ObservationScope` (`scraper_detection/extraction/observation_extractor.py` -> `StoreExtractionResult.to_dict()["observation_scope"]`):**
  - Fields: `scope_type` (`"current_page"` | `"observed_pages"`), `inspected_page_urls`, `inaccessible_page_urls`, `observation_windows`, `coverage_complete`, `exhaustive_absence_claimed` (always `False`), `scope_note`.
  - Records exact per-page URLs, `scroll_observation`, `page_readiness`, `deadline_timeout`, `inspection_error`, and `crawl_error` diagnostics without treating diagnostic keys as marketing/popup keywords (`DIAGNOSTIC_EXTRA_KEYS`).
- **`ExtractionCoverage` (`scraper_detection/pipeline.py` -> `StoreExtractionResult.to_dict()["coverage"]`):**
  - Fields: `pages_seen`, `pages_accessible`, `pages_blocked`, `pages_unavailable`, `pages_error`, `pages_missing_html`, `manifest_total_discovered`, `manifest_selected_count`, `manifest_skipped_count`, `manifest_failed_count`, `products_sampled`, `priced_products_sampled`, `fields_found`, `fields_not_observed`, `fields_unverified`, `fields_unavailable`, `fields_blocked`, `fields_error`, `field_status_counts`, `field_names_found`, `field_names_not_observed`, `parse_errors`, `parse_error_count`.
  - Intentionally omits any single composite success percentage.

---

## 5. Known Limitations

- Deterministic parsing cannot execute client-only JS templates after crawl or read price/offer pixels embedded inside images/canvas/closed Shadow DOM.
- Non-standard HTML product listings lacking schema.org JSON-LD or recognized product card/price selectors fall back conservatively and may yield partial samples (`UNVERIFIED` total count).
- `product_count_estimate` is populated only when authoritative collection totals agree and D2 `manifest` confirms no commerce collection pages were omitted or failed (`count_type == "authoritative"`).
- Weak single-country currency clues without address/ccTLD corroboration and single-source title/description category clues intentionally remain `UNVERIFIED` (`value=None`) to avoid false positives.
- Dynamic overlay detection (`has_email_popup`, `has_sms_optin`, `has_discount_offer`) applies only to D2's recorded pages and wait/scroll windows (`exhaustive_absence_claimed = False`).

---

## 6. Pending D1 / D4 / D5 / D6 Approvals & Integration Dependencies (Outside D3)

> Note: The Extraction v1 candidate is **not yet formally team-approved or Git-tagged**. The items below require cross-developer sign-off or integration work in other teams' modules:

1. **D1 Backend (`origin/feature/dev1-backend-core` — `backend/app/services/pipeline_factory.py` & `supabase_repository.py`):**
   - Wire `map_extraction_result_to_db(result)` instead of reading `extraction.to_dict()` manually (fixes `NOT_OBSERVED` `platform_confidence=1.0` -> `"high"` mapping, preserves blocked/unavailable crawl evidence instead of raising `StageError` pre-D3, and passes `coverage.pages_seen` to `crawl_runs.pages_visited`).
   - Persist `stores.platform_evidence` in `SupabaseRepository.persist_profile()`.
2. **D1 / D4 Confidence Tier Threshold Alignment & Evidence Validation Sign-off:**
   - Formally align D3 `confidence_to_tier()` (`>= 0.80` high / `>= 0.65` medium) with D4 `evidence_validator.py` (`0.85` high / `0.60` medium, imported by D1) once D1/D4 confirm, and merge D4's `technology_evidence.py` into D1.
3. **D1 / D4 / D5 Evidence Field & Display Contract Decisions:**
   - D4 `narrative_input.py` (`FIELD_POLICY`) already covers D3's Day 12 keys while intentionally excluding `store.about_text`, `discount_text_sample`, `promotion.discount_code`, `signup.popup`, and `product.*`.
   - Confirm `"review"` vs `"reviews"` category literal across `detected_technologies`, whether `ecommerce` remains excluded by default in `map_extraction_result_to_db()` (`include_ecommerce_in_technologies=False`), `has_email_popup` semantics (`"all_email_signup_forms"` vs modal-only `signup.popup`), `source_url` vs `canonical_url` priority, and D4/D5 approval of country/category uncertainty & sampled product count labels.
4. **D2 / D6 QA & CI Dependencies:**
   - Obtain 8–10 real e-commerce store `CrawlBundle` exports from DEV2 for joint D2/D6 false-positive review & benchmark validation, obtain D6 review of MVP rule matrix coverage, and resolve Playwright availability in D6 CI (`pytest` root collection currently errors on D2 Playwright tests without Playwright installed).
