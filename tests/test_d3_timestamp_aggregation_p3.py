"""Tests for P3: Earliest Crawl Timestamp Aggregation in D3.

Verifies:
1. Multiple CrawlRecords with varying valid ISO-8601 timestamps -> earliest is selected.
2. Missing or invalid timestamps are safely ignored and handled without crashing.
3. Fallback behavior when all timestamps are missing or invalid (uses current UTC time).
4. Earliest timestamp propagation across:
   - PlatformDetector.detect_from_crawl_records()
   - StoreExtractor.extract_from_crawl_records()
   - ContactSocialExtractor.extract_from_crawl_records()
5. Combination of P1/P2 access-state aggregation with earliest timestamp propagation.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import pytest

from scraper_detection.detection.platform_detector import PlatformDetector
from scraper_detection.extraction.contact_social_extractor import ContactSocialExtractor
from scraper_detection.extraction.store_extractor import StoreExtractor
from scraper_detection.schemas.evidence import EvidenceStatus, parse_iso_timestamp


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
    source_url: str
    canonical_url: str = ""
    page_type: PageType = PageType.HOMEPAGE
    access_state: AccessState = AccessState.ACCESSIBLE
    fetch_timestamp: str | None = None
    rendered_html: str = ""
    visible_text: str = ""
    script_urls: list[str] = field(default_factory=list)
    http_status: int | None = 200
    content_type: str | None = "text/html"
    access_reason: str = ""
    error_message: str | None = None


def test_parse_iso_timestamp_variants():
    """Verify parse_iso_timestamp handles Z, numeric offsets, naive datetimes, and invalid strings."""
    # UTC with Z
    dt_z = parse_iso_timestamp("2026-11-24T10:00:00Z")
    assert dt_z == datetime(2026, 11, 24, 10, 0, 0, tzinfo=timezone.utc)

    # UTC with +00:00
    dt_offset0 = parse_iso_timestamp("2026-11-24T10:00:00+00:00")
    assert dt_offset0 == datetime(2026, 11, 24, 10, 0, 0, tzinfo=timezone.utc)

    # Non-UTC offset converts to UTC properly
    dt_ist = parse_iso_timestamp("2026-11-24T15:30:00+05:30")
    assert dt_ist == datetime(2026, 11, 24, 10, 0, 0, tzinfo=timezone.utc)

    # Native datetime object
    dt_obj = datetime(2026, 11, 24, 8, 0, 0, tzinfo=timezone.utc)
    assert parse_iso_timestamp(dt_obj) == dt_obj

    # Invalid / empty cases
    assert parse_iso_timestamp(None) is None
    assert parse_iso_timestamp("") is None
    assert parse_iso_timestamp("not-a-timestamp") is None
    assert parse_iso_timestamp(12345) is None


def test_platform_detector_earliest_timestamp_selected():
    """Verify earliest timestamp is selected across multiple CrawlRecords."""
    t_early = "2026-11-24T08:00:00Z"
    t_mid = "2026-11-24T09:00:00Z"
    t_late = "2026-11-24T10:00:00Z"

    expected_dt = datetime(2026, 11, 24, 8, 0, 0, tzinfo=timezone.utc)

    # Records in non-chronological order: mid, early, late
    records = [
        CrawlRecord(
            source_url="https://store.example.com/about",
            rendered_html='<html><body>About us</body></html>',
            fetch_timestamp=t_mid,
            access_state=AccessState.ACCESSIBLE,
        ),
        CrawlRecord(
            source_url="https://store.example.com",
            rendered_html='<html><head><script>window.Shopify = {};</script></head><body>Shopify store</body></html>',
            fetch_timestamp=t_early,
            access_state=AccessState.ACCESSIBLE,
        ),
        CrawlRecord(
            source_url="https://store.example.com/contact",
            rendered_html='<html><body>Contact</body></html>',
            fetch_timestamp=t_late,
            access_state=AccessState.ACCESSIBLE,
        ),
    ]

    detector = PlatformDetector()
    result = detector.detect_from_crawl_records(records)
    assert result.evidence.status == EvidenceStatus.FOUND
    assert result.evidence.observed_at == expected_dt


def test_store_extractor_earliest_timestamp_selected():
    """Verify StoreExtractor propagates earliest timestamp across all extracted records."""
    t_early = "2026-11-24T07:15:00Z"
    t_mid = "2026-11-24T08:30:00Z"
    t_late = "2026-11-24T11:00:00Z"

    expected_dt = datetime(2026, 11, 24, 7, 15, 0, tzinfo=timezone.utc)

    records = [
        CrawlRecord(
            source_url="https://store.example.com/products",
            rendered_html='<html><head><title>Acme Catalog</title></head></html>',
            fetch_timestamp=t_late,
            access_state=AccessState.ACCESSIBLE,
        ),
        CrawlRecord(
            source_url="https://store.example.com",
            rendered_html='<html><head><meta property="og:site_name" content="Acme Official"></head></html>',
            fetch_timestamp=t_early,
            access_state=AccessState.ACCESSIBLE,
        ),
        CrawlRecord(
            source_url="https://store.example.com/about",
            rendered_html='<html><body><div class="about-us"><p>We build fine things.</p></div></body></html>',
            fetch_timestamp=t_mid,
            access_state=AccessState.ACCESSIBLE,
        ),
    ]

    extractor = StoreExtractor()
    extracted = extractor.extract_from_crawl_records(records)

    name_rec = extracted.get_record("store.name")
    assert name_rec is not None
    assert name_rec.observed_at == expected_dt

    about_rec = extracted.get_record("store.about_text")
    assert about_rec is not None
    assert about_rec.observed_at == expected_dt


def test_contact_social_extractor_earliest_timestamp_selected():
    """Verify ContactSocialExtractor propagates earliest timestamp to all contact fields."""
    t_early = "2026-11-24T06:45:00+00:00"
    t_late = "2026-11-24T09:15:00+00:00"

    expected_dt = datetime(2026, 11, 24, 6, 45, 0, tzinfo=timezone.utc)

    records = [
        CrawlRecord(
            source_url="https://store.example.com/contact",
            rendered_html='<html><body><a href="mailto:support@store.example.com">Email Us</a></body></html>',
            fetch_timestamp=t_late,
            access_state=AccessState.ACCESSIBLE,
        ),
        CrawlRecord(
            source_url="https://store.example.com",
            rendered_html='<html><footer><a href="https://instagram.com/storebrand">Instagram</a></footer></html>',
            fetch_timestamp=t_early,
            access_state=AccessState.ACCESSIBLE,
        ),
    ]

    extractor = ContactSocialExtractor()
    extracted = extractor.extract_from_crawl_records(records)

    email_rec = extracted.get_record("contact_email")
    assert email_rec is not None
    assert email_rec.value == "support@store.example.com"
    assert email_rec.observed_at == expected_dt

    ig_rec = extracted.get_social_record("instagram")
    assert ig_rec is not None
    assert ig_rec.value == "https://www.instagram.com/storebrand/"
    assert ig_rec.observed_at == expected_dt
    assert extracted.get_social_link("instagram").url == "https://www.instagram.com/storebrand/"


def test_mixed_valid_and_invalid_timestamps():
    """Verify invalid and missing timestamps are skipped and valid earliest is used."""
    t_valid_1 = "2026-11-24T12:00:00Z"
    t_valid_earliest = "2026-11-24T08:30:00Z"

    expected_dt = datetime(2026, 11, 24, 8, 30, 0, tzinfo=timezone.utc)

    records = [
        CrawlRecord(
            source_url="https://store.example.com/page1",
            rendered_html='<html><head><meta name="generator" content="WooCommerce 7.0"></head></html>',
            fetch_timestamp="invalid-timestamp-string",
            access_state=AccessState.ACCESSIBLE,
        ),
        CrawlRecord(
            source_url="https://store.example.com/page2",
            rendered_html='<html><body><a href="mailto:info@store.example.com">Info</a></body></html>',
            fetch_timestamp=None,
            access_state=AccessState.ACCESSIBLE,
        ),
        CrawlRecord(
            source_url="https://store.example.com/page3",
            rendered_html='<html><body><title>Acme Shop</title></body></html>',
            fetch_timestamp=t_valid_1,
            access_state=AccessState.ACCESSIBLE,
        ),
        CrawlRecord(
            source_url="https://store.example.com/page4",
            rendered_html='<html><body>Welcome</body></html>',
            fetch_timestamp=t_valid_earliest,
            access_state=AccessState.ACCESSIBLE,
        ),
    ]

    # Platform
    plat = PlatformDetector().detect_from_crawl_records(records)
    assert plat.evidence.observed_at == expected_dt

    # Store
    store = StoreExtractor().extract_from_crawl_records(records)
    assert store.get_record("store.name").observed_at == expected_dt

    # Contact
    contact = ContactSocialExtractor().extract_from_crawl_records(records)
    assert contact.get_record("contact_email").observed_at == expected_dt


def test_all_missing_or_invalid_timestamps_safe_fallback():
    """Verify safe fallback to current UTC time when all timestamps are missing or invalid."""
    records = [
        CrawlRecord(
            source_url="https://store.example.com/page1",
            rendered_html='<html><body>Hello</body></html>',
            fetch_timestamp="corrupted-time",
            access_state=AccessState.ACCESSIBLE,
        ),
        CrawlRecord(
            source_url="https://store.example.com/page2",
            rendered_html='<html><body>World</body></html>',
            fetch_timestamp=None,
            access_state=AccessState.ACCESSIBLE,
        ),
    ]

    # Platform
    before_plat = datetime.now(timezone.utc)
    plat = PlatformDetector().detect_from_crawl_records(records)
    after_plat = datetime.now(timezone.utc)
    assert before_plat <= plat.evidence.observed_at <= after_plat

    # Store
    before_store = datetime.now(timezone.utc)
    store = StoreExtractor().extract_from_crawl_records(records)
    after_store = datetime.now(timezone.utc)
    assert before_store <= store.get_record("store.name").observed_at <= after_store

    # Contact
    before_contact = datetime.now(timezone.utc)
    contact = ContactSocialExtractor().extract_from_crawl_records(records)
    after_contact = datetime.now(timezone.utc)
    assert before_contact <= contact.get_record("contact_email").observed_at <= after_contact


def test_timestamp_with_non_accessible_aggregation():
    """Verify earliest timestamp is preserved even when records aggregate to BLOCKED/UNAVAILABLE/ERROR."""
    t_early = "2026-11-24T05:00:00Z"
    t_late = "2026-11-24T06:00:00Z"

    expected_dt = datetime(2026, 11, 24, 5, 0, 0, tzinfo=timezone.utc)

    records = [
        CrawlRecord(
            source_url="https://store.example.com/page1",
            fetch_timestamp=t_late,
            access_state=AccessState.BLOCKED,
        ),
        CrawlRecord(
            source_url="https://store.example.com/page2",
            fetch_timestamp=t_early,
            access_state=AccessState.UNAVAILABLE,
        ),
    ]

    # Blocked > Unavailable priority: status is BLOCKED, timestamp is t_early
    plat = PlatformDetector().detect_from_crawl_records(records)
    assert plat.evidence.status == EvidenceStatus.BLOCKED
    assert plat.evidence.observed_at == expected_dt

    store = StoreExtractor().extract_from_crawl_records(records)
    store_name_rec = store.get_record("store.name")
    assert store_name_rec.status == EvidenceStatus.BLOCKED
    assert store_name_rec.observed_at == expected_dt

    contact = ContactSocialExtractor().extract_from_crawl_records(records)
    contact_email_rec = contact.get_record("contact_email")
    assert contact_email_rec.status == EvidenceStatus.BLOCKED
    assert contact_email_rec.observed_at == expected_dt
