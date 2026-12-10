"""SQLite MVP Integration & Compatibility Tests for D3 -> D1 Database Adapter.

Loads the exact D1 SQLite MVP schema (`store_research_tool_final_schema.sql`)
into an in-memory SQLite database (`PRAGMA foreign_keys = ON`) and verifies
`D1DatabaseMapper` / `map_extraction_result_to_db` payloads against actual SQLite
types, NOT NULLs, UNIQUE constraints, CHECK constraints, json_valid(), and FKs.

Separately marks:
- Passing SQLite compatibility behaviors (`PASSED`)
- Expected contract failures caused by unresolved D1/D4 decisions (`XFAIL` with
  `EXPECTED CONTRACT FAILURE`)
- Actual adapter implementation defects (`XFAIL` with `ACTUAL ADAPTER DEFECT`)
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import pytest

from scraper_detection import (
    D1DatabasePayload,
    D1DetectedTechnologyRow,
    D1SocialLinkRow,
    D1StoreProfileRow,
    D1StoreRow,
    extract_store_data,
    map_extraction_result_to_db,
)


# Exact D1 SQLite MVP schema (`store_research_tool_final_schema.sql`)
SQLITE_FINAL_SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS stores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL UNIQUE,
    name TEXT,
    input_url TEXT NOT NULL,
    category TEXT,
    country_code TEXT,
    platform TEXT NOT NULL DEFAULT 'unknown'
        CHECK (platform IN ('shopify','woocommerce','magento','other','unknown')),
    platform_confidence TEXT NOT NULL DEFAULT 'low'
        CHECK (platform_confidence IN ('high','medium','low')),
    platform_evidence TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_stores_domain ON stores(domain);

CREATE TABLE IF NOT EXISTS crawl_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    store_id INTEGER NOT NULL REFERENCES stores(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','running','success','partial','blocked','failed')),
    pages_visited INTEGER NOT NULL DEFAULT 0 CHECK (pages_visited >= 0),
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    completed_at TEXT,
    duration_seconds INTEGER CHECK (duration_seconds IS NULL OR duration_seconds >= 0),
    error_message TEXT
);
CREATE INDEX IF NOT EXISTS idx_crawl_store ON crawl_runs(store_id);
CREATE INDEX IF NOT EXISTS idx_crawl_status ON crawl_runs(status);
CREATE INDEX IF NOT EXISTS idx_crawl_started ON crawl_runs(started_at DESC);

CREATE TABLE IF NOT EXISTS store_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    crawl_id INTEGER NOT NULL UNIQUE REFERENCES crawl_runs(id) ON DELETE CASCADE,
    product_count_estimate INTEGER CHECK (product_count_estimate IS NULL OR product_count_estimate >= 0),
    price_min REAL CHECK (price_min IS NULL OR price_min >= 0),
    price_max REAL CHECK (price_max IS NULL OR price_max >= 0),
    price_currency TEXT,
    has_email_popup TEXT NOT NULL DEFAULT 'not_checked'
        CHECK (has_email_popup IN ('found','not_found','blocked','not_checked')),
    has_sms_optin TEXT NOT NULL DEFAULT 'not_checked'
        CHECK (has_sms_optin IN ('found','not_found','blocked','not_checked')),
    has_discount_offer TEXT NOT NULL DEFAULT 'not_checked'
        CHECK (has_discount_offer IN ('found','not_found','blocked','not_checked')),
    discount_text_sample TEXT,
    contact_email TEXT,
    contact_name TEXT,
    contact_phone TEXT,
    source_pages TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(source_pages))
);

CREATE TABLE IF NOT EXISTS detected_technologies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    crawl_id INTEGER NOT NULL REFERENCES crawl_runs(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    confidence TEXT NOT NULL DEFAULT 'medium'
        CHECK (confidence IN ('high','medium','low')),
    evidence TEXT NOT NULL,
    source_url TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tech_crawl ON detected_technologies(crawl_id);
CREATE INDEX IF NOT EXISTS idx_tech_name ON detected_technologies(name);
CREATE INDEX IF NOT EXISTS idx_tech_category ON detected_technologies(category);

CREATE TABLE IF NOT EXISTS social_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    crawl_id INTEGER NOT NULL REFERENCES crawl_runs(id) ON DELETE CASCADE,
    platform TEXT NOT NULL,
    url TEXT NOT NULL,
    follower_count INTEGER CHECK (follower_count IS NULL OR follower_count >= 0),
    source_url TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_social_crawl ON social_links(crawl_id);
CREATE INDEX IF NOT EXISTS idx_social_platform ON social_links(platform);

CREATE TABLE IF NOT EXISTS fit_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    crawl_id INTEGER NOT NULL UNIQUE REFERENCES crawl_runs(id) ON DELETE CASCADE,
    total_score INTEGER NOT NULL CHECK (total_score BETWEEN 0 AND 100),
    breakdown TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(breakdown)),
    marketing_gap_note TEXT,
    formula_version TEXT NOT NULL DEFAULT 'v1.0',
    confidence TEXT NOT NULL DEFAULT 'medium'
        CHECK (confidence IN ('high','medium','low'))
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    crawl_id INTEGER NOT NULL REFERENCES crawl_runs(id) ON DELETE CASCADE,
    format TEXT NOT NULL CHECK (format IN ('json','xlsx','pdf')),
    file_path TEXT NOT NULL,
    generated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_reports_crawl ON reports(crawl_id);

CREATE TABLE IF NOT EXISTS research_pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    crawl_id INTEGER NOT NULL REFERENCES crawl_runs(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    canonical_url TEXT,
    page_type TEXT NOT NULL DEFAULT 'unknown'
        CHECK (page_type IN ('home','product','collection','about','contact','policy','blog','other','unknown')),
    title TEXT,
    http_status INTEGER CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599),
    content_type TEXT,
    depth INTEGER NOT NULL DEFAULT 0 CHECK (depth >= 0),
    discovered_from_url TEXT,
    crawl_status TEXT NOT NULL DEFAULT 'discovered'
        CHECK (crawl_status IN ('discovered','queued','visited','skipped','blocked','failed')),
    is_relevant INTEGER CHECK (is_relevant IS NULL OR is_relevant IN (0,1)),
    relevance_reason TEXT,
    content_hash TEXT,
    extracted_text TEXT,
    discovered_at TEXT NOT NULL DEFAULT (datetime('now')),
    fetched_at TEXT,
    UNIQUE (crawl_id, url)
);
CREATE INDEX IF NOT EXISTS idx_research_pages_crawl ON research_pages(crawl_id);
CREATE INDEX IF NOT EXISTS idx_research_pages_status ON research_pages(crawl_id, crawl_status);
CREATE INDEX IF NOT EXISTS idx_research_pages_type ON research_pages(crawl_id, page_type);
CREATE INDEX IF NOT EXISTS idx_research_pages_relevant ON research_pages(crawl_id, is_relevant);
CREATE INDEX IF NOT EXISTS idx_research_pages_canonical ON research_pages(canonical_url);

CREATE VIEW IF NOT EXISTS visited_research_pages AS
SELECT * FROM research_pages WHERE crawl_status = 'visited';
"""


