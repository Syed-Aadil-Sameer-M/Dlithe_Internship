# Developer 3 — Day 25: Detector Precision & False-Positive/Negative Review

- **Branch:** `feature/dev3-scraper-detection`
- **Role:** Developer 3 (Deterministic Scraping, Store Profile & Technology Detection)
- **Scope Covered Here:** Offline precision hardening and synthetic regression verification across Days 13, 17, pre-PR audit, and Day 22.
- **Honesty Disclosure:** Live commercial benchmark runs (Days 23–24) and D6 manual ground-truth labels are not yet present in the repository; therefore, **real-world precision, recall, false-positive rates, and false-negative rates are NOT reported or fabricated here.**

---

## 1. Offline vs. Real-World Verification Boundary

| Verification Layer | Current Repository Evidence | What It Proves | What Remains Unverified |
|---|---|---|---|
| **Offline Positive/Negative Fixtures & Unit Matrices** | `test_d3_day13_false_positives.py`, `test_d3_day17_tech_matrix.py`, `test_d3_pre_pr_audit_regressions.py`, `test_d3_day22_regression_suite.py`, `test_d3_day23_cross_store_qa.py`, `fp_*.html`, `positive_multi_tech_real.html` | Rules reject targeted prose, comments, lookalike hosts, disabled attributes, negative prices, and category leaks under controlled HTML inputs. | Cannot measure empirical precision/recall or discover unseen real-site noise patterns. |
| **Live External Store Benchmark (Days 23–24)** | **0** genuine commercial D2 `CrawlBundle` exports committed locally (3 scraping sandbox bundles exist only on `origin/feature/dev2-browser-automation`). | N/A | Repeated rule mistakes on live stores, false-negative rates on custom themes/CDNs, and D6 benchmark impact logging. |

---

## 2. Documented Evidence-Backed Rule Improvements (Days 13–22)

