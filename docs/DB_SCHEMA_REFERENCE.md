# Store Research Tool — Database Schema Documentation

**Schema File Reference:** `store_research_tool_final_schema.sql`  
**Database Engine:** SQLite MVP (`PRAGMA foreign_keys = ON`)  
**Scope Note:** Includes `research_pages`; excludes `research_observations`  
**Owner:** Developer 1 (Backend Core & Persistence)  
**D3 Role:** Read/Contract alignment only (D3 runs in-memory on branch `feature/dev3-scraper-detection` and produces `StoreExtractionResult` + `EvidenceRecord`s for D1 persistence)

---

## 1. Overview

The active database schema consists of **8 tables**, **15 indexes**, and **1 SQL view**.  
It replaces the earlier Week 1 Supabase PostgreSQL plan (`stores`, `research_runs`, `field_evidence`, `cache_entries`) with a self-contained SQLite MVP schema enforcing strict `CHECK` constraints, `NOT NULL` guarantees, `UNIQUE` keys, `json_valid(...)` checks, and `ON DELETE CASCADE` foreign key chains.

### Entity-Relationship Diagram

```mermaid
erDiagram
    stores ||--o{ crawl_runs : "has many (store_id)"
    crawl_runs ||--o| store_profiles : "has one (crawl_id UK)"
    crawl_runs ||--o| fit_scores : "has one (crawl_id UK)"
    crawl_runs ||--o{ detected_technologies : "has many (crawl_id)"
    crawl_runs ||--o{ social_links : "has many (crawl_id)"
    crawl_runs ||--o{ reports : "has many (crawl_id)"
    crawl_runs ||--o{ research_pages : "has many (crawl_id)"
```

---

## 2. Table Specifications

### 2.1 `stores`
Core store identity and detected e-commerce platform metadata.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Surrogate key |
| `domain` | `TEXT` | `NOT NULL UNIQUE` | Canonical store domain |
| `name` | `TEXT` | Nullable | Store display name |
| `input_url` | `TEXT` | `NOT NULL` | Raw input URL |
| `category` | `TEXT` | Nullable | Store category (`store.category` in D3 Day 11) |
| `country_code` | `TEXT` | Nullable | ISO 3166-1 alpha-2 (`store.country` in D3 Day 11) |
| `platform` | `TEXT` | `NOT NULL DEFAULT 'unknown' CHECK (platform IN ('shopify','woocommerce','magento','other','unknown'))` | Lowercase normalized platform |
| `platform_confidence` | `TEXT` | `NOT NULL DEFAULT 'low' CHECK (platform_confidence IN ('high','medium','low'))` | Bucketed confidence tier |
| `platform_evidence` | `TEXT` | Nullable | Evidence summary / snippet |
| `created_at` | `TEXT` | `NOT NULL DEFAULT (datetime('now'))` | Creation UTC timestamp |
| `updated_at` | `TEXT` | `NOT NULL DEFAULT (datetime('now'))` | Update UTC timestamp |

**Index:** `idx_stores_domain` on `stores(domain)`

---

