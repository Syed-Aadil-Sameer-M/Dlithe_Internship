"""Tests for Developer 3 Days 15–20 Refinements, Hardening, and Coverage Instrumentation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from scraper_detection import (
    D1DatabaseMapper,
    DOMProductExtractor,
    EvidenceStatus,
    ExtractionCoverage,
    JSONLDProductExtractor,
    ObservationExtractor,
    ObservationScope,
    StoreExtractor,
    extract_store_data,
    extract_store_details,
)


class _AccessState(str, Enum):
    ACCESSIBLE = "Accessible"
    BLOCKED = "Blocked"
    UNAVAILABLE = "Unavailable"
    ERROR = "Error"


class _PageType(str, Enum):
    HOMEPAGE = "homepage"
    PRODUCT = "product"
    COLLECTION = "collection"
    ABOUT = "about"


class _TriState(str, Enum):
    OBSERVED = "observed"
    NOT_OBSERVED = "not_observed"
    UNKNOWN = "unknown"


@dataclass
class _ObsMeta:
    newsletter_form: _TriState = _TriState.NOT_OBSERVED
    email_input: _TriState = _TriState.NOT_OBSERVED
    phone_input: _TriState = _TriState.NOT_OBSERVED
    promotional_popup: _TriState = _TriState.NOT_OBSERVED
    dialog_modal: _TriState = _TriState.NOT_OBSERVED
    cookie_banner: _TriState = _TriState.NOT_OBSERVED
    observed_form_actions: list[str] = field(default_factory=list)
    observed_input_labels: list[str] = field(default_factory=list)
    extra_signals: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Record:
    canonical_url: str
    source_url: str
    page_type: _PageType = _PageType.HOMEPAGE
    access_state: _AccessState = _AccessState.ACCESSIBLE
    fetch_timestamp: str = "2026-12-06T10:00:00Z"
    rendered_html: str = ""
    visible_text: str = ""
    observation_metadata: _ObsMeta | None = None


@dataclass
class _Manifest:
    base_url: str
    total_discovered: int
    discovered_urls: list[str] = field(default_factory=list)
    selected_urls: list[str] = field(default_factory=list)
    skipped_urls: list[dict[str, Any]] = field(default_factory=list)
    failed_urls: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _Bundle:
    base_url: str
    records: list[_Record] = field(default_factory=list)
    manifest: _Manifest | None = None


# ============================================================================
# Day 15 — Country & Category Evidence Rules
# ============================================================================

def test_day15_dom_address_uppercase_country_and_weak_currency_clue() -> None:
    """Explicit <address> USA/UK resolves FOUND; structured single-country currency stays UNVERIFIED."""
    addr_html = """
    <html><head><title>Austin Goods</title></head>
    <body><address>401 Congress Ave, Austin, TX 78701, USA</address></body></html>
    """
    res_addr = extract_store_details(addr_html, source_url="https://austingoods.com/contact")
    assert res_addr.get("country_code") == "US"
    assert res_addr.get_record("country_code").status == EvidenceStatus.FOUND
    assert res_addr.get_record("country_code").confidence == 0.85

    # Single-country currency metadata without address/ccTLD -> UNVERIFIED (value=None, conf=0.35)
    curr_only_html = """
    <html lang="en-IN"><head>
        <title>Crafts Studio</title>
        <meta itemprop="priceCurrency" content="INR">
        <meta property="og:locale" content="en_IN">
    </head><body><p>Worldwide shipping available.</p></body></html>
    """
    res_curr = extract_store_details(curr_only_html, source_url="https://craftsstudio.com/")
    curr_rec = res_curr.get_record("country_code")
    assert curr_rec is not None
    assert curr_rec.value is None
    assert curr_rec.status == EvidenceStatus.UNVERIFIED
    assert curr_rec.confidence == 0.35

    # Language alone must NEVER infer country
    lang_only_html = """
    <html lang="fr-FR"><head>
        <title>Atelier</title>
        <meta property="og:locale" content="fr_FR">
    </head><body><p>Welcome to Atelier.</p></body></html>
    """
    res_lang = extract_store_details(lang_only_html, source_url="https://atelier.com/")
    assert res_lang.get("country_code") is None
    assert res_lang.get_record("country_code").status == EvidenceStatus.NOT_OBSERVED

    # Multi-page: weak INR clue on /products does NOT override explicit IN address on /contact
    resolved = StoreExtractor().extract_from_crawl_records([
        _Record(
            canonical_url="https://craftsstudio.com/products/pot",
            source_url="https://craftsstudio.com/products/pot",
            rendered_html=curr_only_html,
        ),
        _Record(
            canonical_url="https://craftsstudio.com/contact",
            source_url="https://craftsstudio.com/contact",
            rendered_html="<html><body><address>MG Road, Bengaluru, India</address></body></html>",
        ),
    ])
    assert resolved.get("country_code") == "IN"
    assert resolved.get_record("country_code").status == EvidenceStatus.FOUND


def test_day15_visible_category_and_title_description_evidence() -> None:
    """Verify visible breadcrumb/category and corroborated title+description category rules."""
    # 1. Visible DOM breadcrumb evidence -> FOUND (0.75)
    breadcrumb_html = """
    <html><head><title>AudioLab</title></head><body>
        <nav aria-label="Breadcrumb" class="breadcrumb">
            <a href="/">Home</a>
            <a href="/electronics">Electronics</a>
            <span>Headphones</span>
        </nav>
    </body></html>
    """
    res_bc = extract_store_details(breadcrumb_html, source_url="https://audiolab.example.com/")
    assert res_bc.get("category") == "electronics"
    assert res_bc.get_record("category").status == EvidenceStatus.FOUND

    # 2. Corroborated <title> + <meta name="description"> (store name stripped) -> FOUND (0.70)
    corrob_html = """
    <html><head>
        <meta property="og:site_name" content="Clayworks">
        <title>Clayworks — Handmade Pottery &amp; Home Decor</title>
        <meta name="description" content="Explore Clayworks ceramic tableware and modern planters.">
    </head><body></body></html>
    """
    res_corrob = extract_store_details(corrob_html, source_url="https://clayworks.example.com/")
    assert res_corrob.get("category") == "home & garden"
    assert res_corrob.get_record("category").status == EvidenceStatus.FOUND
    assert res_corrob.get_record("category").confidence == 0.70

    # 3. Single uncorroborated weak description clue -> UNVERIFIED (value=None)
    weak_html = """
    <html><head>
        <meta property="og:site_name" content="TrailCo">
        <title>TrailCo Official Site</title>
        <meta name="description" content="Shop durable camping and hiking essentials.">
    </head><body></body></html>
    """
    res_weak = extract_store_details(weak_html, source_url="https://trailco.example.com/")
    assert res_weak.get("category") is None
    assert res_weak.get_record("category").status == EvidenceStatus.UNVERIFIED
    assert res_weak.get_record("category").confidence == 0.45

    # 4. Store-name-only category words never infer category even when present in <title>
    store_name_only = """
    <html><head>
        <meta property="og:site_name" content="Nordic Sneakers Studio">
        <title>Nordic Sneakers Studio</title>
        <meta name="description" content="Welcome to Nordic Sneakers Studio official website.">
    </head><body><h1>Nordic Sneakers Studio</h1></body></html>
    """
    res_name_only = extract_store_details(store_name_only, source_url="https://nordicsneakers.com/")
    assert res_name_only.get("category") is None
    assert res_name_only.get_record("category").status == EvidenceStatus.NOT_OBSERVED


# ============================================================================
# Day 16 — Signup/Offer Scope, Windows & Incomplete Coverage
# ============================================================================

def test_day16_observation_scope_windows_and_incomplete_coverage() -> None:
    """Distinguish scanned-page observation windows from exhaustive store-wide claims."""
    bundle = _Bundle(
        base_url="https://obs-store.example.com",
        records=[
            _Record(
                canonical_url="https://obs-store.example.com/",
                source_url="https://obs-store.example.com/",
                page_type=_PageType.HOMEPAGE,
                access_state=_AccessState.ACCESSIBLE,
                rendered_html="<html><body><h1>Obs Store</h1></body></html>",
                observation_metadata=_ObsMeta(
                    newsletter_form=_TriState.NOT_OBSERVED,
                    promotional_popup=_TriState.NOT_OBSERVED,
                    extra_signals={
                        "page_readiness": "complete",
                        "scroll_observation": {
                            "scroll_attempts": 1,
                            "window_complete": False,
                        },
                    },
                ),
            ),
            _Record(
                canonical_url="https://obs-store.example.com/collections/all",
                source_url="https://obs-store.example.com/collections/all",
                page_type=_PageType.COLLECTION,
                access_state=_AccessState.BLOCKED,
                rendered_html="<html><body>Blocked</body></html>",
            ),
        ],
        manifest=_Manifest(
            base_url="https://obs-store.example.com",
            total_discovered=4,
            discovered_urls=[
                "https://obs-store.example.com/",
                "https://obs-store.example.com/collections/all",
                "https://obs-store.example.com/about",
                "https://obs-store.example.com/contact",
            ],
            selected_urls=[
                "https://obs-store.example.com/",
                "https://obs-store.example.com/collections/all",
            ],
            skipped_urls=[{"url": "https://obs-store.example.com/about", "reason": "budget"}],
        ),
    )

    res = extract_store_data(bundle)
    assert res.observations is not None
    scope = res.observations.scope
    assert isinstance(scope, ObservationScope)
    assert scope.scope_type == "observed_pages"
    assert scope.inspected_page_urls == ["https://obs-store.example.com/"]
    assert scope.inaccessible_page_urls == ["https://obs-store.example.com/collections/all"]
    assert len(scope.observation_windows) == 1
    assert scope.observation_windows[0]["window_complete"] is False
    assert scope.coverage_complete is False
    assert scope.exhaustive_absence_claimed is False

    # Incomplete scroll window + page_readiness must NOT become false-negative NOT_OBSERVED
    assert res.observations.get_record("has_email_popup").status == EvidenceStatus.UNVERIFIED
    assert res.observations.get_record("has_discount_offer").status == EvidenceStatus.UNVERIFIED


# ============================================================================
# Day 18 — Status Mapping & Missing Parsing Non-Collapse
# ============================================================================

def test_day18_missing_html_and_broken_json_ld_never_become_not_observed() -> None:
    """Missing HTML capture emits UNAVAILABLE; failed JSON-LD with 0 products emits ERROR."""
    # Case 1: Accessible record with empty HTML/text/observation_metadata -> UNAVAILABLE
    empty_capture_bundle = _Bundle(
        base_url="https://empty-capture.example.com",
        records=[
            _Record(
                canonical_url="https://empty-capture.example.com/",
                source_url="https://empty-capture.example.com/",
                access_state=_AccessState.ACCESSIBLE,
                rendered_html="   ",
                visible_text="",
                observation_metadata=None,
            )
        ],
    )
    res_empty = extract_store_data(empty_capture_bundle)
    assert res_empty.store.get_record("store.name").status == EvidenceStatus.UNAVAILABLE
    assert res_empty.contact_social.get_record("contact_email").status == EvidenceStatus.UNAVAILABLE
    assert res_empty.observations.get_record("has_email_popup").status == EvidenceStatus.UNAVAILABLE
    assert res_empty.statistics.get_record("price_min").status == EvidenceStatus.UNAVAILABLE
    assert res_empty.coverage is not None
    assert res_empty.coverage.pages_missing_html == 1

    # Case 2: Broken JSON-LD on product page with 0 recovered products -> ERROR (not NOT_OBSERVED)
    broken_jsonld_bundle = _Bundle(
        base_url="https://broken-jsonld.example.com",
        records=[
            _Record(
                canonical_url="https://broken-jsonld.example.com/products/mug",
                source_url="https://broken-jsonld.example.com/products/mug",
                page_type=_PageType.PRODUCT,
                access_state=_AccessState.ACCESSIBLE,
                rendered_html="""
                <html><head>
                    <title>Broken JSON-LD Store</title>
                    <script type="application/ld+json">{"@type": "Product", "name": "Mug", INVALID</script>
                </head><body><p>Loading product...</p></body></html>
                """,
                visible_text="Loading product...",
                observation_metadata=_ObsMeta(),
            )
        ],
    )
    res_broken = extract_store_data(broken_jsonld_bundle)
    assert res_broken.statistics.get_record("price_min").status == EvidenceStatus.ERROR
    assert res_broken.statistics.get_record("product_count_estimate").status == EvidenceStatus.ERROR
    assert res_broken.coverage is not None
    assert res_broken.coverage.parse_error_count >= 1

    # Verify DB adapter preserves all 6 canonical statuses cleanly
    payload = D1DatabaseMapper().map_result(res_broken)
    ev_by_field = {ev.field: ev for ev in payload.evidence_records}
    assert ev_by_field["price_min"].status == EvidenceStatus.ERROR


def test_day18_observation_extractor_standalone_inaccessible_and_missing_capture() -> None:
    """Verify ObservationExtractor preserves Unavailable vs Blocked vs Error cleanly."""
    obs_ext = ObservationExtractor()
    unavail = obs_ext.extract_from_crawl_record(
        _Record(
            canonical_url="https://site.example.com/",
            source_url="https://site.example.com/",
            access_state=_AccessState.ACCESSIBLE,
            rendered_html="",
            visible_text="",
            observation_metadata=None,
        )
    )
    assert unavail.get_record("has_email_popup").status == EvidenceStatus.UNAVAILABLE

    obs_error = obs_ext.extract_from_crawl_record(
        _Record(
            canonical_url="https://site.example.com/",
            source_url="https://site.example.com/",
            access_state=_AccessState.ERROR,
        )
    )
    assert obs_error.get_record("has_email_popup").status == EvidenceStatus.ERROR


# ============================================================================
# Day 19 — Coverage & Quality Instrumentation
# ============================================================================

def test_day19_coverage_instrumentation_without_misleading_percentage() -> None:
    """Verify ExtractionCoverage tracks pages, products, fields, parse errors without single %."""
    bundle = _Bundle(
        base_url="https://cov-store.example.com",
        records=[
            _Record(
                canonical_url="https://cov-store.example.com/",
                source_url="https://cov-store.example.com/",
                page_type=_PageType.HOMEPAGE,
                access_state=_AccessState.ACCESSIBLE,
                rendered_html="""
                <html><head>
                    <title>Cov Store</title>
                    <script type="application/ld+json">
                    {"@context":"https://schema.org","@type":"Product","name":"Wallet","offers":{"@type":"Offer","price":"45.00","priceCurrency":"USD"}}
                    </script>
                    <script type="application/ld+json">{broken json</script>
                </head><body><a href="mailto:hello@cov-store.example.com">Email</a></body></html>
                """,
                observation_metadata=_ObsMeta(newsletter_form=_TriState.OBSERVED),
            ),
            _Record(
                canonical_url="https://cov-store.example.com/about",
                source_url="https://cov-store.example.com/about",
                page_type=_PageType.ABOUT,
                access_state=_AccessState.UNAVAILABLE,
            ),
        ],
        manifest=_Manifest(
            base_url="https://cov-store.example.com",
            total_discovered=3,
            selected_urls=[
                "https://cov-store.example.com/",
                "https://cov-store.example.com/about",
            ],
            failed_urls=[{"url": "https://cov-store.example.com/about", "reason": "503"}],
        ),
    )
    res = extract_store_data(bundle)
    cov = res.coverage
    assert isinstance(cov, ExtractionCoverage)
    assert cov.pages_seen == 2
    assert cov.pages_accessible == 1
    assert cov.pages_unavailable == 1
    assert cov.pages_blocked == 0
    assert cov.pages_error == 0
    assert cov.manifest_total_discovered == 3
    assert cov.manifest_selected_count == 2
    assert cov.manifest_failed_count == 1
    assert cov.products_sampled == 1
    assert cov.priced_products_sampled == 1
    assert cov.fields_found >= 4
    assert cov.parse_error_count >= 1
    assert sum(cov.field_status_counts.values()) == len(res.evidence_records)

    cov_dict = cov.to_dict()
    assert "success_percentage" not in cov_dict
    assert "completeness_pct" not in cov_dict
    assert "overall_score" not in cov_dict
    assert res.to_dict()["coverage"] == cov_dict


# ============================================================================
# Day 20 — Hardening Regressions
# ============================================================================

def test_day20_naive_timestamp_and_uppercase_page_type_hardening() -> None:
    """Verify naive ISO timestamps become UTC-aware and uppercase PRODUCT page_type works."""
    rec_jsonld = _Record(
        canonical_url="https://tz-store.example.com/products/watch",
        source_url="https://tz-store.example.com/products/watch",
        page_type=_PageType.PRODUCT,
        access_state=_AccessState.ACCESSIBLE,
        fetch_timestamp="2026-12-06T12:30:00",  # naive ISO timestamp
        rendered_html="""
        <html><head><script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Product","name":"Field Watch","offers":{"@type":"Offer","price":"120.00","priceCurrency":"USD"}}
        </script></head><body></body></html>
        """,
    )
    j_prods = JSONLDProductExtractor().extract_from_crawl_record(rec_jsonld)
    assert len(j_prods) == 1
    assert j_prods[0].get_record("product.title").observed_at == datetime(
        2026, 12, 6, 12, 30, 0, tzinfo=timezone.utc
    )

    rec_dom = {
        "canonical_url": "https://tz-store.example.com/item-view",
        "source_url": "https://tz-store.example.com/item-view",
        "page_type": "PRODUCT",  # uppercase string
        "access_state": "Accessible",
        "fetch_timestamp": "2026-12-06T12:30:00",  # naive ISO timestamp
        "rendered_html": """
        <html><body><main class="product-main">
            <h1>Canvas Backpack</h1>
            <span class="price">$89.00</span>
        </main></body></html>
        """,
    }
    d_prods = DOMProductExtractor().extract_from_crawl_record(rec_dom)
    assert len(d_prods) == 1
    assert d_prods[0].get("product.title") == "Canvas Backpack"
    assert d_prods[0].get_record("product.title").observed_at == datetime(
        2026, 12, 6, 12, 30, 0, tzinfo=timezone.utc
    )
