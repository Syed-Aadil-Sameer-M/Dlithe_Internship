# Developer 3 — Technology Detection Rulebook & Extension Guide

- **Branch:** `feature/dev3-scraper-detection`
- **Owner:** Developer 3 (Deterministic Scraping, Store Profile & Technology Detection)
- **Detector Scope:** **`10`** MVP technologies, **`72`** active fingerprint rules, **`20`** canonical aliases (`DETECTOR_VERSION = "1.0"`, `RULE_VERSION = "1.0"`)
- **Usage Guarantee:** Client-side script/DOM detection proves **public integration presence only** (`active_usage_proved = False`), never active billing, campaign activity, or usage volume.

---

## 1. Detector Architecture

Technology detection runs deterministically and offline across four category-specific detector modules plus a shared normalization layer:

| Module | Technologies Covered | Rule Tuple & Count | Convenience Function |
|---|---|---|---|
| [`platform_detector.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/platform_detector.py) | `Shopify`, `WooCommerce`, `Magento` | `PLATFORM_RULES` (`26`) | `detect_ecommerce_platform()` |
| [`marketing_detector.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/marketing_detector.py) | `Klaviyo`, `Mailchimp` | `MARKETING_RULES` (`17`) | `detect_marketing_platforms()` |
| [`sms_detector.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/sms_detector.py) | `SMSBump` | `SMS_RULES` (`7`) | `detect_sms_platforms()` |
| [`review_detector.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/review_detector.py) | `Yotpo`, `Okendo`, `Stamped`, `Judge.me` | `REVIEW_RULES` (`22`) | `detect_review_apps()` |
| [`_utils.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/_utils.py) | Shared HTML/URL/JS/attr signal extraction | Shared helpers | `collect_dom_signals()`, `extract_url_match_target()`, `extract_inline_js_text()`, `is_disabled_attr_value()` |
| [`normalization.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/normalization.py) | Alias canonicalization & multi-page merge | `CANONICAL_TECHNOLOGY_ALIASES` (`20`) | `normalize_technology_name()`, `build_normalized_technology_profile()` |

Inside [`D3ExtractionPipeline`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/pipeline.py), `BeautifulSoup` parses each accessible record once (`_soups`) and passes the pre-parsed soup to all extractors and detectors. Each detector supports:
- Single HTML strings (`detect_from_html`)
- Single D2 `CrawlRecord`s (`detect_from_crawl_record`)
- Multi-record iterables (`detect_from_crawl_records`)
- Full `CrawlBundle` objects or dicts (`detect_from_crawl_bundle` / `PlatformDetector.detect_from_bundle`)

Finally, `D3ExtractionPipeline` merges raw observations from all four detectors through `build_normalized_technology_profile()`, outputting `StoreExtractionResult.detected_technologies` (`list[DetectedTechnologyRecord]`) and `StoreExtractionResult.technology_profile` (`NormalizedTechnologyProfile`).

---

## 2. Rule Dictionary Structure

Every detector stores rules in an immutable module-level tuple of frozen dataclasses:

- **`PlatformFingerprintRule`** (`platform`, `signal_type`, `indicator_name`, `pattern`, `strength`, `is_regex=False`, `method=EvidenceMethod.DOM`)
  - Supported `signal_type`: `"script_url"`, `"asset_url"`, `"meta_tag"`, `"html_attribute"`, `"html_class"`, `"inline_script"`
- **`MarketingFingerprintRule`** (`platform`, `signal_type`, `indicator_name`, `pattern`, `strength="strong"`, `is_regex=True`, `method=EvidenceMethod.URL`)
  - Supported `signal_type`: `"script_url"`, `"form_action"`, `"inline_script"`, `"dom_element"`
- **`SMSFingerprintRule` / `ReviewFingerprintRule`** (`platform`, `signal_type`, `indicator_name`, `pattern`, `strength="strong"`, `is_regex=True`, `method=EvidenceMethod.URL`)
  - Supported `signal_type`: `"script_url"`, `"dom_element"`, `"dom_attribute"`, `"inline_script"`

### Representative Rule Examples from Repository

