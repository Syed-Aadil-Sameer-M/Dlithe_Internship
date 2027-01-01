"""Day 13 Verification Tests — False-Positive Review & Fixture Expansion.

Covers:
1. Normalization alias & host hardening:
   - "woo" no longer falsely maps to WooCommerce
   - Broad "smsbump." subdomains (smsbump.evil.com, etc.) and spoofed domains do not resolve
   - Canonical technology category cannot be overridden by caller category arguments
   - SMSBump (smsbump.yotpo.com) stays cleanly separated from Yotpo
2. Marketing medium-only consistency & all standalone medium markers:
   - Standalone medium-only DOM/inline rules (conf=0.60) return UNVERIFIED, are omitted
     from detected_platforms and detected_technologies, and appear in unverified_platforms
   - Strong + medium combinations continue to return FOUND
   - Consistent behavior across MarketingDetector, SMSDetector, and ReviewAppDetector
3. Misleading HTML / lookalike script host / query-param / commented script / disabled
   attribute / non-generator meta / non-body class negative fixtures
4. Positive fixture verification & active_usage_proved=False invariant
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

import pytest

from scraper_detection import (
    EvidenceStatus,
    MarketingDetector,
    PlatformDetector,
    RawTechnologyCandidate,
    ReviewAppDetector,
    SMSDetector,
    TechnologyObservation,
    build_normalized_technology_profile,
    detect_ecommerce_platform,
    extract_store_data,
    normalize_technology_name,
)
from scraper_detection.schemas.evidence import EvidenceMethod

FIXTURES_DIR = Path(__file__).parent / "fixtures"


class AccessState(str, Enum):
    ACCESSIBLE = "Accessible"


class PageType(str, Enum):
    HOMEPAGE = "homepage"


@dataclass
class MockCrawlRecord:
    source_url: str
    canonical_url: str
    page_type: PageType = PageType.HOMEPAGE
    access_state: AccessState = AccessState.ACCESSIBLE
    fetch_timestamp: str = "2026-04-02T10:00:00+00:00"
    rendered_html: str = ""
    script_urls: list[str] = field(default_factory=list)


@dataclass
class MockCrawlBundle:
    base_url: str
    records: list[MockCrawlRecord]


def _load_fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


# =============================================================================
# 1. Normalization Hardening Tests (B1, B2, B3, B6)
# =============================================================================


def test_woo_alias_removed_from_canonical_mapping() -> None:
    canon, category = normalize_technology_name("woo")
    assert canon == "woo"
    assert category == "other"

    canon_upper, category_upper = normalize_technology_name("Woo")
    assert canon_upper == "Woo"
    assert category_upper == "other"

    # Full WooCommerce name remains intact
    assert normalize_technology_name("woocommerce") == ("WooCommerce", "ecommerce")
    assert normalize_technology_name("WooCommerce") == ("WooCommerce", "ecommerce")


@pytest.mark.parametrize(
    ("raw_host_or_url", "expected_name"),
    [
        ("smsbump.evil.com", "smsbump.evil.com"),
        ("https://smsbump.unrelated-blog.org/widget.js", "https://smsbump.unrelated-blog.org/widget.js"),
        ("https://fake-smsbump.yotpo.com.attacker.com/app.js", "https://fake-smsbump.yotpo.com.attacker.com/app.js"),
        ("https://fake-stamped.io/files/widget.js", "https://fake-stamped.io/files/widget.js"),
        ("https://not-judge.me/widget.js", "https://not-judge.me/widget.js"),
        ("https://not-cdn.shopify.com/app.js", "https://not-cdn.shopify.com/app.js"),
        ("Google Analytics", "Google Analytics"),
    ],
)
def test_unrelated_hosts_and_lookalike_domains_not_coerced(
    raw_host_or_url: str,
    expected_name: str,
) -> None:
    canon, _ = normalize_technology_name(raw_host_or_url)
    assert canon == expected_name


def test_valid_smsbump_and_review_hosts_still_canonicalize_separately() -> None:
    assert normalize_technology_name("smsbump.yotpo.com") == ("SMSBump", "sms")
    assert normalize_technology_name("https://smsbump.yotpo.com/shopify/widget.js") == ("SMSBump", "sms")
    assert normalize_technology_name("https://cdn.smsbump.com/js/app.js") == ("SMSBump", "sms")
    assert normalize_technology_name("https://staticw2.yotpo.com/key/widget.js") == ("Yotpo", "review")
    assert normalize_technology_name("https://cdn1.stamped.io/files/widget.min.js") == ("Stamped", "review")
    assert normalize_technology_name("https://cdn.judge.me/widget.js") == ("Judge.me", "review")


def test_canonical_category_override_prevented() -> None:
    assert normalize_technology_name("Shopify", category="marketing") == ("Shopify", "ecommerce")
    assert normalize_technology_name("smsbump.yotpo.com", category="review") == ("SMSBump", "sms")
    assert normalize_technology_name("Stamped.io", category="marketing") == ("Stamped", "review")
    assert normalize_technology_name("Klaviyo", category="sms") == ("Klaviyo", "marketing")
    # Unknown technology still honors explicit category
    assert normalize_technology_name("CustomWidget", category="analytics") == ("CustomWidget", "analytics")

    ts = datetime(2026, 4, 2, 10, 0, tzinfo=timezone.utc)
    obs_a = TechnologyObservation("https://s.test/", ts, "script_url", "r1", EvidenceMethod.URL, "strong", "a.js", "1.0")
    obs_b = TechnologyObservation("https://s.test/p", ts, "dom_element", "r2", EvidenceMethod.DOM, "strong", "widget", "1.0")
    profile = build_normalized_technology_profile(
        [
            RawTechnologyCandidate("Stamped", "review", EvidenceStatus.FOUND, 0.75, False, [obs_a]),
            RawTechnologyCandidate("Stamped.io", "wrong_cat", EvidenceStatus.FOUND, 0.85, False, [obs_b]),
        ]
    )
    assert len(profile) == 1
    stamped = profile.get("Stamped")
    assert stamped is not None
    assert stamped.category == "review"
    assert len(stamped.observations) == 2


# =============================================================================
# 2. Standalone Medium-Only Marketing Signals & Cross-Detector Parity (B4, B5)
# =============================================================================


@pytest.mark.parametrize(
    ("platform", "html_snippet", "expected_indicator"),
    [
        ("Klaviyo", '<div class="klaviyo-form-abc123"></div>', "klaviyo_form_class"),
        ("Klaviyo", '<button class="klaviyo-bis-trigger">Notify Me</button>', "klaviyo_bis_trigger"),
        ("Klaviyo", '<script>var _learnq = window._learnq || []; _learnq.push(["account", "XYZ"]);</script>', "klaviyo_learnq_push"),
        ("Klaviyo", '<script>klaviyo.identify({"$email": "a@b.com"});</script>', "klaviyo_identify_call"),
        ("Mailchimp", '<div id="mc_embed_signup"></div>', "mailchimp_embed_signup"),
        ("Mailchimp", '<div class="mc-field-group"><input type="email"></div>', "mailchimp_field_group"),
        ("Mailchimp", '<button class="mc-embedded-subscribe">Join</button>', "mailchimp_embedded_subscribe"),
        ("Mailchimp", '<script>window.fnames = new Array();</script>', "mailchimp_fnames_array"),
        ("Mailchimp", '<script>mc.evalScripts();</script>', "mailchimp_eval_scripts"),
    ],
)
def test_standalone_medium_marketing_signals_are_unverified_and_consistent(
    platform: str,
    html_snippet: str,
    expected_indicator: str,
) -> None:
    detector = MarketingDetector()
    res = detector.detect_from_html(f"<html><body>{html_snippet}</body></html>", source_url="https://store.test/")

    assert res.evidence.status == EvidenceStatus.UNVERIFIED
    assert res.evidence.value is None
    assert res.is_found is False
    assert res.detected_platforms == []
    assert platform in res.unverified_platforms
    assert res.detected_technologies == []
    assert res.active_usage_proved is False
    assert res.confidence_breakdown[platform]["detected"] is False
    assert res.confidence_breakdown[platform]["confidence"] == 0.60
    assert res.confidence_breakdown[platform]["status"] == EvidenceStatus.UNVERIFIED.value
    assert expected_indicator in [i.indicator_name for i in res.matched_indicators]


def test_sms_and_review_medium_only_signals_match_marketing_unverified_behavior() -> None:
    sms_res = SMSDetector().detect_from_html(
        "<html><head><script>SMSBump.init();</script></head></html>",
        source_url="https://store.test/",
    )
    assert sms_res.evidence.status == EvidenceStatus.UNVERIFIED
    assert sms_res.evidence.confidence == 0.60
    assert sms_res.detected_platforms == []
    assert "SMSBump" in sms_res.unverified_platforms
    assert sms_res.detected_technologies == []
    assert sms_res.active_usage_proved is False

    for html_snippet, plat in (
        ("<script>window.yotpo = window.yotpo || {};</script>", "Yotpo"),
        ("<script>okeWidgetApi.init();</script>", "Okendo"),
        ("<script>StampedFn.init();</script>", "Stamped"),
        ("<script>var jdgmSettings = {};</script>", "Judge.me"),
    ):
        rev_res = ReviewAppDetector().detect_from_html(html_snippet, source_url="https://store.test/")
        assert rev_res.evidence.status == EvidenceStatus.UNVERIFIED
        assert rev_res.evidence.confidence == 0.60
        assert rev_res.detected_platforms == []
        assert plat in rev_res.unverified_platforms
        assert rev_res.detected_technologies == []
        assert rev_res.active_usage_proved is False


def test_strong_plus_medium_marketing_remains_found() -> None:
    html = """
    <html>
      <head><script src="https://static.klaviyo.com/onsite/js/klaviyo.js?company_id=ABC"></script></head>
      <body><div class="klaviyo-form-ABC"></div></body>
    </html>
    """
    res = MarketingDetector().detect_from_html(html, source_url="https://store.test/")
    assert res.evidence.status == EvidenceStatus.FOUND
    assert res.is_found is True
    assert res.detected_platforms == ["Klaviyo"]
    assert res.unverified_platforms == []
    assert len(res.detected_technologies) == 1
    assert res.active_usage_proved is False


# =============================================================================
# 3. Negative Fixtures: Misleading HTML, Hosts, Attributes & Comments
# =============================================================================


def test_negative_fixture_misleading_platform_signals_not_detected() -> None:
    html = _load_fixture("fp_platform_misleading.html")
    res = detect_ecommerce_platform(html, source_url="https://agency.example.com/guide")

    assert res.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert res.evidence.value is None
    assert res.matched_indicators == []
    assert res.detected_technologies == []


def test_negative_fixture_misleading_marketing_sms_reviews_not_detected() -> None:
    html = _load_fixture("fp_marketing_sms_reviews_misleading.html")
    url = "https://craft-leather.example.com/"

    mkt_res = MarketingDetector().detect_from_html(html, source_url=url)
    assert mkt_res.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert mkt_res.matched_indicators == []
    assert mkt_res.detected_technologies == []

    sms_res = SMSDetector().detect_from_html(html, source_url=url)
    assert sms_res.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert sms_res.matched_indicators == []
    assert sms_res.detected_technologies == []

    rev_res = ReviewAppDetector().detect_from_html(html, source_url=url)
    assert rev_res.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert rev_res.matched_indicators == []
    assert rev_res.detected_technologies == []


def test_smsbump_yotpo_domain_only_does_not_leak_into_yotpo_reviews() -> None:
    html = _load_fixture("fp_smsbump_only_yotpo_boundary.html")
    bundle = MockCrawlBundle(
        base_url="https://smsonly.example.com/",
        records=[
            MockCrawlRecord(
                source_url="https://smsonly.example.com/",
                canonical_url="https://smsonly.example.com/",
                rendered_html=html,
            )
        ],
    )
    result = extract_store_data(bundle)

    assert result.sms is not None
    assert result.sms.detected_platforms == ["SMSBump"]
    assert result.reviews is not None
    assert result.reviews.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert result.reviews.detected_platforms == []

    assert result.technology_profile is not None
    assert result.technology_profile.get("SMSBump") is not None
    assert result.technology_profile.get("Yotpo") is None
    assert {t.name for t in result.detected_technologies} == {"Shopify", "SMSBump"}


# =============================================================================
# 4. Positive Fixture Regression & Active Usage Invariant (B7)
# =============================================================================


def test_positive_multi_tech_fixture_detects_all_real_tools_with_presence_only() -> None:
    html = _load_fixture("positive_multi_tech_real.html")
    bundle = MockCrawlBundle(
        base_url="https://real-store.example.com/",
        records=[
            MockCrawlRecord(
                source_url="https://real-store.example.com/",
                canonical_url="https://real-store.example.com/",
                rendered_html=html,
            )
        ],
    )
    result = extract_store_data(bundle)

    assert result.platform.platform == "Shopify"
    assert result.marketing is not None
    assert set(result.marketing.detected_platforms) == {"Klaviyo", "Mailchimp"}
    assert result.marketing.active_usage_proved is False
    assert result.sms is not None
    assert result.sms.detected_platforms == ["SMSBump"]
    assert result.sms.active_usage_proved is False
    assert result.reviews is not None
    assert set(result.reviews.detected_platforms) == {"Yotpo", "Okendo", "Stamped", "Judge.me"}
    assert result.reviews.active_usage_proved is False

    assert result.technology_profile is not None
    expected_names = {
        "Shopify",
        "Klaviyo",
        "Mailchimp",
        "SMSBump",
        "Yotpo",
        "Okendo",
        "Stamped",
        "Judge.me",
    }
    assert {t.canonical_name for t in result.technology_profile.confirmed_technologies} == expected_names
    assert all(t.active_usage_proved is False for t in result.technology_profile.technologies)