class AccessState(str, Enum):
    ACCESSIBLE = "Accessible"
    BLOCKED = "Blocked"
    UNAVAILABLE = "Unavailable"
    ERROR = "Error"


class PageType(str, Enum):
    HOMEPAGE = "homepage"
    COLLECTION = "collection"
    PRODUCT = "product"
    ABOUT = "about"
    CONTACT = "contact"
    OTHER = "other"


class TriState(str, Enum):
    OBSERVED = "observed"
    NOT_OBSERVED = "not_observed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ObservationMetadata:
    newsletter_form: TriState = TriState.NOT_OBSERVED
    email_input: TriState = TriState.NOT_OBSERVED
    phone_input: TriState = TriState.NOT_OBSERVED
    promotional_popup: TriState = TriState.NOT_OBSERVED
    dialog_modal: TriState = TriState.NOT_OBSERVED
    cookie_banner: TriState = TriState.NOT_OBSERVED
    observed_form_actions: list[str] = field(default_factory=list)
    observed_input_labels: list[str] = field(default_factory=list)
    extra_signals: dict = field(default_factory=dict)


@dataclass(frozen=True)
class CrawlRecord:
    canonical_url: str
    source_url: str
    page_type: PageType
    access_state: AccessState
    fetch_timestamp: str = "2026-12-03T10:00:00Z"
    rendered_html: str = ""
    visible_text: str = ""
    script_urls: list[str] = field(default_factory=list)
    observation_metadata: ObservationMetadata = field(default_factory=ObservationMetadata)


@dataclass(frozen=True)
class CrawlBundle:
    base_url: str
    records: list[CrawlRecord] = field(default_factory=list)


FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _read_fixture(relative_path: str) -> str:
    return (FIXTURES_DIR / relative_path).read_text(encoding="utf-8")


