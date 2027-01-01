# Developer 3 — Day 22: Parser & Detector Regression Report

- **Branch:** `feature/dev3-scraper-detection`
- **Role:** Developer 3 (Deterministic Scraping, Store Profile & Technology Detection)
- **Day 22 Baseline Result:** **`356 passed, 0 failed, 0 skipped, 0 xfailed`** across **25** `tests/test_d3_*.py` modules
- **Status:** Offline parser & detector regression complete locally; formal D6 CI integration and live-store validation remain pending external dependencies.

---

## 1. Regression Areas Tested

Offline unit, fixture, pipeline, and adapter regression suites verify frozen D3 extraction behavior across:

1. **JSON-LD Product Extraction (`JSONLDProductExtractor`):** `Product`, `ProductGroup`, `Offer`, `AggregateOffer`, `@graph`, `ItemList`, multiple JSON-LD blocks, malformed JSON-LD telemetry (`coverage.parse_errors`), relative offer URL resolution, negative-price rejection, and strict `NOT_OBSERVED` behavior when prices are missing or invalid.
2. **DOM Product Fallback & Price Normalization (`DOMProductExtractor`, `normalize_price_and_currency`):** Card selectors, detail-page single-card `source_url` recovery (`product` / `product_detail` only), multi-currency symbol parsing (`$`, `€`, `£`, `¥`, `₹`, `INR`, `CAD`, `AUD`, `NZD`, etc.), European/Indian comma-decimal parsing, price ranges (`"10 - 20"`, `"$10 - $20"`), and negative-price string rejection.
3. **Cross-Page Product Deduplication & Offer Enrichment (`D3ExtractionPipeline`):** Exact URL identity with case-sensitive path/query preservation, non-merging of URL-less cards across distinct `CrawlRecord`s, currency-aware intra-page deduplication, truncated card title upgrade (`"..."` / `"…"`), and atomic price/currency/original/discount enrichment (`_merge_product_offer`).
4. **Store Metadata, Contacts & Social Profiles (`StoreExtractor`, `ContactSocialExtractor`):** Store name, capped `about_text`, country hierarchy (`addressCountry`, meta, explicit `<address>`/`footer` locations, unambiguous ccTLDs, weak currency clues remaining `UNVERIFIED`), corroborated category taxonomy, email/name/phone extraction (excluding CSS swatch numbers and inline JS noise), and validated social profile URLs.
5. **Observation & Coverage Semantics (`ObservationExtractor`, `ObservationScope`, `ExtractionCoverage`):** Newsletter/email form signals, SMS opt-in vs. phone-only forms, promo banners/popups, cookie-banner filtering, negation handling (`No free shipping`, `We never offer any discounts`), incomplete observation windows (`scroll_observation`, `deadline_timeout`, `inspection_error`, `crawl_error` → `UNVERIFIED`), per-page URL scope (`exhaustive_absence_claimed = False`), and earliest accessible UTC timestamp propagation.
6. **Technology Detectors & Alias Normalization (`PlatformDetector`, `MarketingDetector`, `SMSDetector`, `ReviewAppDetector`, `normalization.py`):** All 10 MVP technologies (72 active rules, 20 aliases), misleading fixture isolation (`fp_*.html`, `negative_signals.html`), `SMSBump` / `Yotpo` host boundary isolation, and presence-only qualification (`active_usage_proved = False`).
7. **Access States & D1 Database Adapter Mapping (`D1DatabaseMapper`, `map_extraction_result_to_db`):** Non-collapse preservation across all six `EvidenceStatus` values (`Found`, `Not observed`, `Unavailable`, `Unverified`, `Blocked`, `Error`), empty `Accessible` captures → `UNAVAILABLE`, `D3_TO_D1_FIELD_MAP` alignment against D1 PostgreSQL columns, HTTP/HTTPS `source_url` validation, and JSON serialization.

---

## 2. Negative-Price Defect & Fix

### Root Cause
1. **`scraper_detection/extraction/product_extractor.py` (`JSONLDProductExtractor._parse_numeric`):**
   - Numeric `int`/`float` inputs checked only `math.isfinite()`, allowing negative numbers (e.g., `-5`, `-5.0`) to pass through as negative floats.
   - String inputs searched directly for `\d+(?:[.,]\d+)*`, skipping leading minus signs and minus signs after currency prefixes (converting `"-5"`, `"-$5.00"`, `"$-5.00"`, `"-₹500"`, `"€-10.00"` into positive floats).
