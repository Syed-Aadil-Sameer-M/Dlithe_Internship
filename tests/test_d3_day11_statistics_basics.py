"""Unit and integration tests for D3 Week 2 Day 11: Store Basics & Product Statistics.

All tests run completely offline and deterministically without Playwright or network access:
1. Sampled versus authoritative product counts
2. Incomplete CrawlBundle manifests contradicting or bounding authoritative counts
3. Valid and invalid prices (sample_size vs priced_sample_size)
4. Mixed currencies (never combined into a single price range)
5. Missing and ambiguous currencies
6. Zero products and inaccessible pages (Blocked > Unavailable > Error)
7. Store country positive and negative cases (ISO 3166-1 alpha-2)
8. Store category positive and negative cases (never inferred from store name)
9. Evidence provenance, extraction_method (json_ld/dom/mixed), and statuses
10. Backward compatibility with existing D3 contracts and pipeline outputs
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math

import pytest

from scraper_detection import (
    ProductStatistics,
    ProductStatisticsExtractor,
    SUPPORTED_STATISTICS_FIELDS,
    extract_product_statistics,
    extract_store_data,
)
from scraper_detection.extraction.product_extractor import (
    ExtractedProduct,
    SUPPORTED_PRODUCT_FIELDS,
)
from scraper_detection.extraction.store_extractor import (
    SUPPORTED_STORE_FIELDS,
    StoreExtractor,
    extract_store_details,
)
from scraper_detection.pipeline import (
    D3ExtractionPipeline,
    StoreExtractionResult,
)
from scraper_detection.schemas.evidence import (
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
)


# ============================================================================
# D2 Typed Test Fixtures Matching Browser Automation Interface
# ============================================================================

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


@dataclass(frozen=True)
class CrawlManifest:
    base_url: str
    total_discovered: int = 0
    discovered_urls: list[str] = field(default_factory=list)
    selected_urls: list[str] = field(default_factory=list)
    skipped_urls: list[dict[str, str]] = field(default_factory=list)
    failed_urls: list[dict[str, str]] = field(default_factory=list)
    crawl_start_time: str = ""
    crawl_end_time: str = ""


@dataclass(frozen=True)
class CrawlRecord:
    canonical_url: str
    source_url: str
    page_type: PageType
    access_state: AccessState
    fetch_timestamp: str = "2026-12-01T10:00:00Z"
    rendered_html: str = ""
    visible_text: str = ""
    script_urls: list[str] = field(default_factory=list)
    http_status: int | None = 200
    content_type: str | None = "text/html"


@dataclass(frozen=True)
class CrawlBundle:
    base_url: str
    records: list[CrawlRecord] = field(default_factory=list)
    manifest: CrawlManifest | None = None


def _make_product(
    title: str,
    price: object,
    currency: str | None = "USD",
    currency_status: EvidenceStatus = EvidenceStatus.FOUND,
    price_status: EvidenceStatus = EvidenceStatus.FOUND,
    method: EvidenceMethod = EvidenceMethod.JSON_LD,
    source_url: str = "https://shop.example.com/products/item",
) -> ExtractedProduct:
    ts = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    records = {
        "product.title": EvidenceRecord(
            field="product.title",
            value=title,
            status=EvidenceStatus.FOUND,
            source_url=source_url,
            observed_at=ts,
            method=method,
            confidence=1.0 if method == EvidenceMethod.JSON_LD else 0.8,
        ),
        "product.url": EvidenceRecord(
            field="product.url",
            value=source_url,
            status=EvidenceStatus.FOUND,
            source_url=source_url,
            observed_at=ts,
            method=method,
            confidence=1.0 if method == EvidenceMethod.JSON_LD else 0.8,
        ),
        "product.price": EvidenceRecord(
            field="product.price",
            value=price,
            status=price_status,
            source_url=source_url,
            observed_at=ts,
            method=method,
            confidence=1.0 if method == EvidenceMethod.JSON_LD else 0.8,
        ),
        "product.currency": EvidenceRecord(
            field="product.currency",
            value=currency,
            status=currency_status if currency is not None else EvidenceStatus.NOT_OBSERVED,
            source_url=source_url,
            observed_at=ts,
            method=method,
            confidence=1.0 if currency_status == EvidenceStatus.FOUND else 0.5,
        ),
    }
    for fld in SUPPORTED_PRODUCT_FIELDS:
        if fld not in records:
            records[fld] = EvidenceRecord(
                field=fld,
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url=source_url,
                observed_at=ts,
                method=method,
                confidence=1.0,
            )
    return ExtractedProduct(records=records)


# ============================================================================
# 1. Sampled vs Authoritative Product Counts
# ============================================================================

def test_sampled_count_never_reported_as_authoritative():
    """Verify len(products) is strictly classified as sampled when no catalog total exists."""
    bundle = CrawlBundle(
        base_url="https://demo-shop.com",
        records=[
            CrawlRecord(
                canonical_url="https://demo-shop.com/collections/all",
                source_url="https://demo-shop.com/collections/all",
                page_type=PageType.COLLECTION,
                access_state=AccessState.ACCESSIBLE,
                rendered_html="""
                <html><body>
                    <div class="product-card"><h3 class="product-title">Shirt</h3><a href="/products/shirt">View</a><span class="price">$25.00</span></div>
                    <div class="product-card"><h3 class="product-title">Pants</h3><a href="/products/pants">View</a><span class="price">$60.00</span></div>
                </body></html>
                """,
            )
        ],
    )

    res = extract_store_data(bundle)
    assert res.statistics is not None
    assert res.statistics.sample_size == 2
    assert res.statistics.priced_sample_size == 2
    assert res.statistics.count_type == "sampled"
    assert res.statistics.authoritative_product_count is None
    assert res.statistics.is_authoritative is False
    assert res.statistics.extraction_method == "dom"
    assert res.statistics.price_min == 25.0
    assert res.statistics.price_max == 60.0
    assert res.statistics.price_currency == "USD"

    count_ev = res.get_evidence("catalog.product_count")
    assert count_ev is not None
    assert count_ev.status == EvidenceStatus.UNVERIFIED
    assert count_ev.value is None


def test_authoritative_count_from_json_ld_collection_and_pagination():
    """Verify authoritative total from CollectionPage numberOfItems and pagination text."""
    # Case A: JSON-LD CollectionPage numberOfItems
    json_ld_bundle = CrawlBundle(
        base_url="https://demo-shop.com",
        records=[
            CrawlRecord(
                canonical_url="https://demo-shop.com/collections/all",
                source_url="https://demo-shop.com/collections/all",
                page_type=PageType.COLLECTION,
                access_state=AccessState.ACCESSIBLE,
                rendered_html="""
                <html><head>
                <script type="application/ld+json">
                {
                    "@context": "https://schema.org",
                    "@type": "CollectionPage",
                    "name": "All Products",
                    "numberOfItems": 148
                }
                </script>
                </head><body>
                    <div class="product-card"><h3 class="product-title">Mug</h3><a href="/products/mug">View</a><span class="price">$18.00</span></div>
                </body></html>
                """,
            )
        ],
    )
    res_a = extract_store_data(json_ld_bundle)
    assert res_a.statistics.count_type == "authoritative"
    assert res_a.statistics.authoritative_product_count == 148
    assert res_a.statistics.sample_size == 1
    assert res_a.statistics.is_authoritative is True
    assert res_a.get_evidence("catalog.product_count").status == EvidenceStatus.FOUND
    assert res_a.get_evidence("catalog.product_count").value == 148
    assert res_a.get_evidence("catalog.product_count").method == EvidenceMethod.JSON_LD

    # Case B: Pagination total on collection page ("Showing 1-24 of 184 products")
    pag_bundle = CrawlBundle(
        base_url="https://demo-shop.com",
        records=[
            CrawlRecord(
                canonical_url="https://demo-shop.com/collections/all",
                source_url="https://demo-shop.com/collections/all",
                page_type=PageType.COLLECTION,
                access_state=AccessState.ACCESSIBLE,
                visible_text="Showing 1-24 of 184 products. Showing 1-5 of 42 reviews.",
                rendered_html="""
                <html><body>
                    <div class="product-card"><h3 class="product-title">Bottle</h3><a href="/products/bottle">View</a><span class="price">$30.00</span></div>
                </body></html>
                """,
            )
        ],
    )
    res_b = extract_store_data(pag_bundle)
    assert res_b.statistics.count_type == "authoritative"
    assert res_b.statistics.authoritative_product_count == 184
    assert res_b.statistics.sample_size == 1


def test_featured_widget_itemlist_and_review_count_not_authoritative():
    """Verify homepage Featured Products widget and review totals are NOT treated as catalog total."""
    bundle = CrawlBundle(
        base_url="https://demo-shop.com",
        records=[
            CrawlRecord(
                canonical_url="https://demo-shop.com/",
                source_url="https://demo-shop.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                visible_text="Showing 1-5 of 42 reviews",
                rendered_html="""
                <html><head>
                <script type="application/ld+json">
                {
                    "@context": "https://schema.org",
                    "@type": "ItemList",
                    "name": "Featured Products",
                    "numberOfItems": 4
                }
                </script>
                </head><body>
                    <div class="product-card"><h3 class="product-title">Cap</h3><a href="/products/cap">View</a><span class="price">$22.00</span></div>
                </body></html>
                """,
            )
        ],
    )
    res = extract_store_data(bundle)
    assert res.statistics.count_type == "sampled"
    assert res.statistics.authoritative_product_count is None
    assert res.statistics.sample_size == 1


# ============================================================================
# 2. Incomplete CrawlBundle Manifests
# ============================================================================

def test_incomplete_manifest_contradictions_downgrade_to_sampled():
    """Verify CrawlBundle.manifest contradictions prevent claiming authoritative totals."""
    narrow_collection_rec = CrawlRecord(
        canonical_url="https://demo-shop.com/collections/shoes",
        source_url="https://demo-shop.com/collections/shoes",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Showing 1-12 of 24 products",
        rendered_html='<div class="product-card"><h3 class="product-title">Boot</h3><a href="/products/boot">View</a><span class="price">$95.00</span></div>',
    )

    # 1. Skipped collection pages in manifest when count came from a single sub-collection
    manifest_skipped_col = CrawlManifest(
        base_url="https://demo-shop.com",
        total_discovered=20,
        discovered_urls=[
            "https://demo-shop.com/collections/shoes",
            "https://demo-shop.com/collections/jackets",
            "https://demo-shop.com/collections/hats",
        ],
        selected_urls=["https://demo-shop.com/collections/shoes"],
        skipped_urls=[{"url": "https://demo-shop.com/collections/hats", "reason": "Exceeded max collection quota (limit 2)"}],
    )
    res1 = extract_store_data(CrawlBundle(base_url="https://demo-shop.com", records=[narrow_collection_rec], manifest=manifest_skipped_col))
    assert res1.statistics.count_type == "sampled"
    assert res1.statistics.authoritative_product_count is None

    # 2. Failed URLs in manifest
    manifest_failed = CrawlManifest(
        base_url="https://demo-shop.com",
        total_discovered=5,
        failed_urls=[{"url": "https://demo-shop.com/collections/all", "error": "Timeout"}],
    )
    all_col_rec = CrawlRecord(
        canonical_url="https://demo-shop.com/collections/all",
        source_url="https://demo-shop.com/collections/all",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Showing 1-12 of 50 products",
        rendered_html='<div class="product-card"><h3 class="product-title">Boot</h3><a href="/products/boot">View</a><span class="price">$95.00</span></div>',
    )
    res2 = extract_store_data(CrawlBundle(base_url="https://demo-shop.com", records=[all_col_rec], manifest=manifest_failed))
    assert res2.statistics.count_type == "sampled"
    assert res2.statistics.authoritative_product_count is None

    # 3. Manifest discovered more product URLs than claimed total (total=2 vs 5 product URLs discovered)
    small_claim_rec = CrawlRecord(
        canonical_url="https://demo-shop.com/collections/all",
        source_url="https://demo-shop.com/collections/all",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Showing 1-2 of 2 products",
    )
    manifest_more_products = CrawlManifest(
        base_url="https://demo-shop.com",
        total_discovered=6,
        discovered_urls=[
            "https://demo-shop.com/products/p1",
            "https://demo-shop.com/products/p2",
            "https://demo-shop.com/products/p3",
            "https://demo-shop.com/products/p4",
            "https://demo-shop.com/products/p5",
        ],
    )
    res3 = extract_store_data(CrawlBundle(base_url="https://demo-shop.com", records=[small_claim_rec], manifest=manifest_more_products))
    assert res3.statistics.count_type == "sampled"
    assert res3.statistics.authoritative_product_count is None

    # 4. Full catalog /collections/all with skipped individual product URLs (does NOT contradict total=184)
    manifest_full_cat = CrawlManifest(
        base_url="https://demo-shop.com",
        total_discovered=25,
        discovered_urls=[f"https://demo-shop.com/products/p{i}" for i in range(10)],
        skipped_urls=[{"url": "https://demo-shop.com/products/p9", "reason": "Exceeded max product quota (limit 2)"}],
    )
    res4 = extract_store_data(CrawlBundle(base_url="https://demo-shop.com", records=[all_col_rec], manifest=manifest_full_cat))
    assert res4.statistics.count_type == "authoritative"
    assert res4.statistics.authoritative_product_count == 50


# ============================================================================
# 3. Valid and Invalid Prices
# ============================================================================

def test_valid_and_invalid_prices():
    """Verify sample_size counts all extracted products while priced_sample_size skips invalid prices."""
    products = [
        _make_product("Valid Low", 19.99, "USD", source_url="https://shop.example.com/p1"),
        _make_product("Valid High", 120.50, "USD", source_url="https://shop.example.com/p2"),
        _make_product("Missing Price", None, "USD", price_status=EvidenceStatus.NOT_OBSERVED, source_url="https://shop.example.com/p3"),
        _make_product("Negative Price", -10.0, "USD", source_url="https://shop.example.com/p4"),
        _make_product("NaN Price", float("nan"), "USD", source_url="https://shop.example.com/p5"),
        _make_product("Bool Price", True, "USD", source_url="https://shop.example.com/p6"),
    ]
    stats = extract_product_statistics(products, base_url="https://shop.example.com")
    assert stats.sample_size == 6
    assert stats.priced_sample_size == 2
    assert stats.price_min == 19.99
    assert stats.price_max == 120.50
    assert stats.price_currency == "USD"
    assert stats.count_type == "sampled"


# ============================================================================
# 4. Mixed Currencies
# ============================================================================

def test_mixed_currencies_never_combined_into_one_range():
    """Verify mixed currencies refuse to compute a combined price_min/price_max or guess currency."""
    products = [
        _make_product("US Item", 50.0, "USD", source_url="https://shop.example.com/p1"),
        _make_product("EU Item", 45.0, "EUR", source_url="https://shop.example.com/p2"),
    ]
    stats = extract_product_statistics(products, base_url="https://shop.example.com")
    assert stats.sample_size == 2
    assert stats.priced_sample_size == 2
    assert stats.price_min is None
    assert stats.price_max is None
    assert stats.price_currency is None
    assert stats.get_record("catalog.price_currency").status == EvidenceStatus.UNVERIFIED
    assert stats.get_record("catalog.price_min").status == EvidenceStatus.UNVERIFIED
    assert stats.get_record("catalog.price_max").status == EvidenceStatus.UNVERIFIED


# ============================================================================
# 5. Missing and Ambiguous Currency
# ============================================================================

def test_missing_and_ambiguous_currency():
    """Verify ambiguous tokens (e.g. kr) and missing currencies are never guessed or turned into FOUND ranges."""
    # Ambiguous currency
    amb_products = [
        _make_product("Nordic Lamp", 299.0, "kr", currency_status=EvidenceStatus.UNVERIFIED, method=EvidenceMethod.DOM),
        _make_product("Nordic Chair", 899.0, "kr", currency_status=EvidenceStatus.UNVERIFIED, method=EvidenceMethod.DOM),
    ]
    amb_stats = extract_product_statistics(amb_products, base_url="https://shop.example.com")
    assert amb_stats.price_currency is None
    assert amb_stats.get_record("catalog.price_currency").status == EvidenceStatus.UNVERIFIED
    assert amb_stats.priced_sample_size == 2
    assert amb_stats.price_min is None
    assert amb_stats.price_max is None
    assert amb_stats.get_record("catalog.price_min").status == EvidenceStatus.UNVERIFIED
    assert amb_stats.get_record("catalog.price_min").value is None
    assert amb_stats.get_record("catalog.price_max").status == EvidenceStatus.UNVERIFIED
    assert amb_stats.get_record("catalog.price_max").value is None

    # Missing currency
    no_curr_products = [
        _make_product("Plain Item", 40.0, None, currency_status=EvidenceStatus.NOT_OBSERVED, method=EvidenceMethod.DOM),
    ]
    no_curr_stats = extract_product_statistics(no_curr_products, base_url="https://shop.example.com")
    assert no_curr_stats.price_currency is None
    assert no_curr_stats.get_record("catalog.price_currency").status == EvidenceStatus.NOT_OBSERVED
    assert no_curr_stats.priced_sample_size == 1
    assert no_curr_stats.price_min is None
    assert no_curr_stats.price_max is None
    assert no_curr_stats.get_record("catalog.price_min").status == EvidenceStatus.UNVERIFIED
    assert no_curr_stats.get_record("catalog.price_min").value is None
    assert no_curr_stats.get_record("catalog.price_max").status == EvidenceStatus.UNVERIFIED
    assert no_curr_stats.get_record("catalog.price_max").value is None


# ============================================================================
# 6. Zero Products and Inaccessible Pages
# ============================================================================

def test_zero_products_and_inaccessible_pages():
    """Verify zero products and Blocked/Unavailable/Error bundles behave deterministically."""
    # Accessible store with 0 products
    empty_bundle = CrawlBundle(
        base_url="https://empty-store.com",
        records=[
            CrawlRecord(
                canonical_url="https://empty-store.com/",
                source_url="https://empty-store.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html="<html><head><title>Empty Store</title></head><body><p>Coming soon.</p></body></html>",
            )
        ],
    )
    empty_res = extract_store_data(empty_bundle)
    assert empty_res.statistics.sample_size == 0
    assert empty_res.statistics.priced_sample_size == 0
    assert empty_res.statistics.price_min is None
    assert empty_res.statistics.price_max is None
    assert empty_res.statistics.price_currency is None
    assert empty_res.statistics.extraction_method is None
    assert empty_res.statistics.count_type == "sampled"
    assert empty_res.get_evidence("catalog.product_count").status == EvidenceStatus.NOT_OBSERVED

    # All inaccessible pages -> Blocked > Unavailable > Error
    blocked_bundle = CrawlBundle(
        base_url="https://blocked-store.com",
        records=[
            CrawlRecord(
                canonical_url="https://blocked-store.com/about",
                source_url="https://blocked-store.com/about",
                page_type=PageType.ABOUT,
                access_state=AccessState.UNAVAILABLE,
                fetch_timestamp="2026-12-01T09:05:00Z",
            ),
            CrawlRecord(
                canonical_url="https://blocked-store.com/",
                source_url="https://blocked-store.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.BLOCKED,
                fetch_timestamp="2026-12-01T09:00:00Z",
            ),
        ],
    )
    blocked_res = extract_store_data(blocked_bundle)
    for fld in SUPPORTED_STATISTICS_FIELDS:
        ev = blocked_res.get_evidence(fld)
        assert ev is not None
        assert ev.status == EvidenceStatus.BLOCKED
        assert ev.value is None
        assert ev.observed_at == datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone.utc)
    for fld in SUPPORTED_STORE_FIELDS:
        assert blocked_res.store.get_record(fld).status == EvidenceStatus.BLOCKED
        assert blocked_res.store.get_record(fld).value is None


# ============================================================================
# 7. Store Country Positive and Negative Cases
# ============================================================================

def test_country_positive_and_negative_cases():
    """Verify store.country normalizes unambiguous evidence to ISO-2 and avoids guessing."""
    # 1. JSON-LD PostalAddress ("United Kingdom" -> "GB")
    html_jsonld = """
    <html><head>
    <script type="application/ld+json">
    {
        "@context": "https://schema.org",
        "@type": "Store",
        "name": "Thames Goods",
        "address": {
            "@type": "PostalAddress",
            "addressLocality": "London",
            "addressCountry": "United Kingdom"
        }
    }
    </script>
    </head><body></body></html>
    """
    res_uk = extract_store_details(html_jsonld, source_url="https://thamesgoods.com/")
    assert res_uk.get_record("store.country").status == EvidenceStatus.FOUND
    assert res_uk.get("store.country") == "GB"
    assert res_uk.get_record("store.country").method == EvidenceMethod.JSON_LD

    # 2. Geo meta tag ("geo.region": "CA-ON" -> "CA")
    html_meta = '<html><head><meta name="geo.region" content="CA-ON"></head><body></body></html>'
    res_ca = extract_store_details(html_meta, source_url="https://maplecraft.com/")
    assert res_ca.get_record("store.country").status == EvidenceStatus.FOUND
    assert res_ca.get("store.country") == "CA"
    assert res_ca.get_record("store.country").method == EvidenceMethod.META

    # 3. Unambiguous ccTLD (.de -> DE)
    html_plain = "<html><head><title>Berlin Atelier</title></head><body></body></html>"
    res_de = extract_store_details(html_plain, source_url="https://berlin-atelier.de/")
    assert res_de.get_record("store.country").status == EvidenceStatus.FOUND
    assert res_de.get("store.country") == "DE"
    assert res_de.get_record("store.country").method == EvidenceMethod.URL

    # 4. Negative cases: .com + lang="en-US" + adjective "Indian spices" -> NOT_OBSERVED
    html_neg = """
    <html lang="en-US">
    <head><title>Global Spices</title></head>
    <body><h2>Pure Single-Origin Indian Spices</h2><p>Ships worldwide in USD.</p></body>
    </html>
    """
    res_neg = extract_store_details(html_neg, source_url="https://globalspices.com/")
    assert res_neg.get_record("store.country").status == EvidenceStatus.NOT_OBSERVED
    assert res_neg.get("store.country") is None

    # 5. Negative case: generic .co TLD must NOT be guessed as Colombia
    res_co = extract_store_details(html_plain, source_url="https://moderncraft.co/")
    assert res_co.get_record("store.country").status == EvidenceStatus.NOT_OBSERVED

    # 6. Conflicting countries in JSON-LD -> UNVERIFIED
    html_conflict = """
    <html><head>
    <script type="application/ld+json">
    [
        {"@type": "PostalAddress", "addressCountry": "US"},
        {"@type": "PostalAddress", "addressCountry": "DE"}
    ]
    </script>
    </head></html>
    """
    res_conf = extract_store_details(html_conflict, source_url="https://dualstore.com/")
    assert res_conf.get_record("store.country").status == EvidenceStatus.UNVERIFIED
    assert res_conf.get("store.country") is None


# ============================================================================
# 8. Store Category Positive and Negative Cases
# ============================================================================

def test_category_positive_and_negative_cases():
    """Verify store.category uses structured evidence only and never guesses from store name."""
    # 1. JSON-LD specialized subtype (ClothingStore -> fashion)
    html_subtype = """
    <html><head>
    <script type="application/ld+json">
    {"@context": "https://schema.org", "@type": "ClothingStore", "name": "Nordic Loom"}
    </script>
    </head></html>
    """
    res_fashion = extract_store_details(html_subtype, source_url="https://nordicloom.com/")
    assert res_fashion.get_record("store.category").status == EvidenceStatus.FOUND
    assert res_fashion.get("store.category") == "fashion"
    assert res_fashion.get_record("store.category").method == EvidenceMethod.JSON_LD

    # 2. Meta category tag
    html_meta_cat = '<html><head><meta name="category" content="Skincare & Cosmetics"></head></html>'
    res_meta = extract_store_details(html_meta_cat, source_url="https://glowlab.com/")
    assert res_meta.get_record("store.category").status == EvidenceStatus.FOUND
    assert res_meta.get("store.category") == "skincare & cosmetics"
    assert res_meta.get_record("store.category").method == EvidenceMethod.META

    # 3. JSON-LD Product.category consensus (top-level segment)
    html_prod_cat = """
    <html><head>
    <script type="application/ld+json">
    {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Ceramic Vase",
        "category": "Home & Garden > Decor"
    }
    </script>
    </head></html>
    """
    res_pcat = extract_store_details(html_prod_cat, source_url="https://clayworks.com/")
    assert res_pcat.get_record("store.category").status == EvidenceStatus.FOUND
    assert res_pcat.get("store.category") == "home & garden"

    # 4. Negative: Never infer category from store name alone ("Celestial Gems", "Acme Shoe Outlet")
    html_name_only = """
    <html><head>
        <meta property="og:site_name" content="Celestial Gems Jewelry & Shoes">
        <meta name="category" content="online store">
        <script type="application/ld+json">
        {"@context": "https://schema.org", "@type": "Store", "name": "Celestial Gems"}
        </script>
    </head><body><h1>Celestial Gems</h1></body></html>
    """
    res_neg = extract_store_details(html_name_only, source_url="https://celestialgems.com/")
    assert res_neg.get_record("store.category").status == EvidenceStatus.NOT_OBSERVED
    assert res_neg.get("store.category") is None


# ============================================================================
# 9. Evidence Provenance, Mixed Extraction Method & Statuses
# ============================================================================

def test_mixed_extraction_method_and_provenance():
    """Verify mixed JSON-LD + DOM extraction method and earliest timestamp provenance."""
    bundle = CrawlBundle(
        base_url="https://hybrid-store.com",
        records=[
            CrawlRecord(
                canonical_url="https://hybrid-store.com/products/alpha",
                source_url="https://hybrid-store.com/products/alpha",
                page_type=PageType.PRODUCT,
                access_state=AccessState.ACCESSIBLE,
                fetch_timestamp="2026-12-01T08:00:00Z",
                rendered_html="""
                <html><head>
                <script type="application/ld+json">
                {
                    "@context": "https://schema.org",
                    "@type": "Product",
                    "name": "Alpha Watch",
                    "url": "https://hybrid-store.com/products/alpha",
                    "offers": {"@type": "Offer", "price": "199.00", "priceCurrency": "USD"}
                }
                </script>
                </head></html>
                """,
            ),
            CrawlRecord(
                canonical_url="https://hybrid-store.com/collections/straps",
                source_url="https://hybrid-store.com/collections/straps",
                page_type=PageType.COLLECTION,
                access_state=AccessState.ACCESSIBLE,
                fetch_timestamp="2026-12-01T09:00:00Z",
                rendered_html="""
                <html><body>
                    <div class="product-card">
                        <h3 class="product-title">Leather Strap</h3>
                        <a href="/products/strap">View</a>
                        <span class="price">$39.00</span>
                    </div>
                </body></html>
                """,
            ),
        ],
    )

    res = extract_store_data(bundle)
    assert res.statistics is not None
    assert res.statistics.sample_size == 2
    assert res.statistics.priced_sample_size == 2
    assert res.statistics.extraction_method == "mixed"
    assert res.statistics.price_min == 39.0
    assert res.statistics.price_max == 199.0
    assert res.statistics.price_currency == "USD"
    assert res.statistics.count_type == "sampled"

    min_ev = res.get_evidence("catalog.price_min")
    assert min_ev is not None
    assert min_ev.status == EvidenceStatus.FOUND
    assert min_ev.observed_at == datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)
    assert min_ev.source_url.startswith("https://hybrid-store.com")


# ============================================================================
# 10. Backward Compatibility Tests
# ============================================================================

def test_store_extraction_result_backward_compatibility():
    """Verify StoreExtractionResult and to_dict() preserve all legacy keys alongside Day 11 keys."""
    bundle = CrawlBundle(
        base_url="https://compat-store.co.uk",
        records=[
            CrawlRecord(
                canonical_url="https://compat-store.co.uk/",
                source_url="https://compat-store.co.uk/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                fetch_timestamp="2026-12-01T10:00:00Z",
                rendered_html="""
                <html><head>
                    <title>Compat Store</title>
                    <script type="application/ld+json">
                    {"@context": "https://schema.org", "@type": "BookStore", "name": "Compat Books"}
                    </script>
                </head><body>
                    <div class="product-card">
                        <h3 class="product-title">Novel</h3>
                        <a href="/products/novel">Read</a>
                        <span class="price">£12.50</span>
                    </div>
                </body></html>
                """,
            )
        ],
    )

    result = extract_store_data(bundle)
    assert isinstance(result, StoreExtractionResult)
    payload = result.to_dict()

    # Legacy keys intact
    assert payload["base_url"] == "https://compat-store.co.uk"
    assert payload["records_analyzed"] == 1
    assert payload["store_name"] == "Compat Books"
    assert payload["product_count"] == 1
    assert "total_evidence_records" in payload

    # Day 11 keys populated
    assert payload["store_country"] == "GB"
    assert payload["store_category"] == "books"
    assert payload["product_sample_size"] == 1
    assert payload["priced_sample_size"] == 1
    assert payload["product_count_type"] == "sampled"
    assert payload["authoritative_product_count"] is None
    assert payload["price_min"] == 12.50
    assert payload["price_max"] == 12.50
    assert payload["price_currency"] == "GBP"
    assert payload["product_extraction_method"] == "dom"


# ============================================================================
# 11. Review Corrections & Regression Hardening
# ============================================================================

def test_conflicting_collection_totals_downgrade_to_unverified():
    """Conflicting authoritative counts across collection pages must downgrade to sampled / UNVERIFIED."""
    products = [
        _make_product("Tee", 25.0, "USD"),
        _make_product("Boot", 90.0, "USD"),
    ]
    tops_rec = CrawlRecord(
        canonical_url="https://shop.example.com/collections/tops",
        source_url="https://shop.example.com/collections/tops",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Showing 1-20 of 40 products",
    )
    shoes_rec = CrawlRecord(
        canonical_url="https://shop.example.com/collections/shoes",
        source_url="https://shop.example.com/collections/shoes",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Showing 1-20 of 25 products",
    )
    manifest = CrawlManifest(
        base_url="https://shop.example.com",
        total_discovered=2,
        discovered_urls=[tops_rec.canonical_url, shoes_rec.canonical_url],
        selected_urls=[tops_rec.canonical_url, shoes_rec.canonical_url],
    )
    stats = extract_product_statistics(
        products,
        records=[tops_rec, shoes_rec],
        manifest=manifest,
        base_url="https://shop.example.com",
    )
    assert stats.count_type == "sampled"
    assert stats.authoritative_product_count is None
    assert stats.get_record("catalog.product_count").status == EvidenceStatus.UNVERIFIED
    assert stats.get_record("catalog.product_count").value is None


def test_minicart_and_stock_messages_never_become_authoritative_total():
    """Mini-cart item counts and stock scarcity messages must not be mistaken for catalogue totals."""
    products = [_make_product("Notebook", 15.0, "USD")]
    homepage_rec = CrawlRecord(
        canonical_url="https://shop.example.com/",
        source_url="https://shop.example.com/",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Total items: 2. Only 5 items available in stock. 120 customer reviews.",
    )
    collection_rec = CrawlRecord(
        canonical_url="https://shop.example.com/collections/all",
        source_url="https://shop.example.com/collections/all",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Total items: 2 in your bag. Only 5 items available.",
    )
    manifest = CrawlManifest(
        base_url="https://shop.example.com",
        total_discovered=2,
        discovered_urls=[homepage_rec.canonical_url, collection_rec.canonical_url],
        selected_urls=[homepage_rec.canonical_url, collection_rec.canonical_url],
    )
    stats = extract_product_statistics(
        products,
        records=[homepage_rec, collection_rec],
        manifest=manifest,
        base_url="https://shop.example.com",
    )
    assert stats.count_type == "sampled"
    assert stats.authoritative_product_count is None
    assert stats.get_record("catalog.product_count").status == EvidenceStatus.UNVERIFIED


def test_mixed_verified_and_missing_currency_products_do_not_report_found_range():
    """If one priced product has USD and another lacks currency, price_currency and price range must stay UNVERIFIED."""
    products = [
        _make_product("Verified Tee", 20.0, "USD", currency_status=EvidenceStatus.FOUND),
        _make_product("Unverified Hat", 35.0, None, currency_status=EvidenceStatus.NOT_OBSERVED, method=EvidenceMethod.DOM),
    ]
    stats = extract_product_statistics(products, base_url="https://shop.example.com")
    assert stats.priced_sample_size == 2
    assert stats.price_currency is None
    assert stats.get_record("catalog.price_currency").status == EvidenceStatus.UNVERIFIED
    assert stats.price_min is None
    assert stats.price_max is None
    assert stats.get_record("catalog.price_min").status == EvidenceStatus.UNVERIFIED
    assert stats.get_record("catalog.price_min").value is None
    assert stats.get_record("catalog.price_max").status == EvidenceStatus.UNVERIFIED
    assert stats.get_record("catalog.price_max").value is None


def test_country_iso2_expansion_brand_isolation_and_cctld_confidence():
    """Verify full ISO-2 support, no Product.brand leakage, ambiguous ccTLD handling, and address > ccTLD confidence."""
    # 1. Extended ISO-2 codes outside the top-25 mapping (PT, FI, HK, CN)
    for iso_code in ("PT", "FI", "HK", "CN"):
        html = f"""
        <html><head><script type="application/ld+json">
        {{"@context":"https://schema.org","@type":"Organization","name":"Global Store","address":{{"@type":"PostalAddress","addressCountry":"{iso_code}"}}}}
        </script></head><body></body></html>
        """
        details = extract_store_details(html, source_url="https://global.example.com/contact")
        assert details.get("store.country") == iso_code
        assert details.get_record("store.country").status == EvidenceStatus.FOUND

    # 2. Product.brand.address.addressCountry must NOT leak into store.country
    brand_only_html = """
    <html><head><script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "Product",
      "name": "Leather Bag",
      "brand": {
        "@type": "Brand",
        "name": "Maison Paris",
        "address": {"@type": "PostalAddress", "addressCountry": "FR"}
      }
    }
    </script></head><body></body></html>
    """
    brand_only_details = extract_store_details(brand_only_html, source_url="https://shop.example.com/products/bag")
    assert brand_only_details.get("store.country") is None
    assert brand_only_details.get_record("store.country").status == EvidenceStatus.NOT_OBSERVED

    # 3. Ambiguous domain-hack ccTLD (.it) without corroboration -> UNVERIFIED
    ambig_details = extract_store_details("<html><body><h1>Grab It Deals</h1></body></html>", source_url="https://grab.it/")
    assert ambig_details.get("store.country") is None
    assert ambig_details.get_record("store.country").status == EvidenceStatus.UNVERIFIED

    # 4. DOM address (0.85) has higher confidence than unconflicting high-signal ccTLD (0.70)
    cctld_details = extract_store_details("<html><body><h1>UK Shop</h1></body></html>", source_url="https://shop.example.co.uk/")
    assert cctld_details.get("store.country") == "GB"
    assert cctld_details.get_record("store.country").confidence == pytest.approx(0.70)

    dom_addr_details = extract_store_details(
        "<html><body><address>10 Downing St, London, United Kingdom</address></body></html>",
        source_url="https://shop.example.co.uk/contact",
    )
    assert dom_addr_details.get("store.country") == "GB"
    assert dom_addr_details.get_record("store.country").confidence == pytest.approx(0.85)
    assert dom_addr_details.get_record("store.country").confidence > cctld_details.get_record("store.country").confidence


def test_subcollection_without_manifest_or_with_budget_skipped_collections_is_sampled():
    """Narrow sub-collections must stay sampled when manifest is missing or other collections were skipped."""
    products = [_make_product("Running Shoe", 110.0, "USD")]
    shoes_rec = CrawlRecord(
        canonical_url="https://shop.example.com/collections/shoes",
        source_url="https://shop.example.com/collections/shoes",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Showing 1-12 of 48 products",
    )

    # Case A: manifest is None on narrow sub-collection
    no_manifest_stats = extract_product_statistics(
        products,
        records=[shoes_rec],
        manifest=None,
        base_url="https://shop.example.com",
    )
    assert no_manifest_stats.count_type == "sampled"
    assert no_manifest_stats.authoritative_product_count is None

    # Case B: another collection skipped with D2 max_pages budget reason
    budget_manifest = CrawlManifest(
        base_url="https://shop.example.com",
        total_discovered=10,
        discovered_urls=[shoes_rec.canonical_url, "https://shop.example.com/collections/jackets"],
        selected_urls=[shoes_rec.canonical_url],
        skipped_urls=[
            {
                "url": "https://shop.example.com/collections/jackets",
                "reason": "Exceeded crawl max_pages budget (7)",
            }
        ],
    )
    budget_stats = extract_product_statistics(
        products,
        records=[shoes_rec],
        manifest=budget_manifest,
        base_url="https://shop.example.com",
    )
    assert budget_stats.count_type == "sampled"
    assert budget_stats.authoritative_product_count is None


def test_same_page_cctld_vs_jsonld_country_conflict_is_unverified():
    """Conflicting same-page ccTLD (.co.uk) and JSON-LD (DE) country signals must not guess one country."""
    conflict_html = """
    <html><head><script type="application/ld+json">
    {"@context":"https://schema.org","@type":"Organization","name":"Berlin UK Co","address":{"@type":"PostalAddress","addressCountry":"DE"}}
    </script></head><body></body></html>
    """
    details = extract_store_details(conflict_html, source_url="https://merchant.co.uk/contact")
    rec = details.get_record("store.country")
    assert rec.value is None
    assert rec.status == EvidenceStatus.UNVERIFIED


def test_partial_accessibility_preserves_accessible_products_basics_and_provenance():
    """Partial accessibility (1 Accessible + 1 Blocked record) extracts store basics and products cleanly."""
    blocked_home = CrawlRecord(
        canonical_url="https://shop.example.com/",
        source_url="https://shop.example.com/",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.BLOCKED,
        fetch_timestamp="2026-12-01T08:00:00Z",
        http_status=403,
        rendered_html="<html><body>Access Denied</body></html>",
        visible_text="Access Denied",
    )
    accessible_collection = CrawlRecord(
        canonical_url="https://shop.example.com/collections/all",
        source_url="https://shop.example.com/collections/all",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-12-01T09:15:00Z",
        rendered_html="""
        <html>
          <head>
            <script type="application/ld+json">
            {
              "@context": "https://schema.org",
              "@type": "Store",
              "name": "North Peak Supply",
              "address": {"@type": "PostalAddress", "addressCountry": "CA"}
            }
            </script>
            <script type="application/ld+json">
            {
              "@context": "https://schema.org",
              "@type": "Product",
              "name": "Trail Flask",
              "category": "Outdoor Gear",
              "offers": {"@type": "Offer", "price": "32.00", "priceCurrency": "CAD"}
            }
            </script>
          </head>
          <body><h1>All Outdoor Gear</h1></body>
        </html>
        """,
        visible_text="All Outdoor Gear Trail Flask CAD 32.00",
    )
    bundle = CrawlBundle(
        base_url="https://shop.example.com",
        records=[blocked_home, accessible_collection],
        manifest=CrawlManifest(
            base_url="https://shop.example.com",
            total_discovered=2,
            discovered_urls=[blocked_home.canonical_url, accessible_collection.canonical_url],
            selected_urls=[accessible_collection.canonical_url],
            failed_urls=[{"url": blocked_home.canonical_url, "reason": "HTTP 403"}],
        ),
    )
    result = extract_store_data(bundle)
    assert result.records_analyzed == 2
    assert result.store.get("store.country") == "CA"
    assert result.store.get("store.category") == "outdoor gear"
    assert result.store.get_record("store.country").source_url == accessible_collection.source_url
    assert result.statistics.sample_size == 1
    assert result.statistics.priced_sample_size == 1
    assert result.statistics.price_currency == "CAD"
    assert result.statistics.price_min == 32.0
    assert result.statistics.price_max == 32.0
    assert result.statistics.get_record("catalog.price_min").source_url == accessible_collection.source_url
    assert result.statistics.get_record("catalog.price_min").observed_at == datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)


def test_zero_price_placeholder_excluded_while_verified_free_product_included():
    """Unsupported $0.00 placeholders must not distort price_min, while explicit free items in stock do."""
    ts = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)

    placeholder = _make_product("Coming Soon Jacket", 0.0, "USD", currency_status=EvidenceStatus.FOUND)
    paid_item = _make_product("Canvas Tote", 25.0, "USD", currency_status=EvidenceStatus.FOUND)

    stats_with_placeholder = extract_product_statistics([placeholder, paid_item], base_url="https://shop.example.com")
    assert stats_with_placeholder.sample_size == 2
    assert stats_with_placeholder.priced_sample_size == 1
    assert stats_with_placeholder.price_min == 25.0
    assert stats_with_placeholder.price_max == 25.0

    # Explicit free promotional sample with verified currency and in-stock status
    free_sample = _make_product("Free Gift Sample", 0.0, "USD", currency_status=EvidenceStatus.FOUND)
    free_sample.records["product.availability"] = EvidenceRecord(
        field="product.availability",
        value="https://schema.org/InStock",
        status=EvidenceStatus.FOUND,
        source_url="https://shop.example.com/products/free-sample",
        observed_at=ts,
        method=EvidenceMethod.JSON_LD,
        confidence=1.0,
    )

    stats_with_free = extract_product_statistics([free_sample, paid_item], base_url="https://shop.example.com")
    assert stats_with_free.sample_size == 2
    assert stats_with_free.priced_sample_size == 2
    assert stats_with_free.price_min == 0.0
    assert stats_with_free.price_max == 25.0


# ============================================================================
# 12. Final Pre-Commit Audit Fixes
# ============================================================================

def test_subcollection_not_invalidated_by_unrelated_discovered_or_budget_skipped_urls():
    """total_discovered > len(selected_urls) due to unrelated pages (/about, /privacy, /blog, /cart) must not invalidate."""
    products = [_make_product("Watch", 150.0, "USD")]
    watches_rec = CrawlRecord(
        canonical_url="https://boutique.example.com/collections/watches",
        source_url="https://boutique.example.com/collections/watches",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Showing 1-12 of 24 products",
    )
    manifest = CrawlManifest(
        base_url="https://boutique.example.com",
        total_discovered=8,
        discovered_urls=[
            "https://boutique.example.com/",
            "https://boutique.example.com/collections/watches",
            "https://boutique.example.com/about",
            "https://boutique.example.com/privacy",
            "https://boutique.example.com/blog/launch-story",
            "https://boutique.example.com/cart",
            "https://boutique.example.com/products/watch-1",
            "https://boutique.example.com/products/watch-2",
        ],
        selected_urls=[
            "https://boutique.example.com/",
            "https://boutique.example.com/collections/watches",
        ],
        skipped_urls=[
            {"url": "https://boutique.example.com/privacy", "reason": "Non-commerce policy page"},
            {"url": "https://boutique.example.com/blog/launch-story", "reason": "Exceeded crawl max_pages budget (7)"},
        ],
    )
    stats = extract_product_statistics(
        products,
        records=[watches_rec],
        manifest=manifest,
        base_url="https://boutique.example.com",
    )
    assert stats.count_type == "authoritative"
    assert stats.authoritative_product_count == 24
    assert stats.get_record("catalog.product_count").status == EvidenceStatus.FOUND


def test_omitted_or_skipped_collection_url_keeps_count_sampled():
    """A genuinely omitted or skipped collection URL must keep the catalog count sampled."""
    products = [_make_product("Watch", 150.0, "USD")]
    watches_rec = CrawlRecord(
        canonical_url="https://boutique.example.com/collections/watches",
        source_url="https://boutique.example.com/collections/watches",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Showing 1-12 of 24 products",
    )
    omitted_manifest = CrawlManifest(
        base_url="https://boutique.example.com",
        total_discovered=3,
        discovered_urls=[
            "https://boutique.example.com/collections/watches",
            "https://boutique.example.com/collections/straps",
        ],
        selected_urls=["https://boutique.example.com/collections/watches"],
    )
    stats_omitted = extract_product_statistics(
        products,
        records=[watches_rec],
        manifest=omitted_manifest,
        base_url="https://boutique.example.com",
    )
    assert stats_omitted.count_type == "sampled"
    assert stats_omitted.authoritative_product_count is None

    skipped_manifest = CrawlManifest(
        base_url="https://boutique.example.com",
        total_discovered=2,
        discovered_urls=["https://boutique.example.com/collections/watches"],
        selected_urls=["https://boutique.example.com/collections/watches"],
        skipped_urls=[
            {
                "url": "https://boutique.example.com/collections/accessories",
                "reason": "Exceeded crawl max_pages budget (7)",
            }
        ],
    )
    stats_skipped = extract_product_statistics(
        products,
        records=[watches_rec],
        manifest=skipped_manifest,
        base_url="https://boutique.example.com",
    )
    assert stats_skipped.count_type == "sampled"
    assert stats_skipped.authoritative_product_count is None


def test_cross_page_found_and_unverified_country_conflict_stays_unverified():
    """A FOUND country on one page and an UNVERIFIED conflict on another must aggregate as UNVERIFIED."""
    # Case A: ccTLD FOUND on homepage vs JSON-LD/ccTLD conflict UNVERIFIED on contact
    home_uk = CrawlRecord(
        canonical_url="https://merchant.co.uk/",
        source_url="https://merchant.co.uk/",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        rendered_html="<html><body><h1>Merchant Store</h1></body></html>",
    )
    contact_conflict = CrawlRecord(
        canonical_url="https://merchant.co.uk/contact",
        source_url="https://merchant.co.uk/contact",
        page_type=PageType.CONTACT,
        access_state=AccessState.ACCESSIBLE,
        rendered_html="""
        <html><head><script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Organization","name":"Merchant","address":{"@type":"PostalAddress","addressCountry":"DE"}}
        </script></head><body></body></html>
        """,
    )
    res_cctld_conflict = StoreExtractor().extract_from_crawl_records([home_uk, contact_conflict])
    assert res_cctld_conflict.get("store.country") is None
    assert res_cctld_conflict.get_record("store.country").status == EvidenceStatus.UNVERIFIED

    # Case B: Explicit JSON-LD FOUND ("US") on /about + explicit conflicting JSON-LD on /contact
    about_us = CrawlRecord(
        canonical_url="https://globalshop.com/about",
        source_url="https://globalshop.com/about",
        page_type=PageType.ABOUT,
        access_state=AccessState.ACCESSIBLE,
        rendered_html="""
        <html><head><script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Organization","name":"Global","address":{"@type":"PostalAddress","addressCountry":"US"}}
        </script></head><body></body></html>
        """,
    )
    contact_multi = CrawlRecord(
        canonical_url="https://globalshop.com/contact",
        source_url="https://globalshop.com/contact",
        page_type=PageType.CONTACT,
        access_state=AccessState.ACCESSIBLE,
        rendered_html="""
        <html><head><script type="application/ld+json">
        [
          {"@type":"PostalAddress","addressCountry":"US"},
          {"@type":"PostalAddress","addressCountry":"DE"}
        ]
        </script></head><body></body></html>
        """,
    )
    res_explicit_conflict = StoreExtractor().extract_from_crawl_records([about_us, contact_multi])
    assert res_explicit_conflict.get("store.country") is None
    assert res_explicit_conflict.get_record("store.country").status == EvidenceStatus.UNVERIFIED

    # Case C: Ambiguous .it homepage (UNVERIFIED URL) IS reliably resolved by explicit JSON-LD on /contact
    grab_it_home = CrawlRecord(
        canonical_url="https://grab.it/",
        source_url="https://grab.it/",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        rendered_html="<html><body><h1>Grab It</h1></body></html>",
    )
    grab_it_contact = CrawlRecord(
        canonical_url="https://grab.it/contact",
        source_url="https://grab.it/contact",
        page_type=PageType.CONTACT,
        access_state=AccessState.ACCESSIBLE,
        rendered_html="""
        <html><head><script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Organization","name":"Grab It Inc","address":{"@type":"PostalAddress","addressCountry":"US"}}
        </script></head><body></body></html>
        """,
    )
    res_resolved = StoreExtractor().extract_from_crawl_records([grab_it_home, grab_it_contact])
    assert res_resolved.get("store.country") == "US"
    assert res_resolved.get_record("store.country").status == EvidenceStatus.FOUND


def test_conflicting_country_meta_tags_on_same_page_remain_unverified():
    """Conflicting meta country tags on the same page must never resolve to whichever appears first."""
    html_conflict = """
    <html><head>
        <meta name="geo.country" content="US">
        <meta property="og:country-name" content="Canada">
    </head><body></body></html>
    """
    res = extract_store_details(html_conflict, source_url="https://dualshop.co.uk/")
    rec = res.get_record("store.country")
    assert rec.value is None
    assert rec.status == EvidenceStatus.UNVERIFIED
    assert rec.method == EvidenceMethod.META


def test_inaccessible_collection_record_withholds_authoritative_count_without_manifest_failure():
    """Blocked or Unavailable collection CrawlRecords must withhold authoritative counts even without manifest.failed_urls."""
    products = [_make_product("Jacket", 120.0, "USD")]
    all_col_accessible = CrawlRecord(
        canonical_url="https://shop.example.com/collections/all",
        source_url="https://shop.example.com/collections/all",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        visible_text="Showing 1-24 of 60 products",
    )
    blocked_col = CrawlRecord(
        canonical_url="https://shop.example.com/collections/hats",
        source_url="https://shop.example.com/collections/hats",
        page_type=PageType.COLLECTION,
        access_state=AccessState.BLOCKED,
        http_status=403,
    )
    unavailable_col = CrawlRecord(
        canonical_url="https://shop.example.com/collections/shoes",
        source_url="https://shop.example.com/collections/shoes",
        page_type=PageType.COLLECTION,
        access_state=AccessState.UNAVAILABLE,
        http_status=503,
    )

    # Without manifest at all
    stats_no_manifest = extract_product_statistics(
        products,
        records=[all_col_accessible, blocked_col],
        manifest=None,
        base_url="https://shop.example.com",
    )
    assert stats_no_manifest.count_type == "sampled"
    assert stats_no_manifest.authoritative_product_count is None
    assert stats_no_manifest.get_record("catalog.product_count").status == EvidenceStatus.UNVERIFIED

    # With manifest whose failed_urls is empty
    clean_manifest = CrawlManifest(
        base_url="https://shop.example.com",
        total_discovered=2,
        discovered_urls=[all_col_accessible.canonical_url, unavailable_col.canonical_url],
        selected_urls=[all_col_accessible.canonical_url, unavailable_col.canonical_url],
        failed_urls=[],
    )
    stats_empty_failed = extract_product_statistics(
        products,
        records=[all_col_accessible, unavailable_col],
        manifest=clean_manifest,
        base_url="https://shop.example.com",
    )
    assert stats_empty_failed.count_type == "sampled"
    assert stats_empty_failed.authoritative_product_count is None
    assert stats_empty_failed.get_record("catalog.product_count").status == EvidenceStatus.UNVERIFIED
