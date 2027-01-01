"""Unit tests for D3 Day 9: SMS and Review-App Technology Indicators.

All tests run completely offline and deterministically without external network requests:
1. Positive detection for SMS:
   - SMSBump: script_urls (cdn.smsbump.com), DOM widgets (smsbump-subscription-form),
     data attributes (data-smsbump-id).
2. Positive detection for Review apps:
   - Yotpo: script_urls (staticw2.yotpo.com), DOM classes (yotpo-main-widget),
     data attributes (data-yotpo-product-id).
   - Okendo: script_urls (cdn.okendo.io), DOM classes (okeReviews),
     data attributes (data-oke-reviews-product-id).
   - Stamped (Stamped.io): script_urls (cdn1.stamped.io), DOM containers (stamped-main-widget),
     data attributes (data-stamped-widget).
   - Judge.me: script_urls (cdn.judge.me), DOM classes (jdgm-widget, jdgm-rev-widg),
     data attributes (data-jdgm-installed).
3. Negative & false-positive protection:
   - Generic words in body text (e.g. "hand-stamped leather", "send an sms", "don't judge me")
     do NOT trigger false positives.
   - Unrelated vendor domains and generic scripts do NOT trigger false positives.
   - Clean page with no signals returns NOT_OBSERVED.
4. Strong vs Uncertain evidence separation:
   - Strong indicators (vendor script, full widget markup) -> Found (confidence >= 0.70).
   - Weak / ambiguous markers (generic class only, inline variable only) -> Unverified (confidence < 0.70).
   - Provenance preserved: source_url, method, observed_at, active_usage_proved is False.
5. Access-state preservation and earliest timestamp propagation:
   - Blocked, Unavailable, and Error states preserved with priority Blocked > Unavailable > Error.
   - Earliest crawl timestamp propagated to observed_at.
6. Pipeline integration:
   - D3ExtractionPipeline processes bundle and populates StoreExtractionResult.sms,
     StoreExtractionResult.reviews, and canonical evidence_records.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import pytest

from scraper_detection.detection.review_detector import (
    ALL_REVIEW_PLATFORMS,
    REVIEW_JUDGEME,
    REVIEW_OKENDO,
    REVIEW_STAMPED,
    REVIEW_YOTPO,
    ReviewAppDetector,
    ReviewDetectionResult,
    detect_review_apps,
)
from scraper_detection.detection.sms_detector import (
    SMS_SMSBUMP,
    SMSDetectionResult,
    SMSDetector,
    detect_sms_platforms,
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
# D2 Typed Test Fixtures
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


# ============================================================================
# 1. SMS Positive Detection Tests (SMSBump)
# ============================================================================

def test_smsbump_script_url_detection():
    """Verify SMSBump is detected from public script URLs."""
    detector = SMSDetector()
    record = CrawlRecord(
        canonical_url="https://store.example.com",
        source_url="https://store.example.com",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-11-24T10:00:00Z",
        script_urls=[
            "https://cdn.example.com/bundle.js",
            "https://cdn.smsbump.com/shopify/smsbump.js?shop=mystore.myshopify.com",
        ],
        rendered_html="<html><body><h1>Store</h1></body></html>",
    )

    res = detector.detect_from_crawl_record(record)
    assert res.is_found
    assert res.is_platform_detected(SMS_SMSBUMP)
    assert SMS_SMSBUMP in res.detected_platforms

    # EvidenceRecord validation
    ev = res.evidence
    assert ev.status == EvidenceStatus.FOUND
    assert ev.field == "detected_technologies"
    assert ev.value == SMS_SMSBUMP
    assert ev.confidence == 0.75  # Strong script confidence
    assert ev.source_url == "https://store.example.com"
    assert ev.method == EvidenceMethod.URL

    # DB-compatible detected_technologies record
    smsbump_tech = res.get_technology(SMS_SMSBUMP)
    assert smsbump_tech is not None
    assert smsbump_tech.category == "sms"
    assert smsbump_tech.name == SMS_SMSBUMP
    assert smsbump_tech.confidence == "medium"
    assert smsbump_tech.source_url == "https://store.example.com"

    # Provenance and active usage qualifier
    assert res.active_usage_proved is False
    assert "presence" in res.evidence_qualification.lower()
    assert "not proved" in res.evidence_qualification.lower()
    for ind in res.matched_indicators:
        assert ind.active_usage_proved is False
        assert ind.source_url == "https://store.example.com"


def test_smsbump_dom_form_and_data_attr_detection():
    """Verify SMSBump is detected from DOM form widgets and data attributes."""
    detector = SMSDetector()
    html = """
    <html>
    <body>
        <div class="smsbump-subscription-form" data-smsbump-id="sub_form_123">
            <input type="tel" name="phone" placeholder="Enter mobile number" />
            <button type="submit">Sign up for SMS</button>
        </div>
    </body>
    </html>
    """
    res = detector.detect_from_html(
        html=html,
        source_url="https://store.example.com",
        script_urls=["https://smsbump.yotpo.com/app/widget.js"],
    )

    assert res.is_found
    assert res.is_platform_detected(SMS_SMSBUMP)
    # Combined script + strong DOM yields 0.85 confidence -> high tier
    assert res.evidence.confidence == 0.85
    assert res.evidence.status == EvidenceStatus.FOUND
    assert res.get_technology(SMS_SMSBUMP).confidence == "high"


# ============================================================================
# 2. Review Apps Positive Detection Tests (Yotpo, Okendo, Stamped, Judge.me)
# ============================================================================

def test_yotpo_script_and_widget_detection():
    """Verify Yotpo is detected from public script and widget markup."""
    detector = ReviewAppDetector()
    html = """
    <html>
    <body>
        <div class="yotpo yotpo-main-widget"
             data-product-id="101"
             data-yotpo-product-id="101"
             data-name="Sneakers">
        </div>
    </body>
    </html>
    """
    res = detector.detect_from_html(
        html=html,
        source_url="https://store.example.com/product/1",
        script_urls=["https://staticw2.yotpo.com/myKey123/widget.js"],
    )

    assert res.is_found
    assert res.is_platform_detected(REVIEW_YOTPO)
    assert REVIEW_YOTPO in res.detected_platforms

    ev = res.evidence
    assert ev.status == EvidenceStatus.FOUND
    assert ev.confidence == 0.85  # Combined script + widget
    assert res.active_usage_proved is False

    yotpo_tech = res.get_technology(REVIEW_YOTPO)
    assert yotpo_tech is not None
    assert yotpo_tech.category == "review"
    assert yotpo_tech.name == REVIEW_YOTPO
    assert yotpo_tech.confidence == "high"
    assert yotpo_tech.source_url == "https://store.example.com/product/1"


def test_okendo_script_and_widget_detection():
    """Verify Okendo is detected from cdn.okendo.io and okeReviews widget."""
    detector = ReviewAppDetector()
    html = """
    <html>
    <body>
        <div class="okeReviews" data-oke-reviews-product-id="prod-999"></div>
    </body>
    </html>
    """
    res = detector.detect_from_html(
        html=html,
        source_url="https://store.example.com/product/2",
        script_urls=["https://cdn.okendo.io/reviews-widget-plus/js/okendo-reviews.js"],
    )

    assert res.is_found
    assert res.is_platform_detected(REVIEW_OKENDO)
    assert REVIEW_OKENDO in res.detected_platforms

    okendo_tech = res.get_technology(REVIEW_OKENDO)
    assert okendo_tech is not None
    assert okendo_tech.category == "review"
    assert okendo_tech.confidence == "high"


def test_stamped_script_and_widget_detection():
    """Verify Stamped.io is detected from stamped.io CDN and widget container."""
    detector = ReviewAppDetector()
    html = """
    <html>
    <body>
        <div id="stamped-main-widget" class="stamped-main-widget" data-stamped-widget="reviews" data-product-id="1234"></div>
    </body>
    </html>
    """
    res = detector.detect_from_html(
        html=html,
        source_url="https://store.example.com/product/3",
        script_urls=["https://cdn1.stamped.io/files/widget.min.js"],
    )

    assert res.is_found
    assert res.is_platform_detected(REVIEW_STAMPED)
    assert REVIEW_STAMPED in res.detected_platforms

    stamped_tech = res.get_technology(REVIEW_STAMPED)
    assert stamped_tech is not None
    assert stamped_tech.category == "review"
    assert stamped_tech.confidence == "high"


def test_judgeme_script_and_widget_detection():
    """Verify Judge.me is detected from cdn.judge.me and jdgm-widget classes."""
    detector = ReviewAppDetector()
    html = """
    <html>
    <body>
        <div class="jdgm-widget jdgm-rev-widg" data-jdgm-installed="true"></div>
    </body>
    </html>
    """
    res = detector.detect_from_html(
        html=html,
        source_url="https://store.example.com/product/4",
        script_urls=["https://cdn.judge.me/shopify_v2.js"],
    )

    assert res.is_found
    assert res.is_platform_detected(REVIEW_JUDGEME)
    assert REVIEW_JUDGEME in res.detected_platforms

    judgeme_tech = res.get_technology(REVIEW_JUDGEME)
    assert judgeme_tech is not None
    assert judgeme_tech.category == "review"
    assert judgeme_tech.confidence == "high"


# ============================================================================
# 3. False-Positive Protection Tests
# ============================================================================

def test_arbitrary_body_text_containing_names_is_not_detected():
    """Verify that arbitrary visible page text mentioning names does NOT trigger detection."""
    sms_detector = SMSDetector()
    review_detector = ReviewAppDetector()

    # Highly realistic false-positive trap:
    # - "stamped" in "hand-stamped leather", "stamped brass"
    # - "sms" in "Receive an SMS text message when your order ships"
    # - "judge" / "judge.me" in colloquial or review copy
    # - "yotpo", "okendo" discussed in a blog article
    tricky_html = """
    <html>
    <body>
        <h1>Custom Hand-Stamped Jewelry Collection</h1>
        <p>Each leather bag is beautifully hand-stamped with genuine brass dies.</p>
        <p>Our artisans stamped every initial individually.</p>
        <p>We will send an SMS alert once your package is dispatched.</p>
        <p>Don't judge me by my choices; judge for yourself with our satisfaction guarantee!</p>
        <p>In our industry review, we evaluated platforms like Yotpo, Okendo, and Judge.me.</p>
    </body>
    </html>
    """

    sms_res = sms_detector.detect_from_html(
        html=tricky_html,
        source_url="https://store.example.com/about",
        script_urls=["https://cdn.example.com/site.js"],
    )
    assert not sms_res.is_found
    assert sms_res.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert sms_res.detected_technologies == []

    review_res = review_detector.detect_from_html(
        html=tricky_html,
        source_url="https://store.example.com/about",
        script_urls=["https://cdn.example.com/site.js"],
    )
    assert not review_res.is_found
    assert review_res.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert review_res.detected_technologies == []


def test_unrelated_scripts_and_generic_markup_not_detected():
    """Verify unrelated scripts and generic review markup do not trigger detectors."""
    sms_detector = SMSDetector()
    review_detector = ReviewAppDetector()

    generic_html = """
    <html>
    <body>
        <div class="user-reviews-container customer-feedback">
            <h3>Customer Reviews</h3>
            <p>5 out of 5 stars!</p>
        </div>
    </body>
    </html>
    """
    unrelated_scripts = [
        "https://www.google-analytics.com/analytics.js",
        "https://connect.facebook.net/en_US/fbevents.js",
        "https://cdn.example.com/custom-slider.js",
    ]

    sms_res = sms_detector.detect_from_html(
        html=generic_html,
        source_url="https://store.example.com",
        script_urls=unrelated_scripts,
    )
    assert sms_res.evidence.status == EvidenceStatus.NOT_OBSERVED

    review_res = review_detector.detect_from_html(
        html=generic_html,
        source_url="https://store.example.com",
        script_urls=unrelated_scripts,
    )
    assert review_res.evidence.status == EvidenceStatus.NOT_OBSERVED


# ============================================================================
# 4. Strong vs Uncertain / Weak Evidence Separation Tests
# ============================================================================

def test_smsbump_weak_marker_yields_unverified():
    """Verify that a weak or ambiguous indicator yields UNVERIFIED, not FOUND."""
    detector = SMSDetector()
    # Only a generic class without vendor script or full widget
    html = """
    <html>
    <body>
        <div class="smsbump">Some generic text</div>
    </body>
    </html>
    """
    res = detector.detect_from_html(html=html, source_url="https://store.example.com")
    assert not res.is_found
    assert SMS_SMSBUMP in res.unverified_platforms
    assert res.evidence.status == EvidenceStatus.UNVERIFIED
    assert res.evidence.confidence < 0.70
    assert res.detected_technologies == []


def test_review_app_weak_marker_yields_unverified():
    """Verify that weak review app markers yield UNVERIFIED status."""
    detector = ReviewAppDetector()
    # Only generic weak classes
    html = """
    <html>
    <body>
        <div class="yotpo"></div>
        <div class="stamped"></div>
    </body>
    </html>
    """
    res = detector.detect_from_html(html=html, source_url="https://store.example.com")
    assert not res.is_found
    assert REVIEW_YOTPO in res.unverified_platforms
    assert REVIEW_STAMPED in res.unverified_platforms
    assert res.evidence.status == EvidenceStatus.UNVERIFIED
    assert res.evidence.confidence < 0.70
    assert res.detected_technologies == []


# ============================================================================
# 5. Access-State Handling & Timestamp Propagation Tests
# ============================================================================

def test_detectors_preserve_non_accessible_states():
    """Verify that non-accessible crawl states are preserved with priority Blocked > Unavailable > Error."""
    sms_detector = SMSDetector()
    review_detector = ReviewAppDetector()

    blocked_rec = CrawlRecord(
        canonical_url="https://store.example.com",
        source_url="https://store.example.com",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.BLOCKED,
        fetch_timestamp="2026-11-24T12:00:00Z",
    )
    unavailable_rec = CrawlRecord(
        canonical_url="https://store.example.com/about",
        source_url="https://store.example.com/about",
        page_type=PageType.ABOUT,
        access_state=AccessState.UNAVAILABLE,
        fetch_timestamp="2026-11-24T12:05:00Z",
    )

    # Single-record preservation
    sms_res = sms_detector.detect_from_crawl_record(blocked_rec)
    assert sms_res.evidence.status == EvidenceStatus.BLOCKED
    assert sms_res.detected_technologies == []

    review_res = review_detector.detect_from_crawl_record(unavailable_rec)
    assert review_res.evidence.status == EvidenceStatus.UNAVAILABLE
    assert review_res.detected_technologies == []

    # Aggregated priority: Blocked > Unavailable
    bundle_res_sms = sms_detector.detect_from_crawl_records([unavailable_rec, blocked_rec])
    assert bundle_res_sms.evidence.status == EvidenceStatus.BLOCKED

    bundle_res_review = review_detector.detect_from_crawl_records([unavailable_rec, blocked_rec])
    assert bundle_res_review.evidence.status == EvidenceStatus.BLOCKED


def test_detectors_earliest_timestamp_propagation():
    """Verify earliest valid ISO timestamp is preserved as observed_at."""
    sms_detector = SMSDetector()
    review_detector = ReviewAppDetector()

    rec1 = CrawlRecord(
        canonical_url="https://store.example.com",
        source_url="https://store.example.com",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-11-24T08:00:00Z",
        script_urls=["https://cdn.smsbump.com/shopify/smsbump.js"],
    )
    rec2 = CrawlRecord(
        canonical_url="https://store.example.com/product/1",
        source_url="https://store.example.com/product/1",
        page_type=PageType.PRODUCT,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-11-24T09:30:00Z",
        script_urls=["https://cdn.judge.me/shopify_v2.js"],
    )

    sms_res = sms_detector.detect_from_crawl_records([rec2, rec1])
    assert sms_res.evidence.observed_at == datetime(2026, 11, 24, 8, 0, 0, tzinfo=timezone.utc)

    review_res = review_detector.detect_from_crawl_records([rec2, rec1])
    assert review_res.evidence.observed_at == datetime(2026, 11, 24, 8, 0, 0, tzinfo=timezone.utc)


# ============================================================================
# 6. Pipeline Integration Tests
# ============================================================================

def test_pipeline_integration_with_sms_and_reviews():
    """Verify D3ExtractionPipeline integrates SMS and review app detectors cleanly."""
    bundle = CrawlBundle(
        base_url="https://mystore.example.com",
        records=[
            CrawlRecord(
                canonical_url="https://mystore.example.com",
                source_url="https://mystore.example.com",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                fetch_timestamp="2026-11-24T10:00:00Z",
                script_urls=[
                    "https://static.klaviyo.com/onsite/js/klaviyo.js?company_id=KL123",
                    "https://cdn.smsbump.com/shopify/smsbump.js",
                ],
                rendered_html="<html><body><h1>My Store</h1></body></html>",
            ),
            CrawlRecord(
                canonical_url="https://mystore.example.com/products/shirt",
                source_url="https://mystore.example.com/products/shirt",
                page_type=PageType.PRODUCT,
                access_state=AccessState.ACCESSIBLE,
                fetch_timestamp="2026-11-24T10:05:00Z",
                script_urls=[
                    "https://cdn.judge.me/shopify_v2.js",
                ],
                rendered_html="""
                <html>
                <body>
                    <div class="jdgm-widget jdgm-rev-widg"></div>
                </body>
                </html>
                """,
            ),
        ],
    )

    result = extract_store_data(bundle)

    # 1. Marketing platform (Klaviyo from Day 8)
    assert result.marketing is not None
    assert result.marketing.is_platform_detected("Klaviyo")

    # 2. SMS platform (SMSBump from Day 9)
    assert result.sms is not None
    assert result.sms.is_platform_detected(SMS_SMSBUMP)
    assert SMS_SMSBUMP in result.sms.detected_platforms

    # 3. Review apps (Judge.me from Day 9)
    assert result.reviews is not None
    assert result.reviews.is_platform_detected(REVIEW_JUDGEME)
    assert REVIEW_JUDGEME in result.reviews.detected_platforms

    # 4. Check DB-compatible detected_technologies collection (no fake technology.* field keys)
    assert result.get_evidence("technology.sms_platform") is None
    assert result.get_evidence("technology.review_app") is None
    assert result.get_evidence("technology.judgeme") is None

    sms_tech = next((t for t in result.detected_technologies if t.name == SMS_SMSBUMP), None)
    assert sms_tech is not None
    assert sms_tech.category == "sms"
    assert sms_tech.confidence == "medium"

    judgeme_tech = next((t for t in result.detected_technologies if t.name == REVIEW_JUDGEME), None)
    assert judgeme_tech is not None
    assert judgeme_tech.category == "review"
    assert judgeme_tech.confidence == "high"

    # 5. Serialization dictionary verification
    data_dict = result.to_dict()
    assert "detected_technologies" in data_dict
    assert any(t["category"] == "marketing" and t["name"] == "Klaviyo" for t in data_dict["detected_technologies"])
    assert any(t["category"] == "sms" and t["name"] == SMS_SMSBUMP for t in data_dict["detected_technologies"])
    assert any(t["category"] == "review" and t["name"] == REVIEW_JUDGEME for t in data_dict["detected_technologies"])
    assert "detected_sms_platforms" not in data_dict
    assert "detected_review_apps" not in data_dict


def test_yotpo_widgetsrepository_and_stamped_azure_cdn_scripts_with_negatives():
    """Verify yotpo_widgetsrepository_script and stamped_azure_cdn positive and negative boundaries."""
    rev_detector = ReviewAppDetector()

    res_yotpo = rev_detector.detect_from_html(
        html="<html><body></body></html>",
        source_url="https://store.example.com/",
        script_urls=["https://cdn-widgetsrepository.yotpo.com/v1/loader/abc123"],
    )
    assert res_yotpo.evidence.status == EvidenceStatus.FOUND
    assert REVIEW_YOTPO in res_yotpo.detected_platforms
    assert "yotpo_widgetsrepository_script" in [i.indicator_name for i in res_yotpo.matched_indicators]

    res_stamped = rev_detector.detect_from_html(
        html="<html><body></body></html>",
        source_url="https://store.example.com/",
        script_urls=["https://cdn-stamped-io.azureedge.net/files/widget.min.js"],
    )
    assert res_stamped.evidence.status == EvidenceStatus.FOUND
    assert REVIEW_STAMPED in res_stamped.detected_platforms
    assert "stamped_azure_cdn" in [i.indicator_name for i in res_stamped.matched_indicators]

    neg_res = rev_detector.detect_from_html(
        html="<html><body></body></html>",
        source_url="https://neg.example.com/",
        script_urls=[
            "https://evil-cdn-widgetsrepository.yotpo.com/loader.js",
            "https://not-cdn-stamped-io.azureedge.net/files/widget.min.js",
            "https://example.com/pixel.js?next=cdn-widgetsrepository.yotpo.com",
        ],
    )
    assert neg_res.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert neg_res.detected_platforms == []


def test_okendo_and_judgeme_generic_weak_classes_remain_unverified_and_respect_boundaries():
    """Verify weak generic classes map deterministically to UNVERIFIED and ignore lookalike classes."""
    rev_detector = ReviewAppDetector()

    res_oke = rev_detector.detect_from_html(
        html='<html><body><div class="oke-reviews-summary">4.8 stars</div></body></html>',
        source_url="https://store.example.com/",
    )
    assert res_oke.evidence.status == EvidenceStatus.UNVERIFIED
    assert res_oke.evidence.confidence == 0.40
    assert REVIEW_OKENDO in res_oke.unverified_platforms
    assert res_oke.detected_technologies == []
    assert "okendo_generic_class" in [i.indicator_name for i in res_oke.matched_indicators]

    res_jdgm = rev_detector.detect_from_html(
        html='<html><body><div class="jdgm">Rating box</div></body></html>',
        source_url="https://store.example.com/",
    )
    assert res_jdgm.evidence.status == EvidenceStatus.UNVERIFIED
    assert res_jdgm.evidence.confidence == 0.40
    assert REVIEW_JUDGEME in res_jdgm.unverified_platforms
    assert res_jdgm.detected_technologies == []
    assert "judgeme_generic_class" in [i.indicator_name for i in res_jdgm.matched_indicators]

    # Lookalike or hyphenated non-widget tokens must remain NOT_OBSERVED
    neg_res = rev_detector.detect_from_html(
        html='<html><body><div class="oke-header"></div><div class="joke-reviews"></div><div class="jdgm-custom"></div><div class="myjdgm"></div></body></html>',
        source_url="https://neg.example.com/",
    )
    assert neg_res.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert neg_res.matched_indicators == []