@pytest.fixture
def sqlite_conn() -> sqlite3.Connection:
    """Create a fresh in-memory SQLite database loaded with D1's final schema."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SQLITE_FINAL_SCHEMA_SQL)
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
    finally:
        conn.close()


def _insert_store_row(conn: sqlite3.Connection, store: D1StoreRow) -> int:
    cur = conn.execute(
        """
        INSERT INTO stores (
            domain, name, input_url, category, country_code,
            platform, platform_confidence, platform_evidence
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            store.domain,
            store.name,
            store.input_url,
            store.category,
            store.country_code,
            store.platform,
            store.platform_confidence,
            store.platform_evidence,
        ),
    )
    return int(cur.lastrowid)


def _insert_crawl_run(
    conn: sqlite3.Connection,
    store_id: int,
    *,
    status: str = "success",
    pages_visited: int = 1,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO crawl_runs (store_id, status, pages_visited)
        VALUES (?, ?, ?)
        """,
        (store_id, status, pages_visited),
    )
    return int(cur.lastrowid)


def _insert_store_profile(
    conn: sqlite3.Connection,
    crawl_id: int,
    profile: D1StoreProfileRow,
    *,
    serialize_source_pages: bool = True,
) -> int:
    source_pages_val = (
        json.dumps(profile.source_pages)
        if serialize_source_pages
        else profile.source_pages
    )
    cur = conn.execute(
        """
        INSERT INTO store_profiles (
            crawl_id, product_count_estimate, price_min, price_max, price_currency,
            has_email_popup, has_sms_optin, has_discount_offer, discount_text_sample,
            contact_email, contact_name, contact_phone, source_pages
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            crawl_id,
            profile.product_count_estimate,
            profile.price_min,
            profile.price_max,
            profile.price_currency,
            profile.has_email_popup,
            profile.has_sms_optin,
            profile.has_discount_offer,
            profile.discount_text_sample,
            profile.contact_email,
            profile.contact_name,
            profile.contact_phone,
            source_pages_val,
        ),
    )
    return int(cur.lastrowid)


def _insert_technologies(
    conn: sqlite3.Connection,
    crawl_id: int,
    rows: list[D1DetectedTechnologyRow],
) -> None:
    conn.executemany(
        """
        INSERT INTO detected_technologies (crawl_id, category, name, confidence, evidence, source_url)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (crawl_id, r.category, r.name, r.confidence, r.evidence, r.source_url)
            for r in rows
        ],
    )


def _insert_social_links(
    conn: sqlite3.Connection,
    crawl_id: int,
    rows: list[D1SocialLinkRow],
) -> None:
    conn.executemany(
        """
        INSERT INTO social_links (crawl_id, platform, url, follower_count, source_url)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (crawl_id, r.platform, r.url, r.follower_count, r.source_url)
            for r in rows
        ],
    )


def _build_realistic_shopify_bundle() -> CrawlBundle:
    home_html = """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Verdant Home</title>
        <meta name="shopify-digital-wallet" content="/123/digital_wallets/dialog">
        <script src="https://cdn.shopify.com/s/files/1/0001/theme.js"></script>
        <script src="https://static.klaviyo.com/onsite/js/klaviyo.js"></script>
        <script src="https://cdn.smsbump.com/shopify/smsbump.js"></script>
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "HomeGoodsStore",
            "name": "Verdant Home",
            "address": {"@type": "PostalAddress", "addressCountry": "US"}
        }
        </script>
    </head>
    <body class="shopify-section">
        <div class="klaviyo-form-123">
            <form action="https://manage.kmail-lists.com/subscriptions/subscribe" method="POST">
                <input type="email" name="email" />
            </form>
        </div>
        <footer>
            <a href="https://www.instagram.com/verdanthome/">Instagram</a>
            <a href="https://www.facebook.com/verdanthome">Facebook</a>
        </footer>
    </body>
    </html>
    """
    collection_html = """
    <html>
    <head>
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "All Home Goods",
            "numberOfItems": 42
        }
        </script>
    </head>
    <body>
        <div class="product-card">
            <h3 class="product-title">Ceramic Planter</h3>
            <a href="/products/ceramic-planter">View</a>
            <span class="price">$29.00</span>
        </div>
        <div class="product-card">
            <h3 class="product-title">Linen Throw</h3>
            <a href="/products/linen-throw">View</a>
            <span class="price">$85.00</span>
        </div>
    </body>
    </html>
    """
    contact_html = """
    <html>
    <head>
        <script src="https://cdn.judge.me/shopify_v2.js"></script>
    </head>
    <body>
        <div class="contact-details">
            <p>Contact Person: Maya Lin</p>
            <p>Email: <a href="mailto:hello@verdanthome.com">hello@verdanthome.com</a></p>
            <p>Phone: <a href="tel:+18005550177">+1 800 555 0177</a></p>
        </div>
        <div class="jdgm-widget jdgm-rev-widg" data-jdgm-installed="true"></div>
    </body>
    </html>
    """
    return CrawlBundle(
        base_url="https://verdanthome.com",
        records=[
            CrawlRecord(
                canonical_url="https://verdanthome.com/",
                source_url="https://verdanthome.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=home_html,
                observation_metadata=ObservationMetadata(
                    newsletter_form=TriState.OBSERVED,
                    email_input=TriState.OBSERVED,
                    phone_input=TriState.OBSERVED,
                    promotional_popup=TriState.OBSERVED,
                    observed_input_labels=[
                        "Get 15% off your first order",
                        "VIP SMS updates",
                    ],
                ),
            ),
            CrawlRecord(
                canonical_url="https://verdanthome.com/collections/all",
                source_url="https://verdanthome.com/collections/all",
                page_type=PageType.COLLECTION,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=collection_html,
            ),
            CrawlRecord(
                canonical_url="https://verdanthome.com/pages/contact",
                source_url="https://verdanthome.com/pages/contact",
                page_type=PageType.CONTACT,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=contact_html,
            ),
        ],
    )


