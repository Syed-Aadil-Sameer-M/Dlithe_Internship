# Developer 3 — Day 23: Cross-Store QA Report

- **Branch:** `feature/dev3-scraper-detection`
- **Pipeline Tested:** `D3ExtractionPipeline` / `extract_store_data()` + `D1DatabaseMapper` (`map_extraction_result_to_db()`)
- **Automated Verification:** `.\.venv\Scripts\python.exe -m pytest -v tests\test_d3_day23_cross_store_qa.py` -> **`20 passed in 0.61s`**; full suite -> **`309 passed, 5 xfailed in 1.90s`**

---

## 1. Dataset Provenance & Coverage Disclosure

An exhaustive repository and remote-branch scan (`origin/feature/dev2-browser-automation`, `origin/feature/dev1-backend-core`, `origin/feature/dev6-devops-qa`, `origin/Integration/Testing`) confirmed:
- **0 live external D2 browser-crawled `CrawlBundle` files** are committed in the repository (D2 unit tests contain only `https://example.com` test stubs).
- **20 approved in-repo store/page datasets** were available and tested independently:
  - **Stores 01–03 (3):** Multi-page HTML reference store fixtures in `tests/fixtures/reference_shopify/`, `tests/fixtures/reference_woocommerce/`, and `tests/fixtures/reference_magento/` (using authentic canonical URLs embedded in those fixtures).
  - **Stores 04–15 (12):** Single-page HTML fixture datasets in `tests/fixtures/*.html`.
  - **Stores 16–20 (5):** Existing synthetic `CrawlBundle` store datasets already defined in approved D3 test modules (`test_d3_final_db_schema_alignment.py`, `test_d3_day11_statistics_basics.py`, `test_d3_day10_observation_mapping.py`, `test_d3_day7_handoff.py`).

**Important Honesty Constraint:** Because zero live external D2 crawl bundles exist in the repo yet, this Day 23 QA verifies cross-store behavior across the **20 available in-repo fixtures and existing test bundles**. Live-site 20-store crawl QA remains pending D2 live crawl bundle availability.

---

## 2. Per-Store Extraction & Detector Matrix (20 In-Repo Datasets)

