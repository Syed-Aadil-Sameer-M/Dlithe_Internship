"""Day 17 Technology Dictionary & Test Matrix (Developer 3).

Verifies positive and negative detection fixtures, host boundaries, DOM fingerprints,
alias normalization, and false-positive resistance across all 10 supported MVP technologies:
- E-commerce: Shopify, WooCommerce, Magento
- Marketing: Klaviyo, Mailchimp
- SMS: SMSBump
- Reviews: Yotpo, Okendo, Stamped, Judge.me
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from scraper_detection import (
    CANONICAL_TECHNOLOGY_ALIASES,
    EvidenceStatus,
    detect_ecommerce_platform,
    detect_marketing_platforms,
    detect_review_apps,
    detect_sms_platforms,
    extract_store_data,
    normalize_technology_name,
)


@dataclass
class MatrixCrawlRecord:
    canonical_url: str
    source_url: str
    rendered_html: str
    visible_text: str = ""
    page_type: str = "homepage"
    access_state: str = "Accessible"
    fetch_timestamp: str = "2026-12-05T10:00:00Z"
    observation_metadata: Any = None


@dataclass
class MatrixCrawlBundle:
    base_url: str
    records: list[MatrixCrawlRecord] = field(default_factory=list)
    manifest: Any = None


@pytest.mark.parametrize(
    "expected_platform,pos_html,neg_html",
    [
        (
            "Shopify",
            """
            <html><head>
                <script src="https://cdn.shopify.com/shopifycloud/boomerang/shopify-boomerang-1.0.0.min.js"></script>
                <link rel="stylesheet" href="https://cdn.shopify.com/s/files/1/0001/assets/theme.css">
                <script>window.Shopify = window.Shopify || {};</script>
            </head><body><form action="/cart/add"></form></body></html>
            """,
            """
            <html><head>
                <script src="https://analytics.example.com/cdn-shopify-tracker.js"></script>
            </head><body>
                <p>Compare WooCommerce vs Shopify pricing before choosing Magento.</p>
                <!-- window.Shopify -->
            </body></html>
            """,
        ),
        (
            "WooCommerce",
            """
            <html><head>
                <link rel="stylesheet" href="/wp-content/plugins/woocommerce/assets/css/woocommerce.css">
                <script src="/wp-content/plugins/woocommerce/assets/js/frontend/add-to-cart.min.js"></script>
            </head><body class="woocommerce woocommerce-page"></body></html>
            """,
            """
            <html><head>
                <script src="https://cdn.example.com/wp-theme-blog.js"></script>
            </head><body class="wordpress-blog">
                <p>Guide on migrating off WooCommerce plugins to custom stores.</p>
            </body></html>
            """,
        ),
        (
            "Magento",
            """
            <html><head>
                <script src="/static/version123/frontend/Magento/luma/en_US/mage/cookies.js"></script>
                <script type="text/x-magento-init">{"*": {"Magento_Ui/js/core/app": {}}}</script>
            </head><body data-mage-init='{"loader": {}}'></body></html>
            """,
            """
            <html><head>
                <script src="https://cdn.example.com/cookies.js"></script>
            </head><body>
                <p>Magento enterprise architecture overview without live runtime assets.</p>
            </body></html>
            """,
        ),
    ],
)
def test_mvp_ecommerce_platform_positive_and_negative_matrix(
    expected_platform: str,
    pos_html: str,
    neg_html: str,
) -> None:
    """Verify positive and negative fixtures for Shopify, WooCommerce, and Magento."""
    pos_res = detect_ecommerce_platform(pos_html, source_url="https://matrix-shop.example.com/")
    assert pos_res.platform == expected_platform
    assert pos_res.evidence is not None
    assert pos_res.evidence.status == EvidenceStatus.FOUND
    assert pos_res.evidence.confidence >= 0.65

    neg_res = detect_ecommerce_platform(neg_html, source_url="https://matrix-shop.example.com/")
    assert neg_res.platform != expected_platform or (
        neg_res.evidence is not None and neg_res.evidence.status != EvidenceStatus.FOUND
    )


@pytest.mark.parametrize(
    "expected_name,pos_html,neg_html",
    [
        (
            "Klaviyo",
            """
            <html><head>
                <script src="https://static.klaviyo.com/onsite/js/klaviyo.js?company_id=AbCdEf"></script>
            </head><body>
                <form action="https://manage.kmail-lists.com/subscriptions/subscribe" class="klaviyo-form"></form>
            </body></html>
            """,
            """
            <html><head>
                <script src="https://evil-klaviyo.example.com/onsite/js/main.js"></script>
            </head><body>
                <p>We integrate Klaviyo and Mailchimp guides on our blog.</p>
            </body></html>
            """,
        ),
        (
            "Mailchimp",
            """
            <html><head>
                <script src="https://chimpstatic.com/mcjs-connected/js/users/abc/123.js"></script>
            </head><body>
                <form action="https://store.us10.list-manage.com/subscribe/post" id="mc-embedded-subscribe-form"></form>
            </body></html>
            """,
            """
            <html><head>
                <script src="https://cdn.example.com/mailchimp-comparison.js"></script>
            </head><body>
                <p>Mailchimp newsletter comparison article.</p>
            </body></html>
            """,
        ),
    ],
)
def test_mvp_marketing_positive_and_negative_matrix(
    expected_name: str,
    pos_html: str,
    neg_html: str,
) -> None:
    """Verify positive and negative fixtures for Klaviyo and Mailchimp."""
    pos_bundle = MatrixCrawlBundle(
        base_url="https://matrix-shop.example.com",
        records=[MatrixCrawlRecord("https://matrix-shop.example.com/", "https://matrix-shop.example.com/", pos_html)],
    )
    neg_bundle = MatrixCrawlBundle(
        base_url="https://matrix-shop.example.com",
        records=[MatrixCrawlRecord("https://matrix-shop.example.com/", "https://matrix-shop.example.com/", neg_html)],
    )
    pos_res = detect_marketing_platforms(pos_bundle)
    assert expected_name in pos_res.detected_platforms

    neg_res = detect_marketing_platforms(neg_bundle)
    assert expected_name not in neg_res.detected_platforms


def test_mvp_smsbump_positive_and_yotpo_isolation_matrix() -> None:
    """Verify SMSBump host/DOM detection and confirm sms-bump.yotpo.com never leaks into Yotpo Reviews."""
    pos_html = """
    <html><head>
        <script src="https://sms-bump.yotpo.com/js/smsbump-embed.js"></script>
    </head><body>
        <form data-smsbump-form="true"><input type="tel" name="phone"></form>
    </body></html>
    """
    neg_html = """
    <html><head>
        <script src="https://example.com/sms-widget.js"></script>
    </head><body>
        <p>SMSBump SMS marketing overview text only.</p>
    </body></html>
    """
    pos_bundle = MatrixCrawlBundle(
        base_url="https://matrix-shop.example.com",
        records=[MatrixCrawlRecord("https://matrix-shop.example.com/", "https://matrix-shop.example.com/", pos_html)],
    )
    neg_bundle = MatrixCrawlBundle(
        base_url="https://matrix-shop.example.com",
        records=[MatrixCrawlRecord("https://matrix-shop.example.com/", "https://matrix-shop.example.com/", neg_html)],
    )
    sms_pos = detect_sms_platforms(pos_bundle)
    assert sms_pos.detected_platforms == ["SMSBump"]
    assert sms_pos.active_usage_proved is False

    # Yotpo SMSBump domain must NOT leak into Yotpo Reviews
    rev_isolated = detect_review_apps(pos_bundle)
    assert "Yotpo" not in rev_isolated.detected_platforms

    sms_neg = detect_sms_platforms(neg_bundle)
    assert sms_neg.detected_platforms == []


@pytest.mark.parametrize(
    "expected_name,pos_html,neg_html",
    [
        (
            "Yotpo",
            """
            <html><head>
                <script src="https://staticw2.yotpo.com/abc123token/widget.js"></script>
            </head><body><div class="yotpo yotpo-main-widget" data-product-id="42"></div></body></html>
            """,
            """
            <html><head><script src="https://evil-yotpo.example.com/widget.js"></script></head>
            <body><p>Yotpo reviews benchmark article.</p></body></html>
            """,
        ),
        (
            "Okendo",
            """
            <html><head>
                <script src="https://cdn-static.okendo.io/reviews-widget-app/js/okendo-reviews.js"></script>
            </head><body><div data-oke-reviews-widget data-oke-widget></div></body></html>
            """,
            """
            <html><head><script src="https://example.com/reviews.js"></script></head>
            <body><p>Okendo widget setup docs.</p></body></html>
            """,
        ),
        (
            "Stamped",
            """
            <html><head>
                <script src="https://cdn1.stamped.io/files/widget.min.js"></script>
            </head><body><div id="stamped-main-widget" data-widget-type="full"></div></body></html>
            """,
            """
            <html><head><script src="https://example.com/stamped-notes.js"></script></head>
            <body><p>Stamped.io case study text.</p></body></html>
            """,
        ),
        (
            "Judge.me",
            """
            <html><head>
                <script src="https://cdn.judge.me/widget_preloader.js"></script>
            </head><body><div class="jdgm-widget jdgm-review-widget"></div></body></html>
            """,
            """
            <html><head><script src="https://example.com/jdgm-blog.js"></script></head>
            <body><p>Judge.me review plugin guide.</p></body></html>
            """,
        ),
    ],
)
def test_mvp_review_apps_positive_and_negative_matrix(
    expected_name: str,
    pos_html: str,
    neg_html: str,
) -> None:
    """Verify positive and negative fixtures for Yotpo, Okendo, Stamped, and Judge.me."""
    pos_bundle = MatrixCrawlBundle(
        base_url="https://matrix-shop.example.com",
        records=[MatrixCrawlRecord("https://matrix-shop.example.com/", "https://matrix-shop.example.com/", pos_html)],
    )
    neg_bundle = MatrixCrawlBundle(
        base_url="https://matrix-shop.example.com",
        records=[MatrixCrawlRecord("https://matrix-shop.example.com/", "https://matrix-shop.example.com/", neg_html)],
    )
    pos_res = detect_review_apps(pos_bundle)
    assert expected_name in pos_res.detected_platforms
    assert pos_res.active_usage_proved is False

    neg_res = detect_review_apps(neg_bundle)
    assert expected_name not in neg_res.detected_platforms


def test_supported_mvp_aliases_and_multi_page_pipeline_profile() -> None:
    """Verify canonical alias dictionary covers MVP technologies cleanly without duplicates."""
    alias_checks = {
        "cdn.shopify.com": ("Shopify", "ecommerce"),
        "WooCommerce": ("WooCommerce", "ecommerce"),
        "Adobe Commerce": ("Magento", "ecommerce"),
        "Klaviyo": ("Klaviyo", "marketing"),
        "Mailchimp": ("Mailchimp", "marketing"),
        "Yotpo SMSBump": ("SMSBump", "sms"),
        "Yotpo": ("Yotpo", "review"),
        "Okendo": ("Okendo", "review"),
        "Stamped.io": ("Stamped", "review"),
        "judgeme": ("Judge.me", "review"),
    }
    for raw_alias, (expected_canonical, expected_category) in alias_checks.items():
        assert raw_alias.lower() in CANONICAL_TECHNOLOGY_ALIASES
        assert normalize_technology_name(raw_alias) == (expected_canonical, expected_category)

    bundle = MatrixCrawlBundle(
        base_url="https://matrix-full.example.com",
        records=[
            MatrixCrawlRecord(
                canonical_url="https://matrix-full.example.com/",
                source_url="https://matrix-full.example.com/",
                rendered_html="""
                <html><head>
                    <title>Matrix Full</title>
                    <script src="https://cdn.shopify.com/shopifycloud/boomerang/shopify.js"></script>
                    <script src="https://static.klaviyo.com/onsite/js/klaviyo.js?company_id=XYZ"></script>
                    <script src="https://sms-bump.yotpo.com/js/smsbump.js"></script>
                </head><body>
                    <div class="klaviyo-form"></div>
                    <form data-smsbump-form="true"><input type="tel"></form>
                </body></html>
                """,
            ),
            MatrixCrawlRecord(
                canonical_url="https://matrix-full.example.com/products/lamp",
                source_url="https://matrix-full.example.com/products/lamp",
                page_type="product",
                rendered_html="""
                <html><head>
                    <script src="https://cdn.judge.me/widget_preloader.js"></script>
                </head><body>
                    <div class="jdgm-widget jdgm-review-widget"></div>
                </body></html>
                """,
            ),
        ],
    )
    res = extract_store_data(bundle)
    assert res.platform.platform == "Shopify"
    assert {(t.category, t.name) for t in res.detected_technologies} == {
        ("ecommerce", "Shopify"),
        ("marketing", "Klaviyo"),
        ("sms", "SMSBump"),
        ("review", "Judge.me"),
    }