# ============================================================================
# 1. Full Realistic Payload Insertion (when statuses are 'found' or 'blocked')
# ============================================================================

def test_realistic_payload_inserts_into_all_applicable_sqlite_tables(sqlite_conn):
    """Verify D1StoreRow, D1StoreProfileRow, technologies, and social links insert cleanly."""
    bundle = _build_realistic_shopify_bundle()
    payload: D1DatabasePayload = map_extraction_result_to_db(
        extract_store_data(bundle),
        crawl_bundle=bundle,
    )

    store_id = _insert_store_row(sqlite_conn, payload.stores)
    crawl_id = _insert_crawl_run(sqlite_conn, store_id, status="success", pages_visited=3)
    _insert_store_profile(sqlite_conn, crawl_id, payload.store_profiles, serialize_source_pages=True)
    _insert_technologies(sqlite_conn, crawl_id, payload.detected_technologies)
    _insert_social_links(sqlite_conn, crawl_id, payload.social_links)

    store_row = sqlite_conn.execute("SELECT * FROM stores WHERE id = ?", (store_id,)).fetchone()
    assert store_row["domain"] == "verdanthome.com"
    assert store_row["name"] == "Verdant Home"
    assert store_row["country_code"] == "US"
    assert store_row["category"] == "home & furniture"
    assert store_row["platform"] == "shopify"
    assert store_row["platform_confidence"] == "high"
    assert "shopify" in store_row["platform_evidence"].lower()

    profile_row = sqlite_conn.execute("SELECT * FROM store_profiles WHERE crawl_id = ?", (crawl_id,)).fetchone()
    assert profile_row["product_count_estimate"] == 42
    assert profile_row["price_min"] == 29.0
    assert profile_row["price_max"] == 85.0
    assert profile_row["price_currency"] == "USD"
    assert profile_row["has_email_popup"] == "found"
    assert profile_row["has_sms_optin"] == "found"
    assert profile_row["has_discount_offer"] == "found"
    assert profile_row["discount_text_sample"] == "Get 15% off your first order"
    assert profile_row["contact_email"] == "hello@verdanthome.com"
    assert profile_row["contact_name"] == "Maya Lin"
    assert profile_row["contact_phone"] == "+18005550177"
    assert json.loads(profile_row["source_pages"]) == [
        "https://verdanthome.com/",
        "https://verdanthome.com/collections/all",
        "https://verdanthome.com/pages/contact",
    ]

    tech_rows = sqlite_conn.execute(
        "SELECT category, name, confidence, evidence, source_url FROM detected_technologies WHERE crawl_id = ?",
        (crawl_id,),
    ).fetchall()
    assert {(r["category"], r["name"]) for r in tech_rows} == {
        ("marketing", "Klaviyo"),
        ("sms", "SMSBump"),
        ("review", "Judge.me"),
    }

    social_rows = sqlite_conn.execute(
        "SELECT platform, url, follower_count, source_url FROM social_links WHERE crawl_id = ?",
        (crawl_id,),
    ).fetchall()
    assert {r["platform"] for r in social_rows} == {"instagram", "facebook"}
    assert all(r["follower_count"] is None for r in social_rows)