### 2.2 `crawl_runs`
Execution history and lifecycle tracking for each crawl run of a store.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Surrogate key |
| `store_id` | `INTEGER` | `NOT NULL REFERENCES stores(id) ON DELETE CASCADE` | Parent store |
| `status` | `TEXT` | `NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','success','partial','blocked','failed'))` | Run execution status |
| `pages_visited` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK (pages_visited >= 0)` | Visited page counter |
| `started_at` | `TEXT` | `NOT NULL DEFAULT (datetime('now'))` | Run start timestamp |
| `completed_at` | `TEXT` | Nullable | Run completion timestamp |
| `duration_seconds` | `INTEGER` | `CHECK (duration_seconds IS NULL OR duration_seconds >= 0)` | Elapsed duration |
| `error_message` | `TEXT` | Nullable | Failure details if any |

**Indexes:**
- `idx_crawl_store` on `crawl_runs(store_id)`
- `idx_crawl_status` on `crawl_runs(status)`
- `idx_crawl_started` on `crawl_runs(started_at DESC)`

---

### 2.3 `store_profiles`
Per-crawl extracted store commercial summary, pricing range, signup/discount signals, and contact details (1-to-1 with `crawl_runs`).

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Surrogate key |
| `crawl_id` | `INTEGER` | `NOT NULL UNIQUE REFERENCES crawl_runs(id) ON DELETE CASCADE` | 1:1 with `crawl_runs` |
| `product_count_estimate` | `INTEGER` | `CHECK (product_count_estimate IS NULL OR product_count_estimate >= 0)` | Authoritative count or sampled count |
| `price_min` | `REAL` | `CHECK (price_min IS NULL OR price_min >= 0)` | Minimum observed valid price |
| `price_max` | `REAL` | `CHECK (price_max IS NULL OR price_max >= 0)` | Maximum observed valid price |
| `price_currency` | `TEXT` | Nullable | ISO-4217 currency code when verified |
| `has_email_popup` | `TEXT` | `NOT NULL DEFAULT 'not_checked' CHECK (has_email_popup IN ('found','not_found','blocked','not_checked'))` | Email popup status |
| `has_sms_optin` | `TEXT` | `NOT NULL DEFAULT 'not_checked' CHECK (has_sms_optin IN ('found','not_found','blocked','not_checked'))` | SMS opt-in status |
| `has_discount_offer` | `TEXT` | `NOT NULL DEFAULT 'not_checked' CHECK (has_discount_offer IN ('found','not_found','blocked','not_checked'))` | Discount offer status |
| `discount_text_sample` | `TEXT` | Nullable | Extracted offer text snippet |
| `contact_email` | `TEXT` | Nullable | Primary business email |
| `contact_name` | `TEXT` | Nullable | Contact / store name |
| `contact_phone` | `TEXT` | Nullable | Primary business phone |
| `source_pages` | `TEXT` | `NOT NULL DEFAULT '[]' CHECK (json_valid(source_pages))` | Valid JSON array of page URLs |

---

### 2.4 `detected_technologies`
Marketing, SMS, review, and related third-party technologies detected during a crawl run.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Surrogate key |
| `crawl_id` | `INTEGER` | `NOT NULL REFERENCES crawl_runs(id) ON DELETE CASCADE` | Parent crawl run |
| `category` | `TEXT` | `NOT NULL` | e.g., `marketing`, `sms`, `reviews` |
| `name` | `TEXT` | `NOT NULL` | Canonical technology name (e.g., `Klaviyo`, `SMSBump`, `Yotpo`) |
| `confidence` | `TEXT` | `NOT NULL DEFAULT 'medium' CHECK (confidence IN ('high','medium','low'))` | Bucketed confidence tier |
| `evidence` | `TEXT` | `NOT NULL` | Evidence snippet / indicator summary |
| `source_url` | `TEXT` | `NOT NULL` | Page URL where evidence was observed |

**Indexes:**
- `idx_tech_crawl` on `detected_technologies(crawl_id)`
- `idx_tech_name` on `detected_technologies(name)`
- `idx_tech_category` on `detected_technologies(category)`

---

### 2.5 `social_links`
Extracted social media links associated with a crawl run.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Surrogate key |
| `crawl_id` | `INTEGER` | `NOT NULL REFERENCES crawl_runs(id) ON DELETE CASCADE` | Parent crawl run |
| `platform` | `TEXT` | `NOT NULL` | `instagram`, `facebook`, `youtube`, `twitter`, `linkedin` |
| `url` | `TEXT` | `NOT NULL` | Normalized profile URL |
| `follower_count` | `INTEGER` | `CHECK (follower_count IS NULL OR follower_count >= 0)` | Optional follower count |
| `source_url` | `TEXT` | `NOT NULL` | Page URL where link was found |

**Indexes:**
- `idx_social_crawl` on `social_links(crawl_id)`
- `idx_social_platform` on `social_links(platform)`

---

### 2.6 `fit_scores`
Explainable fit scoring produced by Developer 4 (1-to-1 with `crawl_runs`).

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Surrogate key |
| `crawl_id` | `INTEGER` | `NOT NULL UNIQUE REFERENCES crawl_runs(id) ON DELETE CASCADE` | 1:1 with `crawl_runs` |
| `total_score` | `INTEGER` | `NOT NULL CHECK (total_score BETWEEN 0 AND 100)` | Overall score (`0..100`) |
| `breakdown` | `TEXT` | `NOT NULL DEFAULT '{}' CHECK (json_valid(breakdown))` | Valid JSON scoring breakdown |
| `marketing_gap_note` | `TEXT` | Nullable | Gap explanation note |
| `formula_version` | `TEXT` | `NOT NULL DEFAULT 'v1.0'` | Scoring formula version |
| `confidence` | `TEXT` | `NOT NULL DEFAULT 'medium' CHECK (confidence IN ('high','medium','low'))` | Score confidence tier |

---

### 2.7 `reports`
Generated export report files per crawl run.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Surrogate key |
| `crawl_id` | `INTEGER` | `NOT NULL REFERENCES crawl_runs(id) ON DELETE CASCADE` | Parent crawl run |
| `format` | `TEXT` | `NOT NULL CHECK (format IN ('json','xlsx','pdf'))` | Export file format |
| `file_path` | `TEXT` | `NOT NULL` | Path to generated report |
| `generated_at` | `TEXT` | `NOT NULL DEFAULT (datetime('now'))` | Generation timestamp |

**Index:** `idx_reports_crawl` on `reports(crawl_id)`

---

### 2.8 `research_pages`
Per-URL crawl discovery, HTTP fetch status, relevance, and page metadata tracking.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Surrogate key |
| `crawl_id` | `INTEGER` | `NOT NULL REFERENCES crawl_runs(id) ON DELETE CASCADE` | Parent crawl run |
| `url` | `TEXT` | `NOT NULL` | Discovered URL (`UNIQUE (crawl_id, url)`) |
| `canonical_url` | `TEXT` | Nullable | Canonical page URL |
| `page_type` | `TEXT` | `NOT NULL DEFAULT 'unknown' CHECK (page_type IN ('home','product','collection','about','contact','policy','blog','other','unknown'))` | Page role classification |
| `title` | `TEXT` | Nullable | Page title |
| `http_status` | `INTEGER` | `CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599)` | HTTP response code |
| `content_type` | `TEXT` | Nullable | MIME content type |
| `depth` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK (depth >= 0)` | Crawl depth |
| `discovered_from_url` | `TEXT` | Nullable | Referrer URL |
| `crawl_status` | `TEXT` | `NOT NULL DEFAULT 'discovered' CHECK (crawl_status IN ('discovered','queued','visited','skipped','blocked','failed'))` | Crawl queue/fetch outcome |
| `is_relevant` | `INTEGER` | `CHECK (is_relevant IS NULL OR is_relevant IN (0,1))` | SQLite boolean flag |
| `relevance_reason` | `TEXT` | Nullable | Selection/skip rationale |
| `content_hash` | `TEXT` | Nullable | Content hash for dedup |
| `extracted_text` | `TEXT` | Nullable | Extracted visible page text |
| `discovered_at` | `TEXT` | `NOT NULL DEFAULT (datetime('now'))` | Discovery timestamp |
| `fetched_at` | `TEXT` | Nullable | Fetch timestamp |

