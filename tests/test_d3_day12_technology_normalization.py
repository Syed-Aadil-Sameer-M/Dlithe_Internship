"""Day 12 Verification Tests — Technology Normalization & Evidence Provenance.

Covers:
A. Canonical alias normalization (Shopify, WooCommerce, Magento, Klaviyo, Mailchimp,
   SMSBump / smsbump.yotpo.com without merging into Yotpo, Stamped / Stamped.io, Judge.me / judgeme)
B. Independent evidence & deduplication across pages, signals, and script_url vs asset_url
C. Multi-page source_url, observed_at, evidence_snippet, detector_version, rule_version provenance
D. Preservation of existing detector confidence values, statuses, and active_usage_proved=False
E. Additive pipeline integration (`StoreExtractionResult.technology_profile`) and DB compatibility
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum

import pytest

from scraper_detection import (
    DetectedTechnologyRecord,
    D3ExtractionPipeline,
    EvidenceMethod,
    EvidenceStatus,
    MarketingDetector,
    NormalizedTechnology,
    NormalizedTechnologyProfile,
    PlatformDetector,
    RawTechnologyCandidate,
    ReviewAppDetector,
    SMSDetector,
    TechnologyObservation,
    build_normalized_technology_profile,
    deduplicate_observations,
    extract_store_data,
    normalize_technology_name,
)
from scraper_detection.detection import (
    marketing_detector as md_mod,
    platform_detector as pd_mod,
    review_detector as rd_mod,
    sms_detector as sd_mod,
)


class AccessState(str, Enum):
    ACCESSIBLE = "Accessible"
    BLOCKED = "Blocked"


class PageType(str, Enum):
    HOMEPAGE = "homepage"
    PRODUCT = "product"
    CART = "cart"
    CONTACT = "contact"


@dataclass
class MockCrawlRecord:
    source_url: str
    canonical_url: str
    page_type: PageType = PageType.HOMEPAGE
    access_state: AccessState = AccessState.ACCESSIBLE
    fetch_timestamp: str = "2026-04-01T10:00:00+00:00"
    rendered_html: str = ""
    script_urls: list[str] = field(default_factory=list)


@dataclass
class MockCrawlBundle:
    base_url: str
    records: list[MockCrawlRecord]


def _make_obs(
    source_url: str = "https://example.com/",
    signal_type: str = "script_url",
    indicator_name: str = "test_rule",
    snippet: str = "https://cdn.example.com/script.js",
    strength: str = "strong",
    method: EvidenceMethod = EvidenceMethod.URL,
    observed_at: datetime | None = None,
    rule_version: str = "1.0",
    raw_name: str = "",
) -> TechnologyObservation:
    return TechnologyObservation(
        source_url=source_url,
        observed_at=observed_at or datetime(2026, 4, 1, 10, 0, tzinfo=timezone.utc),
        signal_type=signal_type,
        indicator_name=indicator_name,
        method=method,
        strength=strength,
        evidence_snippet=snippet,
        rule_version=rule_version,
        raw_name=raw_name,
    )


# =============================================================================
# A. Alias Normalization
# =============================================================================


@pytest.mark.parametrize(
    ("raw_name", "expected_canonical", "expected_category"),
    [
        ("Shopify", "Shopify", "ecommerce"),
        ("shopify", "Shopify", "ecommerce"),
        ("WooCommerce", "WooCommerce", "ecommerce"),
        ("woocommerce", "WooCommerce", "ecommerce"),
        ("Magento", "Magento", "ecommerce"),
        ("Klaviyo", "Klaviyo", "marketing"),
        ("Mailchimp", "Mailchimp", "marketing"),
        ("SMSBump", "SMSBump", "sms"),
        ("smsbump.yotpo.com", "SMSBump", "sms"),
        ("Yotpo", "Yotpo", "review"),
        ("Stamped", "Stamped", "review"),
        ("Stamped.io", "Stamped", "review"),
        ("Judge.me", "Judge.me", "review"),
        ("judgeme", "Judge.me", "review"),
    ],
)
def test_canonical_alias_resolution(
    raw_name: str,
    expected_canonical: str,
    expected_category: str,
) -> None:
    canon, category = normalize_technology_name(raw_name)
    assert canon == expected_canonical
    assert category == expected_category


def test_alias_merging_produces_single_normalized_entry() -> None:
    t1 = datetime(2026, 4, 1, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 4, 1, 10, 5, tzinfo=timezone.utc)

    candidates = [
        RawTechnologyCandidate(
            raw_name="Stamped",
            category="review",
            status=EvidenceStatus.FOUND,
            confidence=0.75,
            active_usage_proved=False,
            observations=[
                _make_obs("https://shop.test/", "script_url", "stamped_script", "cdn1.stamped.io/files/widget.min.js", observed_at=t1)
            ],
        ),
        RawTechnologyCandidate(
            raw_name="Stamped.io",
            category="review",
            status=EvidenceStatus.FOUND,
            confidence=0.75,
            active_usage_proved=False,
            observations=[
                _make_obs("https://shop.test/products/a", "dom_element", "stamped_widget", "stamped-main-widget", method=EvidenceMethod.DOM, observed_at=t2)
            ],
        ),
        RawTechnologyCandidate(
            raw_name="Judge.me",
            category="review",
            status=EvidenceStatus.FOUND,
            confidence=0.75,
            active_usage_proved=False,
            observations=[_make_obs("https://shop.test/", "script_url", "judgeme_script", "cdn.judge.me/widget.js")],
        ),
        RawTechnologyCandidate(
            raw_name="judgeme",
            category="review",
            status=EvidenceStatus.FOUND,
            confidence=0.75,
            active_usage_proved=False,
            observations=[_make_obs("https://shop.test/products/a", "dom_element", "judgeme_widget", "jdgm-widget", method=EvidenceMethod.DOM)],
        ),
        RawTechnologyCandidate(
            raw_name="Shopify",
            category="ecommerce",
            status=EvidenceStatus.FOUND,
            confidence=0.85,
            active_usage_proved=False,
            observations=[_make_obs("https://shop.test/", "script_url", "shopify_cdn_script", "cdn.shopify.com/s/files/a.js")],
        ),
        RawTechnologyCandidate(
            raw_name="shopify",
            category="ecommerce",
            status=EvidenceStatus.FOUND,
            confidence=0.85,
            active_usage_proved=False,
            observations=[_make_obs("https://shop.test/products/a", "meta_tag", "shopify_meta", "generator=Shopify", method=EvidenceMethod.DOM)],
        ),
    ]

    profile = build_normalized_technology_profile(candidates)
    assert len(profile) == 3

    stamped = profile.get("Stamped")
    assert stamped is not None
    assert stamped.canonical_name == "Stamped"
    assert set(stamped.aliases_matched) == {"Stamped", "Stamped.io"}
    assert len(stamped.observations) == 2
    assert stamped.source_urls == ["https://shop.test/", "https://shop.test/products/a"]

    judgeme = profile.get("judgeme")
    assert judgeme is not None
    assert judgeme.canonical_name == "Judge.me"
    assert set(judgeme.aliases_matched) == {"Judge.me", "judgeme"}
    assert len(judgeme.observations) == 2

    shopify = profile.get("shopify")
    assert shopify is not None
    assert shopify.canonical_name == "Shopify"
    assert set(shopify.aliases_matched) == {"Shopify", "shopify"}
    assert len(shopify.observations) == 2


def test_smsbump_yotpo_domain_does_not_merge_with_yotpo_reviews() -> None:
    candidates = [
        RawTechnologyCandidate(
            raw_name="SMSBump",
            category="sms",
            status=EvidenceStatus.FOUND,
            confidence=0.75,
            active_usage_proved=False,
            observations=[_make_obs("https://shop.test/", "script_url", "smsbump_cdn_script", "https://cdn.smsbump.com/js/app.js")],
        ),
        RawTechnologyCandidate(
            raw_name="smsbump.yotpo.com",
            category="sms",
            status=EvidenceStatus.FOUND,
            confidence=0.75,
            active_usage_proved=False,
            observations=[_make_obs("https://shop.test/cart", "script_url", "smsbump_yotpo_script", "https://smsbump.yotpo.com/script.js")],
        ),
        RawTechnologyCandidate(
            raw_name="Yotpo",
            category="review",
            status=EvidenceStatus.FOUND,
            confidence=0.75,
            active_usage_proved=False,
            observations=[_make_obs("https://shop.test/products/item", "script_url", "yotpo_staticw2_script", "https://staticw2.yotpo.com/abc/widget.js")],
        ),
    ]

    profile = build_normalized_technology_profile(candidates)
    assert len(profile) == 2

    smsbump = profile.get("SMSBump")
    yotpo = profile.get("Yotpo")
    assert smsbump is not None and yotpo is not None
    assert smsbump.category == "sms"
    assert yotpo.category == "review"
    assert set(smsbump.aliases_matched) == {"SMSBump", "smsbump.yotpo.com"}
    assert len(smsbump.observations) == 2
    assert len(yotpo.observations) == 1


# =============================================================================
# B. Independent Evidence & Deduplication
# =============================================================================


def test_multi_page_observations_preserved_as_one_technology() -> None:
    rec1 = MockCrawlRecord(
        source_url="https://shop.test/",
        canonical_url="https://shop.test/",
        fetch_timestamp="2026-04-01T10:00:00+00:00",
        rendered_html="""
        <html>
          <head><script src="https://cdn.shopify.com/s/files/1/store.js"></script></head>
          <body>Home</body>
        </html>
        """,
    )
    rec2 = MockCrawlRecord(
        source_url="https://shop.test/products/jacket",
        canonical_url="https://shop.test/products/jacket",
        page_type=PageType.PRODUCT,
        fetch_timestamp="2026-04-01T10:02:00+00:00",
        rendered_html="""
        <html>
          <head><script>window.Shopify = window.Shopify || {}; Shopify.shop = "demo.myshopify.com";</script></head>
          <body><form action="/cart/add"></form></body>
        </html>
        """,
    )

    bundle = MockCrawlBundle(base_url="https://shop.test/", records=[rec1, rec2])
    result = extract_store_data(bundle)

    assert result.technology_profile is not None
    ecom = result.technology_profile.get_by_category("ecommerce")
    assert len(ecom) == 1
    shopify = ecom[0]
    assert shopify.canonical_name == "Shopify"
    assert "https://shop.test/" in shopify.source_urls
    assert "https://shop.test/products/jacket" in shopify.source_urls
    assert len(shopify.observations) >= 2


def test_same_page_same_signal_deduplicated_while_different_signals_preserved() -> None:
    obs_dup_a = _make_obs("https://shop.test/", "script_url", "klaviyo_onsite_script", "https://static.klaviyo.com/onsite/js/klaviyo.js")
    obs_dup_b = _make_obs("https://shop.test/", "script_url", "klaviyo_onsite_script", "https://static.klaviyo.com/onsite/js/klaviyo.js")
    obs_diff_signal = _make_obs(
        "https://shop.test/",
        "form_action",
        "klaviyo_subscribe_action",
        "https://manage.kmail-lists.com/subscriptions/subscribe",
        method=EvidenceMethod.DOM,
    )

    deduped = deduplicate_observations("Klaviyo", [obs_dup_a, obs_dup_b, obs_diff_signal])
    assert len(deduped) == 2
    assert {o.signal_type for o in deduped} == {"script_url", "form_action"}


def test_platform_script_url_and_asset_url_same_underlying_url_deduplicated() -> None:
    shopify_url = "https://cdn.shopify.com/s/files/1/0001/theme.js"
    html_shopify = f'<html><head><script src="{shopify_url}"></script></head><body></body></html>'
    res_shopify = PlatformDetector().detect_from_html(
        html=html_shopify,
        source_url="https://shop.test/",
        script_urls=[shopify_url],
    )
    matching_shopify_urls = [
        ind for ind in res_shopify.matched_indicators if ind.matched_value == shopify_url
    ]
    assert len(matching_shopify_urls) == 1
    assert matching_shopify_urls[0].signal_type == "script_url"

    woo_url = "https://woo.test/wp-content/plugins/woocommerce/assets/js/frontend/cart.min.js"
    html_woo = f'<html><head><script src="{woo_url}"></script></head><body></body></html>'
    res_woo = PlatformDetector().detect_from_html(
        html=html_woo,
        source_url="https://woo.test/",
        script_urls=[woo_url],
    )
    matching_woo_urls = [
        ind for ind in res_woo.matched_indicators if ind.matched_value == woo_url
    ]
    assert len(matching_woo_urls) == 1
    assert matching_woo_urls[0].signal_type == "script_url"


# =============================================================================
# C. Provenance & Detector/Rule Versioning
# =============================================================================


def test_consistent_detector_and_rule_versions_across_detectors() -> None:
    for mod in (pd_mod, md_mod, sd_mod, rd_mod):
        assert hasattr(mod, "DETECTOR_VERSION")
        assert hasattr(mod, "RULE_VERSION")
        assert mod.DETECTOR_VERSION == "1.0"
        assert mod.RULE_VERSION == "1.0"


def test_multi_page_source_url_preservation_across_detectors() -> None:
    empty_home = MockCrawlRecord(
        source_url="https://store.test/",
        canonical_url="https://store.test/",
        fetch_timestamp="2026-04-01T10:00:00+00:00",
        rendered_html="<html><body>Welcome</body></html>",
    )
    page_klaviyo_a = MockCrawlRecord(
        source_url="https://store.test/products/tea",
        canonical_url="https://store.test/products/tea",
        page_type=PageType.PRODUCT,
        fetch_timestamp="2026-04-01T10:01:00+00:00",
        rendered_html='<script src="https://static.klaviyo.com/onsite/js/klaviyo.js?company_id=ABC"></script>',
    )
    page_klaviyo_b = MockCrawlRecord(
        source_url="https://store.test/contact",
        canonical_url="https://store.test/contact",
        page_type=PageType.CONTACT,
        fetch_timestamp="2026-04-01T10:03:00+00:00",
        rendered_html='<form action="https://manage.kmail-lists.com/subscriptions/subscribe"></form>',
    )

    mkt_res = MarketingDetector().detect_from_crawl_records([empty_home, page_klaviyo_a, page_klaviyo_b])
    assert mkt_res.detector_version == "1.0"
    assert mkt_res.rule_version == "1.0"
    assert mkt_res.confidence_breakdown["Klaviyo"]["source_urls"] == [
        "https://store.test/products/tea",
        "https://store.test/contact",
    ]
    assert {i.source_url for i in mkt_res.raw_indicators} == {
        "https://store.test/products/tea",
        "https://store.test/contact",
    }
    assert all(i.observed_at is not None for i in mkt_res.raw_indicators)

    # Also verify SMS and Review detectors preserve multiple matched URLs when page 1 is empty
    page_sms = MockCrawlRecord(
        source_url="https://store.test/cart",
        canonical_url="https://store.test/cart",
        page_type=PageType.CART,
        fetch_timestamp="2026-04-01T10:04:00+00:00",
        rendered_html='<script src="https://smsbump.yotpo.com/shopify/widget.js"></script>',
    )
    sms_res = SMSDetector().detect_from_crawl_records([empty_home, page_sms])
    assert sms_res.confidence_breakdown["SMSBump"]["source_urls"] == ["https://store.test/cart"]
    assert sms_res.detected_technologies[0].source_url == "https://store.test/cart"

    page_rev_a = MockCrawlRecord(
        source_url="https://store.test/products/tea",
        canonical_url="https://store.test/products/tea",
        fetch_timestamp="2026-04-01T10:05:00+00:00",
        rendered_html='<script src="https://staticw2.yotpo.com/xyz/widget.js"></script>',
    )
    page_rev_b = MockCrawlRecord(
        source_url="https://store.test/products/mug",
        canonical_url="https://store.test/products/mug",
        fetch_timestamp="2026-04-01T10:06:00+00:00",
        rendered_html='<div class="yotpo-main-widget"></div>',
    )
    rev_res = ReviewAppDetector().detect_from_crawl_records([empty_home, page_rev_a, page_rev_b])
    assert rev_res.confidence_breakdown["Yotpo"]["source_urls"] == [
        "https://store.test/products/tea",
        "https://store.test/products/mug",
    ]


# =============================================================================
# D. Existing Detector Behavior & Confidence Preservation
# =============================================================================


def test_existing_detector_confidences_and_active_usage_proved_unchanged() -> None:
    rec = MockCrawlRecord(
        source_url="https://store.test/",
        canonical_url="https://store.test/",
        rendered_html="""
        <html>
          <head>
            <script src="https://cdn.shopify.com/s/files/1/store.js"></script>
            <script src="https://static.klaviyo.com/onsite/js/klaviyo.js"></script>
            <script src="https://smsbump.yotpo.com/shopify/js/sms.js"></script>
            <script src="https://cdn.judge.me/widget.js"></script>
          </head>
          <body>
            <form action="https://manage.kmail-lists.com/subscriptions/subscribe"></form>
            <div class="jdgm-widget"></div>
          </body>
        </html>
        """,
    )
    result = extract_store_data(MockCrawlBundle(base_url="https://store.test/", records=[rec]))
    profile = result.technology_profile
    assert isinstance(profile, NormalizedTechnologyProfile)

    # Marketing: script + form = 0.85 unchanged
    klaviyo = profile.get("Klaviyo")
    assert klaviyo is not None
    assert klaviyo.confidence == 0.85
    assert klaviyo.confidence_tier == "high"
    assert klaviyo.active_usage_proved is False

    # SMS: script only = 0.75 unchanged
    smsbump = profile.get("SMSBump")
    assert smsbump is not None
    assert smsbump.confidence == 0.75
    assert smsbump.confidence_tier == "medium"
    assert smsbump.active_usage_proved is False

    # Review: script + dom = 0.85 unchanged
    judgeme = profile.get("Judge.me")
    assert judgeme is not None
    assert judgeme.confidence == 0.85
    assert judgeme.active_usage_proved is False


# =============================================================================
# E. Pipeline Integration & Final DB Compatibility
# =============================================================================


def test_pipeline_technology_profile_additive_and_db_compatible() -> None:
    rec1 = MockCrawlRecord(
        source_url="https://brand.test/",
        canonical_url="https://brand.test/",
        fetch_timestamp="2026-04-01T12:00:00+00:00",
        rendered_html="""
        <html>
          <head>
            <meta name="generator" content="Shopify" />
            <script src="https://cdn.shopify.com/s/files/1/app.js"></script>
            <script src="https://static.klaviyo.com/onsite/js/klaviyo.js"></script>
          </head>
          <body>Brand Store</body>
        </html>
        """,
    )
    rec2 = MockCrawlRecord(
        source_url="https://brand.test/products/item",
        canonical_url="https://brand.test/products/item",
        page_type=PageType.PRODUCT,
        fetch_timestamp="2026-04-01T12:01:00+00:00",
        rendered_html="""
        <html>
          <head>
            <script src="https://staticw2.yotpo.com/key/widget.js"></script>
            <script src="https://smsbump.yotpo.com/shopify/widget.js"></script>
          </head>
          <body><div class="yotpo-main-widget"></div></body>
        </html>
        """,
    )

    pipeline = D3ExtractionPipeline()
    result = pipeline.process_bundle(MockCrawlBundle(base_url="https://brand.test/", records=[rec1, rec2]))

    # Existing outputs preserved
    assert result.platform.platform == "Shopify"
    assert len(result.detected_technologies) >= 4
    payload = result.to_dict()
    assert payload["platform"] == "Shopify"
    assert "detected_technologies" in payload
    assert "technology_profile" in payload

    tp_dict = payload["technology_profile"]
    assert tp_dict["detector_versions"] == {
        "ecommerce": "1.0",
        "marketing": "1.0",
        "sms": "1.0",
        "review": "1.0",
    }
    assert tp_dict["rule_versions"] == {
        "ecommerce": "1.0",
        "marketing": "1.0",
        "sms": "1.0",
        "review": "1.0",
    }

    # Verify DB compatibility of normalized records
    assert result.technology_profile is not None
    db_records = result.technology_profile.to_detected_technologies()
    assert all(isinstance(r, DetectedTechnologyRecord) for r in db_records)
    names = [r.name for r in db_records]
    assert len(names) == len(set(names))
    assert set(names) == {"Shopify", "Klaviyo", "SMSBump", "Yotpo"}
    for db_rec in db_records:
        d = db_rec.to_dict()
        assert set(d.keys()) == {"category", "name", "confidence", "evidence", "source_url"}
        assert d["confidence"] in {"high", "medium", "low"}
        assert d["source_url"].startswith("https://brand.test/")