def test_reference_fixtures_insert_stores_technologies_and_social_links(sqlite_conn):
    """Verify Shopify, WooCommerce, and Magento reference stores insert into stores & social_links."""
    bundles = [
        CrawlBundle(
            base_url="https://aurora-atelier.com",
            records=[
                CrawlRecord(
                    canonical_url="https://aurora-atelier.com/",
                    source_url="https://aurora-atelier.com/",
                    page_type=PageType.HOMEPAGE,
                    access_state=AccessState.ACCESSIBLE,
                    rendered_html=_read_fixture("reference_shopify/home.html"),
                    script_urls=["https://cdn.shopify.com/s/files/1/0123/4567/t/1/assets/theme.js?v=987"],
                ),
                CrawlRecord(
                    canonical_url="https://aurora-atelier.com/pages/about",
                    source_url="https://aurora-atelier.com/pages/about",
                    page_type=PageType.ABOUT,
                    access_state=AccessState.ACCESSIBLE,
                    rendered_html=_read_fixture("reference_shopify/about.html"),
                ),
            ],
        ),
        CrawlBundle(
            base_url="https://spicewoodorganics.in",
            records=[
                CrawlRecord(
                    canonical_url="https://spicewoodorganics.in/",
                    source_url="https://spicewoodorganics.in/",
                    page_type=PageType.HOMEPAGE,
                    access_state=AccessState.ACCESSIBLE,
                    rendered_html=_read_fixture("reference_woocommerce/home.html"),
                    script_urls=["https://spicewoodorganics.in/wp-content/plugins/woocommerce/assets/js/frontend/woocommerce.min.js"],
                ),
                CrawlRecord(
                    canonical_url="https://spicewoodorganics.in/contact/",
                    source_url="https://spicewoodorganics.in/contact/",
                    page_type=PageType.CONTACT,
                    access_state=AccessState.ACCESSIBLE,
                    rendered_html=_read_fixture("reference_woocommerce/contact.html"),
                ),
            ],
        ),
        CrawlBundle(
            base_url="https://lumina-hardware.com",
            records=[
                CrawlRecord(
                    canonical_url="https://lumina-hardware.com/",
                    source_url="https://lumina-hardware.com/",
                    page_type=PageType.HOMEPAGE,
                    access_state=AccessState.ACCESSIBLE,
                    rendered_html=_read_fixture("reference_magento/home.html"),
                    script_urls=["https://lumina-hardware.com/static/version1680000000/frontend/Magento/luma/en_US/mage/calendar.js"],
                ),
            ],
        ),
    ]

    expected_platforms = ["shopify", "woocommerce", "magento"]
    for bundle, expected_plat in zip(bundles, expected_platforms):
        payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)
        store_id = _insert_store_row(sqlite_conn, payload.stores)
        crawl_id = _insert_crawl_run(sqlite_conn, store_id, status="success", pages_visited=len(bundle.records))
        _insert_technologies(sqlite_conn, crawl_id, payload.detected_technologies)
        _insert_social_links(sqlite_conn, crawl_id, payload.social_links)

        row = sqlite_conn.execute("SELECT platform, platform_confidence FROM stores WHERE id = ?", (store_id,)).fetchone()
        assert row["platform"] == expected_plat
        assert row["platform_confidence"] == "high"


# ============================================================================
# 2. Status Constraint Verification (Valid vs Unresolved Contract Failures)
# ============================================================================

@pytest.mark.parametrize("allowed_status", ["found", "not_found", "blocked", "not_checked"])
def test_sqlite_accepts_currently_allowed_status_values(sqlite_conn, allowed_status):
    """Verify the 4 status values defined in SQLite MVP CHECK constraints insert cleanly."""
    store_id = _insert_store_row(
        sqlite_conn,
        D1StoreRow(
            domain=f"{allowed_status}.example.com",
            input_url=f"https://{allowed_status}.example.com",
            name=None,
            category=None,
            country_code=None,
            platform="unknown",
            platform_confidence="low",
            platform_evidence=None,
        ),
    )
    crawl_id = _insert_crawl_run(sqlite_conn, store_id, status="success")
    profile = D1StoreProfileRow(
        product_count_estimate=None,
        price_min=None,
        price_max=None,
        price_currency=None,
        has_email_popup=allowed_status,
        has_sms_optin=allowed_status,
        has_discount_offer=allowed_status,
        discount_text_sample=None,
        contact_email=None,
        contact_name=None,
        contact_phone=None,
        source_pages=[],
    )
    _insert_store_profile(sqlite_conn, crawl_id, profile, serialize_source_pages=True)
    row = sqlite_conn.execute("SELECT has_email_popup FROM store_profiles WHERE crawl_id = ?", (crawl_id,)).fetchone()
    assert row["has_email_popup"] == allowed_status