**Table Constraint:** `UNIQUE (crawl_id, url)`  
**Indexes:**
- `idx_research_pages_crawl` on `research_pages(crawl_id)`
- `idx_research_pages_status` on `research_pages(crawl_id, crawl_status)`
- `idx_research_pages_type` on `research_pages(crawl_id, page_type)`
- `idx_research_pages_relevant` on `research_pages(crawl_id, is_relevant)`
- `idx_research_pages_canonical` on `research_pages(canonical_url)`

---

## 3. SQL View

### `visited_research_pages`
```sql
CREATE VIEW IF NOT EXISTS visited_research_pages AS
SELECT * FROM research_pages WHERE crawl_status = 'visited';
```

---

## 4. D3 Integration & Transformation Rules

Because D3 operates in memory and produces typed `StoreExtractionResult` and `EvidenceRecord` objects, D1's persistence adapter applies these normalisations when storing into the SQLite schema:

| D3 Output | Target Table.Column | Transformation / Note |
|---|---|---|
| `platform.platform` (`Shopify`, `WooCommerce`, `Magento`) | `stores.platform` | Lowercase to `'shopify' \| 'woocommerce' \| 'magento' \| 'other' \| 'unknown'` |
| Numeric confidence (`0.0..1.0`) | `stores.platform_confidence`, `detected_technologies.confidence` | Bucketed to `'high'` (`>= 0.80`), `'medium'` (`0.50..0.79`), or `'low'` (`< 0.50`) |
| `store.country` | `stores.country_code` | Direct ISO 3166-1 alpha-2 code (or `NULL` when unverified/absent) |
| `store.category` | `stores.category` | Normalized lowercase structured category (or `NULL`) |
| `statistics.authoritative_product_count` / `sample_size` | `store_profiles.product_count_estimate` | Mapped per D1 policy (authoritative count vs sampled count) |
| `statistics.price_min`, `price_max`, `price_currency` | `store_profiles.price_min`, `price_max`, `price_currency` | Populated only when currency is consistent/verified (`NULL` on mixed/missing currencies) |
| `EvidenceStatus` (`Found`, `Not observed`, `Blocked`, `Unavailable`, `Unverified`) | `store_profiles.has_email_popup`, `has_sms_optin`, `has_discount_offer` | Normalized to `'found' \| 'not_found' \| 'blocked' \| 'not_checked'` |
| `marketing`, `sms`, `reviews` detections | `detected_technologies` | One row per detected technology (`category`, `name`, bucketed `confidence`, `evidence`, `source_url`) |
| `contact_social` (`social.*`) | `social_links` | One row per observed social URL (`follower_count` remains `NULL`) |
| `products` (item-level list), `discount_code`, `about_text`, raw `EvidenceRecord`s | *No dedicated table in SQLite MVP* | Currently excluded by SQLite MVP schema (`excludes research_observations`); kept in D3 `StoreExtractionResult` / JSON API outputs |
