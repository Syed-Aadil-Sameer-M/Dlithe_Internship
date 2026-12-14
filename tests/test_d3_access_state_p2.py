"""Unit tests for P2: Access-State Aggregation Logic & Coverage (Developer 3).

Verifies bundle-level aggregation when multiple CrawlRecords are processed:
1. All-Unavailable bundle -> aggregate status UNAVAILABLE
2. All-Error bundle -> aggregate status ERROR
3. Mixed Blocked + Unavailable bundle (no accessible records) -> aggregate status BLOCKED
4. Mixed Blocked + Error bundle (no accessible records) -> aggregate status BLOCKED
5. Mixed Unavailable + Error bundle (no accessible records) -> aggregate status UNAVAILABLE
6. Mixed Accessible + Inaccessible records -> Accessible record still takes normal extraction path

Verifies across:
- PlatformDetector.detect_from_crawl_records()
- StoreExtractor.extract_from_crawl_records()
- ContactSocialExtractor.extract_from_crawl_records()
- D3ExtractionPipeline / extract_store_data()
"""

from dataclasses import dataclass, field
from enum import Enum
import pytest

from scraper_detection.detection.platform_detector import (
    PlatformDetector,
)
from scraper_detection.extraction.contact_social_extractor import (
    SUPPORTED_CONTACT_FIELDS,
    ContactSocialExtractor,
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
)


# ============================================================================
# D2 Typed Interfaces (matching browser_automation/bundle.py exactly)
# ============================================================================

class AccessState(str, Enum):
    """Classification of page accessibility from D2."""
    ACCESSIBLE = "Accessible"
    BLOCKED = "Blocked"
    UNAVAILABLE = "Unavailable"
    ERROR = "Error"


class PageType(str, Enum):
    """Semantic page roles from D2."""
    HOMEPAGE = "homepage"
    COLLECTION = "collection"
    PRODUCT = "product"
    ABOUT = "about"
    CONTACT = "contact"
    OTHER = "other"


@dataclass(frozen=True)
class CrawlRecord:
    """Page-level crawl artifact matching D2 CrawlRecord contract."""
    canonical_url: str
    source_url: str
    page_type: PageType
    access_state: AccessState
    fetch_timestamp: str  # ISO 8601 UTC string
    rendered_html: str = ""
    visible_text: str = ""
    script_urls: list[str] = field(default_factory=list)
    http_status: int | None = 200
    content_type: str | None = "text/html"
    access_reason: str = ""
    error_message: str | None = None


@dataclass(frozen=True)
class CrawlBundle:
    """Store-level crawl bundle produced by D2 crawler."""
    base_url: str
    records: list[CrawlRecord] = field(default_factory=list)
    crawler_user_agent: str = "StoreResearchCrawler/1.0"


# ============================================================================
# 1. All-Unavailable Bundle Tests
# ============================================================================

def test_all_unavailable_bundle_aggregation():
    """Verify all-Unavailable bundle aggregates to UNAVAILABLE across all extractors."""
    records = [
        CrawlRecord(
            canonical_url="https://down-store.com/",
            source_url="https://down-store.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.UNAVAILABLE,
            fetch_timestamp="2026-11-22T10:00:00Z",
            http_status=503,
            access_reason="503 Service Unavailable",
        ),
        CrawlRecord(
            canonical_url="https://down-store.com/about",
            source_url="https://down-store.com/about",
            page_type=PageType.ABOUT,
            access_state=AccessState.UNAVAILABLE,
            fetch_timestamp="2026-11-22T10:01:00Z",
            http_status=504,
            access_reason="504 Gateway Timeout",
        ),
    ]

    # Platform Detector
    pd = PlatformDetector()
    plat_res = pd.detect_from_crawl_records(records)
    assert plat_res.evidence.status == EvidenceStatus.UNAVAILABLE
    assert plat_res.evidence.value is None

    # Store Extractor
    se = StoreExtractor()
    store_res = se.extract_from_crawl_records(records)
    for fld in SUPPORTED_STORE_FIELDS:
        assert store_res.get_record(fld).status == EvidenceStatus.UNAVAILABLE
        assert store_res.get_record(fld).value is None

    # Contact & Social Extractor
    ce = ContactSocialExtractor()
    cs_res = ce.extract_from_crawl_records(records)
    for fld in SUPPORTED_CONTACT_FIELDS:
        assert cs_res.get_record(fld).status == EvidenceStatus.UNAVAILABLE
        assert cs_res.get_record(fld).value is None

    # Full Pipeline
    bundle = CrawlBundle(base_url="https://down-store.com", records=records)
    pipeline_res = extract_store_data(bundle)
    assert pipeline_res.platform.evidence.status == EvidenceStatus.UNAVAILABLE
    assert pipeline_res.store.records["store.name"].status == EvidenceStatus.UNAVAILABLE
    assert pipeline_res.contact_social.records["contact_email"].status == EvidenceStatus.UNAVAILABLE
    assert len(pipeline_res.products) == 0


# ============================================================================
# 2. All-Error Bundle Tests
# ============================================================================