```python
# Script host rule (MarketingDetector — Klaviyo)
MarketingFingerprintRule(
    MARKETING_KLAVIYO,
    "script_url",
    "klaviyo_onsite_script",
    r"(?:^|\.)static\.klaviyo\.com/onsite/js/klaviyo\.js",
)

# SMSBump/Yotpo host isolation (SMSDetector — SMSBump)
SMSFingerprintRule(
    SMS_SMSBUMP,
    "script_url",
    "smsbump_yotpo_script",
    r"(?:^|\.)sms-?bump\.yotpo\.com(?:/|$)",
)

# Hyphen-safe CSS token boundary (ReviewAppDetector — Stamped)
ReviewFingerprintRule(
    REVIEW_STAMPED,
    "dom_element",
    "stamped_widget_container",
    r"(?<![a-zA-Z0-9_-])stamped-(?:main-widget|reviews-widget|reviews-badge|carousel)(?![a-zA-Z0-9_-])|id=stamped-main-widget",
    method=EvidenceMethod.DOM,
)
```

---

## 3. `DETECTOR_VERSION` & `RULE_VERSION`

Every detector module defines:
```python
DETECTOR_VERSION = "1.0"
RULE_VERSION = "1.0"
```
- Exposed on each result object (`PlatformDetectionResult`, `MarketingDetectionResult`, `SMSDetectionResult`, `ReviewDetectionResult`) as `detector_version` and `rule_version`.
- Recorded on every `TechnologyObservation`, `NormalizedTechnology`, and serialized inside `NormalizedTechnologyProfile.to_dict()["detector_versions"]` / `["rule_versions"]`.
- **When to bump:** Bump `RULE_VERSION` (e.g., `"1.0"` → `"1.1"`) whenever fingerprint rules, signal weights, or host patterns change; bump `DETECTOR_VERSION` on structural scoring/schema changes.

---

## 4. Shared Matching Safeguards (`_utils.py`)

