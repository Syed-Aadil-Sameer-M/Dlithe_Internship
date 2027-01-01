# Developer 3 — Day 15: Country & Category Evidence Rules

- **Branch:** `feature/dev3-scraper-detection`
- **Module:** `scraper_detection/extraction/store_extractor.py`
- **Test Suites:** `tests/test_d3_day15_country_category_evidence.py`, `tests/test_d3_day15_20_refinements.py`, `tests/test_d3_day11_statistics_basics.py`

---

## 1. Country Evidence Hierarchy & Confidence Values (`country_code`)

| Priority | Source / Signal | Method | Status | Confidence | Notes |
|---|---|---|---|---|---|
| 1 | JSON-LD store/organization `addressCountry` | `JSON_LD` | `Found` | `0.95` | `Product`, `ProductGroup`, `Brand`, `Offer`, and `AggregateOffer` subtrees excluded to prevent manufacturer leakage. |
| 2 | HTML Meta (`geo.country`, `og:country-name`, `business:contact_data:country_name`, `geo.region`) | `META` | `Found` | `0.90` | All matching tags are checked so conflicts are never hidden. |
| 3 | Explicit DOM `<address>`, `footer`, `[class*="contact-info"]`, `[class*="store-address"]`, `[class*="company-address"]` | `DOM` | `Found` | `0.85` | Scans **all** matching containers (`<address>` without country text never masks `footer` or `contact-info`). Duplicate ISO codes across containers collapse into a single `EvidenceRecord`. |
| 4 | Unambiguous ccTLD (`.uk`/`.co.uk`, `.de`, `.in`, `.ca`, etc.) | `URL` | `Found` | `0.70` | Generic TLDs (`.com`, `.co`, `.io`, `.store`, etc.) produce no country clue. |
| 5 | Conflicting signals or uncorroborated ambiguous domain-hack ccTLD (`.it`, `.be`, `.at`, `.es`, `.no`, `.se`) | Highest conflicting method / `URL` | `Unverified` | `0.50` | `value=None`; never silently picks one country. |
| 6 | Structured single-country currency metadata (`meta` currency tags or JSON-LD `Offer.priceCurrency` in `SINGLE_COUNTRY_CURRENCY_CLUES`) | `META` / `JSON_LD` | `Unverified` | `0.35` | `value=None`; treated strictly as a weak clue. Never overrides an explicit `Found` country across pages (`confidence < 0.50`). |
| 7 | Absent country signals | `DOM` | `Not observed` | `0.85` | Language attributes (`<html lang>`, `og:locale`, `content-language`) are never used. Accessible records with empty `rendered_html` + `visible_text` return `Unavailable`. |

### Supported DOM Location Phrases & Boundaries
- `_extract_dom_address_countries()` accepts full country names (length `> 3`) and explicit uppercase postal tokens (`USA`, `U.S.A.`, `UK`, `U.K.`, `UAE`) inside `<address>`, `footer`, `[class*="contact-info"]`, `[class*="store-address"]`, and `[class*="company-address"]` when preceded by `, ` or an explicit location phrase (`based in`, `located in`, `headquartered in`, `shipped from`, `ships from`).
- **Contract boundary:** Unstructured location phrases outside explicit address/footer/contact containers (e.g., arbitrary `<section><p>...</p></section>` prose), city/region-only strings without a country (`"Based in Seattle"`), and nationality adjectives (`"German-engineered"`) do **not** emit a confirmed country (`Not observed`).

### Currency-Only Limitations
- Only structured single-country ISO-4217 metadata (`SINGLE_COUNTRY_CURRENCY_CLUES`, e.g., `INR`, `JPY`, `GBP`, `CAD`, `AUD`) emits a weak `Unverified` clue (`0.35`, `value=None`).
- Multi-country currencies (`USD`, `EUR`, etc.) produce no country clue (`Not observed`).
- **DOM-only currency symbols (`₹`, `£`, `¥`, `$`) in product cards or body prose without structured `<meta>`/`JSON-LD` `priceCurrency` are intentionally not treated as country evidence** (`Not observed`) because display currency can reflect storefront localization or international shipping rather than legal operating country.

---

## 2. Category Evidence Hierarchy & Confidence Values (`category`)