def test_all_error_bundle_aggregation():
    """Verify all-Error bundle aggregates to ERROR across all extractors."""
    records = [
        CrawlRecord(
            canonical_url="https://error-store.com/",
            source_url="https://error-store.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ERROR,
            fetch_timestamp="2026-11-22T10:00:00Z",
            http_status=None,
            error_message="DNS failure: ENOTFOUND",
        ),
        CrawlRecord(
            canonical_url="https://error-store.com/contact",
            source_url="https://error-store.com/contact",
            page_type=PageType.CONTACT,
            access_state=AccessState.ERROR,
            fetch_timestamp="2026-11-22T10:01:00Z",
            http_status=None,
            error_message="Browser crash",
        ),
    ]

    # Platform Detector
    pd = PlatformDetector()
    plat_res = pd.detect_from_crawl_records(records)
    assert plat_res.evidence.status == EvidenceStatus.ERROR
    assert plat_res.evidence.value is None

    # Store Extractor
    se = StoreExtractor()
    store_res = se.extract_from_crawl_records(records)
    for fld in SUPPORTED_STORE_FIELDS:
        assert store_res.get_record(fld).status == EvidenceStatus.ERROR
        assert store_res.get_record(fld).value is None

    # Contact & Social Extractor
    ce = ContactSocialExtractor()
    cs_res = ce.extract_from_crawl_records(records)
    for fld in SUPPORTED_CONTACT_FIELDS:
        assert cs_res.get_record(fld).status == EvidenceStatus.ERROR
        assert cs_res.get_record(fld).value is None

    # Full Pipeline
    bundle = CrawlBundle(base_url="https://error-store.com", records=records)
    pipeline_res = extract_store_data(bundle)
    assert pipeline_res.platform.evidence.status == EvidenceStatus.ERROR
    assert pipeline_res.store.records["store.name"].status == EvidenceStatus.ERROR
    assert pipeline_res.contact_social.records["contact_email"].status == EvidenceStatus.ERROR
    assert len(pipeline_res.products) == 0


# ============================================================================
# 3. Mixed Blocked + Unavailable Bundle Tests (Blocked > Unavailable)
# ============================================================================

def test_mixed_blocked_and_unavailable_aggregates_to_blocked():
    """Verify Blocked takes priority over Unavailable when no records are Accessible."""
    records = [
        CrawlRecord(
            canonical_url="https://mixed-store.com/",
            source_url="https://mixed-store.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.BLOCKED,
            fetch_timestamp="2026-11-22T10:00:00Z",
            http_status=403,
            access_reason="Cloudflare Turnstile",
        ),
        CrawlRecord(
            canonical_url="https://mixed-store.com/about",
            source_url="https://mixed-store.com/about",
            page_type=PageType.ABOUT,
            access_state=AccessState.UNAVAILABLE,
            fetch_timestamp="2026-11-22T10:01:00Z",
            http_status=500,
            access_reason="500 Internal Server Error",
        ),
    ]

    # Platform Detector
    pd = PlatformDetector()
    plat_res = pd.detect_from_crawl_records(records)
    assert plat_res.evidence.status == EvidenceStatus.BLOCKED
    assert plat_res.evidence.value is None

    # Store Extractor
    se = StoreExtractor()
    store_res = se.extract_from_crawl_records(records)
    for fld in SUPPORTED_STORE_FIELDS:
        assert store_res.get_record(fld).status == EvidenceStatus.BLOCKED
        assert store_res.get_record(fld).value is None

    # Contact & Social Extractor
    ce = ContactSocialExtractor()
    cs_res = ce.extract_from_crawl_records(records)
    for fld in SUPPORTED_CONTACT_FIELDS:
        assert cs_res.get_record(fld).status == EvidenceStatus.BLOCKED
        assert cs_res.get_record(fld).value is None

    # Full Pipeline
    bundle = CrawlBundle(base_url="https://mixed-store.com", records=records)
    pipeline_res = extract_store_data(bundle)
    assert pipeline_res.platform.evidence.status == EvidenceStatus.BLOCKED
    assert pipeline_res.store.records["store.name"].status == EvidenceStatus.BLOCKED
    assert pipeline_res.contact_social.records["contact_email"].status == EvidenceStatus.BLOCKED


# ============================================================================
# 4. Mixed Blocked + Error Bundle Tests (Blocked > Error)
# ============================================================================

def test_mixed_blocked_and_error_aggregates_to_blocked():
    """Verify Blocked takes priority over Error when no records are Accessible."""
    records = [
        CrawlRecord(
            canonical_url="https://mixed-store.com/",
            source_url="https://mixed-store.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.BLOCKED,
            fetch_timestamp="2026-11-22T10:00:00Z",
            http_status=403,
            access_reason="WAF block",
        ),
        CrawlRecord(
            canonical_url="https://mixed-store.com/catalog",
            source_url="https://mixed-store.com/catalog",
            page_type=PageType.COLLECTION,
            access_state=AccessState.ERROR,
            fetch_timestamp="2026-11-22T10:01:00Z",
            http_status=None,
            error_message="Browser timeout",
        ),
    ]

    pd = PlatformDetector()
    assert pd.detect_from_crawl_records(records).evidence.status == EvidenceStatus.BLOCKED

    se = StoreExtractor()
    assert se.extract_from_crawl_records(records)["store.name"].status == EvidenceStatus.BLOCKED

    ce = ContactSocialExtractor()
    assert ce.extract_from_crawl_records(records)["contact_email"].status == EvidenceStatus.BLOCKED