Rules **must** operate on sanitized targets produced by [`scraper_detection/detection/_utils.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/_utils.py) rather than raw `rendered_html`:

1. **`extract_url_match_target(raw_url)`:** Normalizes scheme/relative URLs to lowercase `host + path` and strips query strings (`?...`) and fragments (`#...`). Prevents false positives from tracking/redirect URLs such as `?next=cdn.shopify.com` or `?sms=smsbump.yotpo.com`.
2. **`extract_inline_js_text(soup)` / `collect_dom_signals()`:**
   - Collects external `script[src]` separately from inline JS.
   - Ignores non-executable script types (`_NON_JS_SCRIPT_TYPES`: `application/json`, `application/ld+json`, `text/x-magento-init`, `text/template`, `text/html`, `text/plain`, `importmap`, `speculationrules`).
   - Strips JS block comments (`/* ... */`) and line comments (`// ...`) so commented-out integrations never match.
3. **`is_disabled_attr_value(value)`:** Filters attributes in `data-*` inspection when their values are `"false"`, `"0"`, `"off"`, `"no"`, or `"disabled"` (e.g. `data-jdgm-installed="false"`). Note: also inspect `attr_prefixes` inside `_collect_matched_indicators()` if adding a new vendor `data-*` prefix (`SMSDetector` passes `("data-smsbump",)`; `ReviewAppDetector` passes `("data-yotpo", "data-oke", "data-stamped", "data-jdgm")`).
4. **Prose & Token Boundaries:** Detectors never run keyword searches across arbitrary `<body>` text. Use `(?:^|\.)` before hosts in `script_url`/`form_action` rules and `(?<![a-zA-Z0-9_-])...(?![a-zA-Z0-9_-])` around CSS class tokens (because standard regex `\b` breaks at hyphens such as `hand-stamped`).

---

## 5. Canonical Technology Aliases (`normalization.py`)

[`scraper_detection/detection/normalization.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/detection/normalization.py) maintains `CANONICAL_TECHNOLOGY_ALIASES` (**20** entries) and host-matching rules inside `normalize_technology_name()`:

- Enforces canonical category lock: known aliases ignore mismatched caller category overrides so aliases never split across categories (`shopify` → `("Shopify", "ecommerce")`, `stamped.io` → `("Stamped", "review")`).
- Enforces host/subdomain boundaries via `_host_matches_domain(host, domain)` and evaluates SMSBump (`smsbump`, `smsbump.com`, `smsbump.yotpo.com`, `sms-bump.yotpo.com`) **before** `yotpo.com` so SMSBump on Yotpo subdomains never resolves to `Yotpo` (`review`).
- Intentionally excludes short ambiguous aliases such as `"woo"`.
- Deduplicates identical per-page observations via `deduplicate_observations()` (and suppresses redundant `asset_url` echoes when the exact same URL matched `script_url` on that page).

---

## 6. Confidence Scoring & Evidence Statuses

### Confidence Assignment Rules
- **`PlatformDetector._compute_platform_confidence(strong, medium, weak)`:**
  - `strong >= 2` → `0.95 + min(0.03, medium * 0.01)` (up to `0.98`)
  - `strong == 1` → `0.85 + min(0.10, medium * 0.05 + weak * 0.02)` (up to `0.95`)
  - `medium >= 2` → `0.75 + min(0.15, (medium - 2) * 0.05 + weak * 0.02)` (up to `0.90`)
  - `medium == 1` → `0.55 + min(0.05, weak * 0.02)` (`UNVERIFIED`)
  - `weak >= 1` → `0.35 + min(0.10, (weak - 1) * 0.05)` (`UNVERIFIED`)
  - Promotes to `FOUND` only when `(top_conf >= 0.70 and top_info["strong"] >= 1) or top_info["medium"] >= 2`. Close ties between two competing platforms (`diff < 0.15` or multiple strong platforms) yield `EvidenceStatus.UNVERIFIED` (`confidence = 0.50`).
- **`MarketingDetector._evaluate_marketing_scores()`:**
  - Strong script + form action → `0.90` (`FOUND`)
  - Strong form action → `0.80` (`FOUND`)
  - Strong script → `0.75` (`FOUND`)
  - Medium-only DOM/inline JS → `0.60` (`UNVERIFIED`, listed in `unverified_platforms`)
  - Weak-only/other → `0.50` (`UNVERIFIED`)
  - Confirmed `detected_technologies` emission requires `status == EvidenceStatus.FOUND and conf >= 0.70`.
- **`SMSDetector` & `ReviewAppDetector`:**
  - Strong script + strong DOM/attr → `0.85` (`FOUND`)
  - Strong script → `0.75` (`FOUND`)
  - Strong DOM element/attribute → `0.75` (`FOUND`)
  - Medium-only inline JS → `0.60` (`UNVERIFIED`)
  - Weak-only class → `0.40` (`UNVERIFIED`)

### Tier Mapping & All Six `EvidenceStatus` Values
- `confidence_to_tier()` in [`scraper_detection/schemas/evidence.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/scraper_detection/schemas/evidence.py) currently maps `>= 0.80` → `"high"`, `>= 0.65` → `"medium"`, `< 0.65` → `"low"` (alignment to DEV4/DEV1 `0.85` / `0.60` cutoffs is pending formal D1/D4 approval).
- Missing/inaccessible captures follow strict precedence on multi-page bundles without usable accessible evidence: `Blocked` (`BLOCKED`) > `Unavailable` (`UNAVAILABLE`, including `Accessible` records with missing HTML/text/scripts) > `Error` (`ERROR`), with `confidence = 1.0`. Clean inspected pages without matches emit `Not observed` (`NOT_OBSERVED`), never claiming exhaustive store-wide absence.

---

## 7. Existing Frozen MVP Inventory (10 Technologies, 72 Rules)

| Category | Technology | Rule Tuple | Rule Count |
|---|---|---|---|
| `ecommerce` | **Shopify** | `PLATFORM_RULES` | `10` |
| `ecommerce` | **WooCommerce** | `PLATFORM_RULES` | `9` |
| `ecommerce` | **Magento** | `PLATFORM_RULES` | `7` |
| `marketing` | **Klaviyo** | `MARKETING_RULES` | `8` |
| `marketing` | **Mailchimp** | `MARKETING_RULES` | `9` |
| `sms` | **SMSBump** | `SMS_RULES` | `7` |
| `review` | **Yotpo** | `REVIEW_RULES` | `6` |
| `review` | **Okendo** | `REVIEW_RULES` | `5` |
| `review` | **Stamped** | `REVIEW_RULES` | `6` |
| `review` | **Judge.me** | `REVIEW_RULES` | `5` |
| **Total** | **10 Technologies** | **4 Modules** | **72 Rules** |

*(Also preserved: 20 entries in `CANONICAL_TECHNOLOGY_ALIASES`.)*

---

## 8. How to Add a New Rule or Extension Safely

### Adding a New Rule to an Existing MVP Technology
1. Locate the category module (`platform_detector.py`, `marketing_detector.py`, `sms_detector.py`, or `review_detector.py`). You do **not** need to modify unrelated extractors or parsers.
2. Choose the narrowest `signal_type`, appropriate `strength` (`"strong"` only for unambiguous vendor hosts/explicit containers/attrs; `"medium"` for inline globals/form hints; `"weak"` for generic CSS tokens), and matching `EvidenceMethod` (`URL`, `DOM`, `META`, or `REGEX`).
3. Apply `_utils.py` anchoring (`(?:^|\.)` for hosts; `(?<![a-zA-Z0-9_-])` for classes). If introducing a new `data-*` attribute rule in SMS or Review detectors, ensure its prefix is included in `collect_dom_signals(..., attr_prefixes=...)`.
4. Bump `RULE_VERSION` in the modified detector module.
5. Add tests verifying both **positive** and **negative** fixtures (see Section 9).

### Adding a New Technology (Post-v1 Only — Requires Freeze Exception/D1/D4 Review)
1. Register the new canonical constant (`PLATFORM_*`, `MARKETING_*`, `SMS_*`, or `REVIEW_*`), include it in the module's evaluation loop (e.g., `ALL_REVIEW_PLATFORMS` or marketing loop), and add fingerprint rules.
2. Add lowercase aliases and exact domain/subdomain branches to `CANONICAL_TECHNOLOGY_ALIASES` and `normalize_technology_name()` in `normalization.py`.
3. Coordinate downstream DB category/platform constraints (`stores.platform` has a strict PostgreSQL CHECK constraint `'shopify', 'woocommerce', 'magento', 'other', 'unknown'` in D1 `supabase/migrations/`; `detected_technologies.category` expects aligned category literals).

---

## 9. Positive & Negative Fixture / Test Requirements

Every rule addition or modification must add tests (e.g., in [`test_d3_day17_tech_matrix.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/tests/test_d3_day17_tech_matrix.py), [`test_d3_day13_false_positives.py`](file:///c:/Users/keert/OneDrive/Documents/GitHub/Dlithe_Internship/tests/test_d3_day13_false_positives.py), or module unit tests) covering:
1. **Positive Fixture:** Authentic `<script src>`, `<form action>`, widget class, or `data-*` attribute producing `EvidenceStatus.FOUND`, valid HTTP/HTTPS `source_url`, `active_usage_proved is False`, and canonical normalization via `normalize_technology_name()`.
2. **Prose / Comment Negative Fixture:** Vendor name in `<p>` prose, HTML comments (`<!-- ... -->`), or JS comments (`// ...`, `/* ... */`) → `NOT_OBSERVED`, `0` detections.
3. **Host Spoof & Query-Param Negative Fixture:** Lookalike host (`not-<vendor>.com`, `<vendor>.mirror.example`) and query-string mention (`https://other.example.com/a.js?ref=<vendor_host>`) → `0` detections.
4. **Disabled Attribute Negative Fixture:** Explicit falsy attribute (`data-<vendor>-enabled="false"`) → `0` detections.
5. **Cross-Category Boundary Check (where host-shared):** Confirm no cross-leakage (e.g. `SMSBump` vs `Yotpo`).

---

## 10. Known Limitations & Post-v1 Stretch Backlog

- **Known Limitations:**
  - Client-only runtime injections after D2 page capture, closed Shadow DOM elements, or image/canvas badges are not visible to deterministic HTML parsing.
  - Subdomain/self-hosted white-label proxy paths that strip vendor hostnames and DOM attributes cannot be attributed deterministically.
  - Public markers indicate presence on inspected URLs only; inactive leftover theme snippets can still emit `FOUND` (`active_usage_proved = False`).
  - `include_ecommerce_in_technologies=False` by default in `map_extraction_result_to_db()`, preserving ecommerce platform metadata on `stores.platform` / `stores.platform_evidence` unless callers opt in.
- **Post-v1 Stretch Backlog (Deferred Past Day 21 Feature Freeze):**
  - Subscriptions: `Recharge`
  - Customer Support / Helpdesk: `Gorgias`
  - Email / Marketing: `Omnisend`
  - SMS Marketing: `Attentive`, `Postscript`
  - Loyalty & Retention: `Loyalty applications` (e.g., Smile.io, LoyaltyLion, Yotpo Loyalty)
  - Scale & Enrichment: `50-store batch validation`, `Social follower-count enrichment`
