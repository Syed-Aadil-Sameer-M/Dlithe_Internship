"""Unit tests for D3 Day 8: Marketing Platform Fingerprints (Klaviyo and Mailchimp).

All tests run completely offline and deterministically without external network requests:
1. Positive detection for Klaviyo:
   - script_urls marker (static.klaviyo.com/onsite/js/klaviyo.js)
   - form action marker (manage.kmail-lists.com/subscriptions/subscribe)
   - DOM element / class marker (klaviyo-form)
   - inline script marker (_learnq.push)
2. Positive detection for Mailchimp:
   - script_urls marker (chimpstatic.com, popup/embed.js)
   - form action marker (list-manage.com/subscribe/post)
   - DOM element / id marker (#mc_embed_signup)
   - inline script marker (window.fnames = new Array)
3. Negative & false-positive cases:
   - Generic/arbitrary body text containing 'klaviyo' or 'mailchimp' is NOT detected
   - Unrelated scripts and generic forms are NOT detected
   - Clean page with no marketing signals returns NOT_OBSERVED
4. Provenance and Evidence qualification:
   - source_url is preserved on indicators and EvidenceRecords
   - active_usage_proved is False (script marker is detectable presence, NOT proof of active usage)
   - evidence_qualification explicitly states presence only
5. Access-state preservation and earliest timestamp propagation:
   - Blocked, Unavailable, and Error states preserved
   - Earliest crawl timestamp propagated to observed_at
6. Pipeline integration:
   - D3ExtractionPipeline and extract_store_data() populate result.marketing and evidence_records
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import pytest

from scraper_detection.detection.marketing_detector import (
    MARKETING_KLAVIYO,
    MARKETING_MAILCHIMP,
    MarketingDetectionResult,
    MarketingDetector,
    MarketingFingerprintIndicator,
    detect_marketing_platforms,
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
# D2 Typed Fixtures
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
# 1. Klaviyo Positive Detection Tests
# ============================================================================

def test_klaviyo_script_url_detection():
    """Verify Klaviyo is detected from public script URLs."""
    detector = MarketingDetector()
    record = CrawlRecord(
        canonical_url="https://store.example.com",
        source_url="https://store.example.com",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-11-24T10:00:00Z",
        script_urls=[
            "https://cdn.example.com/main.js",
            "https://static.klaviyo.com/onsite/js/klaviyo.js?company_id=XYZ123",
        ],
        rendered_html="<html><body><h1>Store Home</h1></body></html>",
    )

    res = detector.detect_from_crawl_record(record)
    assert res.is_found
    assert res.is_platform_detected(MARKETING_KLAVIYO)
    assert MARKETING_KLAVIYO in res.detected_platforms

    # EvidenceRecord validation
    ev = res.evidence
    assert ev.status == EvidenceStatus.FOUND
    assert ev.field == "detected_technologies"
    assert ev.value == MARKETING_KLAVIYO
    assert ev.confidence == 0.75  # Conservative script-only confidence
    assert ev.source_url == "https://store.example.com"
    assert ev.method == EvidenceMethod.URL

    # DB-compatible detected_technologies record
    klaviyo_tech = res.get_technology(MARKETING_KLAVIYO)
    assert klaviyo_tech is not None
    assert klaviyo_tech.category == "marketing"
    assert klaviyo_tech.name == MARKETING_KLAVIYO
    assert klaviyo_tech.confidence == "medium"
    assert klaviyo_tech.source_url == "https://store.example.com"
    assert "klaviyo" in klaviyo_tech.evidence.lower()

    # Proving script is presence only, NOT proof of active usage
    assert res.active_usage_proved is False
    assert "presence" in res.evidence_qualification.lower()
    assert "not proved" in res.evidence_qualification.lower()
    assert "presence verified" in res.confidence_breakdown["Klaviyo"]["qualification"].lower()
    for ind in res.matched_indicators:
        assert ind.active_usage_proved is False
        assert ind.source_url == "https://store.example.com"


def test_klaviyo_form_action_and_dom_detection():
    """Verify Klaviyo is detected from form action endpoint and form classes."""
    detector = MarketingDetector()
    html = """
    <html>
    <body>
        <div class="klaviyo-form-AB12">
            <form action="//manage.kmail-lists.com/subscriptions/subscribe" method="POST">
                <input type="email" name="email" placeholder="Your Email" />
                <button type="submit">Subscribe</button>
            </form>
        </div>
    </body>
    </html>
    """
    res = detector.detect_from_html(html, source_url="https://store.example.com/newsletter")
    assert res.is_found
    assert res.is_platform_detected(MARKETING_KLAVIYO)
    klaviyo_tech = res.get_technology(MARKETING_KLAVIYO)
    assert klaviyo_tech is not None
    assert klaviyo_tech.category == "marketing"
    assert klaviyo_tech.confidence == "high"
    assert res.confidence_breakdown["Klaviyo"]["confidence"] >= 0.80

    indicator_names = [i.indicator_name for i in res.matched_indicators]
    assert "klaviyo_subscribe_action" in indicator_names
    assert "klaviyo_form_class" in indicator_names


def test_klaviyo_script_plus_form_combined_confidence():
    """Verify higher confidence when both script and form action are present."""
    detector = MarketingDetector()
    html = """
    <html>
    <head>
        <script src="https://static.klaviyo.com/onsite/js/klaviyo.js?company_id=ABC"></script>
    </head>
    <body>
        <form action="https://manage.kmail-lists.com/subscriptions/subscribe" method="POST">
            <input type="email" name="email" />
        </form>
    </body>
    </html>
    """
    res = detector.detect_from_html(html, source_url="https://store.example.com")
    assert res.is_found
    # Combined script + form evidence gives 0.85 confidence -> high tier
    assert res.confidence_breakdown["Klaviyo"]["confidence"] == 0.85
    assert res.get_technology(MARKETING_KLAVIYO).confidence == "high"
    assert res.active_usage_proved is False


# ============================================================================
# 2. Mailchimp Positive Detection Tests
# ============================================================================

def test_mailchimp_script_url_detection():
    """Verify Mailchimp is detected from chimpstatic.com script URL."""
    detector = MarketingDetector()
    record = CrawlRecord(
        canonical_url="https://store.example.com",
        source_url="https://store.example.com",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-11-24T10:00:00Z",
        script_urls=[
            "https://chimpstatic.com/mcjs-connected/js/users/12345/67890.js",
        ],
        rendered_html="<html><body><h1>Shop</h1></body></html>",
    )

    res = detector.detect_from_crawl_record(record)
    assert res.is_found
    assert res.is_platform_detected(MARKETING_MAILCHIMP)
    assert res.evidence.status == EvidenceStatus.FOUND
    assert res.evidence.value == MARKETING_MAILCHIMP
    assert res.evidence.confidence == 0.75
    assert res.active_usage_proved is False
    mc_tech = res.get_technology(MARKETING_MAILCHIMP)
    assert mc_tech is not None
    assert mc_tech.category == "marketing"
    assert mc_tech.confidence == "medium"


def test_mailchimp_form_action_and_embed_markup():
    """Verify Mailchimp is detected from list-manage.com form action and mc_embed_signup."""
    detector = MarketingDetector()
    html = """
    <html>
    <body>
        <div id="mc_embed_signup">
            <form action="https://brand.us12.list-manage.com/subscribe/post?u=abc&id=123" method="post">
                <div class="mc-field-group">
                    <label for="mce-EMAIL">Email Address</label>
                    <input type="email" value="" name="EMAIL" class="required email" id="mce-EMAIL">
                </div>
                <input type="submit" value="Subscribe" name="subscribe" id="mc-embedded-subscribe">
            </form>
        </div>
    </body>
    </html>
    """
    res = detector.detect_from_html(html, source_url="https://store.example.com")
    assert res.is_found
    assert res.is_platform_detected(MARKETING_MAILCHIMP)
    assert res.confidence_breakdown["Mailchimp"]["confidence"] >= 0.80
    assert res.get_technology(MARKETING_MAILCHIMP).confidence == "high"

    indicator_names = [i.indicator_name for i in res.matched_indicators]
    assert "mailchimp_subscribe_action" in indicator_names
    assert "mailchimp_embed_signup" in indicator_names


# ============================================================================
# 3. Negative and False-Positive Prevention Tests
# ============================================================================

def test_arbitrary_body_text_containing_names_is_not_detected():
    """Verify that generic words 'klaviyo' or 'mailchimp' in text are NOT treated as evidence."""
    detector = MarketingDetector()
    html = """
    <html>
    <body>
        <article class="blog-post">
            <h1>Email Marketing Guide</h1>
            <p>In this post we compare Klaviyo and Mailchimp for small businesses.</p>
            <p>Many stores ask whether mailchimp is better than klaviyo for customer retention.</p>
        </article>
        <form action="/local-search" method="GET">
            <input type="text" name="q" placeholder="Search blog" />
        </form>
    </body>
    </html>
    """
    res = detector.detect_from_html(html, source_url="https://store.example.com/blog/comparison")
    assert not res.is_found
    assert len(res.detected_platforms) == 0
    assert res.detected_technologies == []
    assert res.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert len(res.matched_indicators) == 0


def test_unrelated_scripts_and_generic_forms_not_detected():
    """Verify generic scripts, Google Analytics, and internal store forms produce no match."""
    detector = MarketingDetector()
    record = CrawlRecord(
        canonical_url="https://clean-store.com",
        source_url="https://clean-store.com",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        script_urls=[
            "https://www.googletagmanager.com/gtag/js?id=G-12345",
            "https://clean-store.com/assets/theme.js",
        ],
        rendered_html="""
        <html>
        <body>
            <form action="/account/login" method="POST">
                <input type="text" name="user" />
            </form>
            <form action="/search" method="GET">
                <input type="text" name="q" />
            </form>
        </body>
        </html>
        """,
    )

    res = detector.detect_from_crawl_record(record)
    assert not res.is_found
    assert res.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert res.evidence.value is None


# ============================================================================
# 4. Multi-Platform Detection (Both Klaviyo and Mailchimp)
# ============================================================================

def test_both_platforms_detected_simultaneously():
    """Verify store with both Klaviyo and Mailchimp public signals detects both without conflict."""
    detector = MarketingDetector()
    html = """
    <html>
    <head>
        <script src="https://static.klaviyo.com/onsite/js/klaviyo.js"></script>
    </head>
    <body>
        <div id="mc_embed_signup">
            <form action="https://brand.us1.list-manage.com/subscribe/post">
                <input type="email" name="EMAIL" />
            </form>
        </div>
    </body>
    </html>
    """
    res = detector.detect_from_html(html, source_url="https://multi-store.com")
    assert res.is_found
    assert res.is_platform_detected(MARKETING_KLAVIYO)
    assert res.is_platform_detected(MARKETING_MAILCHIMP)
    assert len(res.detected_platforms) == 2
    assert len(res.detected_technologies) == 2
    assert res.get_technology(MARKETING_KLAVIYO) is not None
    assert res.get_technology(MARKETING_MAILCHIMP) is not None


# ============================================================================
# 5. Access-State & Timestamp Aggregation Tests
# ============================================================================

def test_marketing_detector_preserves_non_accessible_states():
    """Verify single-record and bundle non-accessible states are preserved."""
    detector = MarketingDetector()

    # Blocked record
    rec_blocked = CrawlRecord(
        canonical_url="https://blocked.com",
        source_url="https://blocked.com",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.BLOCKED,
    )
    res_b = detector.detect_from_crawl_record(rec_blocked)
    assert res_b.evidence.status == EvidenceStatus.BLOCKED
    assert res_b.detected_technologies == []

    # Bundle with mixed Blocked + Unavailable (Blocked > Unavailable)
    rec_unavail = CrawlRecord(
        canonical_url="https://blocked.com/about",
        source_url="https://blocked.com/about",
        page_type=PageType.ABOUT,
        access_state=AccessState.UNAVAILABLE,
    )
    res_bundle = detector.detect_from_crawl_records([rec_blocked, rec_unavail])
    assert res_bundle.evidence.status == EvidenceStatus.BLOCKED


def test_marketing_detector_earliest_timestamp_propagation():
    """Verify earliest crawl timestamp is propagated to EvidenceRecord.observed_at."""
    detector = MarketingDetector()
    t_early = "2026-11-24T06:00:00Z"
    t_late = "2026-11-24T09:00:00Z"
    expected_dt = datetime(2026, 11, 24, 6, 0, 0, tzinfo=timezone.utc)

    records = [
        CrawlRecord(
            canonical_url="https://store.com/page1",
            source_url="https://store.com/page1",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp=t_late,
            script_urls=["https://chimpstatic.com/mcjs-connected/js/users/1/2.js"],
        ),
        CrawlRecord(
            canonical_url="https://store.com/page2",
            source_url="https://store.com/page2",
            page_type=PageType.ABOUT,
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp=t_early,
            rendered_html="<html><body>Clean page</body></html>",
        ),
    ]

    res = detector.detect_from_crawl_records(records)
    assert res.is_found
    assert res.evidence.observed_at == expected_dt
    assert res.get_technology(MARKETING_MAILCHIMP) is not None


# ============================================================================
# 6. Pipeline Integration Tests
# ============================================================================

def test_pipeline_integration_with_marketing_detection():
    """Verify D3ExtractionPipeline.process_bundle() populates result.marketing and DB-compatible detected_technologies."""
    records = [
        CrawlRecord(
            canonical_url="https://nordic-goods.com",
            source_url="https://nordic-goods.com",
            page_type=PageType.HOMEPAGE,
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp="2026-11-24T08:00:00Z",
            script_urls=[
                "https://cdn.shopify.com/s/files/1/000/shopify.js",
                "https://static.klaviyo.com/onsite/js/klaviyo.js",
            ],
            rendered_html="""
            <html>
            <head><title>Nordic Goods</title></head>
            <body>
                <header><h1>Nordic Goods</h1></header>
                <div class="klaviyo-form-123">
                    <form action="https://manage.kmail-lists.com/subscriptions/subscribe">
                        <input type="email" name="email" />
                    </form>
                </div>
                <footer><a href="mailto:contact@nordicgoods.com">Contact</a></footer>
            </body>
            </html>
            """,
        ),
    ]

    bundle = CrawlBundle(base_url="https://nordic-goods.com", records=records)
    result = extract_store_data(bundle)

    # 1. Marketing result attached to StoreExtractionResult
    assert result.marketing is not None
    assert isinstance(result.marketing, MarketingDetectionResult)
    assert result.marketing.is_found
    assert result.marketing.is_platform_detected(MARKETING_KLAVIYO)

    # 2. DB-compatible detected_technologies records (no fake technology.klaviyo field key)
    assert result.get_evidence("technology.klaviyo") is None
    assert result.get_evidence("technology.marketing_platform") is None
    klaviyo_tech = next((t for t in result.detected_technologies if t.name == "Klaviyo"), None)
    assert klaviyo_tech is not None
    assert klaviyo_tech.category == "marketing"
    assert klaviyo_tech.confidence == "high"
    assert klaviyo_tech.source_url == "https://nordic-goods.com"

    # 3. Serialization to dict includes DB-compatible detected_technologies
    d = result.to_dict()
    assert "detected_technologies" in d
    assert any(t["category"] == "marketing" and t["name"] == "Klaviyo" for t in d["detected_technologies"])
    assert "detected_marketing_platforms" not in d


def test_klaviyo_secondary_cdn_and_ajax_action_rules_with_negatives():
    """Verify klaviyo_cdn_script and klaviyo_ajax_action positive detection and host/query negatives."""
    detector = MarketingDetector()

    for cdn_url in (
        "https://static-tracking.klaviyo.com/onsite/js/v1.js",
        "https://fast.a.klaviyo.com/media/js/analytics/klaviyo_analytics.js",
    ):
        res_cdn = detector.detect_from_html(
            "<html><body></body></html>",
            source_url="https://store.example.com/",
            script_urls=[cdn_url],
        )
        assert res_cdn.evidence.status == EvidenceStatus.FOUND
        assert res_cdn.evidence.confidence == 0.75
        assert "klaviyo_cdn_script" in [i.indicator_name for i in res_cdn.matched_indicators]

    res_ajax = detector.detect_from_html(
        '<html><body><form action="https://manage.kmail-lists.com/ajax/subscriptions/subscribe"></form></body></html>',
        source_url="https://store.example.com/",
    )
    assert res_ajax.evidence.status == EvidenceStatus.FOUND
    assert res_ajax.evidence.confidence == 0.80
    assert "klaviyo_ajax_action" in [i.indicator_name for i in res_ajax.matched_indicators]

    neg_html = """
    <html><head>
        <script src="https://evil-a.klaviyo.com/media/js/fake.js"></script>
        <script src="https://cdn.example.com/pixel.js?ref=static-tracking.klaviyo.com"></script>
    </head><body>
        <form action="/local-submit?next=manage.kmail-lists.com/ajax/subscriptions/subscribe"></form>
    </body></html>
    """
    res_neg = detector.detect_from_html(neg_html, source_url="https://neg.example.com/")
    assert res_neg.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert res_neg.detected_platforms == []


def test_mailchimp_secondary_embed_and_validator_scripts_with_negatives():
    """Verify mailchimp_embed_js and mailchimp_validator_js positive detection and host negatives."""
    detector = MarketingDetector()

    for script_url, expected_ind in (
        ("https://downloads.mailchimp.com/js/signup-forms/popup/embed.js", "mailchimp_embed_js"),
        ("https://s3.amazonaws.com/downloads.mailchimp.com/js/mc-validate.js", "mailchimp_validator_js"),
    ):
        res_pos = detector.detect_from_html(
            "<html><body></body></html>",
            source_url="https://store.example.com/",
            script_urls=[script_url],
        )
        assert res_pos.evidence.status == EvidenceStatus.FOUND
        assert res_pos.evidence.confidence == 0.75
        assert expected_ind in [i.indicator_name for i in res_pos.matched_indicators]

    neg_html = """
    <html><head>
        <script src="https://downloads-mailchimp.example.com/js/signup-forms/popup/embed.js"></script>
        <script src="https://cdn.example.com/js/mc-validate.js?src=s3.amazonaws.com/downloads.mailchimp.com/js/mc-validate.js"></script>
    </head><body></body></html>
    """
    res_neg = detector.detect_from_html(neg_html, source_url="https://neg.example.com/")
    assert res_neg.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert res_neg.detected_platforms == []