2. **`scraper_detection/extraction/dom_product_extractor.py` (`normalize_price_and_currency`):**
   - `adjacent_pattern`, `rev_adjacent_pattern`, and the fallback number token scan ignored leading minus signs before currency symbols or digits, converting `"-5"`, `"-$5.00"`, `"$-5.00"`, `"-₹500"`, and `"€-10.00"` into positive values.

### Resolution Implemented
- `JSONLDProductExtractor._parse_numeric` now rejects negative numeric inputs (`fval < 0`) by returning `None`, normalizes `0` / `-0.0` to `0.0`, and inspects the prefix before the first numeric token for unary `-`/`\u2212` (before the number or its currency token, not preceded by a digit) while keeping non-negative prices and ranges (`"10 - 20"`, `"$10 - $20"`) intact.
- `normalize_price_and_currency` adds `_is_unary_minus_prefix()` plus an optional unary-minus capture inside `adjacent_pattern`, returning `(None, detected_currency, currency_status)` immediately on unary negative matches so fallback token scans cannot re-parse negative prices as positive while currency normalization and range handling remain preserved.
- Invalid/negative prices propagate downstream as `product.price = None` with `EvidenceStatus.NOT_OBSERVED`, matching existing missing/invalid evidence conventions.

---

## 3. Existing & Added Test Coverage

- **Dedicated Day 22 Suite:** [`tests/test_d3_day22_regression_suite.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/tests/test_d3_day22_regression_suite.py) (6 tests covering broken JSON-LD fallback/error semantics, missing HTML `UNAVAILABLE`, invalid/missing `source_url`, incomplete diagnostics, mixed/inaccessible `CrawlBundle` status preservation, misleading tech fixtures, cross-page dedup, earliest UTC timestamp, and `ObservationScope`/`ExtractionCoverage` JSON output).
- **Negative-Price Regression Cases Added (+29 parametrized test cases over 327 baseline):**
  - [`tests/test_d3_json_ld_extractor.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/tests/test_d3_json_ld_extractor.py): `test_negative_json_ld_prices_rejected` (8 inputs: `-5`, `-5.0`, `"-5"`, `"-5.00"`, `"-$5.00"`, `"$-5.00"`, `"-₹500"`, `"€-10.00"`) and `test_valid_zero_positive_and_range_json_ld_prices_preserved` (8 inputs including `0`, `0.0`, `"$0.00"`, `"10 - 20"`, `"$10 - $20"`).
  - [`tests/test_d3_dom_product_extractor.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/tests/test_d3_dom_product_extractor.py): `test_negative_dom_price_strings_rejected` (6 inputs verifying `normalize_price_and_currency` and `DOMProductExtractor` emit `product.price = None` / `EvidenceStatus.NOT_OBSERVED` while preserving currency detection) and `test_valid_zero_positive_and_range_dom_prices_preserved` (7 inputs).
- **Targeted Verification Command:**
  - `.venv\Scripts\python.exe -m pytest -q tests/test_d3_json_ld_extractor.py tests/test_d3_dom_product_extractor.py -rsxX` → **`63 passed`** in `0.51s`.
- **Full DEV3 Suite Command (25 modules):**
  - `.venv\Scripts\python.exe -m pytest -q (Get-ChildItem tests/test_d3_*.py | ForEach-Object { $_.FullName }) -rsxX` → **`356 passed, 0 failed, 0 skipped, 0 xfailed`** in `1.48s`.

---

## 4. Offline Fixture Limitations & External Dependencies

- **Offline Synthetic Scope:** All **356** Day 22 tests operate strictly offline on repository HTML fixtures (`tests/fixtures/*.html`, `reference_*`) and synthetic `CrawlBundle` objects; no live browser crawl or network call is performed, and real-world live storefront DOM variability is not covered by Day 22 offline regressions.
- **Outstanding D6 CI Dependency:** On `origin/feature/dev6-devops-qa`, [`.github/workflows/ci.yml`](https://github.com) installs only `beautifulsoup4` and `pytest` before executing bare `python -m pytest -q`. Because [pytest.ini](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/pytest.ini) sets `testpaths = tests` and DEV2 unit tests inside `tests/` import Playwright, D6 CI either needs Playwright installed in the Python job or scoped test selection (`tests/test_d3_*.py`) to match local DEV3 execution.
- **PostgreSQL Persistence Integration:** End-to-end persistence via D1's `pipeline_factory.py` / `SupabaseRepository` against a live PostgreSQL instance was not executed inside DEV3's offline test suite.
