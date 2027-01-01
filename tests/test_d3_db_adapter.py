"""Tests for D3 -> D1 Final Database Schema Mapping Adapter Layer.

Verifies:
1. Every mapped field reaches the exact D1 database table & column name.
2. Existing D3 extraction output (StoreExtractionResult & to_dict) remains unchanged.
3. Missing values remain None (never False, 0, or empty string).
4. Original numeric confidence values and tier mappings are preserved.
5. Evidence source URLs are retained across evidence_records, technologies, and social_links.
6. Marketing, SMS, and review technologies map cleanly to `detected_technologies`,
   while e-commerce platform maps to `stores.platform`, `platform_confidence`, `platform_evidence`.
7. All six D3 statuses (found, not_observed, unavailable, unverified, blocked, error)
   are preserved on signup/discount fields without collapsing Unverified/Unavailable to Not observed.
8. Email signup semantics remain unchanged (all email/newsletter forms map to has_email_popup).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

import pytest

from scraper_detection import (
    D1DatabaseMapper,
    D1DatabasePayload,
    D3_TO_D1_FIELD_MAP,
    DetectedTechnologyRecord,
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    SocialLinkRecord,
    StoreExtractionResult,
    extract_store_data,
    map_extraction_result_to_db,
)
from scraper_detection.detection.platform_detector import (
    PLATFORM_FIELD_KEY,
    PlatformDetectionResult,
)
from scraper_detection.extraction import (
    SUPPORTED_CONTACT_FIELDS,
    SUPPORTED_OBSERVATION_FIELDS,
    SUPPORTED_STATISTICS_FIELDS,
    SUPPORTED_STORE_FIELDS,
)
from scraper_detection.extraction.contact_social_extractor import ExtractedContactSocial
from scraper_detection.extraction.observation_extractor import ExtractedObservations
from scraper_detection.extraction.store_extractor import ExtractedStoreDetails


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


class TriState(str, Enum):
    OBSERVED = "observed"
    NOT_OBSERVED = "not_observed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ObservationMetadata:
    newsletter_form: TriState = TriState.NOT_OBSERVED
    email_input: TriState = TriState.NOT_OBSERVED
    phone_input: TriState = TriState.NOT_OBSERVED
    promotional_popup: TriState = TriState.NOT_OBSERVED
    dialog_modal: TriState = TriState.NOT_OBSERVED
    cookie_banner: TriState = TriState.NOT_OBSERVED
    observed_form_actions: list[str] = field(default_factory=list)
    observed_input_labels: list[str] = field(default_factory=list)
    extra_signals: dict = field(default_factory=dict)


@dataclass(frozen=True)
class CrawlManifest:
    base_url: str
    total_discovered: int = 0
    discovered_urls: list[str] = field(default_factory=list)
    selected_urls: list[str] = field(default_factory=list)
    skipped_urls: list[dict[str, str]] = field(default_factory=list)
    failed_urls: list[dict[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class CrawlRecord:
    canonical_url: str
    source_url: str
    page_type: PageType
    access_state: AccessState
    fetch_timestamp: str = "2026-12-03T10:00:00Z"
    rendered_html: str = ""
    visible_text: str = ""
    script_urls: list[str] = field(default_factory=list)
    observation_metadata: ObservationMetadata = field(default_factory=ObservationMetadata)


@dataclass(frozen=True)
class CrawlBundle:
    base_url: str
    records: list[CrawlRecord] = field(default_factory=list)
    manifest: CrawlManifest | None = None


FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _read_fixture(relative_path: str) -> str:
    return (FIXTURES_DIR / relative_path).read_text(encoding="utf-8")


def test_every_required_field_maps_to_exact_d1_column():
    """Verify every required D3 field maps to its exact D1 table and column name."""
    home_html = """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Verdant Home</title>
        <meta name="shopify-digital-wallet" content="/123/digital_wallets/dialog">
        <script src="https://cdn.shopify.com/s/files/1/0001/theme.js"></script>
        <script src="https://static.klaviyo.com/onsite/js/klaviyo.js"></script>
        <script src="https://cdn.smsbump.com/shopify/smsbump.js"></script>
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "HomeGoodsStore",
            "name": "Verdant Home",
            "address": {"@type": "PostalAddress", "addressCountry": "US"}
        }
        </script>
    </head>
    <body class="shopify-section">
        <div class="klaviyo-form-123">
            <form action="https://manage.kmail-lists.com/subscriptions/subscribe" method="POST">
                <input type="email" name="email" />
            </form>
        </div>
        <footer>
            <a href="https://www.instagram.com/verdanthome/">Instagram</a>
        </footer>
    </body>
    </html>
    """
    collection_html = """
    <html>
    <head>
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "All Home Goods",
            "numberOfItems": 42
        }
        </script>
    </head>
    <body>
        <div class="product-card">
            <h3 class="product-title">Ceramic Planter</h3>
            <a href="/products/ceramic-planter">View</a>
            <span class="price">$29.00</span>
        </div>
        <div class="product-card">
            <h3 class="product-title">Linen Throw</h3>
            <a href="/products/linen-throw">View</a>
            <span class="price">$85.00</span>
        </div>
    </body>
    </html>
    """
    contact_html = """
    <html>
    <head>
        <script src="https://cdn.judge.me/shopify_v2.js"></script>
    </head>
    <body>
        <div class="contact-details">
            <p>Contact Person: Maya Lin</p>
            <p>Email: <a href="mailto:hello@verdanthome.com">hello@verdanthome.com</a></p>
            <p>Phone: <a href="tel:+18005550177">+1 800 555 0177</a></p>
        </div>
        <div class="jdgm-widget jdgm-rev-widg" data-jdgm-installed="true"></div>
    </body>
    </html>
    """

    bundle = CrawlBundle(
        base_url="https://verdanthome.com",
        records=[
            CrawlRecord(
                canonical_url="https://verdanthome.com/",
                source_url="https://verdanthome.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=home_html,
                observation_metadata=ObservationMetadata(
                    newsletter_form=TriState.OBSERVED,
                    email_input=TriState.OBSERVED,
                    phone_input=TriState.OBSERVED,
                    promotional_popup=TriState.OBSERVED,
                    observed_input_labels=[
                        "Get 15% off your first order",
                        "VIP SMS updates",
                    ],
                ),
            ),
            CrawlRecord(
                canonical_url="https://verdanthome.com/collections/all",
                source_url="https://verdanthome.com/collections/all",
                page_type=PageType.COLLECTION,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=collection_html,
            ),
            CrawlRecord(
                canonical_url="https://verdanthome.com/pages/contact",
                source_url="https://verdanthome.com/pages/contact",
                page_type=PageType.CONTACT,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=contact_html,
            ),
        ],
    )

    result = extract_store_data(bundle)
    pre_map_dict = result.to_dict()

    payload = map_extraction_result_to_db(result, crawl_bundle=bundle)
    assert isinstance(payload, D1DatabasePayload)

    # 1. Existing D3 extraction output remains completely unchanged
    assert result.to_dict() == pre_map_dict

    # 2. Verify every required mapping column in D3_TO_D1_FIELD_MAP
    stores = payload.stores.to_dict()
    profiles = payload.store_profiles.to_dict()

    assert stores["domain"] == "verdanthome.com"
    assert stores["input_url"] == "https://verdanthome.com"
    assert stores["name"] == "Verdant Home"
    assert stores["category"] == "home & furniture"
    assert stores["country_code"] == "US"
    assert stores["platform"] == "shopify"
    assert stores["platform_confidence"] == "high"
    assert stores["platform_evidence"] is not None
    assert "shopify" in stores["platform_evidence"].lower()

    assert profiles["product_count_estimate"] == 42
    assert profiles["price_min"] == 29.0
    assert profiles["price_max"] == 85.0
    assert profiles["price_currency"] == "USD"
    assert profiles["has_email_popup"] == "found"
    assert profiles["has_sms_optin"] == "found"
    assert profiles["has_discount_offer"] == "found"
    assert profiles["discount_text_sample"] == "Get 15% off your first order"
    assert profiles["contact_email"] == "hello@verdanthome.com"
    assert profiles["contact_name"] == "Maya Lin"
    assert profiles["contact_phone"] == "+18005550177"
    assert profiles["source_pages"] == [
        "https://verdanthome.com/",
        "https://verdanthome.com/collections/all",
        "https://verdanthome.com/pages/contact",
    ]

    # Check flat view matches required columns
    flat = payload.to_flat_db_dict()
    for _, (_, col_name) in D3_TO_D1_FIELD_MAP.items():
        assert col_name in flat

    # 3. Confidence values (numeric & tiered) and source URLs are preserved
    assert payload.metadata["platform_numeric_confidence"] == result.platform.evidence.confidence
    assert payload.metadata["platform_source_url"] == "https://verdanthome.com/"
    assert payload.evidence_records == result.evidence_records
    for ev in payload.evidence_records:
        assert ev.source_url.startswith("https://verdanthome.com")
        assert 0.0 <= ev.confidence <= 1.0

    # 4. Technology records (marketing, sms, review) mapped cleanly without claiming active usage
    tech_rows = payload.detected_technologies
    assert {(t.category, t.name) for t in tech_rows} == {
        ("marketing", "Klaviyo"),
        ("sms", "SMSBump"),
        ("review", "Judge.me"),
    }
    for t in tech_rows:
        row_dict = t.to_dict()
        assert set(row_dict.keys()) == {"category", "name", "confidence", "evidence", "source_url"}
        assert row_dict["confidence"] in ("high", "medium", "low")
        assert row_dict["evidence"]
        assert row_dict["source_url"].startswith("https://verdanthome.com")
    assert payload.metadata["active_usage_proved"] is False

    # 5. Social links retained with source_url
    assert len(payload.social_links) == 1
    assert payload.social_links[0].platform == "instagram"
    assert payload.social_links[0].source_url == "https://verdanthome.com/"


def test_missing_values_remain_none_and_unobserved_not_fabricated():
    """Verify missing fields remain None (never False, 0, or empty string)."""
    minimal_html = "<html><head><title>Plain Site</title></head><body><p>Hello world.</p></body></html>"
    bundle = CrawlBundle(
        base_url="https://plainsite.org",
        records=[
            CrawlRecord(
                canonical_url="https://plainsite.org/",
                source_url="https://plainsite.org/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=minimal_html,
            )
        ],
    )

    result = extract_store_data(bundle)
    payload = map_extraction_result_to_db(result, crawl_bundle=bundle)
    stores = payload.stores.to_dict()
    profiles = payload.store_profiles.to_dict()

    assert stores["platform"] == "unknown"
    assert stores["platform_confidence"] == "low"
    assert stores["platform_evidence"] is None
    assert stores["country_code"] is None
    assert stores["category"] is None

    assert profiles["product_count_estimate"] is None
    assert profiles["price_min"] is None
    assert profiles["price_max"] is None
    assert profiles["price_currency"] is None
    assert profiles["discount_text_sample"] is None
    assert profiles["contact_email"] is None
    assert profiles["contact_name"] is None
    assert profiles["contact_phone"] is None
    assert profiles["has_email_popup"] == "not_observed"
    assert profiles["has_sms_optin"] == "not_observed"
    assert profiles["has_discount_offer"] == "not_observed"
    assert payload.detected_technologies == []
    assert payload.social_links == []
    # Numeric 1.0 confidence on NOT_OBSERVED platform evidence is preserved in evidence_records & metadata
    assert payload.metadata["platform_numeric_confidence"] == 1.0


def test_unverified_and_inaccessible_statuses_are_never_collapsed_to_not_observed():
    """Verify Unverified, Unavailable, Blocked, and Error statuses remain distinct."""
    # Case 1: Unverified observation states (generic email/phone inputs + promo popup without offer text)
    unverified_bundle = CrawlBundle(
        base_url="https://unverified-shop.com",
        records=[
            CrawlRecord(
                canonical_url="https://unverified-shop.com/",
                source_url="https://unverified-shop.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html="<html><body><p>Welcome</p></body></html>",
                observation_metadata=ObservationMetadata(
                    newsletter_form=TriState.NOT_OBSERVED,
                    email_input=TriState.OBSERVED,
                    phone_input=TriState.OBSERVED,
                    promotional_popup=TriState.OBSERVED,
                    observed_input_labels=["Account Email", "Contact Phone"],
                ),
            )
        ],
    )
    unverified_payload = map_extraction_result_to_db(extract_store_data(unverified_bundle))
    assert unverified_payload.store_profiles.has_email_popup == "unverified"
    assert unverified_payload.store_profiles.has_sms_optin == "unverified"
    assert unverified_payload.store_profiles.has_discount_offer == "unverified"
    assert unverified_payload.store_profiles.discount_text_sample is None

    # Case 2: Blocked, Unavailable, Error bundles
    for acc_state, expected_db_status in (
        (AccessState.BLOCKED, "blocked"),
        (AccessState.UNAVAILABLE, "unavailable"),
        (AccessState.ERROR, "error"),
    ):
        inacc_bundle = CrawlBundle(
            base_url="https://inaccessible-shop.com",
            records=[
                CrawlRecord(
                    canonical_url="https://inaccessible-shop.com/",
                    source_url="https://inaccessible-shop.com/",
                    page_type=PageType.HOMEPAGE,
                    access_state=acc_state,
                )
            ],
        )
        res = extract_store_data(inacc_bundle)
        mapped = map_extraction_result_to_db(res, crawl_bundle=inacc_bundle)

        assert mapped.stores.platform == "unknown"
        assert mapped.stores.platform_confidence == "low"
        assert mapped.stores.platform_evidence is None
        assert mapped.store_profiles.has_email_popup == expected_db_status
        assert mapped.store_profiles.has_sms_optin == expected_db_status
        assert mapped.store_profiles.has_discount_offer == expected_db_status
        assert mapped.store_profiles.product_count_estimate is None
        assert mapped.store_profiles.source_pages == []
        assert all(ev.status.value.lower() == expected_db_status for ev in mapped.evidence_records)


def test_email_signup_preserves_all_newsletter_form_semantics():
    """Verify inline/non-popup newsletter form still maps to has_email_popup == 'found' unchanged."""
    bundle = CrawlBundle(
        base_url="https://newsletter-shop.com",
        records=[
            CrawlRecord(
                canonical_url="https://newsletter-shop.com/",
                source_url="https://newsletter-shop.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html="<html><body><footer><form><input type='email'></form></footer></body></html>",
                observation_metadata=ObservationMetadata(
                    newsletter_form=TriState.OBSERVED,
                    email_input=TriState.OBSERVED,
                    promotional_popup=TriState.NOT_OBSERVED,
                    dialog_modal=TriState.NOT_OBSERVED,
                ),
            )
        ],
    )
    res = extract_store_data(bundle)
    payload = map_extraction_result_to_db(res)

    assert res.observations is not None
    assert res.observations.records["has_email_popup"].status == EvidenceStatus.FOUND
    assert payload.store_profiles.has_email_popup == "found"
    assert payload.metadata["email_popup_semantics"] == "all_email_signup_forms"


def test_reference_store_fixtures_map_cleanly_to_db_payloads():
    """Verify existing Shopify, WooCommerce, and Magento fixtures map cleanly through D1DatabaseMapper."""
    mapper = D1DatabaseMapper()

    # 1. Shopify reference store
    shopify_bundle = CrawlBundle(
        base_url="https://aurora-atelier.com",
        records=[
            CrawlRecord(
                canonical_url="https://aurora-atelier.com/",
                source_url="https://aurora-atelier.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=_read_fixture("reference_shopify/home.html"),
                script_urls=["https://cdn.shopify.com/s/files/1/0123/4567/t/1/assets/theme.js?v=987"],
            ),
            CrawlRecord(
                canonical_url="https://aurora-atelier.com/products/merino-wool-artisan-sweater",
                source_url="https://aurora-atelier.com/products/merino-wool-artisan-sweater",
                page_type=PageType.PRODUCT,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=_read_fixture("reference_shopify/product.html"),
            ),
            CrawlRecord(
                canonical_url="https://aurora-atelier.com/pages/about",
                source_url="https://aurora-atelier.com/pages/about",
                page_type=PageType.ABOUT,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=_read_fixture("reference_shopify/about.html"),
            ),
        ],
    )
    shopify_payload = mapper.map_result(extract_store_data(shopify_bundle), crawl_bundle=shopify_bundle)
    assert shopify_payload.stores.platform == "shopify"
    assert shopify_payload.stores.platform_confidence == "high"
    assert shopify_payload.stores.platform_evidence is not None
    assert shopify_payload.store_profiles.contact_email == "concierge@aurora-atelier.com"
    assert shopify_payload.store_profiles.price_min == 185.0
    assert shopify_payload.store_profiles.price_currency == "USD"

    # 2. WooCommerce reference store
    woo_bundle = CrawlBundle(
        base_url="https://spicewoodorganics.in",
        records=[
            CrawlRecord(
                canonical_url="https://spicewoodorganics.in/",
                source_url="https://spicewoodorganics.in/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=_read_fixture("reference_woocommerce/home.html"),
                script_urls=["https://spicewoodorganics.in/wp-content/plugins/woocommerce/assets/js/frontend/woocommerce.min.js"],
            ),
            CrawlRecord(
                canonical_url="https://spicewoodorganics.in/product/organic-kashmiri-saffron-5g/",
                source_url="https://spicewoodorganics.in/product/organic-kashmiri-saffron-5g/",
                page_type=PageType.PRODUCT,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=_read_fixture("reference_woocommerce/product.html"),
            ),
            CrawlRecord(
                canonical_url="https://spicewoodorganics.in/contact/",
                source_url="https://spicewoodorganics.in/contact/",
                page_type=PageType.CONTACT,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=_read_fixture("reference_woocommerce/contact.html"),
            ),
        ],
    )
    woo_payload = mapper.map_result(extract_store_data(woo_bundle), crawl_bundle=woo_bundle)
    assert woo_payload.stores.platform == "woocommerce"
    assert woo_payload.stores.platform_confidence == "high"
    assert woo_payload.store_profiles.contact_email == "care@spicewoodorganics.in"
    assert woo_payload.store_profiles.price_currency == "INR"

    # 3. Magento reference store
    magento_bundle = CrawlBundle(
        base_url="https://lumina-hardware.com",
        records=[
            CrawlRecord(
                canonical_url="https://lumina-hardware.com/",
                source_url="https://lumina-hardware.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=_read_fixture("reference_magento/home.html"),
                script_urls=["https://lumina-hardware.com/static/version1680000000/frontend/Magento/luma/en_US/mage/calendar.js"],
            ),
        ],
    )
    magento_payload = mapper.map_result(extract_store_data(magento_bundle), crawl_bundle=magento_bundle)
    assert magento_payload.stores.platform == "magento"
    assert magento_payload.stores.platform_confidence == "high"
    assert magento_payload.stores.platform_evidence is not None


# ============================================================================
# Task 1 & Task 2 Validation Tests (base_url and source_url)
# ============================================================================

@pytest.mark.parametrize("bad_base_url", ["", "   ", None])
def test_empty_base_url_raises_value_error(bad_base_url):
    """Reject empty or None base_url rather than emitting empty domain/input_url."""
    res = extract_store_data(CrawlBundle(base_url="", records=[]))
    res.base_url = bad_base_url  # type: ignore[assignment]
    with pytest.raises(ValueError, match="base_url"):
        map_extraction_result_to_db(res)


@pytest.mark.parametrize(
    "malformed_url",
    [
        "not-a-url",
        "://missing-scheme.com",
        "ftp://example.com",
        "http://exa mple.com",
        "https://example.com:99999",
        "https://user:pass@example.com",
        "https://[invalid-ipv6",
    ],
)
def test_malformed_base_url_raises_value_error(malformed_url):
    """Reject malformed or non-HTTP/HTTPS base_url values."""
    res = extract_store_data(CrawlBundle(base_url=malformed_url, records=[]))
    with pytest.raises(ValueError, match="base_url"):
        map_extraction_result_to_db(res)


@pytest.mark.parametrize(
    "hostless_url",
    [
        "https://",
        "http:///products",
        "/relative/path",
        "https://.",
    ],
)
def test_hostless_base_url_raises_value_error(hostless_url):
    """Reject hostless or relative base_url values."""
    res = extract_store_data(CrawlBundle(base_url=hostless_url, records=[]))
    with pytest.raises(ValueError, match="base_url"):
        map_extraction_result_to_db(res)


@pytest.mark.parametrize(
    "valid_url,expected_domain,expected_input_url",
    [
        ("http://example.com", "example.com", "http://example.com"),
        ("https://Shop.Example.COM:8443/store", "shop.example.com", "https://Shop.Example.COM:8443/store"),
        ("  https://aurora-atelier.com/  ", "aurora-atelier.com", "https://aurora-atelier.com/"),
    ],
)
def test_valid_http_and_https_base_urls_preserved(valid_url, expected_domain, expected_input_url):
    """Preserve valid HTTP and HTTPS base URLs and extract normalized domain."""
    bundle = CrawlBundle(
        base_url=valid_url,
        records=[
            CrawlRecord(
                canonical_url=expected_input_url,
                source_url=expected_input_url,
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html="<html><head><title>Test Shop</title></head><body>Hi</body></html>",
            )
        ],
    )
    payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)
    assert payload.stores.domain == expected_domain
    assert payload.stores.input_url == expected_input_url


def test_missing_source_url_uses_valid_base_url_fallback_and_preserves_statuses_and_timestamps():
    """Verify missing source_url falls back to valid base_url without altering statuses or timestamps."""
    ts_found = datetime(2026, 12, 1, 9, 30, 0, tzinfo=timezone.utc)
    ts_unverified = datetime(2026, 12, 1, 9, 31, 0, tzinfo=timezone.utc)
    ts_not_obs = datetime(2026, 12, 1, 9, 32, 0, tzinfo=timezone.utc)
    ts_unavail = datetime(2026, 12, 1, 9, 33, 0, tzinfo=timezone.utc)
    ts_blocked = datetime(2026, 12, 1, 9, 34, 0, tzinfo=timezone.utc)
    ts_error = datetime(2026, 12, 1, 9, 35, 0, tzinfo=timezone.utc)

    # 1. Pipeline path: CrawlRecord with missing source_url/canonical_url and valid base_url
    bundle = CrawlBundle(
        base_url="https://fallback-store.com",
        records=[
            CrawlRecord(
                canonical_url="",
                source_url="",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                fetch_timestamp="2026-12-01T09:30:00Z",
                rendered_html="""
                <html><head>
                    <meta name="shopify-digital-wallet" content="/123">
                    <script src="https://cdn.shopify.com/s/files/1/theme.js"></script>
                    <script src="https://static.klaviyo.com/onsite/js/klaviyo.js"></script>
                </head><body>
                    <a href="https://instagram.com/fallbackstore">IG</a>
                </body></html>
                """,
            )
        ],
    )
    res = extract_store_data(bundle)
    payload = map_extraction_result_to_db(res, crawl_bundle=bundle)
    assert all(ev.source_url == "https://fallback-store.com" for ev in payload.evidence_records)
    assert all(t.source_url == "https://fallback-store.com" for t in payload.detected_technologies)
    assert all(s.source_url == "https://fallback-store.com" for s in payload.social_links)

    # 2. Direct adapter path: StoreExtractionResult with empty source_url across all 6 statuses
    plat_ev = EvidenceRecord(
        field="platform",
        value="Shopify",
        status=EvidenceStatus.FOUND,
        source_url="",
        observed_at=ts_found,
        method=EvidenceMethod.URL,
        confidence=0.95,
    )
    synthetic = StoreExtractionResult(
        base_url="https://fallback-store.com",
        records_analyzed=1,
        platform=PlatformDetectionResult(evidence=plat_ev, platform="Shopify"),
        store=ExtractedStoreDetails(),
        contact_social=ExtractedContactSocial(),
        products=[],
        evidence_records=[
            plat_ev,
            EvidenceRecord("contact_email", None, EvidenceStatus.NOT_OBSERVED, "", ts_not_obs, EvidenceMethod.REGEX, 1.0),
            EvidenceRecord("has_email_popup", "Email input observed", EvidenceStatus.UNVERIFIED, "", ts_unverified, EvidenceMethod.DOM, 0.5),
            EvidenceRecord("has_sms_optin", None, EvidenceStatus.UNAVAILABLE, "", ts_unavail, EvidenceMethod.DOM, 1.0),
            EvidenceRecord("has_discount_offer", None, EvidenceStatus.BLOCKED, "", ts_blocked, EvidenceMethod.DOM, 1.0),
            EvidenceRecord("store.name", None, EvidenceStatus.ERROR, "", ts_error, EvidenceMethod.DOM, 1.0),
        ],
        social_links=[SocialLinkRecord("instagram", "https://instagram.com/a", None, "")],
    )
    # Inject a marketing detection with empty source_url
    from scraper_detection.detection.marketing_detector import MarketingDetectionResult
    synthetic.marketing = MarketingDetectionResult(
        evidence=EvidenceRecord("detected_technologies", "Klaviyo", EvidenceStatus.FOUND, "", ts_found, EvidenceMethod.URL, 0.75),
        detected_platforms=["Klaviyo"],
        detected_technologies=[
            DetectedTechnologyRecord("marketing", "Klaviyo", "medium", "script_url", ""),
        ],
    )

    mapped = map_extraction_result_to_db(synthetic)
    by_field = {ev.field: ev for ev in mapped.evidence_records}

    assert by_field["platform"].status == EvidenceStatus.FOUND
    assert by_field["platform"].source_url == "https://fallback-store.com"
    assert by_field["platform"].observed_at == ts_found

    assert by_field["contact_email"].status == EvidenceStatus.NOT_OBSERVED
    assert by_field["contact_email"].value is None
    assert by_field["contact_email"].observed_at == ts_not_obs

    assert by_field["has_email_popup"].status == EvidenceStatus.UNVERIFIED
    assert by_field["has_email_popup"].observed_at == ts_unverified

    assert by_field["has_sms_optin"].status == EvidenceStatus.UNAVAILABLE
    assert by_field["has_sms_optin"].observed_at == ts_unavail

    assert by_field["has_discount_offer"].status == EvidenceStatus.BLOCKED
    assert by_field["has_discount_offer"].observed_at == ts_blocked

    assert by_field["store.name"].status == EvidenceStatus.ERROR
    assert by_field["store.name"].observed_at == ts_error

    assert mapped.detected_technologies[0].source_url == "https://fallback-store.com"
    assert mapped.social_links[0].source_url == "https://fallback-store.com"
    assert mapped.metadata["platform_source_url"] == "https://fallback-store.com"


def test_missing_source_url_and_missing_base_url_never_invents_urls():
    """Verify missing source_url + missing base_url never fabricates URLs or FOUND evidence."""
    bundle = CrawlBundle(
        base_url="",
        records=[
            CrawlRecord(
                canonical_url="",
                source_url="",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html="<html><body><p>Minimal</p></body></html>",
            )
        ],
    )
    res = extract_store_data(bundle)
    assert res.platform.evidence.status == EvidenceStatus.NOT_OBSERVED
    assert all(ev.status != EvidenceStatus.FOUND for ev in res.evidence_records)
    assert all(ev.source_url == "" for ev in res.evidence_records)

    with pytest.raises(ValueError, match="base_url"):
        map_extraction_result_to_db(res, crawl_bundle=bundle)


def test_invalid_non_empty_source_url_rejected_by_adapter():
    """Verify malformed non-empty source_url on FOUND evidence is rejected rather than silently altered."""
    ts = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    bad_ev = EvidenceRecord("platform", "Shopify", EvidenceStatus.FOUND, "/relative/path", ts, EvidenceMethod.URL, 0.95)
    synthetic = StoreExtractionResult(
        base_url="https://valid-store.com",
        records_analyzed=1,
        platform=PlatformDetectionResult(evidence=bad_ev, platform="Shopify"),
        store=ExtractedStoreDetails(),
        contact_social=ExtractedContactSocial(),
        products=[],
        evidence_records=[bad_ev],
    )
    with pytest.raises(ValueError, match="source_url"):
        map_extraction_result_to_db(synthetic)


def test_multiple_crawl_records_preserve_distinct_source_urls():
    """Verify FOUND and non-FOUND evidence across multiple CrawlRecords keep distinct source URLs."""
    home_html = """
    <html><head>
        <meta name="shopify-digital-wallet" content="/1">
        <script src="https://cdn.shopify.com/s/files/1/theme.js"></script>
        <script src="https://static.klaviyo.com/onsite/js/klaviyo.js"></script>
    </head><body class="shopify-section"><h1>Store</h1></body></html>
    """
    contact_html = """
    <html><head><script src="https://cdn.judge.me/shopify_v2.js"></script></head>
    <body>
        <div class="contact-details">
            <p>Email: <a href="mailto:team@multi-url.com">team@multi-url.com</a></p>
            <a href="https://instagram.com/multiurl">Instagram</a>
        </div>
        <div class="jdgm-widget" data-jdgm-installed="true"></div>
    </body></html>
    """
    bundle = CrawlBundle(
        base_url="https://multi-url.com",
        records=[
            CrawlRecord(
                canonical_url="https://multi-url.com/",
                source_url="https://multi-url.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                fetch_timestamp="2026-12-01T08:00:00Z",
                rendered_html=home_html,
            ),
            CrawlRecord(
                canonical_url="https://multi-url.com/pages/contact",
                source_url="https://multi-url.com/pages/contact",
                page_type=PageType.CONTACT,
                access_state=AccessState.ACCESSIBLE,
                fetch_timestamp="2026-12-01T08:05:00Z",
                rendered_html=contact_html,
            ),
            CrawlRecord(
                canonical_url="https://multi-url.com/pages/vip",
                source_url="https://multi-url.com/pages/vip",
                page_type=PageType.OTHER,
                access_state=AccessState.BLOCKED,
                fetch_timestamp="2026-12-01T08:10:00Z",
            ),
        ],
    )

    payload = map_extraction_result_to_db(extract_store_data(bundle), crawl_bundle=bundle)
    by_field = {ev.field: ev for ev in payload.evidence_records}

    # FOUND evidence retains the specific page URL where each fact was observed
    assert by_field["platform"].status == EvidenceStatus.FOUND
    assert by_field["platform"].source_url == "https://multi-url.com/"

    assert by_field["contact_email"].status == EvidenceStatus.FOUND
    assert by_field["contact_email"].source_url == "https://multi-url.com/pages/contact"

    # Non-FOUND evidence retains original status (not converted to FOUND) & valid source_url
    assert by_field["contact_phone"].status == EvidenceStatus.NOT_OBSERVED
    assert by_field["contact_phone"].source_url == "https://multi-url.com/"

    tech_urls = {(t.category, t.name): t.source_url for t in payload.detected_technologies}
    assert tech_urls[("marketing", "Klaviyo")] == "https://multi-url.com/"
    assert tech_urls[("review", "Judge.me")] == "https://multi-url.com/pages/contact"
    assert payload.social_links[0].source_url == "https://multi-url.com/pages/contact"
    assert payload.store_profiles.source_pages == [
        "https://multi-url.com/",
        "https://multi-url.com/pages/contact",
    ]


def test_field_map_keys_match_supported_and_emitted_dev3_fields():
    """All D3_TO_D1_FIELD_MAP keys match supported emitted DEV3 EvidenceRecord fields and valid DB columns."""
    supported_emitted_fields = (
        {PLATFORM_FIELD_KEY}
        | set(SUPPORTED_STORE_FIELDS)
        | set(SUPPORTED_CONTACT_FIELDS)
        | set(SUPPORTED_OBSERVATION_FIELDS)
        | set(SUPPORTED_STATISTICS_FIELDS)
    )

    assert set(D3_TO_D1_FIELD_MAP.keys()).issubset(supported_emitted_fields)
    # Derived columns are computed in map_result() rather than emitted as EvidenceRecord fields
    assert "platform_confidence" not in D3_TO_D1_FIELD_MAP
    assert "platform_evidence" not in D3_TO_D1_FIELD_MAP
    # store.about_text is intentionally evidence-only (no stores/store_profiles column)
    assert "store.about_text" not in D3_TO_D1_FIELD_MAP

    bundle = CrawlBundle(
        base_url="https://fieldmap-check.com",
        records=[
            CrawlRecord(
                canonical_url="https://fieldmap-check.com/",
                source_url="https://fieldmap-check.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html=(
                    "<!DOCTYPE html><html><head>"
                    "<title>Cedar Supply | Outdoor Gear</title>"
                    "<meta name='category' content='outdoor gear'>"
                    "<meta name='shopify-digital-wallet' content='/1'>"
                    "<script src='https://cdn.shopify.com/s/files/1/theme.js'></script>"
                    "</head><body>"
                    "<footer>120 Pine Rd, Seattle, WA, USA</footer>"
                    "<p>About us: Cedar Supply crafts trail packs in Seattle.</p>"
                    "<a href='mailto:support@fieldmap-check.com'>Email</a>"
                    "<p>Save 10% with code TRAIL10</p>"
                    "</body></html>"
                ),
                visible_text="Cedar Supply crafts trail packs in Seattle. Save 10% with code TRAIL10.",
                observation_metadata=ObservationMetadata(
                    newsletter_form=TriState.OBSERVED,
                    email_input=TriState.OBSERVED,
                    promotional_popup=TriState.OBSERVED,
                ),
            ),
        ],
    )

    result = extract_store_data(bundle)
    emitted_fields = {ev.field for ev in result.evidence_records}
    # Every mapped key is genuinely emitted by the pipeline, and every emitted field
    # except evidence-only store.about_text has an explicit DB column destination.
    assert set(D3_TO_D1_FIELD_MAP.keys()) == (emitted_fields - {"store.about_text"})

    payload = map_extraction_result_to_db(result, crawl_bundle=bundle)
    payload_tables = payload.to_dict()

    for field_key, (table_name, col_name) in D3_TO_D1_FIELD_MAP.items():
        assert table_name in {"stores", "store_profiles"}
        assert col_name in payload_tables[table_name], (
            f"Target {table_name}.{col_name} for '{field_key}' missing from payload"
        )

    # Verify store.name and category resolve via their mapped destinations
    assert D3_TO_D1_FIELD_MAP["store.name"] == ("stores", "name")
    assert D3_TO_D1_FIELD_MAP["category"] == ("stores", "category")
    name_ev = result.get_evidence("store.name")
    cat_ev = result.get_evidence("category")
    assert name_ev is not None and name_ev.status == EvidenceStatus.FOUND
    assert cat_ev is not None and cat_ev.status == EvidenceStatus.FOUND
    assert payload.stores.name == name_ev.value
    assert payload.stores.category == cat_ev.value

    # Derived platform columns and evidence-only store.about_text stay intact
    assert payload.stores.platform == "shopify"
    assert payload.stores.platform_confidence in {"high", "medium", "low"}
    assert payload.stores.platform_evidence is not None
    about_ev = result.get_evidence("store.about_text")
    assert about_ev is not None
    assert about_ev in payload.evidence_records
    assert "about_text" not in payload_tables["stores"]
    assert "about_text" not in payload_tables["store_profiles"]


def test_unknown_and_unmapped_fields_handled_safely_by_db_mapper():
    """Unsupported or evidence-only fields never crash map_result() or invent DB columns."""
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    unknown_ev = EvidenceRecord(
        field="custom.unmapped_metric",
        value="raw-value",
        status=EvidenceStatus.UNVERIFIED,
        source_url="",
        observed_at=now,
        method=EvidenceMethod.REGEX,
        confidence=0.45,
    )
    about_ev = EvidenceRecord(
        field="store.about_text",
        value="Founded in Portland",
        status=EvidenceStatus.FOUND,
        source_url="https://unknown-field-shop.com/about",
        observed_at=now,
        method=EvidenceMethod.DOM,
        confidence=0.80,
    )
    plat_ev = EvidenceRecord(
        field=PLATFORM_FIELD_KEY,
        value=None,
        status=EvidenceStatus.UNVERIFIED,
        source_url="https://unknown-field-shop.com/",
        observed_at=now,
        method=EvidenceMethod.DOM,
        confidence=0.50,
    )

    synthetic = StoreExtractionResult(
        base_url="https://unknown-field-shop.com",
        records_analyzed=1,
        platform=PlatformDetectionResult(evidence=plat_ev, platform=None),
        store=ExtractedStoreDetails(
            records={
                "store.about_text": about_ev,
                "custom.extra_store_key": unknown_ev,
            }
        ),
        contact_social=ExtractedContactSocial(records={"custom.extra_contact": unknown_ev}),
        products=[],
        observations=ExtractedObservations(records={"custom.extra_obs": unknown_ev}),
        evidence_records=[plat_ev, about_ev, unknown_ev],
    )

    payload = map_extraction_result_to_db(synthetic)
    payload_dict = payload.to_dict()

    # Derived platform columns still map conservatively without raising
    assert payload.stores.platform == "unknown"
    assert payload.stores.platform_confidence == "low"
    assert payload.stores.platform_evidence is None

    # No invented columns appear on DB row dicts
    assert "unmapped_metric" not in payload_dict["stores"]
    assert "unmapped_metric" not in payload_dict["store_profiles"]
    assert "about_text" not in payload_dict["stores"]
    assert "about_text" not in payload_dict["store_profiles"]

    # Unknown and evidence-only records remain preserved in payload.evidence_records with resolved source_url
    preserved = {ev.field: ev for ev in payload.evidence_records}
    assert preserved["custom.unmapped_metric"].source_url == "https://unknown-field-shop.com"
    assert preserved["store.about_text"].source_url == "https://unknown-field-shop.com/about"


def test_db_mapper_accepts_bundle_after_filtering_control_char_social_links():
    """Store extraction with control-char social anchors maps cleanly into D1DatabasePayload."""
    bundle = CrawlBundle(
        base_url="https://clean-social-shop.com",
        records=[
            CrawlRecord(
                canonical_url="https://clean-social-shop.com/",
                source_url="https://clean-social-shop.com/",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                rendered_html="""
                <html><head><title>Clean Social Shop</title></head><body>
                    <a href="mailto:team@clean-social-shop.com">Contact</a>
                    <a href="https://instagram.com/cafeetoile\x00">IG Broken</a>
                    <a href="https://facebook.com/cleansocial\x07">FB Broken</a>
                    <a href="https://x.com/cleansocial">X Valid</a>
                    <a href="https://www.x.com/cleansocial">X Duplicate</a>
                </body></html>
                """,
            )
        ],
    )

    result = extract_store_data(bundle)
    payload = map_extraction_result_to_db(result, crawl_bundle=bundle)

    assert payload.stores.domain == "clean-social-shop.com"
    assert payload.store_profiles.contact_email == "team@clean-social-shop.com"
    assert [(s.platform, s.url) for s in payload.social_links] == [
        ("twitter", "https://x.com/cleansocial"),
    ]
