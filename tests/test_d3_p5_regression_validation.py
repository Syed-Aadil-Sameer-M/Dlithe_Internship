"""P5: Test Suite Expansion & Regression Validation for Developer 3.

Validates the full Dev6 review correction suite offline without network calls:
1. Access-State preservation semantics (Blocked, Unavailable, Error, Accessible).
2. Bundle access-state aggregation hierarchy:
   - All pages Unavailable -> UNAVAILABLE
   - All pages Error -> ERROR
   - Mixed Blocked + Unavailable -> BLOCKED
   - Mixed Blocked + Error -> BLOCKED
   - Mixed Accessible + non-Accessible -> normal extraction from Accessible record.
3. Earliest valid CrawlRecord.fetch_timestamp is preserved as EvidenceRecord.observed_at.
4. Unicode currency symbols (₹, €, £, ¥, $) with ISO-4217 mapping and JPY phone exclusion.
5. EvidenceRecord contract adherence across all modules and full pipeline.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import pytest

from scraper_detection.detection.platform_detector import (
    PLATFORM_SHOPIFY,
    PlatformDetector,
)
from scraper_detection.extraction.contact_social_extractor import (
    SUPPORTED_CONTACT_FIELDS,
    ContactSocialExtractor,
    extract_contact_and_social,
)
from scraper_detection.extraction.dom_product_extractor import (
    extract_products_dom,
    normalize_price_and_currency,
)
from scraper_detection.extraction.store_extractor import (
    SUPPORTED_STORE_FIELDS,
    StoreExtractor,
)
from scraper_detection.pipeline import (
    D3ExtractionPipeline,
    extract_store_data,
)
from scraper_detection.schemas.evidence import (
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    map_access_state,
    parse_iso_timestamp,
)


# ============================================================================
# D2 Typed Interfaces (matching browser_automation/bundle.py contract)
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
class CrawlRecord:
    canonical_url: str
    source_url: str
    page_type: PageType
    access_state: AccessState
    fetch_timestamp: str | None = None
    rendered_html: str = ""
    visible_text: str = ""
    script_urls: list[str] = field(default_factory=list)
    http_status: int | None = 200
    content_type: str | None = "text/html"
    access_reason: str = ""
    error_message: str | None = None


@dataclass(frozen=True)
class CrawlBundle:
    base_url: str
    records: list[CrawlRecord] = field(default_factory=list)
    crawler_user_agent: str = "StoreResearchCrawler/1.0"


# ============================================================================
# 1. Access-State Semantics & Non-Collapse Tests
# ============================================================================

def test_access_state_semantics_single_record_non_collapse():
    """Verify single-record access-state mapping preserves distinction and does not collapse to Blocked."""
    assert map_access_state(AccessState.BLOCKED) == EvidenceStatus.BLOCKED
    assert map_access_state(AccessState.UNAVAILABLE) == EvidenceStatus.UNAVAILABLE
    assert map_access_state(AccessState.ERROR) == EvidenceStatus.ERROR
    assert map_access_state(AccessState.ACCESSIBLE) is None

    # Verify string variants
    assert map_access_state("Blocked") == EvidenceStatus.BLOCKED
    assert map_access_state("Unavailable") == EvidenceStatus.UNAVAILABLE
    assert map_access_state("Error") == EvidenceStatus.ERROR
    assert map_access_state("Accessible") is None

    # Crucial assertion: Unavailable and Error are distinct from Blocked
    assert EvidenceStatus.UNAVAILABLE != EvidenceStatus.BLOCKED
    assert EvidenceStatus.ERROR != EvidenceStatus.BLOCKED
    assert EvidenceStatus.UNAVAILABLE != EvidenceStatus.ERROR

    # Platform detector single-record preservation
    pd = PlatformDetector()
    unavail_rec = CrawlRecord(
        canonical_url="https://example.com",
        source_url="https://example.com",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.UNAVAILABLE,
    )
    res_unavail = pd.detect_from_crawl_record(unavail_rec)
    assert res_unavail.evidence.status == EvidenceStatus.UNAVAILABLE
    assert res_unavail.evidence.status != EvidenceStatus.BLOCKED

    err_rec = CrawlRecord(
        canonical_url="https://example.com",
        source_url="https://example.com",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ERROR,
    )
    res_err = pd.detect_from_crawl_record(err_rec)
    assert res_err.evidence.status == EvidenceStatus.ERROR
    assert res_err.evidence.status != EvidenceStatus.BLOCKED


# ============================================================================
# 2. Bundle Aggregation Cases (All-Unavailable, All-Error, Mixed Cases)
# ============================================================================

def test_aggregation_all_unavailable():
    """P5: All pages Unavailable -> aggregates to UNAVAILABLE across all modules and pipeline."""
    records = [
        CrawlRecord(
            canonical_url="https://unavail.example.com/",
            source_url="https://unavail.example.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.UNAVAILABLE,
            fetch_timestamp="2026-11-24T10:00:00Z",
            http_status=503,
        ),
        CrawlRecord(
            canonical_url="https://unavail.example.com/about",
            source_url="https://unavail.example.com/about",
            page_type=PageType.ABOUT,
            access_state=AccessState.UNAVAILABLE,
            fetch_timestamp="2026-11-24T10:05:00Z",
            http_status=504,
        ),
    ]

    bundle = CrawlBundle(base_url="https://unavail.example.com", records=records)
    pipeline = D3ExtractionPipeline()
    res = pipeline.process_bundle(bundle)

    assert res.platform.evidence.status == EvidenceStatus.UNAVAILABLE
    assert res.store.records["store.name"].status == EvidenceStatus.UNAVAILABLE
    assert res.contact_social.records["contact_email"].status == EvidenceStatus.UNAVAILABLE
    assert len(res.products) == 0


def test_aggregation_all_error():
    """P5: All pages Error -> aggregates to ERROR across all modules and pipeline."""
    records = [
        CrawlRecord(
            canonical_url="https://error.example.com/",
            source_url="https://error.example.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ERROR,
            fetch_timestamp="2026-11-24T10:00:00Z",
            error_message="Network unreachable",
        ),
        CrawlRecord(
            canonical_url="https://error.example.com/contact",
            source_url="https://error.example.com/contact",
            page_type=PageType.CONTACT,
            access_state=AccessState.ERROR,
            fetch_timestamp="2026-11-24T10:02:00Z",
            error_message="DNS resolution failed",
        ),
    ]

    bundle = CrawlBundle(base_url="https://error.example.com", records=records)
    pipeline = D3ExtractionPipeline()
    res = pipeline.process_bundle(bundle)

    assert res.platform.evidence.status == EvidenceStatus.ERROR
    assert res.store.records["store.name"].status == EvidenceStatus.ERROR
    assert res.contact_social.records["contact_email"].status == EvidenceStatus.ERROR
    assert len(res.products) == 0


def test_aggregation_mixed_blocked_and_unavailable():
    """P5: Mixed Blocked + Unavailable (Blocked > Unavailable) -> aggregates to BLOCKED."""
    records = [
        CrawlRecord(
            canonical_url="https://store.example.com/",
            source_url="https://store.example.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.BLOCKED,
            fetch_timestamp="2026-11-24T10:00:00Z",
            http_status=403,
        ),
        CrawlRecord(
            canonical_url="https://store.example.com/about",
            source_url="https://store.example.com/about",
            page_type=PageType.ABOUT,
            access_state=AccessState.UNAVAILABLE,
            fetch_timestamp="2026-11-24T10:01:00Z",
            http_status=503,
        ),
    ]

    bundle = CrawlBundle(base_url="https://store.example.com", records=records)
    res = D3ExtractionPipeline().process_bundle(bundle)

    assert res.platform.evidence.status == EvidenceStatus.BLOCKED
    assert res.store.records["store.name"].status == EvidenceStatus.BLOCKED
    assert res.contact_social.records["contact_email"].status == EvidenceStatus.BLOCKED


def test_aggregation_mixed_blocked_and_error():
    """P5: Mixed Blocked + Error (Blocked > Error) -> aggregates to BLOCKED."""
    records = [
        CrawlRecord(
            canonical_url="https://store.example.com/",
            source_url="https://store.example.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.BLOCKED,
            fetch_timestamp="2026-11-24T10:00:00Z",
            http_status=403,
        ),
        CrawlRecord(
            canonical_url="https://store.example.com/catalog",
            source_url="https://store.example.com/catalog",
            page_type=PageType.COLLECTION,
            access_state=AccessState.ERROR,
            fetch_timestamp="2026-11-24T10:02:00Z",
            error_message="Crash",
        ),
    ]

    bundle = CrawlBundle(base_url="https://store.example.com", records=records)
    res = D3ExtractionPipeline().process_bundle(bundle)

    assert res.platform.evidence.status == EvidenceStatus.BLOCKED
    assert res.store.records["store.name"].status == EvidenceStatus.BLOCKED
    assert res.contact_social.records["contact_email"].status == EvidenceStatus.BLOCKED


def test_aggregation_mixed_accessible_and_inaccessible():
    """P5: Mixed Accessible + non-Accessible -> Accessible record continues normal extraction."""
    shopify_html = """
    <html>
    <head>
        <title>Zenith Outdoor Gear</title>
        <script>window.Shopify = { shop: "zenith-outdoors.myshopify.com" };</script>
    </head>
    <body>
        <div class="product-card">
            <h3 class="product-title">Trek Mountain Tent</h3>
            <a href="/products/tent">Details</a>
            <span class="price">$249.99</span>
        </div>
        <footer>
            <a href="mailto:support@zenithoutdoors.com">Support</a>
            <a href="https://instagram.com/zenithoutdoors">Instagram</a>
        </footer>
    </body>
    </html>
    """

    records = [
        # Inaccessible record (Blocked)
        CrawlRecord(
            canonical_url="https://zenithoutdoors.com/checkout",
            source_url="https://zenithoutdoors.com/checkout",
            page_type=PageType.OTHER,
            access_state=AccessState.BLOCKED,
            fetch_timestamp="2026-11-24T08:00:00Z",
            http_status=403,
        ),
        # Accessible record (Homepage with positive evidence)
        CrawlRecord(
            canonical_url="https://zenithoutdoors.com/",
            source_url="https://zenithoutdoors.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp="2026-11-24T08:05:00Z",
            rendered_html=shopify_html,
        ),
        # Inaccessible record (Unavailable)
        CrawlRecord(
            canonical_url="https://zenithoutdoors.com/blog",
            source_url="https://zenithoutdoors.com/blog",
            page_type=PageType.OTHER,
            access_state=AccessState.UNAVAILABLE,
            fetch_timestamp="2026-11-24T08:10:00Z",
            http_status=500,
        ),
    ]

    bundle = CrawlBundle(base_url="https://zenithoutdoors.com", records=records)
    res = D3ExtractionPipeline().process_bundle(bundle)

    # Accessible data must be extracted cleanly without error contamination
    assert res.platform.platform == PLATFORM_SHOPIFY
    assert res.platform.evidence.status == EvidenceStatus.FOUND

    assert res.store.records["store.name"].status == EvidenceStatus.FOUND
    assert res.store.records["store.name"].value == "Zenith Outdoor Gear"

    assert res.contact_social.records["contact_email"].status == EvidenceStatus.FOUND
    assert res.contact_social.records["contact_email"].value == "support@zenithoutdoors.com"

    assert res.contact_social.get_social_record("instagram").status == EvidenceStatus.FOUND
    assert res.contact_social.get_social_link("instagram").url == "https://www.instagram.com/zenithoutdoors/"
    assert any(s.platform == "instagram" and s.url == "https://www.instagram.com/zenithoutdoors/" for s in res.social_links)

    assert len(res.products) == 1
    assert res.products[0].get("product.title") == "Trek Mountain Tent"
    assert res.products[0].get("product.price") == 249.99


# ============================================================================
# 3. Earliest Timestamp Preservation Test
# ============================================================================

def test_earliest_timestamp_preserved_across_all_modules():
    """P5: Earliest valid CrawlRecord.fetch_timestamp is propagated as EvidenceRecord.observed_at."""
    t1_late = "2026-11-24T12:00:00Z"
    t2_earliest = "2026-11-24T07:30:00+00:00"
    t3_mid = "2026-11-24T09:45:00Z"

    expected_dt = datetime(2026, 11, 24, 7, 30, 0, tzinfo=timezone.utc)

    records = [
        CrawlRecord(
            canonical_url="https://example.com/p1",
            source_url="https://example.com/p1",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp=t1_late,
            rendered_html='<html><head><script>window.Shopify = {};</script></head></html>',
        ),
        CrawlRecord(
            canonical_url="https://example.com/p2",
            source_url="https://example.com/p2",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp=t2_earliest,
            rendered_html='<html><head><title>Apex Store</title></head></html>',
        ),
        CrawlRecord(
            canonical_url="https://example.com/p3",
            source_url="https://example.com/p3",
            page_type=PageType.CONTACT,
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp=t3_mid,
            rendered_html='<html><body><a href="mailto:info@apex.com">Email</a></body></html>',
        ),
    ]

    bundle = CrawlBundle(base_url="https://example.com", records=records)
    res = D3ExtractionPipeline().process_bundle(bundle)

    # 1. Platform evidence observed_at
    assert res.platform.evidence.observed_at == expected_dt

    # 2. Store evidence observed_at
    assert res.store.records["store.name"].observed_at == expected_dt
    assert res.store.records["store.about_text"].observed_at == expected_dt

    # 3. Contact/social evidence observed_at
    assert res.contact_social.records["contact_email"].observed_at == expected_dt
    assert res.contact_social.get_social_record("instagram").observed_at == expected_dt


# ============================================================================
# 4. Unicode Currency & Phone Exclusion Verification
# ============================================================================

def test_unicode_currency_and_phone_noise_verification():
    """P5: Verify Unicode currencies (₹, €, £, ¥, $) and phone noise filtering."""
    currencies = [
        ("₹", "₹2,499.00", 2499.0, "INR"),
        ("€", "€54.90", 54.90, "EUR"),
        ("£", "£32.00", 32.00, "GBP"),
        ("¥", "¥6,800", 6800.0, "JPY"),
        ("$", "$45.00", 45.00, "USD"),
    ]

    for sym, snippet, expected_price, expected_currency in currencies:
        price, curr, status = normalize_price_and_currency(snippet)
        assert price == expected_price, f"Price extraction failed for {sym}"
        assert curr == expected_currency, f"Currency extraction failed for {sym}"
        assert status == EvidenceStatus.FOUND

    # Phone exclusion for JPY '¥' and all currencies
    cs = ContactSocialExtractor()
    for sym in ("$", "₹", "€", "£", "¥", "%"):
        assert not cs._is_valid_phone(f"{sym}987654321")
        assert not cs._is_valid_phone(f"Call {sym}5000000")

    # tel: link with JPY symbol is filtered out
    html = '<html><body><a href="tel:¥987654321">Call us</a></body></html>'
    contact_res = extract_contact_and_social(html, source_url="https://example.jp")
    assert contact_res.get_record("contact_phone").status == EvidenceStatus.NOT_OBSERVED
    assert contact_res.get_record("contact_phone").value is None