def test_blocked_bundle_from_adapter_inserts_into_sqlite(sqlite_conn):
    """Verify a D3 Blocked bundle maps to 'blocked' and satisfies SQLite store_profiles CHECK."""
    bundle = CrawlBundle(
        base_url="https://blocked-store.example",
        records=[
            CrawlRecord(
                canonical_url="https://blocked-store.example/",
                source_url="https://blocked-store.example/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.BLOCKED,
            )
        ],
    )
    payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)
    store_id = _insert_store_row(sqlite_conn, payload.stores)
    crawl_id = _insert_crawl_run(sqlite_conn, store_id, status="blocked", pages_visited=0)
    _insert_store_profile(sqlite_conn, crawl_id, payload.store_profiles, serialize_source_pages=True)

    row = sqlite_conn.execute("SELECT * FROM store_profiles WHERE crawl_id = ?", (crawl_id,)).fetchone()
    assert row["has_email_popup"] == "blocked"
    assert row["has_sms_optin"] == "blocked"
    assert row["has_discount_offer"] == "blocked"
    assert row["product_count_estimate"] is None
    assert json.loads(row["source_pages"]) == []


@pytest.mark.parametrize(
    "bundle_kind,expected_status",
    [
        ("accessible_clean", "not_observed"),
        ("accessible_unverified", "unverified"),
        ("unavailable_page", "unavailable"),
        ("error_page", "error"),
    ],
)
@pytest.mark.xfail(
    strict=True,
    raises=sqlite3.IntegrityError,
    reason=(
        "EXPECTED CONTRACT FAILURE (Unresolved D1/D4 decision): SQLite MVP store_profiles "
        "CHECK restricts statuses to ('found','not_found','blocked','not_checked'), while D3 "
        "adapter preserves all 6 canonical statuses ('not_observed','unverified','unavailable','error')."
    ),
)
def test_unresolved_d3_statuses_fail_current_sqlite_check_constraints(
    sqlite_conn, bundle_kind, expected_status
):
    """Demonstrate that 4 of 6 D3 statuses fail SQLite MVP CHECK until D1/D4 resolve status mapping."""
    if bundle_kind == "accessible_clean":
        record = CrawlRecord(
            canonical_url="https://clean.example/",
            source_url="https://clean.example/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ACCESSIBLE,
            rendered_html="<html><body><p>Hello</p></body></html>",
        )
    elif bundle_kind == "accessible_unverified":
        record = CrawlRecord(
            canonical_url="https://unverified.example/",
            source_url="https://unverified.example/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ACCESSIBLE,
            rendered_html="<html><body><p>Hello</p></body></html>",
            observation_metadata=ObservationMetadata(
                email_input=TriState.OBSERVED,
                phone_input=TriState.OBSERVED,
                promotional_popup=TriState.OBSERVED,
                observed_input_labels=["Email", "Phone"],
            ),
        )
    elif bundle_kind == "unavailable_page":
        record = CrawlRecord(
            canonical_url="https://unavailable.example/",
            source_url="https://unavailable.example/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.UNAVAILABLE,
        )
    else:
        record = CrawlRecord(
            canonical_url="https://error.example/",
            source_url="https://error.example/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ERROR,
        )

    bundle = CrawlBundle(base_url=record.source_url, records=[record])
    payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)
    assert payload.store_profiles.has_email_popup == expected_status

    store_id = _insert_store_row(sqlite_conn, payload.stores)
    crawl_id = _insert_crawl_run(sqlite_conn, store_id, status="success")
    _insert_store_profile(sqlite_conn, crawl_id, payload.store_profiles, serialize_source_pages=True)


# ============================================================================
# 3. source_pages JSON Serialization & Adapter Defect Verification
# ============================================================================

def test_source_pages_json_dumps_passes_json_valid_and_invalid_json_fails(sqlite_conn):
    """Verify json.dumps(source_pages) satisfies CHECK(json_valid(source_pages)) and bad JSON fails."""
    bundle = _build_realistic_shopify_bundle()
    payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)

    store_id = _insert_store_row(sqlite_conn, payload.stores)
    crawl_id = _insert_crawl_run(sqlite_conn, store_id, status="success", pages_visited=3)
    _insert_store_profile(sqlite_conn, crawl_id, payload.store_profiles, serialize_source_pages=True)

    stored = sqlite_conn.execute(
        "SELECT json_valid(source_pages) AS valid, source_pages FROM store_profiles WHERE crawl_id = ?",
        (crawl_id,),
    ).fetchone()
    assert stored["valid"] == 1
    assert json.loads(stored["source_pages"]) == payload.store_profiles.source_pages

    # Verify SQLite rejects malformed JSON strings
    crawl_id_2 = _insert_crawl_run(sqlite_conn, store_id, status="success")
    with pytest.raises(sqlite3.IntegrityError):
        sqlite_conn.execute(
            """
            INSERT INTO store_profiles (
                crawl_id, has_email_popup, has_sms_optin, has_discount_offer, source_pages
            )
            VALUES (?, 'found', 'found', 'found', ?)
            """,
            (crawl_id_2, "{not-valid-json"),
        )


