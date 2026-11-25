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
    """Verify newsletter_form == OBSERVED produces signup.email FOUND."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        newsletter_form=TriState.OBSERVED,
        email_input=TriState.OBSERVED,
        observed_form_actions=["https://store.example.com/apps/newsletter"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )

    rec = res.get_record("signup.email")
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
    rec1 = res_context.get_record("signup.email")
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
    rec2 = res_generic.get_record("signup.email")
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
    rec = res.get_record("signup.email")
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
    rec = res.get_record("signup.email")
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
    rec = res.get_record("signup.sms")
    assert rec is not None
    assert rec.status == EvidenceStatus.UNVERIFIED
    assert rec.status != EvidenceStatus.FOUND
    assert rec.confidence == 0.50
    assert "not verified" in str(rec.value).lower()
    assert res.sms_signup_observed is False


def test_explicit_sms_related_label_and_action():
    """Verify explicit SMS marketing/opt-in label produces signup.sms FOUND."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        phone_input=TriState.OBSERVED,
        observed_input_labels=["Sign up for VIP SMS text deals and promotions"],
        observed_form_actions=["https://store.example.com/apps/smsbump/subscribe"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_record("signup.sms")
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
    rec = res.get_record("signup.sms")
    assert rec.status == EvidenceStatus.UNVERIFIED
    assert rec.status != EvidenceStatus.FOUND


# ============================================================================
# 3. Popup & Modal Tests
# ============================================================================

def test_promotional_popup_observed():
    """Verify promotional_popup == OBSERVED maps to signup.popup FOUND."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.OBSERVED,
        dialog_modal=TriState.OBSERVED,
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_record("signup.popup")
    assert rec is not None
    assert rec.status == EvidenceStatus.FOUND
    assert rec.confidence == 0.85
    assert res.popup_signup_observed is True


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
    rec = res.get_record("signup.popup")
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
    rec = res.get_record("signup.popup")
    assert rec is not None
    assert rec.status == EvidenceStatus.NOT_OBSERVED
    assert res.popup_signup_observed is False


# ============================================================================
# 4. Discount Offer and Discount Code Tests
# ============================================================================

def test_discount_offer_with_visible_text():
    """Verify visible promotion/offer text is extracted without fabrication."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.OBSERVED,
        observed_input_labels=["Get 15% off your first order when you subscribe!"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_record("promotion.discount_offer")
    assert rec is not None
    assert rec.status == EvidenceStatus.FOUND
    assert "15% off" in str(rec.value)
    assert res.discount_offer == rec.value


def test_discount_code_with_visible_code():
    """Verify visible discount code is extracted accurately without fabrication."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.OBSERVED,
        observed_input_labels=["Use code SAVE20 for $20 off your cart"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    rec = res.get_record("promotion.discount_code")
    assert rec is not None
    assert rec.status == EvidenceStatus.FOUND
    assert rec.value == "SAVE20"
    assert res.discount_code == "SAVE20"


def test_promotional_popup_without_discount_details():
    """Verify promotional popup without discount details preserves distinction."""
    extractor = ObservationExtractor()
    obs = ObservationMetadata(
        promotional_popup=TriState.OBSERVED,
        observed_input_labels=["Welcome to our store!"],
    )
    res = extractor.extract_from_observation_metadata(
        obs, source_url="https://store.example.com"
    )
    # Offer is preserved as general observed popup
    rec_offer = res.get_record("promotion.discount_offer")
    assert rec_offer.status == EvidenceStatus.FOUND
    assert "specific terms not parsed" in str(rec_offer.value)

    # Code is NOT fabricated
    rec_code = res.get_record("promotion.discount_code")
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
    rec_offer = res.get_record("promotion.discount_offer")
    assert rec_offer.status == EvidenceStatus.NOT_OBSERVED
    assert rec_offer.value is None

    rec_code = res.get_record("promotion.discount_code")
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
    email_rec = res.get_record("signup.email")
    assert email_rec.status == EvidenceStatus.FOUND
    assert email_rec.source_url == "https://store.example.com"

    popup_rec = res.get_record("signup.popup")
    assert popup_rec.status == EvidenceStatus.FOUND

    offer_rec = res.get_record("promotion.discount_offer")
    assert offer_rec.status == EvidenceStatus.FOUND
    assert "10% off" in str(offer_rec.value)

    code_rec = res.get_record("promotion.discount_code")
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
    email_rec = res.get_record("signup.email")
    assert email_rec.observed_at == datetime(2026, 11, 25, 8, 30, 0, tzinfo=timezone.utc)
    assert email_rec.source_url == "https://store.example.com/canonical-home"


def test_inaccessible_records_preserve_access_states():
    """Verify inaccessible records yield Blocked > Unavailable > Error."""
    extractor = ObservationExtractor()
    blocked_rec = CrawlRecord(
        canonical_url="https://store.example.com",
        source_url="https://store.example.com",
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

    # Single-record preservation
    single_res = extractor.extract_from_crawl_record(blocked_rec)
    for fld in SUPPORTED_OBSERVATION_FIELDS:
        assert single_res.records[fld].status == EvidenceStatus.BLOCKED

    # Aggregate priority: Blocked > Unavailable
    bundle_res = extractor.extract_from_crawl_records([unavailable_rec, blocked_rec])
    for fld in SUPPORTED_OBSERVATION_FIELDS:
        assert bundle_res.records[fld].status == EvidenceStatus.BLOCKED


# ============================================================================
# 6. Pipeline Integration Tests
# ============================================================================

def test_pipeline_integration_with_observation_mapping():
    """Verify D3ExtractionPipeline integrates observation mapping cleanly."""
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
    assert result.observations.discount_offer is not None
    assert "15% off" in result.observations.discount_offer
    assert result.observations.discount_code == "WELCOME15"

    # EvidenceRecords present in unified collection
    email_ev = result.get_evidence("signup.email")
    assert email_ev is not None
    assert email_ev.status == EvidenceStatus.FOUND

    sms_ev = result.get_evidence("signup.sms")
    assert sms_ev is not None
    assert sms_ev.status == EvidenceStatus.FOUND

    offer_ev = result.get_evidence("promotion.discount_offer")
    assert offer_ev is not None
    assert offer_ev.status == EvidenceStatus.FOUND

    code_ev = result.get_evidence("promotion.discount_code")
    assert code_ev is not None
    assert code_ev.status == EvidenceStatus.FOUND
    assert code_ev.value == "WELCOME15"

    # Dictionary serialization check
    data_dict = result.to_dict()
    assert data_dict["email_signup_observed"] is True
    assert data_dict["sms_signup_observed"] is True
    assert data_dict["popup_signup_observed"] is True
    assert "15% off" in data_dict["discount_offer"]
    assert data_dict["discount_code"] == "WELCOME15"