1. **Host-Boundary Matching (`normalization.py`, `*_detector.py`):**
   - Added `_host_matches_domain(host, domain)` in [`scraper_detection/detection/normalization.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/normalization.py) (`host == domain or host.endswith(f".{domain}")`) replacing loose substring checks (`"stamped.io" in host`, `"judge.me" in host`, `host.startswith("smsbump.")`) so lookalike domains (`fake-stamped.io`, `not-judge.me`, `smsbump.evil.com`) are rejected.
   - Anchored script and form-action URL regexes with `(?:^|\.)` across [`platform_detector.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/platform_detector.py), [`marketing_detector.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/marketing_detector.py), [`sms_detector.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/sms_detector.py), and [`review_detector.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/review_detector.py).
2. **`"woo"` Alias Removal (`normalization.py`):**
   - Removed short ambiguous token `"woo"` from `CANONICAL_TECHNOLOGY_ALIASES`, keeping `"woocommerce"` (`WooCommerce`, `ecommerce`) so generic mentions of `"woo"` cannot coerce into WooCommerce.
3. **Comment, Query-String, Non-JS Script, and Disabled-Attribute Stripping (`_utils.py`, `*_detector.py`):**
   - `extract_url_match_target()` strips query parameters and URL fragments before rule matching so `?next=cdn.shopify.com` or `?sms=smsbump.yotpo.com` cannot trigger detections.
   - `extract_inline_js_text()` and `collect_dom_signals()` skip `_NON_JS_SCRIPT_TYPES` (`application/json`, `application/ld+json`, `text/x-magento-init`, templates, `importmap`, etc.) and strip `/* ... */` block and `// ...` line comments.
   - `is_disabled_attr_value()` suppresses attributes explicitly marked `"false"`, `"0"`, `"off"`, `"no"`, or `"disabled"` (e.g., `data-smsbump-enabled="false"`, `data-jdgm-installed="false"`).
   - Replaced word-boundary `\b` on CSS classes with hyphen-aware boundaries `(?<![a-zA-Z0-9_-])...(?![a-zA-Z0-9_-])`, preventing tokens like `class="hand-stamped"` or `not-shopify-section` from matching.
4. **Weak-Signal `UNVERIFIED` Containment (`marketing_detector.py`, `sms_detector.py`, `review_detector.py`, `platform_detector.py`):**
   - Standalone medium indicators (`conf = 0.60`, e.g., `klaviyo.identify`, `_learnq.push`, `window.fnames`, single CSS/JS init snippet) and weak-only markers (`conf = 0.35–0.45`) emit `EvidenceStatus.UNVERIFIED` (`unverified_platforms`) rather than `FOUND`, excluding them from `detected_platforms` and confirmed `detected_technologies`.
   - `MarketingDetector` / `SMSDetector` / `ReviewAppDetector` promote to `FOUND` only when strong script, form-action, widget container, or data-attribute evidence achieves `conf >= 0.70`; `PlatformDetector` requires `>= 1` strong signal or `>= 2` medium signals without close platform conflict (`diff < 0.15` → `UNVERIFIED`).
5. **`SMSBump` / `Yotpo` Host-Boundary Isolation (`normalization.py`, `sms_detector.py`, `review_detector.py`):**
   - `smsbump.yotpo.com`, `sms-bump.yotpo.com`, `"yotpo smsbump"`, and `"smsbump by yotpo"` resolve strictly to `("SMSBump", "sms")` inside `CANONICAL_TECHNOLOGY_ALIASES` and `normalize_technology_name()` (checked before `yotpo.com`).
   - `ReviewAppDetector` restricts Yotpo `script_url` rules to `staticw2.yotpo.com` and `cdn-widgetsrepository.yotpo.com`; [`tests/fixtures/fp_smsbump_only_yotpo_boundary.html`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/tests/fixtures/fp_smsbump_only_yotpo_boundary.html) verifies `SMSBump` detects without leaking into `Yotpo` (`review`).
6. **Negative-Price Rejection (`product_extractor.py`, `dom_product_extractor.py`) & Non-Tech Hardening:**
   - Rejects negative numeric/string JSON-LD prices (`-5`, `-5.0`, `"-$5.00"`, `"$-5.00"`, `"-₹500"`, `"€-10.00"`) and negative DOM price strings rather than converting them into positive values, preserving valid zero, positive, and price-range values.
   - Additional Day 15–20 false-positive safeguards: color-swatch numeric values and script content excluded from phone extraction (`contact_social_extractor.py`), bare `"book"` excluded from category taxonomy (`store_extractor.py`), explicit discount/newsletter/SMS negations prevented from matching `FOUND` (`observation_extractor.py`), and `Okendo` `cdn-static.okendo.io` + structured attribute scoping preserved.

---

## 3. Confidence Threshold Alignment Status (Pending D1/D4 Approval)

There is an unresolved, documented threshold difference between DEV3 and DEV4/DEV1:

| Component | File | High Confidence | Medium Confidence | Low Confidence |
|---|---|---|---|---|
| **DEV3 (`confidence_to_tier`)** | [`scraper_detection/schemas/evidence.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/schemas/evidence.py#L129-L135) | `>= 0.80` | `0.65 <= c < 0.80` | `< 0.65` |
| **DEV4 (`to_confidence_bucket`, imported by D1)** | `origin/feature/dev4-evidence-scoring-ai:backend/app/analysis/evidence_validator.py` | `>= 0.85` (`HIGH_CONFIDENCE_MIN`) | `0.60 <= c < 0.85` (`MEDIUM_CONFIDENCE_MIN`) | `< 0.60` |

- **Current Practical Effect:** Existing strong-single-script (`0.75`) and form-action (`0.80`) technology detections in `MarketingDetector`, `SMSDetector`, and `ReviewAppDetector` are classified identically (`"medium"` for `0.75`) under both scales **except** at **`0.80`** (`MarketingDetector` `form_action` `0.80` → `"high"` in DEV3 vs `"medium"` in DEV4/D1). Platform weak-single-strong detections at `0.85` map to `"high"` in both.
- **No Unapproved Threshold Change Made:** Thresholds in `scraper_detection/schemas/evidence.py` were **kept unchanged** (`0.80` / `0.65`) pending explicit shared team/D1/D4 confirmation in the alignment PR.

---

## 4. Remaining Day 25 Work & Dependencies

- **Blocked on Day 23–24 Live Inputs (D2 / D6):** Prioritizing rules with repeated real-world errors requires running against live commercial store `CrawlBundle` captures (D2) and D6-maintained ground-truth labels.
- **D4 Sign-Off & D6 Benchmark Recording:** Formal sign-off from D4 on confidence tiers (`0.85`/`0.60` alignment) and precision impact entry in D6's final benchmark log.