@pytest.mark.xfail(
    strict=True,
    raises=sqlite3.ProgrammingError,
    reason=(
        "ACTUAL ADAPTER DEFECT: D1StoreProfileRow.source_pages and to_dict()['source_pages'] "
        "return a Python list instead of JSON TEXT, so direct sqlite3 binding without caller "
        "json.dumps() raises ProgrammingError."
    ),
)
def test_raw_adapter_source_pages_list_fails_direct_sqlite_binding(sqlite_conn):
    """Demonstrate direct insertion of D1StoreProfileRow.source_pages without json.dumps fails."""
    bundle = _build_realistic_shopify_bundle()
    payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)

    store_id = _insert_store_row(sqlite_conn, payload.stores)
    crawl_id = _insert_crawl_run(sqlite_conn, store_id, status="success")
    _insert_store_profile(sqlite_conn, crawl_id, payload.store_profiles, serialize_source_pages=False)


# ============================================================================
# 4. Missing Values, Numeric Bounds, Duplicate & Empty Domains
# ============================================================================

def test_missing_product_counts_prices_and_contacts_preserved_as_null(sqlite_conn):
    """Verify missing numeric and contact fields insert as SQL NULL and negative bounds fail."""
    bundle = CrawlBundle(
        base_url="https://minimal-blocked.example",
        records=[
            CrawlRecord(
                canonical_url="https://minimal-blocked.example/",
                source_url="https://minimal-blocked.example/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.BLOCKED,
            )
        ],
    )
    payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)
    store_id = _insert_store_row(sqlite_conn, payload.stores)
    crawl_id = _insert_crawl_run(sqlite_conn, store_id, status="blocked", pages_visited=0)
    _insert_store_profile(sqlite_conn, crawl_id, payload.store_profiles, serialize_source_pages=True)

    store_row = sqlite_conn.execute("SELECT * FROM stores WHERE id = ?", (store_id,)).fetchone()
    assert store_row["name"] is None
    assert store_row["category"] is None
    assert store_row["country_code"] is None
    assert store_row["platform"] == "unknown"
    assert store_row["platform_confidence"] == "low"
    assert store_row["platform_evidence"] is None

    profile_row = sqlite_conn.execute("SELECT * FROM store_profiles WHERE crawl_id = ?", (crawl_id,)).fetchone()
    assert profile_row["product_count_estimate"] is None
    assert profile_row["price_min"] is None
    assert profile_row["price_max"] is None
    assert profile_row["price_currency"] is None
    assert profile_row["discount_text_sample"] is None
    assert profile_row["contact_email"] is None
    assert profile_row["contact_name"] is None
    assert profile_row["contact_phone"] is None

    # Verify negative bounds are blocked by SQLite CHECK constraints
    crawl_id_neg = _insert_crawl_run(sqlite_conn, store_id, status="success")
    with pytest.raises(sqlite3.IntegrityError):
        sqlite_conn.execute(
            """
            INSERT INTO store_profiles (
                crawl_id, product_count_estimate, has_email_popup, has_sms_optin, has_discount_offer
            )
            VALUES (?, -1, 'found', 'found', 'found')
            """,
            (crawl_id_neg,),
        )


def test_duplicate_domain_rejected_by_sqlite_unique_constraint(sqlite_conn):
    """Verify stores.domain UNIQUE constraint rejects duplicate domain inserts."""
    bundle = _build_realistic_shopify_bundle()
    payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)

    _insert_store_row(sqlite_conn, payload.stores)
    with pytest.raises(sqlite3.IntegrityError):
        _insert_store_row(sqlite_conn, payload.stores)


def test_empty_domain_from_empty_base_url_is_rejected_before_sqlite(sqlite_conn):
    """Verify empty base_url is rejected by D1DatabaseMapper before any SQLite insert."""
    b1 = CrawlBundle(base_url="", records=[])
    with pytest.raises(ValueError, match="base_url"):
        map_extraction_result_to_db(extract_store_data(b1), crawl_bundle=b1)
    assert sqlite_conn.execute("SELECT COUNT(*) FROM stores").fetchone()[0] == 0


# ============================================================================
# 5. Technology Records & Foreign-Key / Cascade Integrity
# ============================================================================