| ID | Data Source | Test-Data Type | Store Name | Country / Status | Category / Status | Platform / Status | Products & Price Sample | Contact (`Email` / `Phone`) | Signup/Offer (`email`/`sms`/`disc`) | Detected Tech (`category`, `name`) | Coverage (`F`/`NO`/`UV`/`UN`/`BK`/`ER`/`PE`) | Scope (`type`, `complete`) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `01_reference_shopify` | `tests/fixtures/reference_shopify/*` | Multi-page HTML fixture (3 pages) | `Aurora Atelier` | `None` / Not observed | `None` / Unverified | `Shopify` / Found | `1` (`185.0–185.0 USD`) | `concierge@aurora-atelier.com` / `+18004567890` | NO / NO / NO | `('ecommerce','Shopify')` | `8/6/2/0/0/0/0` | `observed_pages`, `True` |
| `02_reference_woocommerce` | `tests/fixtures/reference_woocommerce/*` | Multi-page HTML fixture (3 pages) | `Spicewood Organics` | `IN` / Found | `None` / Not observed | `WooCommerce` / Found | `1` (`1499.0–1499.0 INR`) | `care@spicewoodorganics.in` / `+919876543210` | NO / NO / NO | `('ecommerce','WooCommerce')` | `9/6/1/0/0/0/0` | `observed_pages`, `True` |
| `03_reference_magento` | `tests/fixtures/reference_magento/*` | Multi-page HTML fixture (3 pages) | `Lumina Industrial Hardware` | `None` / Not observed | `None` / Not observed | `Magento` / Found | `1` (`249.5–249.5 USD`) | `orders@lumina-hardware.com` / `+15557890123` | NO / NO / NO | `('ecommerce','Magento')` | `8/7/1/0/0/0/0` | `observed_pages`, `True` |
| `04_positive_multi_tech` | `tests/fixtures/positive_multi_tech_real.html` | Single-page HTML fixture | `Full Real Stack Store` | `None` / Not observed | `None` / Not observed | `Shopify` / Found | `0` (`None`) | `None` / `None` | NO / NO / NO | All 8 (`Shopify`, `Klaviyo`, `Mailchimp`, `SMSBump`, `Yotpo`, `Okendo`, `Stamped`, `Judge.me`) | `2/14/0/0/0/0/0` | `current_page`, `True` |
| `05_store_contact_social` | `tests/fixtures/store_contact_social.html` | Single-page HTML fixture | `Komorebi Botanicals` | `None` / Not observed | `None` / Not observed | `None` / Not observed | `0` (`None`) | `care@komorebi.store` / `+18005550244` | NO / NO / NO | `[]` | `4/12/0/0/0/0/0` | `current_page`, `True` |
| `06_product_valid_json_ld` | `tests/fixtures/product_valid_json_ld.html` | Single-page HTML fixture | `Artisan Ceramic Teapot` | `None` / Not observed | `None` / Not observed | `None` / Not observed | `1` (`48.5–48.5 USD`) | `None` / `None` | NO / NO / NO | `[]` | `4/11/1/0/0/0/0` | `current_page`, `True` |
| `07_product_multiple_blocks_graph` | `tests/fixtures/product_multiple_blocks_graph.html` | Single-page HTML fixture | `Studio Terra` | `None` / Not observed | `None` / Not observed | `None` / Not observed | `2` (`34.0–62.0 USD`) | `None` / `None` | NO / NO / NO | `[]` | `4/11/1/0/0/0/1` | `current_page`, `True` |
| `08_product_sale_price` | `tests/fixtures/product_sale_price.html` | Single-page HTML fixture | `Merino Wool Cardigan` | `None` / Not observed | `None` / Unverified | `None` / Not observed | `1` (`89.0–89.0 USD`) | `None` / `None` | NO / NO / NO | `[]` | `4/10/2/0/0/0/0` | `current_page`, `True` |
| `09_product_missing_price` | `tests/fixtures/product_missing_price.html` | Single-page HTML fixture | `Handmade Walnut Dining Table` | `None` / Not observed | `None` / Not observed | `None` / Not observed | `1` (`None`) | `None` / `None` | NO / NO / NO | `[]` | `1/14/1/0/0/0/0` | `current_page`, `True` |
| `10_product_duplicate` | `tests/fixtures/product_duplicate.html` | Single-page HTML fixture | `Featured Products` | `None` / Not observed | `None` / Not observed | `None` / Not observed | `1` (`55.0–55.0 USD`) | `None` / `None` | NO / NO / NO | `[]` | `4/11/1/0/0/0/0` | `current_page`, `True` |
| `11_malformed_html` | `tests/fixtures/malformed_html.html` | Single-page HTML fixture | `Messy Markup Store` | `None` / Not observed | `None` / Not observed | `None` / Not observed | `1` (`19.99–19.99 USD`) | `None` / `None` | NO / NO / NO | `[]` | `4/11/1/0/0/0/2` | `current_page`, `True` |
| `12_negative_signals` | `tests/fixtures/negative_signals.html` | Single-page HTML fixture | `Hiking Through the Cascades: Trail Notes` | `None` / Not observed | `None` / Not observed | `None` / Not observed | `0` (`None`) | `None` / `None` | NO / NO / NO | `[]` | `1/15/0/0/0/0/0` | `current_page`, `True` |
| `13_fp_platform_misleading` | `tests/fixtures/fp_platform_misleading.html` | Single-page HTML fixture | `Ecommerce Platform Migration Guide` | `None` / Not observed | `None` / Not observed | `None` / Not observed | `0` (`None`) | `None` / `None` | NO / NO / NO | `[]` | `1/15/0/0/0/0/0` | `current_page`, `True` |
| `14_fp_marketing_sms_reviews` | `tests/fixtures/fp_marketing_sms_reviews_misleading.html` | Single-page HTML fixture | `Hand-Stamped Leather & Craft Reviews` | `None` / Not observed | `None` / Not observed | `None` / Not observed | `0` (`None`) | `None` / `None` | NO / NO / NO | `[]` | `1/15/0/0/0/0/0` | `current_page`, `True` |
| `15_fp_smsbump_yotpo_boundary` | `tests/fixtures/fp_smsbump_only_yotpo_boundary.html` | Single-page HTML fixture | `SMSBump Only Store` | `None` / Not observed | `None` / Not observed | `Shopify` / Found | `0` (`None`) | `None` / `None` | NO / NO / NO | `('ecommerce','Shopify')`, `('sms','SMSBump')` | `2/14/0/0/0/0/0` | `current_page`, `True` |
| `16_db_align_nordic_outdoor` | `tests/test_d3_final_db_schema_alignment.py` | Existing test CrawlBundle | `Nordic Outdoor` | `SE` / Found | `sports & outdoors` / Found | `Shopify` / Found | `0` (`None`) | `team@nordic-outdoor.com` / `None` | Found / Found / Found | `('ecommerce','Shopify')`, `('marketing','Klaviyo')` | `9/7/0/0/0/0/0` | `current_page`, `True` |
| `17_day11_compat_books` | `tests/test_d3_day11_statistics_basics.py` | Existing test CrawlBundle | `Compat Books` | `GB` / Found | `books` / Found | `None` / Not observed | `1` (`12.5–12.5 GBP`) | `None` / `None` | NO / NO / NO | `[]` | `6/9/1/0/0/0/0` | `current_page`, `True` |
| `18_day11_partial_north_peak` | `tests/test_d3_day11_statistics_basics.py` | Existing test CrawlBundle (2 pages, 1 blocked) | `North Peak Supply` | `CA` / Found | `outdoor gear` / Found | `None` / Not observed | `1` (`32.0–32.0 CAD`) | `None` / `None` | NO / NO / NO | `[]` | `6/9/1/0/0/0/0` | `observed_pages`, `False` |
| `19_day10_obs_window_mystore` | `tests/test_d3_day10_observation_mapping.py` | Existing test CrawlBundle | `MyStore` | `None` / Not observed | `None` / Not observed | `None` / Not observed | `0` (`None`) | `None` / `None` | Found / Found / Found | `[]` | `5/11/0/0/0/0/0` | `current_page`, `True` |
| `20_day7_protected_all_blocked` | `tests/test_d3_day7_handoff.py` | Existing test CrawlBundle (all blocked) | `None` | `None` / Blocked | `None` / Blocked | `None` / Blocked | `0` (`None`) | `None` / `None` | Blocked / Blocked / Blocked | `[]` | `0/0/0/0/16/0/0` | `observed_pages`, `False` |