| Priority | Source / Signal | Method | Status | Confidence | Notes |
|---|---|---|---|---|---|
| 1 | JSON-LD `Store` / subtype (`ClothingStore`, `BookStore`, etc.) or store `category`/`industry` | `JSON_LD` | `Found` | `0.95` | Multiple conflicting store categories stay `Unverified` (`0.50`). |
| 2 | Explicit `<meta name="category">`, `og:category`, `store:category` | `META` | `Found` | `0.90` | Top hierarchical segment normalized; generic noise (`"online store"`, `"shop"`, etc.) ignored. |
| 3 | Consensus across JSON-LD `Product.category` values | `JSON_LD` | `Found` | `0.80` | Disagreement across products emits `Unverified` (`0.50`). |
| 4 | Visible DOM `[itemprop="category"]`, `[data-store-category]`, `[class*="store-category"]`, `[class*="merchant-category"]`, or structured breadcrumbs | `DOM` | `Found` | `0.75` | Skips generic breadcrumb roots (`home`, `shop`, `all`, `products`, `catalog`, `collections`, etc.). Conflicts emit `Unverified` (`0.50`). |
| 5 | Corroborated `<title>`, `<meta name="description">`/`og:description`, and visible `about_text` (`>= 2` agreeing sources) | `META` / `DOM` | `Found` | `0.70` | `store_name` is stripped from all sources before keyword matching so store name alone never infers category. |
| 6 | Single uncorroborated `<title>`/`description`/`about_text` clue or cross-source disagreement | `META` / `DOM` | `Unverified` | `0.45` | `value=None`; weak clues are never promoted without corroboration. |
| 7 | No category signals | `DOM` | `Not observed` | `0.85` | Store-name-only pages yield `Not observed`. Missing capture yields `Unavailable`. |

---

## 3. `CATEGORY_KEYWORD_TAXONOMY` Review (Additions & Exclusions)

- **Added unambiguous keywords:**
  - `"shoes"` -> `footwear`
  - `"laptop"` -> `electronics` (complements existing `"laptops"`)
  - `"bookshop"` -> `books` (complements `"bookstore"`, `"books"`, `"novels"`, `"literature"`, `"paperbacks"`, `"hardcovers"`)
- **Deliberately excluded terms:**
  - Bare singular **`"book"`**: Frequently appears as an action verb on non-bookstore sites (e.g., `"Book a consultation"`, `"Book an appointment"`, `"Book your fitting"`). Including `"book"` via keyword matching creates avoidable false positives; stores selling books are covered conservatively by `"books"`, `"bookstore"`, `"bookshop"`, `"novels"`, `"literature"`, `"paperbacks"`, and `"hardcovers"`, or explicit structured schema/meta tags.

---

## 4. Test Coverage & Remaining Known Limitations

- **Dedicated Day 15 tests:**
  - `tests/test_d3_day15_country_category_evidence.py`: Covers Task 1 (`<address>` + `footer` precedence fix, contact-info, conflicts, deduplication), Task 2 (`Based in`, `Located in`, `Ships from`, ambiguous phrases), Task 3 (JSON-LD `priceCurrency`, Meta `priceCurrency`, DOM symbol limitation, explicit override, currency conflict/ambiguity), Task 4 (`<title>` only `0.45`, `about_text` alone/corroborated, `[itemprop="category"]`, `[data-store-category]`, store-name-only, structured hierarchy `0.95 > 0.90 > 0.80`, conflicts, missing), and Task 5 (`shoes`, `laptop`, `bookshop`, bare verb `book` exclusion).
  - Reinforced by existing suites in `tests/test_d3_day15_20_refinements.py`, `tests/test_d3_day11_statistics_basics.py`, and `tests/test_d3_day23_cross_store_qa.py`.
- **Remaining known limitations:**
  - Only the 13 conservative verticals in `CATEGORY_KEYWORD_TAXONOMY` can corroborate title/description text; specialized verticals outside structured JSON-LD/meta/breadcrumbs must rely on structured schema (`Product.category` / `[itemprop="category"]`) or remain conservatively `Not observed` / `Unverified`.
  - Free-body country mentions outside structured JSON-LD, meta tags, ccTLDs, and explicit `<address>`/`footer`/contact containers are intentionally excluded to avoid product-origin or blog-text false positives.