def test_technology_records_satisfy_all_sqlite_constraints_and_fk(sqlite_conn):
    """Verify marketing, SMS, and review technology records satisfy SQLite CHECK & FK rules."""
    html = """
    <html>
      <head>
        <script src="https://static.klaviyo.com/onsite/js/klaviyo.js"></script>
        <script src="https://downloads.mailchimp.com/js/signup-forms/popup/embed.js"></script>
        <script src="https://cdn.smsbump.com/shopify/smsbump.js"></script>
        <script src="https://staticw2.yotpo.com/abc/widget.js"></script>
        <script src="https://cdn.okendo.io/reviews.js"></script>
        <script src="https://cdn1.stamped.io/files/widget.min.js"></script>
        <script src="https://cdn.judge.me/shopify_v2.js"></script>
      </head>
      <body>
        <div class="yotpo-main-widget" data-yotpo-product-id="123"></div>
        <div class="okeReviews" data-oke-widget="true"></div>
        <div class="stamped-main-widget" data-stamped-widget="true"></div>
        <div class="jdgm-widget" data-jdgm-installed="true"></div>
      </body>
    </html>
    """
    bundle = CrawlBundle(
        base_url="https://multi-tech-store.com",
        records=[
            CrawlRecord(
                canonical_url="https://multi-tech-store.com/",
                source_url="https://multi-tech-store.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=html,
            )
        ],
    )
    payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)

    store_id = _insert_store_row(sqlite_conn, payload.stores)
    crawl_id = _insert_crawl_run(sqlite_conn, store_id, status="success")
    _insert_technologies(sqlite_conn, crawl_id, payload.detected_technologies)

    rows = sqlite_conn.execute(
        "SELECT category, name, confidence, evidence, source_url FROM detected_technologies WHERE crawl_id = ?",
        (crawl_id,),
    ).fetchall()
    assert {(r["category"], r["name"]) for r in rows} == {
        ("marketing", "Klaviyo"),
        ("marketing", "Mailchimp"),
        ("sms", "SMSBump"),
        ("review", "Yotpo"),
        ("review", "Okendo"),
        ("review", "Stamped"),
        ("review", "Judge.me"),
    }
    for r in rows:
        assert r["confidence"] in ("high", "medium", "low")
        assert len(r["evidence"]) > 0
        assert r["source_url"] == "https://multi-tech-store.com/"

    # Invalid confidence tier rejected
    with pytest.raises(sqlite3.IntegrityError):
        sqlite_conn.execute(
            """
            INSERT INTO detected_technologies (crawl_id, category, name, confidence, evidence, source_url)
            VALUES (?, 'marketing', 'Klaviyo', 'very_high', 'script_url', 'https://multi-tech-store.com/')
            """,
            (crawl_id,),
        )


def test_foreign_keys_reject_orphans_and_cascade_on_store_delete(sqlite_conn):
    """Verify PRAGMA foreign_keys = ON rejects missing crawl_id and cascades deletes."""
    # Orphan insert into store_profiles / detected_technologies / social_links must fail
    with pytest.raises(sqlite3.IntegrityError):
        sqlite_conn.execute(
            """
            INSERT INTO store_profiles (crawl_id, has_email_popup, has_sms_optin, has_discount_offer)
            VALUES (9999, 'found', 'found', 'found')
            """
        )
    with pytest.raises(sqlite3.IntegrityError):
        sqlite_conn.execute(
            """
            INSERT INTO detected_technologies (crawl_id, category, name, confidence, evidence, source_url)
            VALUES (9999, 'marketing', 'Klaviyo', 'high', 'script', 'https://a.com/')
            """
        )
    with pytest.raises(sqlite3.IntegrityError):
        sqlite_conn.execute(
            """
            INSERT INTO social_links (crawl_id, platform, url, follower_count, source_url)
            VALUES (9999, 'instagram', 'https://instagram.com/a', NULL, 'https://a.com/')
            """
        )

    # Full parent -> child insertion followed by DELETE CASCADE
    bundle = _build_realistic_shopify_bundle()
    payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)
    store_id = _insert_store_row(sqlite_conn, payload.stores)
    crawl_id = _insert_crawl_run(sqlite_conn, store_id, status="success", pages_visited=3)
    _insert_store_profile(sqlite_conn, crawl_id, payload.store_profiles, serialize_source_pages=True)
    _insert_technologies(sqlite_conn, crawl_id, payload.detected_technologies)
    _insert_social_links(sqlite_conn, crawl_id, payload.social_links)

    sqlite_conn.execute("DELETE FROM stores WHERE id = ?", (store_id,))
    assert sqlite_conn.execute("SELECT COUNT(*) FROM crawl_runs").fetchone()[0] == 0
    assert sqlite_conn.execute("SELECT COUNT(*) FROM store_profiles").fetchone()[0] == 0
    assert sqlite_conn.execute("SELECT COUNT(*) FROM detected_technologies").fetchone()[0] == 0
    assert sqlite_conn.execute("SELECT COUNT(*) FROM social_links").fetchone()[0] == 0