*(Legend: `F`=Found, `NO`=Not observed, `UV`=Unverified, `UN`=Unavailable, `BK`=Blocked, `ER`=Error, `PE`=Parse error count; `NO` in Signup/Offer = Not observed.)*

---

## 3. Consistency Verification Results

1. **Missing fields vs. false negatives:** Cleanly separated — e.g., `09_product_missing_price` preserves `price_min=None` (`Not observed`) and `product_count_estimate=None` (`Unverified`, sampled), while inaccessible `20_day7_protected_all_blocked` preserves `Blocked` across all 16 evidence fields (`fields_blocked=16`, `fields_not_observed=0`).
2. **Weak signals remain `Unverified`:** Single-source `<title>` category clues in `01_reference_shopify` and `08_product_sale_price`, plus sampled-only product counts across `01`–`03`, `06`–`11`, and `17`–`18`, all remain `Unverified` rather than over-claiming `Found`.
3. **Inaccessible page semantics preserved:** `18_day11_partial_north_peak` retains accessible page data (`CA`, `outdoor gear`, `32.0 CAD`) while marking `ObservationScope.coverage_complete=False`, and `20_day7_protected_all_blocked` marks every evidence field `Blocked`.
4. **No cross-category detector bleed:** `04_positive_multi_tech` detects all 8 distinct technologies cleanly; `13_fp_platform_misleading` and `14_fp_marketing_sms_reviews` emit zero false positives; `15_fp_smsbump_yotpo_boundary` detects `Shopify` + `SMSBump` without triggering `Yotpo` reviews.
5. **Duplicate products deduplicated:** `10_product_duplicate` collapses duplicate product blocks to `1` sampled product (`55.0 USD`).
6. **Evidence `source_url` provenance:** Every mapped `EvidenceRecord`, `DetectedTechnologyRecord`, and `SocialLinkRecord` across all 20 datasets passed `parse_http_url()` validation (`ISSUES: []`).
7. **Broken JSON-LD telemetry:** `07_product_multiple_blocks_graph` (`parse_error_count=1`) and `11_malformed_html` (`parse_error_count=2`) recovered valid products via remaining blocks / DOM fallback while accurately incrementing `ExtractionCoverage.parse_error_count`.

---

## 4. False Positives, False Negatives, Limitations & Defects

- **False Positives Found:** `0` across all 20 tested datasets (negative & misleading fixtures returned 0 platform/marketing/SMS/review detections).
- **False Negatives Found:** `0` across all 20 tested datasets.
- **Coverage Limitations:**
  - All `20` datasets ran offline from repository HTML fixtures (`15`) and synthetic test `CrawlBundle` objects (`5`); **0 live D2 browser crawl bundles** were present in the repository.
  - Because most static HTML fixtures omit D2 `ObservationMetadata`, stores `01`–`15` show `Not observed` (`exhaustive_absence_claimed=False`) for dynamic popup/SMS/discount signals; runtime DOM observation coverage (`Found`) is verified on stores `16` and `19`.
- **D3 Code Defects Requiring Correction:** `0` defects discovered in `scraper_detection/`. (Initial QA harness check temporarily used wrong base domain for `reference_woocommerce`; corrected in [test_d3_day23_cross_store_qa.py](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/tests/test_d3_day23_cross_store_qa.py) to match the fixture's embedded canonical URL `https://spicewoodorganics.in/`.)
