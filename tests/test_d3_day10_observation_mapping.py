"""Unit tests for D3 Day 10: Signup, Discount and SMS Observation Mapping.

All tests run completely offline and deterministically without external network requests:
1. newsletter form observed -> signup.email is FOUND
2. email input observed (with and without newsletter context)
3. email signup not observed -> signup.email is NOT_OBSERVED
4. email signup unknown -> signup.email is UNVERIFIED (not NOT_OBSERVED)
5. phone input observed but SMS consent not proven -> signup.sms is UNVERIFIED
6. explicit SMS-related label/action -> signup.sms is FOUND
7. generic phone field is not incorrectly classified as confirmed SMS signup
8. promotional popup observed -> signup.popup is FOUND
9. generic cookie banner is not classified as signup popup -> signup.popup is NOT_OBSERVED
10. discount offer with visible text -> promotion.discount_offer is FOUND with visible string
11. discount code with visible code -> promotion.discount_code is FOUND with extracted code
12. promotional popup without discount details -> discount_code is NOT_OBSERVED, discount_offer is preserved as generic
13. multiple CrawlRecords with conflicting observations -> positive observation preserved
14. source URL propagation -> canonical_url / source_url preserved on all EvidenceRecords
15. fetch timestamp propagation -> earliest fetch timestamp preserved as observed_at
16. no fabricated discount value/code -> missing discounts remain NOT_OBSERVED with value None
17. access-state preservation -> non-accessible states preserved with priority Blocked > Unavailable > Error
18. pipeline integration -> D3ExtractionPipeline populates StoreExtractionResult.observations & to_dict()
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import pytest

from scraper_detection.extraction.observation_extractor import (
    SUPPORTED_OBSERVATION_FIELDS,
    ExtractedObservations,
    ObservationExtractor,
    extract_observation_signals,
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
# D2 Typed Test Fixtures Matching Browser Automation Interface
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
    observation_metadata: ObservationMetadata = field(default_factory=ObservationMetadata)


@dataclass(frozen=True)
class CrawlBundle:
    base_url: str
    records: list[CrawlRecord] = field(default_factory=list)


# ============================================================================
# 1. Email Signup Tests
# ============================================================================

def test_newsletter_form_observed():
    """Verify newsletter_form == OBSERVED produces has_email_popup FOUND."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        newsletter_form=TriState.OBSERVED,
        email_input=TriState.OBSERVED,
        observed_form_actions=["https://store.example.com/apps/newsletter"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )

    rec = res.get_record("has_email_popup")
    assert rec is not None
    assert rec.status == EvidenceStatus.FOUND
    assert rec.confidence == 0.85
    assert "Newsletter" in str(rec.value)
    assert res.email_signup_observed is True


def test_email_input_observed_with_and_without_subscription_context():
    """Verify email_input alone is UNVERIFIED unless subscription context is present."""
    extractor = ObservationExtractor()

    # 1. Email input WITH newsletter context in labels
    obs_with_context = ObservationMetadata(
        newsletter_form=TriState.NOT_OBSERVED,
        email_input=TriState.OBSERVED,
        observed_input_labels=["Subscribe to our newsletter for 10% off"],
    )
    res_context = extractor.extract_from_observation_metadata(
        obs_with_context, source_url="https://store.example.com"
    )
    rec1 = res_context.get_record("has_email_popup")
    assert rec1 is not None
    assert rec1.status == EvidenceStatus.FOUND
    assert rec1.confidence == 0.80

    # 2. Email input WITHOUT newsletter context (e.g. login or contact form)
    obs_generic = ObservationMetadata(
        newsletter_form=TriState.NOT_OBSERVED,
        email_input=TriState.OBSERVED,
        observed_input_labels=["Email address"],
    )
    res_generic = extractor.extract_from_observation_metadata(
        obs_generic, source_url="https://store.example.com"
    )
    rec2 = res_generic.get_record("has_email_popup")
    assert rec2 is not None
    assert rec2.status == EvidenceStatus.UNVERIFIED
    assert rec2.confidence == 0.50
    assert "unverified" in str(rec2.value).lower()
    assert res_generic.email_signup_observed is False


