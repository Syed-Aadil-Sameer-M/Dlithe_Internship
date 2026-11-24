"""Unit tests for P1: Access-State Mapping & Preservation (Developer 3).

Verifies that non-accessible CrawlRecords preserve their distinct access states:
- Blocked -> EvidenceStatus.BLOCKED
- Unavailable -> EvidenceStatus.UNAVAILABLE
- Error -> EvidenceStatus.ERROR

Tests direct map_access_state() helper as well as single-record extraction across:
- PlatformDetector
- StoreExtractor
- ContactSocialExtractor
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
from scraper_detection.schemas.evidence import (
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    map_access_state,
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


# ============================================================================
# map_access_state Direct Tests
# ============================================================================

def test_map_access_state_direct():
    """Verify map_access_state maps D2 AccessState values to EvidenceStatus."""
    # Accessible yields None (signals extraction should proceed)
    assert map_access_state(AccessState.ACCESSIBLE) is None
    assert map_access_state("Accessible") is None
    assert map_access_state("accessible") is None
    assert map_access_state(None) is None

    # Blocked
    assert map_access_state(AccessState.BLOCKED) == EvidenceStatus.BLOCKED
    assert map_access_state("Blocked") == EvidenceStatus.BLOCKED
    assert map_access_state("blocked") == EvidenceStatus.BLOCKED

    # Unavailable
    assert map_access_state(AccessState.UNAVAILABLE) == EvidenceStatus.UNAVAILABLE
    assert map_access_state("Unavailable") == EvidenceStatus.UNAVAILABLE
    assert map_access_state("unavailable") == EvidenceStatus.UNAVAILABLE

    # Error
    assert map_access_state(AccessState.ERROR) == EvidenceStatus.ERROR
    assert map_access_state("Error") == EvidenceStatus.ERROR
    assert map_access_state("error") == EvidenceStatus.ERROR

    # Unknown non-accessible defaults to UNAVAILABLE
    assert map_access_state("unknown_state") == EvidenceStatus.UNAVAILABLE


# ============================================================================
# Platform Detector Single-Record Tests
# ============================================================================

def test_platform_detector_preserves_blocked():
    record = CrawlRecord(
        canonical_url="https://example.com/blocked",
        source_url="https://example.com/blocked",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.BLOCKED,
        fetch_timestamp="2026-11-22T10:00:00Z",
        http_status=403,
        access_reason="403 Forbidden - Cloudflare WAF",
    )
    detector = PlatformDetector()
    res = detector.detect_from_crawl_record(record)
    assert res.evidence.status == EvidenceStatus.BLOCKED
    assert res.evidence.value is None
    assert res.platform is None


def test_platform_detector_preserves_unavailable():
    record = CrawlRecord(
        canonical_url="https://example.com/down",
        source_url="https://example.com/down",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.UNAVAILABLE,
        fetch_timestamp="2026-11-22T10:00:00Z",
        http_status=500,
        access_reason="500 Internal Server Error",
    )
    detector = PlatformDetector()
    res = detector.detect_from_crawl_record(record)
    assert res.evidence.status == EvidenceStatus.UNAVAILABLE
    assert res.evidence.value is None
    assert res.platform is None


def test_platform_detector_preserves_error():
    record = CrawlRecord(
        canonical_url="https://example.com/error",
        source_url="https://example.com/error",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ERROR,
        fetch_timestamp="2026-11-22T10:00:00Z",
        http_status=None,
        error_message="DNS resolution failure",
    )
    detector = PlatformDetector()
    res = detector.detect_from_crawl_record(record)
    assert res.evidence.status == EvidenceStatus.ERROR
    assert res.evidence.value is None
    assert res.platform is None


# ============================================================================
# Store Extractor Single-Record Tests
# ============================================================================

def test_store_extractor_preserves_blocked():
    record = CrawlRecord(
        canonical_url="https://example.com/store",
        source_url="https://example.com/store",
        page_type=PageType.ABOUT,
        access_state=AccessState.BLOCKED,
        fetch_timestamp="2026-11-22T10:00:00Z",
        http_status=403,
    )
    extractor = StoreExtractor()
    res = extractor.extract_from_crawl_record(record)
    for fld in SUPPORTED_STORE_FIELDS:
        rec = res.get_record(fld)
        assert rec is not None
        assert rec.status == EvidenceStatus.BLOCKED
        assert rec.value is None


def test_store_extractor_preserves_unavailable():
    record = CrawlRecord(
        canonical_url="https://example.com/store",
        source_url="https://example.com/store",
        page_type=PageType.ABOUT,
        access_state=AccessState.UNAVAILABLE,
        fetch_timestamp="2026-11-22T10:00:00Z",
        http_status=503,
    )
    extractor = StoreExtractor()
    res = extractor.extract_from_crawl_record(record)
    for fld in SUPPORTED_STORE_FIELDS:
        rec = res.get_record(fld)
        assert rec is not None
        assert rec.status == EvidenceStatus.UNAVAILABLE
        assert rec.value is None


def test_store_extractor_preserves_error():
    record = CrawlRecord(
        canonical_url="https://example.com/store",
        source_url="https://example.com/store",
        page_type=PageType.ABOUT,
        access_state=AccessState.ERROR,
        fetch_timestamp="2026-11-22T10:00:00Z",
        error_message="Browser crash",
    )
    extractor = StoreExtractor()
    res = extractor.extract_from_crawl_record(record)
    for fld in SUPPORTED_STORE_FIELDS:
        rec = res.get_record(fld)
        assert rec is not None
        assert rec.status == EvidenceStatus.ERROR
        assert rec.value is None


# ============================================================================
# Contact & Social Extractor Single-Record Tests
# ============================================================================

def test_contact_social_extractor_preserves_blocked():
    record = CrawlRecord(
        canonical_url="https://example.com/contact",
        source_url="https://example.com/contact",
        page_type=PageType.CONTACT,
        access_state=AccessState.BLOCKED,
        fetch_timestamp="2026-11-22T10:00:00Z",
        http_status=403,
    )
    extractor = ContactSocialExtractor()
    res = extractor.extract_from_crawl_record(record)
    for fld in SUPPORTED_CONTACT_FIELDS:
        rec = res.get_record(fld)
        assert rec is not None
        assert rec.status == EvidenceStatus.BLOCKED
        assert rec.value is None


def test_contact_social_extractor_preserves_unavailable():
    record = CrawlRecord(
        canonical_url="https://example.com/contact",
        source_url="https://example.com/contact",
        page_type=PageType.CONTACT,
        access_state=AccessState.UNAVAILABLE,
        fetch_timestamp="2026-11-22T10:00:00Z",
        http_status=504,
    )
    extractor = ContactSocialExtractor()
    res = extractor.extract_from_crawl_record(record)
    for fld in SUPPORTED_CONTACT_FIELDS:
        rec = res.get_record(fld)
        assert rec is not None
        assert rec.status == EvidenceStatus.UNAVAILABLE
        assert rec.value is None


def test_contact_social_extractor_preserves_error():
    record = CrawlRecord(
        canonical_url="https://example.com/contact",
        source_url="https://example.com/contact",
        page_type=PageType.CONTACT,
        access_state=AccessState.ERROR,
        fetch_timestamp="2026-11-22T10:00:00Z",
        error_message="Connection reset by peer",
    )
    extractor = ContactSocialExtractor()
    res = extractor.extract_from_crawl_record(record)
    for fld in SUPPORTED_CONTACT_FIELDS:
        rec = res.get_record(fld)
        assert rec is not None
        assert rec.status == EvidenceStatus.ERROR
        assert rec.value is None
