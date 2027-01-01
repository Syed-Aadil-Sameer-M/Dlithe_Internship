"""End-to-end verification tests for D3 alignment with store_research_tool_final_schema.sql.

Covers all authoritative final DB schema mappings:
- technology.ecommerce_platform -> platform
- store.country -> country_code
- store.category -> category
- catalog.product_count -> product_count_estimate
- catalog.price_min -> price_min
- catalog.price_max -> price_max
- catalog.price_currency -> price_currency
- signup.email -> has_email_popup (without merging unrelated popup semantics)
- signup.sms -> has_sms_optin
- promotion.discount_offer -> has_discount_offer
- extracted promotional/discount text -> discount_text_sample
- contact.email -> contact_email
- contact.name -> contact_name
- contact.phone -> contact_phone
- detected_technologies -> (category, name, confidence, evidence, source_url)
- social_links -> (platform, url, follower_count, source_url)
- No nonexistent DB fields (e.g. discount_code, signup.popup, technology.*, social.*, product.*, catalog.*)
  are emitted as DB-facing fields.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from scraper_detection import (
    DetectedTechnologyRecord,
    EvidenceStatus,
    SocialLinkRecord,
    extract_contact_and_social,
    extract_store_data,
)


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


def test_full_pipeline_emits_only_final_db_aligned_field_keys():
    """Verify every DB-facing EvidenceRecord, table record, and to_dict() key aligns with final SQL schema."""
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
            <a href="https://www.linkedin.com/company/verdant-home">LinkedIn</a>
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
                        "Use code WELCOME15",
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

    # 1. Store & Platform DB-facing EvidenceRecords
    assert result.get_evidence("platform").value == "Shopify"
    assert result.get_evidence("country_code").value == "US"
    assert result.get_evidence("category").value == "home & furniture"

    # 2. Statistics DB-facing EvidenceRecords
    assert result.get_evidence("product_count_estimate").value == 42
    assert result.get_evidence("price_min").value == 29.0
    assert result.get_evidence("price_max").value == 85.0
    assert result.get_evidence("price_currency").value == "USD"

    # 3. Signup / Promotion DB-facing EvidenceRecords
    assert result.get_evidence("has_email_popup").status == EvidenceStatus.FOUND
    assert result.get_evidence("has_sms_optin").status == EvidenceStatus.FOUND
    assert result.get_evidence("has_discount_offer").status == EvidenceStatus.FOUND
    assert result.get_evidence("discount_text_sample").value == "Get 15% off your first order"
    # discount_code remains internal only, never emitted as DB field
    assert result.observations.discount_code == "WELCOME15"

    # 4. Contact DB-facing EvidenceRecords
    assert result.get_evidence("contact_email").value == "hello@verdanthome.com"
    assert result.get_evidence("contact_name").value == "Maya Lin"
    assert result.get_evidence("contact_phone").value == "+18005550177"

    # 5. Detected Technologies map to (category, name, confidence, evidence, source_url)
    tech_by_key = {(t.category, t.name): t for t in result.detected_technologies}
    assert ("ecommerce", "Shopify") in tech_by_key
    assert ("marketing", "Klaviyo") in tech_by_key
    assert ("sms", "SMSBump") in tech_by_key
    assert ("review", "Judge.me") in tech_by_key
    for tech in result.detected_technologies:
        assert isinstance(tech, DetectedTechnologyRecord)
        assert tech.confidence in ("high", "medium", "low")
        assert tech.evidence
        assert tech.source_url.startswith("https://verdanthome.com")

    # 6. Social Links map to (platform, url, follower_count, source_url)
    social_by_plat = {s.platform: s for s in result.social_links}
    assert set(social_by_plat.keys()) == {"instagram", "linkedin"}
    for s in result.social_links:
        assert isinstance(s, SocialLinkRecord)
        assert s.follower_count is None
        assert s.source_url == "https://verdanthome.com/"

    # 7. Ensure NO forbidden / nonexistent DB field keys are emitted in evidence_records
    emitted_fields = {ev.field for ev in result.evidence_records}
    forbidden_fields = {
        "technology.ecommerce_platform",
        "technology.klaviyo",
        "technology.mailchimp",
        "technology.smsbump",
        "technology.yotpo",
        "technology.okendo",
        "technology.stamped",
        "technology.judgeme",
        "technology.marketing_platform",
        "technology.sms_platform",
        "technology.review_app",
        "store.country",
        "store.category",
        "catalog.product_count",
        "catalog.sample_size",
        "catalog.price_min",
        "catalog.price_max",
        "catalog.price_currency",
        "signup.email",
        "signup.sms",
        "signup.popup",
        "promotion.discount_offer",
        "promotion.discount_code",
        "discount_code",
        "contact.email",
        "contact.name",
        "contact.phone",
        "social.instagram",
        "social.facebook",
        "social.youtube",
        "social.twitter",
        "social.linkedin",
        "product.title",
        "product.url",
        "product.price",
        "product.currency",
        "product.original_price",
        "product.discount_price",
        "product.description",
        "product.availability",
    }
    assert emitted_fields.isdisjoint(forbidden_fields)

    # 8. to_dict() emits DB-aligned keys and omits nonexistent DB fields
    payload = result.to_dict()
    assert payload["platform"] == "Shopify"
    assert payload["country_code"] == "US"
    assert payload["category"] == "home & furniture"
    assert payload["product_count_estimate"] == 42
    assert payload["price_min"] == 29.0
    assert payload["price_max"] == 85.0
    assert payload["price_currency"] == "USD"
    assert payload["has_email_popup"] == "found"
    assert payload["has_sms_optin"] == "found"
    assert payload["has_discount_offer"] == "found"
    assert payload["discount_text_sample"] == "Get 15% off your first order"
    assert payload["contact_email"] == "hello@verdanthome.com"
    assert payload["contact_name"] == "Maya Lin"
    assert payload["contact_phone"] == "+18005550177"
    assert len(payload["detected_technologies"]) == 4
    assert len(payload["social_links"]) == 2
    for bad_key in ("discount_code", "detected_platform", "store_country", "store_category", "product_count", "popup_signup_observed"):
        assert bad_key not in payload


def test_contact_name_json_ld_and_negative_noise_cases():
    """Verify contact_name extracts real JSON-LD ContactPoint/Person names and rejects generic labels."""
    # Positive JSON-LD ContactPoint
    html_jsonld = """
    <html><head>
    <script type="application/ld+json">
    {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": "Kestrel Goods",
        "contactPoint": {
            "@type": "ContactPoint",
            "name": "Jordan Patel",
            "email": "jordan@kestrelgoods.com"
        }
    }
    </script>
    </head><body></body></html>
    """
    res_pos = extract_contact_and_social(html_jsonld, source_url="https://kestrelgoods.com/contact")
    assert res_pos.get("contact_name") == "Jordan Patel"
    assert res_pos.get_record("contact_name").status.value == "Found"

    # Negative: generic department name "Customer Support" must NOT become contact_name
    html_generic = """
    <html><head>
    <script type="application/ld+json">
    {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": "Kestrel Goods",
        "contactPoint": {
            "@type": "ContactPoint",
            "name": "Customer Support"
        }
    }
    </script>
    </head><body><div class="contact"><p>Contact Person: Support Team</p></div></body></html>
    """
    res_neg = extract_contact_and_social(html_generic, source_url="https://kestrelgoods.com/contact")
    assert res_neg.get("contact_name") is None
    assert res_neg.get_record("contact_name").status == EvidenceStatus.NOT_OBSERVED