def test_email_signup_not_observed():
    """Verify NOT_OBSERVED state maps to EvidenceStatus.NOT_OBSERVED."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        newsletter_form=TriState.NOT_OBSERVED,
        email_input=TriState.NOT_OBSERVED,
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_record("has_email_popup")
    assert rec is not None
    assert rec.status == EvidenceStatus.NOT_OBSERVED
    assert rec.value is None
    assert rec.confidence == 1.0


def test_email_signup_unknown_preserves_unverified():
    """Verify UNKNOWN state maps to UNVERIFIED and is not collapsed to NOT_OBSERVED."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        newsletter_form=TriState.UNKNOWN,
        email_input=TriState.UNKNOWN,
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_record("has_email_popup")
    assert rec is not None
    assert rec.status == EvidenceStatus.UNVERIFIED
    assert rec.status != EvidenceStatus.NOT_OBSERVED
    assert rec.confidence == 0.50


# ============================================================================
# 2. SMS Opt-In / Marketing Tests
# ============================================================================

def test_phone_input_without_sms_consent_is_unverified():
    """Verify phone_input alone is UNVERIFIED and does NOT prove SMS marketing/opt-in."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        phone_input=TriState.OBSERVED,
        observed_input_labels=["Mobile phone number for shipping updates"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_record("has_sms_optin")
    assert rec is not None
    assert rec.status == EvidenceStatus.UNVERIFIED
    assert rec.status != EvidenceStatus.FOUND
    assert rec.confidence == 0.50
    assert "not verified" in str(rec.value).lower()
    assert res.sms_signup_observed is False


def test_explicit_sms_related_label_and_action():
    """Verify explicit SMS marketing/opt-in label produces has_sms_optin FOUND."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        phone_input=TriState.OBSERVED,
        observed_input_labels=["Sign up for VIP SMS text deals and promotions"],
        observed_form_actions=["https://store.example.com/apps/smsbump/subscribe"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_record("has_sms_optin")
    assert rec is not None
    assert rec.status == EvidenceStatus.FOUND
    assert rec.confidence == 0.85
    assert "SMS opt-in" in str(rec.value)
    assert res.sms_signup_observed is True


def test_generic_phone_field_is_not_classified_as_confirmed_sms():
    """Verify generic checkout/contact phone input does not trigger confirmed SMS signup."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        phone_input=TriState.OBSERVED,
        observed_input_labels=["Billing Phone", "Contact Telephone"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com/checkout"
    )
    rec = res.get_record("has_sms_optin")
    assert rec.status == EvidenceStatus.UNVERIFIED
    assert rec.status != EvidenceStatus.FOUND


# ============================================================================
# 3. Popup & Modal Tests (Internal Only - Not Merged Into has_email_popup)
# ============================================================================

def test_promotional_popup_observed():
    """Verify promotional_popup == OBSERVED stays internal and is NOT merged into has_email_popup."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.OBSERVED,
        dialog_modal=TriState.OBSERVED,
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_internal_record("signup.popup")
    assert rec is not None
    assert rec.status == EvidenceStatus.FOUND
    assert rec.confidence == 0.85
    assert res.popup_signup_observed is True
    # Unrelated promo popup without email/newsletter signals must NOT falsely mark has_email_popup as FOUND
    assert res.get_record("has_email_popup").status == EvidenceStatus.NOT_OBSERVED
    assert res.get_record("signup.popup") is None


def test_generic_cookie_banner_is_not_classified_as_signup_popup():
    """Verify generic cookie consent banner / modal is NOT classified as signup.popup."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.NOT_OBSERVED,
        dialog_modal=TriState.OBSERVED,
        cookie_banner=TriState.OBSERVED,
        observed_input_labels=["We use cookies to improve your experience"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_internal_record("signup.popup")
    assert rec is not None
    assert rec.status == EvidenceStatus.NOT_OBSERVED
    assert rec.value is None
    assert res.popup_signup_observed is False


def test_unrelated_dialog_modal_is_not_classified_as_signup_popup():
    """Verify unrelated dialog (e.g. search or image zoom) is NOT classified as signup popup."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.NOT_OBSERVED,
        dialog_modal=TriState.OBSERVED,
        cookie_banner=TriState.NOT_OBSERVED,
        observed_input_labels=["Search our catalog"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_internal_record("signup.popup")
    assert rec is not None
    assert rec.status == EvidenceStatus.NOT_OBSERVED
    assert res.popup_signup_observed is False


# ============================================================================
# 4. Discount Offer and Discount Text Sample Tests
# ============================================================================

def test_discount_offer_with_visible_text():
    """Verify visible promotion/offer text maps to has_discount_offer and discount_text_sample."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.OBSERVED,
        observed_input_labels=["Get 15% off your first order when you subscribe!"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    offer_rec = res.get_record("has_discount_offer")
    assert offer_rec is not None
    assert offer_rec.status == EvidenceStatus.FOUND
    sample_rec = res.get_record("discount_text_sample")
    assert sample_rec is not None
    assert sample_rec.status == EvidenceStatus.FOUND
    assert "15% off" in str(sample_rec.value)
    assert res.discount_text_sample == sample_rec.value


def test_discount_code_with_visible_code():
    """Verify discount code is kept internal and NOT emitted as a DB-facing field."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.OBSERVED,
        observed_input_labels=["Use code SAVE20 for $20 off your cart"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    assert res.get_record("promotion.discount_code") is None
    assert res.get_record("discount_code") is None
    rec = res.get_internal_record("promotion.discount_code")
    assert rec is not None
    assert rec.status == EvidenceStatus.FOUND
    assert rec.value == "SAVE20"
    assert res.discount_code == "SAVE20"


def test_promotional_popup_without_discount_details():
    """Verify promotional popup alone does NOT invent a discount offer or amount."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.OBSERVED,
        observed_input_labels=["Welcome to our store!"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    # Popup/modal evidence is distinct and preserved internally as FOUND
    rec_popup = res.get_internal_record("signup.popup")
    assert rec_popup is not None
    assert rec_popup.status == EvidenceStatus.FOUND
    assert res.popup_signup_observed is True

    # Discount offer is NOT fabricated as FOUND when popup lacks discount evidence
    rec_offer = res.get_record("has_discount_offer")
    assert rec_offer is not None
    assert rec_offer.status == EvidenceStatus.UNVERIFIED
    assert rec_offer.value is None
    rec_sample = res.get_record("discount_text_sample")
    assert rec_sample is not None
    assert rec_sample.status == EvidenceStatus.UNVERIFIED
    assert rec_sample.value is None
    assert res.discount_text_sample is None

    # Code is NOT fabricated
    rec_code = res.get_internal_record("promotion.discount_code")
    assert rec_code is not None
    assert rec_code.status == EvidenceStatus.NOT_OBSERVED
    assert rec_code.value is None


def test_no_fabricated_discount_value_or_code():
    """Verify clean page without discounts emits NOT_OBSERVED with value None."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.NOT_OBSERVED,
        observed_input_labels=["First name", "Last name"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec_offer = res.get_record("has_discount_offer")
    assert rec_offer.status == EvidenceStatus.NOT_OBSERVED
    assert rec_offer.value is None

    rec_sample = res.get_record("discount_text_sample")
    assert rec_sample.status == EvidenceStatus.NOT_OBSERVED
    assert rec_sample.value is None

    rec_code = res.get_internal_record("promotion.discount_code")
    assert rec_code.status == EvidenceStatus.NOT_OBSERVED
    assert rec_code.value is None


# ============================================================================
# 5. Multi-Page CrawlRecord Aggregation & Provenance Tests
# ============================================================================

def test_multiple_crawl_records_conflicting_observations():
    """Verify positive observation on one page is not overwritten by a negative page."""
    extractor = ObservationExtractor()
    rec_a = CrawlRecord(
        canonical_url="https://store.example.com/about",
        source_url="https://store.example.com/about",
        page_type=PageType.ABOUT,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-11-25T10:00:00Z",
        observation_metadata=ObservationMetadata(
            newsletter_form=TriState.NOT_OBSERVED,
            promotional_popup=TriState.NOT_OBSERVED,
        ),
    )
    rec_b = CrawlRecord(
        canonical_url="https://store.example.com",
        source_url="https://store.example.com",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-11-25T10:05:00Z",
        observation_metadata=ObservationMetadata(
            newsletter_form=TriState.OBSERVED,
            promotional_popup=TriState.OBSERVED,
            observed_input_labels=["10% off with code WELCOME10"],
        ),
    )

    bundle = CrawlBundle(base_url="https://store.example.com", records=[rec_a, rec_b])
    res = extractor.extract_from_crawl_bundle(bundle)

    # Positive observation from rec_b wins
    email_rec = res.get_record("has_email_popup")
    assert email_rec.status == EvidenceStatus.FOUND
    assert email_rec.source_url == "https://store.example.com"

    popup_rec = res.get_internal_record("signup.popup")
    assert popup_rec.status == EvidenceStatus.FOUND

    offer_rec = res.get_record("has_discount_offer")
    assert offer_rec.status == EvidenceStatus.FOUND
    sample_rec = res.get_record("discount_text_sample")
    assert sample_rec.status == EvidenceStatus.FOUND
    assert "10% off" in str(sample_rec.value)

    code_rec = res.get_internal_record("promotion.discount_code")
    assert code_rec.status == EvidenceStatus.FOUND
    assert code_rec.value == "WELCOME10"


def test_source_url_and_timestamp_propagation():
    """Verify canonical_url and earliest fetch_timestamp are preserved."""
    extractor = ObservationExtractor()
    rec1 = CrawlRecord(
        canonical_url="https://store.example.com/canonical-home",
        source_url="https://store.example.com/home",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-11-25T08:30:00Z",
        observation_metadata=ObservationMetadata(
            newsletter_form=TriState.OBSERVED,
        ),
    )
    rec2 = CrawlRecord(
        canonical_url="https://store.example.com/product/1",
        source_url="https://store.example.com/product/1",
        page_type=PageType.PRODUCT,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-11-25T09:15:00Z",
        observation_metadata=ObservationMetadata(
            newsletter_form=TriState.OBSERVED,
        ),
    )

    res = extractor.extract_from_crawl_records([rec2, rec1])
    email_rec = res.get_record("has_email_popup")
    assert email_rec.observed_at == datetime(2026, 11, 25, 8, 30, 0, tzinfo=timezone.utc)
    assert email_rec.source_url == "https://store.example.com/canonical-home"


def test_inaccessible_records_preserve_access_states():
    """Verify inaccessible records yield Blocked > Unavailable > Error and preserve provenance."""
    extractor = ObservationExtractor()
    blocked_rec = CrawlRecord(
        canonical_url="https://store.example.com/blocked",
        source_url="https://store.example.com/blocked",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.BLOCKED,
        fetch_timestamp="2026-11-25T10:00:00Z",
    )
    unavailable_rec = CrawlRecord(
        canonical_url="https://store.example.com/about",
        source_url="https://store.example.com/about",
        page_type=PageType.ABOUT,
        access_state=AccessState.UNAVAILABLE,
        fetch_timestamp="2026-11-25T10:05:00Z",
    )
    error_rec = CrawlRecord(
        canonical_url="https://store.example.com/error",
        source_url="https://store.example.com/error",
        page_type=PageType.OTHER,
        access_state=AccessState.ERROR,
        fetch_timestamp="2026-11-25T10:10:00Z",
    )

    # Single-record preservation
    single_res = extractor.extract_from_crawl_record(blocked_rec)
    for fld in SUPPORTED_OBSERVATION_FIELDS:
        assert single_res.records[fld].status == EvidenceStatus.BLOCKED
        assert single_res.records[fld].source_url == "https://store.example.com/blocked"

    # Aggregate priority: Blocked > Unavailable
    bundle_res = extractor.extract_from_crawl_records([unavailable_rec, blocked_rec])
    for fld in SUPPORTED_OBSERVATION_FIELDS:
        assert bundle_res.records[fld].status == EvidenceStatus.BLOCKED
        assert bundle_res.records[fld].source_url == "https://store.example.com/blocked"
        assert bundle_res.records[fld].observed_at == datetime(2026, 11, 25, 10, 0, 0, tzinfo=timezone.utc)

    # Aggregate priority: Unavailable > Error
    unavail_res = extractor.extract_from_crawl_records([error_rec, unavailable_rec])
    for fld in SUPPORTED_OBSERVATION_FIELDS:
        assert unavail_res.records[fld].status == EvidenceStatus.UNAVAILABLE
        assert unavail_res.records[fld].source_url == "https://store.example.com/about"

    # All Error -> ERROR
    err_res = extractor.extract_from_crawl_records([error_rec])
    for fld in SUPPORTED_OBSERVATION_FIELDS:
        assert err_res.records[fld].status == EvidenceStatus.ERROR
        assert err_res.records[fld].source_url == "https://store.example.com/error"


# ============================================================================
# 6. D2 extra_signals, Visible Evidence & Negative Guardrail Tests
# ============================================================================

def test_d2_scroll_observation_does_not_cause_false_positives():
    """Verify D2's scroll_observation metadata does not trigger keyword matches."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        newsletter_form=TriState.NOT_OBSERVED,
        email_input=TriState.OBSERVED,
        phone_input=TriState.OBSERVED,
        promotional_popup=TriState.NOT_OBSERVED,
        dialog_modal=TriState.OBSERVED,
        cookie_banner=TriState.OBSERVED,
        observed_input_labels=["Email", "Phone", "Accept cookies"],
        extra_signals={
            "scroll_observation": {
                "scroll_attempts": 2,
                "rechecks_completed": 2,
                "recheck_delay_ms": 250,
                "window_complete": True,
                "signals": {
                    "newsletter_form": "not_observed_within_window",
                    "email_input": "observed_before_scroll",
                    "phone_input": "observed_before_scroll",
                    "promotional_popup": "not_observed_within_window",
                    "dialog_modal": "observed_before_scroll",
                    "cookie_banner": "observed_before_scroll",
                },
            }
        },
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    assert res.get_record("has_email_popup").status == EvidenceStatus.UNVERIFIED
    assert res.get_record("has_sms_optin").status == EvidenceStatus.UNVERIFIED
    assert res.get_internal_record("signup.popup").status == EvidenceStatus.NOT_OBSERVED
    assert res.get_record("has_discount_offer").status == EvidenceStatus.NOT_OBSERVED
    assert res.get_record("discount_text_sample").status == EvidenceStatus.NOT_OBSERVED
    assert res.get_internal_record("promotion.discount_code").status == EvidenceStatus.NOT_OBSERVED


def test_unknown_states_across_all_observation_fields():
    """Verify UNKNOWN TriState and incomplete scroll_observation never collapse to NOT_OBSERVED."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        newsletter_form=TriState.UNKNOWN,
        email_input=TriState.UNKNOWN,
        phone_input=TriState.UNKNOWN,
        promotional_popup=TriState.UNKNOWN,
        dialog_modal=TriState.UNKNOWN,
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    for fld in SUPPORTED_OBSERVATION_FIELDS:
        rec = res.get_record(fld)
        assert rec is not None
        assert rec.status == EvidenceStatus.UNVERIFIED
        assert rec.status != EvidenceStatus.NOT_OBSERVED
        assert rec.value is None

    # Incomplete D2 scroll_observation window signal
    obs_incomplete = ObservationMetadata(
        newsletter_form=TriState.NOT_OBSERVED,
        promotional_popup=TriState.NOT_OBSERVED,
        extra_signals={
            "scroll_observation": {
                "window_complete": False,
                "signals": {
                    "newsletter_form": "unknown",
                    "promotional_popup": "unknown",
                },
            }
        },
    )
    res_inc = extractor.extract_from_observation_metadata(
        obs_incomplete, source_url="https://store.example.com"
    )
    assert res_inc.get_record("has_email_popup").status == EvidenceStatus.UNVERIFIED
    assert res_inc.get_internal_record("signup.popup").status == EvidenceStatus.UNVERIFIED


def test_visible_page_evidence_discount_and_currency_offers():
    """Verify visible_text and popup HTML in CrawlRecord yield supported discount offers."""
    extractor = ObservationExtractor()
    rec = CrawlRecord(
        canonical_url="https://store.example.com/",
        source_url="https://store.example.com/",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-12-01T10:00:00Z",
        rendered_html='<div class="popup"><h2>Get $20 off your first order</h2><p>Use code SAVE20</p></div>',
        visible_text="Get $20 off your first order. Use code SAVE20.",
        observation_metadata=ObservationMetadata(
            promotional_popup=TriState.OBSERVED,
            newsletter_form=TriState.OBSERVED,
            observed_input_labels=["Email"],
        ),
    )
    res = extractor.extract_from_crawl_record(rec)
    offer_rec = res.get_record("has_discount_offer")
    sample_rec = res.get_record("discount_text_sample")
    code_rec = res.get_internal_record("promotion.discount_code")
    assert offer_rec.status == EvidenceStatus.FOUND
    assert sample_rec.status == EvidenceStatus.FOUND
    assert "$20 off your first order" in str(sample_rec.value)
    assert code_rec.status == EvidenceStatus.FOUND
    assert code_rec.value == "SAVE20"


def test_negative_cases_prevent_unsupported_claims():
    """Verify product sale badges, negated copy, and non-promo codes are rejected."""
    extractor = ObservationExtractor()

    # 1. Product sale badge on a product page without promotional popup
    product_rec = CrawlRecord(
        canonical_url="https://store.example.com/products/jacket",
        source_url="https://store.example.com/products/jacket",
        page_type=PageType.PRODUCT,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-12-01T10:00:00Z",
        rendered_html='<div class="product-card"><span class="discount-badge">Save $51!</span></div>',
        visible_text="Winter Jacket Save $51! Postal code 90210. Status code 200.",
        observation_metadata=ObservationMetadata(
            promotional_popup=TriState.NOT_OBSERVED,
        ),
    )
    prod_obs = extractor.extract_from_crawl_record(product_rec)
    assert prod_obs.get_record("has_discount_offer").status == EvidenceStatus.NOT_OBSERVED
    assert prod_obs.get_record("discount_text_sample").status == EvidenceStatus.NOT_OBSERVED
    assert prod_obs.get_internal_record("promotion.discount_code").status == EvidenceStatus.NOT_OBSERVED

    # 2. Negated discount / SMS phrasing & non-promo code words
    neg_rec = CrawlRecord(
        canonical_url="https://store.example.com/",
        source_url="https://store.example.com/",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-12-01T10:00:00Z",
        visible_text="We do not offer any discounts or promo codes. QR code scanner. Country code USA.",
        observation_metadata=ObservationMetadata(
            phone_input=TriState.OBSERVED,
            observed_input_labels=["No SMS updates available", "Postal code 10001"],
        ),
    )
    neg_obs = extractor.extract_from_crawl_record(neg_rec)
    assert neg_obs.get_record("has_sms_optin").status == EvidenceStatus.UNVERIFIED
    assert neg_obs.get_record("has_discount_offer").status == EvidenceStatus.NOT_OBSERVED
    assert neg_obs.get_record("discount_text_sample").status == EvidenceStatus.NOT_OBSERVED
    assert neg_obs.get_internal_record("promotion.discount_code").status == EvidenceStatus.NOT_OBSERVED

    # 3. Cookie dialog containing "save" or "off" must not become signup.popup FOUND
    cookie_modal_obs = ObservationMetadata(
        promotional_popup=TriState.NOT_OBSERVED,
        dialog_modal=TriState.OBSERVED,
        cookie_banner=TriState.OBSERVED,
        observed_input_labels=["Save cookie preferences", "Turn off optional cookies"],
        extra_signals={"code": "scanner"},
    )
    cookie_res = extractor.extract_from_observation_metadata(
        cookie_modal_obs, source_url="https://store.example.com/"
    )
    assert cookie_res.get_internal_record("signup.popup").status == EvidenceStatus.NOT_OBSERVED
    assert cookie_res.get_internal_record("promotion.discount_code").status == EvidenceStatus.NOT_OBSERVED

    # 4. Collection page product-card sale text without popup is not treated as store promo
    collection_rec = CrawlRecord(
        canonical_url="https://store.example.com/collections/all",
        source_url="https://store.example.com/collections/all",
        page_type=PageType.COLLECTION,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-12-01T10:00:00Z",
        visible_text="Jacket Save $20 Shorts 10% off",
        observation_metadata=ObservationMetadata(promotional_popup=TriState.NOT_OBSERVED),
    )
    col_obs = extractor.extract_from_crawl_record(collection_rec)
    assert col_obs.get_record("has_discount_offer").status == EvidenceStatus.NOT_OBSERVED

    # 5. Offer with "no promo code needed" keeps offer FOUND and code NOT_OBSERVED
    auto_offer_rec = CrawlRecord(
        canonical_url="https://store.example.com/",
        source_url="https://store.example.com/",
        page_type=PageType.HOMEPAGE,
        access_state=AccessState.ACCESSIBLE,
        fetch_timestamp="2026-12-01T10:00:00Z",
        visible_text="20% off sitewide — no promo code needed!",
        observation_metadata=ObservationMetadata(promotional_popup=TriState.OBSERVED),
    )
    auto_obs = extractor.extract_from_crawl_record(auto_offer_rec)
    assert auto_obs.get_record("has_discount_offer").status == EvidenceStatus.FOUND
    assert auto_obs.get_record("discount_text_sample").status == EvidenceStatus.FOUND
    assert "20% off" in str(auto_obs.get_record("discount_text_sample").value)
    assert auto_obs.get_internal_record("promotion.discount_code").status == EvidenceStatus.NOT_OBSERVED


# ============================================================================
# 7. Pipeline Integration Tests
# ============================================================================

def test_pipeline_integration_with_observation_mapping():
    """Verify D3ExtractionPipeline integrates observation mapping cleanly with DB-aligned field keys."""
    bundle = CrawlBundle(
        base_url="https://mystore.example.com",
        records=[
            CrawlRecord(
                canonical_url="https://mystore.example.com",
                source_url="https://mystore.example.com",
                page_type=PageType.HOMEPAGE,
                access_state=AccessState.ACCESSIBLE,
                fetch_timestamp="2026-11-25T10:00:00Z",
                observation_metadata=ObservationMetadata(
                    newsletter_form=TriState.OBSERVED,
                    email_input=TriState.OBSERVED,
                    phone_input=TriState.OBSERVED,
                    promotional_popup=TriState.OBSERVED,
                    observed_input_labels=[
                        "Sign up for our newsletter and get 15% off",
                        "VIP SMS alerts",
                        "Use code WELCOME15",
                    ],
                ),
            )
        ],
    )

    result = extract_store_data(bundle)

    # Observations result populated
    assert result.observations is not None
    assert result.observations.email_signup_observed is True
    assert result.observations.sms_signup_observed is True
    assert result.observations.popup_signup_observed is True
    assert result.observations.discount_text_sample is not None
    assert "15% off" in result.observations.discount_text_sample
    assert result.observations.discount_code == "WELCOME15"

    # DB-aligned EvidenceRecords present in unified collection
    email_ev = result.get_evidence("has_email_popup")
    assert email_ev is not None
    assert email_ev.status == EvidenceStatus.FOUND

    sms_ev = result.get_evidence("has_sms_optin")
    assert sms_ev is not None
    assert sms_ev.status == EvidenceStatus.FOUND

    offer_ev = result.get_evidence("has_discount_offer")
    assert offer_ev is not None
    assert offer_ev.status == EvidenceStatus.FOUND

    sample_ev = result.get_evidence("discount_text_sample")
    assert sample_ev is not None
    assert sample_ev.status == EvidenceStatus.FOUND
    assert "15% off" in str(sample_ev.value)

    # Nonexistent DB field discount_code and internal signup.popup must NOT be emitted
    assert result.get_evidence("discount_code") is None
    assert result.get_evidence("promotion.discount_code") is None
    assert result.get_evidence("signup.popup") is None

    # Dictionary serialization check
    data_dict = result.to_dict()
    assert data_dict["has_email_popup"] == "found"
    assert data_dict["has_sms_optin"] == "found"
    assert data_dict["has_discount_offer"] == "found"
    assert "15% off" in data_dict["discount_text_sample"]
    assert "discount_code" not in data_dict
    assert "popup_signup_observed" not in data_dict