# ============================================================================
# 5. Mixed Unavailable + Error Bundle Tests (Unavailable > Error)
# ============================================================================

def test_mixed_unavailable_and_error_aggregates_to_unavailable():
    """Verify Unavailable takes priority over Error when no records are Accessible."""
    records = [
        CrawlRecord(
            canonical_url="https://mixed-store.com/",
            source_url="https://mixed-store.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.UNAVAILABLE,
            fetch_timestamp="2026-11-22T10:00:00Z",
            http_status=500,
        ),
        CrawlRecord(
            canonical_url="https://mixed-store.com/error",
            source_url="https://mixed-store.com/error",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ERROR,
            fetch_timestamp="2026-11-22T10:01:00Z",
            http_status=None,
            error_message="Crawl failed",
        ),
    ]

    pd = PlatformDetector()
    assert pd.detect_from_crawl_records(records).evidence.status == EvidenceStatus.UNAVAILABLE

    se = StoreExtractor()
    assert se.extract_from_crawl_records(records)["store.name"].status == EvidenceStatus.UNAVAILABLE

    ce = ContactSocialExtractor()
    assert ce.extract_from_crawl_records(records)["contact_email"].status == EvidenceStatus.UNAVAILABLE


# ============================================================================
# 6. Mixed Accessible + Inaccessible Bundle (Accessible preserved)
# ============================================================================

def test_accessible_record_preserved_in_mixed_bundle():
    """Verify that an Accessible record takes normal extraction path when mixed with inaccessible records."""
    shopify_html = """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Artisan Crafts Store | Handcrafted Goods</title>
        <script src="https://cdn.shopify.com/s/files/1/0000/files/theme.js"></script>
        <script>window.Shopify = window.Shopify || {};</script>
    </head>
    <body>
        <header><h1>Artisan Crafts Store</h1></header>
        <footer>
            <a href="mailto:hello@artisancrafts.com">Email Us</a>
            <a href="https://instagram.com/artisancrafts">Instagram</a>
        </footer>
    </body>
    </html>
    """

    records = [
        # Record 1: Accessible Homepage with positive evidence
        CrawlRecord(
            canonical_url="https://artisan-crafts.com/",
            source_url="https://artisan-crafts.com/",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp="2026-11-22T10:00:00Z",
            rendered_html=shopify_html,
            script_urls=["https://cdn.shopify.com/s/files/1/0000/files/theme.js"],
        ),
        # Record 2: Blocked checkout page
        CrawlRecord(
            canonical_url="https://artisan-crafts.com/checkout",
            source_url="https://artisan-crafts.com/checkout",
            page_type=PageType.OTHER,
            access_state=AccessState.BLOCKED,
            fetch_timestamp="2026-11-22T10:01:00Z",
            http_status=403,
            access_reason="WAF Block",
        ),
        # Record 3: Unavailable about page
        CrawlRecord(
            canonical_url="https://artisan-crafts.com/pages/about",
            source_url="https://artisan-crafts.com/pages/about",
            page_type=PageType.ABOUT,
            access_state=AccessState.UNAVAILABLE,
            fetch_timestamp="2026-11-22T10:02:00Z",
            http_status=500,
        ),
    ]

    # Platform detection should succeed (FOUND Shopify) despite blocked/unavailable records
    pd = PlatformDetector()
    plat_res = pd.detect_from_crawl_records(records)
    assert plat_res.evidence.status == EvidenceStatus.FOUND
    assert plat_res.platform == "Shopify"
    assert plat_res.evidence.value == "Shopify"

    # Store extraction should succeed for store.name from accessible page
    se = StoreExtractor()
    store_res = se.extract_from_crawl_records(records)
    assert store_res.get_record("store.name").status == EvidenceStatus.FOUND
    assert "Artisan Crafts" in store_res.get("store.name")

    # Contact extraction should succeed for email and instagram from accessible page
    ce = ContactSocialExtractor()
    cs_res = ce.extract_from_crawl_records(records)
    assert cs_res.get_record("contact_email").status == EvidenceStatus.FOUND
    assert cs_res.get("contact_email") == "hello@artisancrafts.com"
    assert cs_res.get_social_record("instagram").status == EvidenceStatus.FOUND
    assert cs_res.get_social_link("instagram") is not None

    # Full pipeline verifies comprehensive preservation
    bundle = CrawlBundle(base_url="https://artisan-crafts.com", records=records)
    result = extract_store_data(bundle)
    assert result.platform.evidence.status == EvidenceStatus.FOUND
    assert result.platform.platform == "Shopify"
    assert result.store.get("store.name") is not None
    assert result.contact_social.get("contact_email") == "hello@artisancrafts.com"
    assert any(s.platform == "instagram" for s in result.social_links)
