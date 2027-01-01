# Developer 3 — Day 26: Parser Robustness, Performance & Malformed-Content QA Report

- **Branch:** `feature/dev3-scraper-detection`
- **Role:** Developer 3 (Deterministic Scraping, Store Profile & Technology Detection)
- **Automated Verification Suite:** [`tests/test_d3_day26_performance_robustness.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/tests/test_d3_day26_performance_robustness.py) (`5 passed`)
- **Environment:** Python `3.15.2` (`.venv`), offline execution on `D3ExtractionPipeline` (`extract_store_data`) + `D1DatabaseMapper` (`map_extraction_result_to_db`)

---

## 1. Scope & Existing vs. New Coverage

Existing D3 tests already verified broken JSON-LD fallback/telemetry, malformed card tags (`tests/fixtures/malformed_html.html`), empty HTML `UNAVAILABLE` semantics, and invalid `base_url` rejection. Day 26 adds targeted robustness tests for previously untested stress and encoding paths without duplicating existing fixtures:

1. **Bounded Oversized HTML (`test_day26_oversized_html_runtime_and_peak_memory_bounds`):** `953,660`-character (~931 KiB) storefront page containing `200` product cards, filler catalog prose, `og:site_name`, Shopify script signal, and ~4,000-character about text (verifying `store.about_text` cap `<= 1000` characters).
2. **Deep & Wide DOM (`test_day26_deep_and_wide_dom_without_recursion_error`):** `120` nested `<div>` wrapper levels combined with `400` sibling `<span>` elements (`12,547` chars), verifying clean traversal without `RecursionError`.
3. **Multi-Page Batch Throughput (`test_day26_multipage_batch_performance_and_memory`):** `10`-page crawl bundle (`759,450` chars total) testing single-pass DOM parsing, product extraction, `Klaviyo` detection, `ExtractionCoverage.pages_seen == 10`, and `map_extraction_result_to_db()` mapping.
4. **Unicode, BOM, Replacement & Control Characters (`test_day26_encoding_bom_replacement_and_control_character_resilience`):** Leading UTF-8 BOM (`\ufeff`), `U+FFFD` replacement characters in titles/addresses, mixed Latin/CJK/symbol scripts (`"Tasse 日本語 ★"`), conflicting `<meta charset="ISO-8859-1">` inside UTF-8 `str`, NUL (`\x00`) in `<title>`, and JSON-escaped `\u0007` control character inside `product.url`.
5. **Malformed Entities, Unclosed Markup & Cross-Page Error Isolation (`test_day26_malformed_entities_unclosed_tags_and_per_page_isolation`):** Broken named/numeric entities (`&amp`, `&#99999999;`, `&#xZZZZ;`, `&madeupentity;`), unclosed attribute quotes, malformed JSON-LD (`{bad json: [1, 2,`), closed/line JS comments containing `window.Shopify`, paired with a clean page 2 (`Verified Leather Tote`) verifying page 1 corruption neither crashes extraction nor drops page 2 data.

---

## 2. Actual Measured Runtime & Memory Results

Measured directly in this environment via `time.perf_counter()` and `tracemalloc.get_traced_memory()`:

| Scenario | Input Size | Raw Runtime (`perf_counter`) | Traced Runtime (`tracemalloc` active) | Peak Traced Memory | Extraction Outcome |
|---|---|---|---|---|---|
| **Oversized HTML (200 cards)** | `953,660` chars (1 page) | `1.9451s` | `4.1077s` | `22.25 MB` | `Shopify`, `200` products (`10.99–99.99`), `about_text <= 1000` chars |
| **Deep & Wide DOM (120 levels, 400 spans)** | `12,547` chars (1 page) | `0.0443s` | N/A | `0.51 MB` | No `RecursionError`, `1` product (`$28.50`), email recovered |
| **10-Page Crawl Batch** | `759,450` chars (10 pages) | `1.0905s` | `3.1434s` | `13.70 MB` | `pages_seen=10`, `10` products, `Klaviyo` mapped |

Pytest assertions measure untraced `perf_counter()` latency separately from `tracemalloc` allocation tracking (since `tracemalloc` hooks observed `4.11s`–`16.72s` overhead on ~18k-node DOM trees under varying CPU load) and enforce conservative non-flaky ceilings (`< 15.0s` / `< 5.0s` raw elapsed, `< 100 MB` traced peak).

---

## 3. Observed Limitations & Robustness Notes

1. **String-Only Input Assumption (No Raw `bytes` Decoding in D3):** `D3ExtractionPipeline` consumes pre-decoded Python `str` fields (`rendered_html`, `visible_text`) from D2 `CrawlRecord`s. Character decoding and upstream charset recovery happen in D2 browser automation / capture serialization before D3 runs; DEV3 only verifies safe tolerance once `str` contains BOMs, `U+FFFD` replacement characters, or conflicting `<meta charset>` tags.
2. **Unescaped Control Characters Inside JSON-LD Blocks:** As confirmed during Day 26 testing, raw unescaped ASCII control characters (e.g. `\x07`) inside `<script type="application/ld+json">` trigger strict RFC 8259 `json.loads()` rejection inside `parse_json_ld_blocks()`, incrementing `coverage.parse_error_count` and yielding `EvidenceStatus.ERROR` if no DOM fallback recovers products (whereas JSON-escaped control chars like `\u0007` in URLs parse cleanly and are safely stripped by `sanitize_http_url()`).
3. **Resolved — Social Link Control-Character Filtering (`ContactSocialExtractor`):** Previously, `ContactSocialExtractor._extract_social_links()` could emit social anchor URLs containing ASCII control characters (such as `\x00`) into `result.social_links`, causing `D1DatabaseMapper.map_result()` to reject the entire store payload with `ValueError` when calling `parse_http_url(link.url)`. This defect is now fixed in `scraper_detection/extraction/contact_social_extractor.py`: `_extract_social_links()` rejects raw `href` values containing ASCII control characters (`ord(ch) < 32 or ord(ch) == 127`) and validates both resolved and canonicalized social URLs via `parse_http_url()`. Verified by `test_social_url_rejects_nul_and_ascii_control_characters` and `test_social_url_malformed_isolation_preserves_valid_and_dedups_links` in `tests/test_d3_store_contact_extractor.py`, plus `test_db_mapper_accepts_bundle_after_filtering_control_char_social_links` in `tests/test_d3_db_adapter.py`, confirming malformed social URLs are rejected independently without interrupting valid extraction or database payload mapping.
4. **Unterminated Block Comments in Inline `<script>`:** `_BLOCK_COMMENT_RE` (`/\*[\s\S]*?\*/`) in `scraper_detection/detection/_utils.py` strips closed `/* ... */` and `// ...` comments safely; malformed inline scripts containing an unterminated `/*` without a closing `*/` are not stripped as comments.
5. **Upstream Size & Timeout Ceilings (External Ownership):** Enforcing HTTP response byte ceilings, maximum page count per crawl, navigation timeouts, and upstream job deadlines belongs strictly to **DEV2 (`CrawlPolicy` / `SafeCrawler`)** and **DEV1 (`ResearchJobManager` / `URLGuard`)**. No D1/D2 upstream numeric limits are modified or assumed by DEV3; DEV3 enforces local text-cap hygiene (`store.about_text <= 1000` chars) and single-parse-per-record `BeautifulSoup` reuse (`_soups`) in `pipeline.py`.
