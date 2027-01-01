"""Focused Day 16 Verification Tests — Signup & Offer Evidence Refinements (Developer 3).

Covers Tasks 2–7 cleanly using D2-compatible CrawlBundle objects and deserialized dicts:
- Page-level vs store-wide observation scope & per-page provenance
- Incomplete observations (scroll window, page_readiness, inspection_error, deadline_timeout,
  crawl_error, missing HTML, Blocked/Unavailable/Error)
- Email vs SMS vs popup vs inline/footer vs contact-form vs cookie-banner vs negated signup forms
- Discount offers, promo codes, expired/negated offers, ambiguous promos, and multi-page offers
- Pipeline integration, ObservationScope/ExtractionCoverage JSON serialization, and D1DatabaseMapper
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from scraper_detection import (
    D1DatabaseMapper,
    EvidenceStatus,
    ObservationScope,
    extract_store_data,
)


@dataclass
class _ObsMeta:
    newsletter_form: str = "not_observed"
    email_input: str = "not_observed"
    phone_input: str = "not_observed"
    promotional_popup: str = "not_observed"
    dialog_modal: str = "not_observed"
    cookie_banner: str = "not_observed"
    observed_form_actions: list[str] = field(default_factory=list)
    observed_input_labels: list[str] = field(default_factory=list)
    extra_signals: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Record:
    canonical_url: str
    source_url: str
    page_type: str = "homepage"
    access_state: str = "Accessible"
    fetch_timestamp: str = "2026-12-10T10:00:00Z"
    rendered_html: str = ""
    visible_text: str = ""
    observation_metadata: _ObsMeta | None = None


@dataclass
class _Manifest:
    base_url: str
    total_discovered: int
    discovered_urls: list[str] = field(default_factory=list)
    selected_urls: list[str] = field(default_factory=list)
    skipped_urls: list[dict[str, Any]] = field(default_factory=list)
    failed_urls: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _Bundle:
    base_url: str
    records: list[_Record] = field(default_factory=list)
    manifest: _Manifest | None = None


# ============================================================================
# TASK 2 — Page-Level Observations vs. Store-Wide Claims
# ============================================================================

def test_day16_page_level_provenance_distinct_from_store_wide_claims() -> None:
    """Multi-page bundle preserves per-page URLs, statuses, windows, and exhaustive_absence_claimed=False."""
    bundle = _Bundle(
        base_url="https://multi-obs.example.com",
        records=[
            _Record(
                canonical_url="https://multi-obs.example.com/",
                source_url="https://multi-obs.example.com/",
                page_type="homepage",
                fetch_timestamp="2026-12-10T09:00:00Z",
                rendered_html="<html><body><footer>Newsletter form</footer></body></html>",
                observation_metadata=_ObsMeta(
                    newsletter_form="observed",
                    email_input="observed",
                    observed_form_actions=["https://multi-obs.example.com/newsletter"],
                    extra_signals={"scroll_observation": {"window_complete": True, "scroll_attempts": 2}},
                ),
            ),
            _Record(
                canonical_url="https://multi-obs.example.com/collections/sale",
                source_url="https://multi-obs.example.com/collections/sale",
                page_type="collection",
                fetch_timestamp="2026-12-10T09:05:00Z",
                rendered_html='<html><body><div class="popup">20% off your first order</div></body></html>',
                observation_metadata=_ObsMeta(
                    promotional_popup="observed",
                    extra_signals={"scroll_observation": {"window_complete": True, "scroll_attempts": 1}},
                ),
            ),
            _Record(
                canonical_url="https://multi-obs.example.com/products/mug",
                source_url="https://multi-obs.example.com/products/mug",
                page_type="product",
                fetch_timestamp="2026-12-10T09:10:00Z",
                rendered_html="<html><body><h1>Stoneware Mug</h1></body></html>",
                observation_metadata=_ObsMeta(),
            ),
        ],
    )
    res = extract_store_data(bundle)
    scope = res.observations.scope
    assert isinstance(scope, ObservationScope)
    assert scope.scope_type == "observed_pages"
    assert scope.coverage_complete is True
    assert scope.exhaustive_absence_claimed is False
    assert len(scope.inspected_page_urls) == 3
    assert len(scope.observation_windows) == 3
    assert len(scope.page_observations) == 3

    # Verify individual source URL attribution on aggregate records
    assert res.get_evidence("has_email_popup").source_url == "https://multi-obs.example.com/"
    assert res.get_evidence("has_discount_offer").source_url == "https://multi-obs.example.com/collections/sale"

    # Per-page observations preserve which page observed what (no store-wide inflation)
    by_url = {entry["source_url"]: entry for entry in scope.page_observations}
    assert by_url["https://multi-obs.example.com/"]["has_email_popup"] == "found"
    assert by_url["https://multi-obs.example.com/"]["has_discount_offer"] == "not_observed"
    assert by_url["https://multi-obs.example.com/collections/sale"]["has_discount_offer"] == "found"
    assert by_url["https://multi-obs.example.com/products/mug"]["has_email_popup"] == "not_observed"
    assert by_url["https://multi-obs.example.com/products/mug"]["has_discount_offer"] == "not_observed"


# ============================================================================
# TASK 3 — Incomplete Observation Handling
# ============================================================================

def test_day16_incomplete_readiness_timeouts_and_errors_stay_unverified() -> None:
    """Incomplete page_readiness, deadline_timeout, inspection_error, crawl_error never become NOT_OBSERVED."""
    diagnostic_payloads = [
        {"page_readiness": "incomplete"},
        {"page_readiness": {"status": "timed_out", "timed_out": True}},
        {"deadline_timeout": True},
        {"inspection_error": "Selector evaluation timed out"},
        {"crawl_error": "Browser target closed mid-scroll"},
        {"scroll_observation": {"window_complete": False, "scroll_attempts": 0}},
    ]
    for extra in diagnostic_payloads:
        bundle = _Bundle(
            base_url="https://incomplete-diag.example.com",
            records=[
                _Record(
                    canonical_url="https://incomplete-diag.example.com/",
                    source_url="https://incomplete-diag.example.com/",
                    rendered_html="<html><body><h1>Incomplete Page</h1></body></html>",
                    observation_metadata=_ObsMeta(extra_signals=extra),
                )
            ],
        )
        res = extract_store_data(bundle)
        assert res.observations.scope is not None
        assert res.observations.scope.coverage_complete is False
        assert res.observations.scope.exhaustive_absence_claimed is False
        assert res.observations.scope.observation_windows[0]["window_complete"] is False
        for fld in ("has_email_popup", "has_sms_optin", "has_discount_offer", "discount_text_sample"):
            ev = res.get_evidence(fld)
            assert ev is not None
            assert ev.status == EvidenceStatus.UNVERIFIED


# ============================================================================
# TASK 4 — Signup Evidence Refinements
# ============================================================================

def test_day16_signup_inline_footer_popup_contact_negation_and_multipage() -> None:
    """Verify inline/footer vs popup, SMS vs phone-only, contact form, cookie dialog, and negations."""
    # 1. Inline/footer newsletter form without popup -> has_email_popup FOUND, signup.popup NOT_OBSERVED
    footer_bundle = _Bundle(
        base_url="https://footer-signup.example.com",
        records=[
            _Record(
                canonical_url="https://footer-signup.example.com/",
                source_url="https://footer-signup.example.com/",
                rendered_html="<html><body><footer><form action='/subscribe'><input type='email'></form></footer></body></html>",
                observation_metadata=_ObsMeta(
                    newsletter_form="observed",
                    email_input="observed",
                    promotional_popup="not_observed",
                    dialog_modal="not_observed",
                    observed_form_actions=["/subscribe"],
                    observed_input_labels=["Footer newsletter signup"],
                ),
            )
        ],
    )
    res_footer = extract_store_data(footer_bundle)
    assert res_footer.get_evidence("has_email_popup").status == EvidenceStatus.FOUND
    assert res_footer.get_evidence("has_email_popup").confidence == 0.85
    assert res_footer.observations.get_internal_record("signup.popup").status == EvidenceStatus.NOT_OBSERVED

    # 2. Modal signup form -> signup.popup FOUND (0.80/0.85) + email/SMS retained separately
    modal_bundle = _Bundle(
        base_url="https://modal-signup.example.com",
        records=[
            _Record(
                canonical_url="https://modal-signup.example.com/",
                source_url="https://modal-signup.example.com/",
                rendered_html='<html><body><dialog>Subscribe for VIP email deals and SMS alerts</dialog></body></html>',
                observation_metadata=_ObsMeta(
                    newsletter_form="observed",
                    email_input="observed",
                    phone_input="observed",
                    promotional_popup="observed",
                    dialog_modal="observed",
                    observed_input_labels=["Subscribe to newsletter", "Sign up for SMS alerts"],
                ),
            )
        ],
    )
    res_modal = extract_store_data(modal_bundle)
    assert res_modal.observations.get_internal_record("signup.popup").status == EvidenceStatus.FOUND
    assert res_modal.get_evidence("has_email_popup").status == EvidenceStatus.FOUND
    assert res_modal.get_evidence("has_sms_optin").status == EvidenceStatus.FOUND

    # 3. Unrelated contact form (email_input + phone_input without newsletter or SMS opt-in) -> UNVERIFIED
    contact_form_bundle = _Bundle(
        base_url="https://contact-form.example.com",
        records=[
            _Record(
                canonical_url="https://contact-form.example.com/contact",
                source_url="https://contact-form.example.com/contact",
                page_type="contact",
                rendered_html="<html><body><form><label>Your email</label><label>Phone number</label></form></body></html>",
                observation_metadata=_ObsMeta(
                    newsletter_form="not_observed",
                    email_input="observed",
                    phone_input="observed",
                    cookie_banner="observed",
                    dialog_modal="observed",
                    observed_input_labels=["Contact support email", "Callback phone number", "Accept cookie preferences"],
                ),
            )
        ],
    )
    res_contact = extract_store_data(contact_form_bundle)
    assert res_contact.get_evidence("has_email_popup").status == EvidenceStatus.UNVERIFIED
    assert res_contact.get_evidence("has_email_popup").confidence == 0.50
    assert res_contact.get_evidence("has_sms_optin").status == EvidenceStatus.UNVERIFIED
    assert res_contact.get_evidence("has_sms_optin").confidence == 0.50
    assert res_contact.observations.get_internal_record("signup.popup").status == EvidenceStatus.NOT_OBSERVED

    # 4. Negated newsletter and SMS labels must NEVER emit FOUND
    negated_bundle = _Bundle(
        base_url="https://neg-signup.example.com",
        records=[
            _Record(
                canonical_url="https://neg-signup.example.com/",
                source_url="https://neg-signup.example.com/",
                rendered_html="<html><body><form><input type='email'><input type='tel'></form></body></html>",
                observation_metadata=_ObsMeta(
                    newsletter_form="not_observed",
                    email_input="observed",
                    phone_input="observed",
                    observed_input_labels=[
                        "Order receipt email (no newsletter)",
                        "Delivery updates only - we do not send SMS marketing",
                    ],
                ),
            )
        ],
    )
    res_neg = extract_store_data(negated_bundle)
    assert res_neg.get_evidence("has_email_popup").status == EvidenceStatus.UNVERIFIED
    assert res_neg.get_evidence("has_sms_optin").status == EvidenceStatus.UNVERIFIED

    # 5. Multiple signup types on distinct pages preserve original page URLs
    multipage_signups = _Bundle(
        base_url="https://split-signups.example.com",
        records=[
            _Record(
                canonical_url="https://split-signups.example.com/",
                source_url="https://split-signups.example.com/",
                rendered_html="<html><body>Footer newsletter</body></html>",
                observation_metadata=_ObsMeta(newsletter_form="observed", email_input="observed"),
            ),
            _Record(
                canonical_url="https://split-signups.example.com/vip-texts",
                source_url="https://split-signups.example.com/vip-texts",
                rendered_html="<html><body>VIP SMS club</body></html>",
                observation_metadata=_ObsMeta(
                    phone_input="observed",
                    observed_input_labels=["Join SMS alerts club"],
                ),
            ),
        ],
    )
    res_split = extract_store_data(multipage_signups)
    assert res_split.get_evidence("has_email_popup").source_url == "https://split-signups.example.com/"
    assert res_split.get_evidence("has_sms_optin").source_url == "https://split-signups.example.com/vip-texts"


# ============================================================================
# TASK 5 — Discount & Offer Evidence Refinements
# ============================================================================

def test_day16_offer_expired_ambiguous_negated_and_multipage() -> None:
    """Expired offers never emit active FOUND; negated offers stay NOT_OBSERVED; multi-page retains both."""
    # 1. Expired offer text inside popup/banner must NOT become active FOUND
    expired_bundle = _Bundle(
        base_url="https://expired-offer.example.com",
        records=[
            _Record(
                canonical_url="https://expired-offer.example.com/",
                source_url="https://expired-offer.example.com/",
                rendered_html='<div class="popup">Promotion expired: 25% off Black Friday (use code BF25)</div>',
                visible_text="Promotion expired: 25% off Black Friday (use code BF25)",
                observation_metadata=_ObsMeta(promotional_popup="observed"),
            )
        ],
    )
    res_exp = extract_store_data(expired_bundle)
    assert res_exp.get_evidence("has_discount_offer").status == EvidenceStatus.UNVERIFIED
    assert res_exp.get_evidence("discount_text_sample").value is None
    assert res_exp.observations.get_internal_record("promotion.discount_code").value is None

    # 2. Ambiguous promotional text inside popup/promo slot -> UNVERIFIED (value=None)
    ambig_offer_bundle = _Bundle(
        base_url="https://ambig-offer.example.com",
        records=[
            _Record(
                canonical_url="https://ambig-offer.example.com/",
                source_url="https://ambig-offer.example.com/",
                rendered_html="<html><body><h1>Storefront</h1></body></html>",
                observation_metadata=_ObsMeta(
                    promotional_popup="not_observed",
                    extra_signals={"promo_text": "Special seasonal savings inside"},
                ),
            )
        ],
    )
    res_ambig = extract_store_data(ambig_offer_bundle)
    assert res_ambig.get_evidence("has_discount_offer").status == EvidenceStatus.UNVERIFIED
    assert res_ambig.get_evidence("discount_text_sample").value is None

    # 3. Negated discount offer + no promo code statement -> NOT_OBSERVED
    neg_offer_bundle = _Bundle(
        base_url="https://no-discounts.example.com",
        records=[
            _Record(
                canonical_url="https://no-discounts.example.com/",
                source_url="https://no-discounts.example.com/",
                rendered_html="<html><body><p>We never offer any discounts or promo codes.</p></body></html>",
                visible_text="We never offer any discounts or promo codes.",
                observation_metadata=_ObsMeta(),
            )
        ],
    )
    res_neg = extract_store_data(neg_offer_bundle)
    assert res_neg.get_evidence("has_discount_offer").status == EvidenceStatus.NOT_OBSERVED
    assert res_neg.get_evidence("discount_text_sample").value is None
    assert res_neg.observations.get_internal_record("promotion.discount_code").status == EvidenceStatus.NOT_OBSERVED

    # 4. Multiple offers across pages retain page-level samples in page_observations + pick highest-confidence
    multi_offer_bundle = _Bundle(
        base_url="https://multi-offers.example.com",
        records=[
            _Record(
                canonical_url="https://multi-offers.example.com/",
                source_url="https://multi-offers.example.com/",
                page_type="homepage",
                fetch_timestamp="2026-12-10T08:00:00Z",
                rendered_html="<html><body><div class='announcement-bar'>Free shipping on orders over $75</div></body></html>",
                visible_text="Free shipping on orders over $75",
                observation_metadata=_ObsMeta(),
            ),
            _Record(
                canonical_url="https://multi-offers.example.com/welcome",
                source_url="https://multi-offers.example.com/welcome",
                page_type="other",
                fetch_timestamp="2026-12-10T08:05:00Z",
                rendered_html='<div class="popup">Get 15% off your first order with code HELLO15</div>',
                observation_metadata=_ObsMeta(
                    promotional_popup="observed",
                    observed_input_labels=["15% off your first order", "Use code HELLO15"],
                ),
            ),
        ],
    )
    res_multi = extract_store_data(multi_offer_bundle)
    assert res_multi.get_evidence("has_discount_offer").status == EvidenceStatus.FOUND
    assert res_multi.get_evidence("discount_text_sample").value == "15% off your first order"
    assert res_multi.get_evidence("discount_text_sample").source_url == "https://multi-offers.example.com/welcome"
    assert res_multi.get_evidence("discount_text_sample").observed_at == datetime(2026, 12, 10, 8, 0, 0, tzinfo=timezone.utc)
    assert res_multi.observations.discount_code == "HELLO15"

    page_obs_by_url = {p["source_url"]: p for p in res_multi.observations.scope.page_observations}
    assert page_obs_by_url["https://multi-offers.example.com/"]["discount_text_sample"] == "Free shipping on orders over $75"
    assert page_obs_by_url["https://multi-offers.example.com/welcome"]["discount_text_sample"] == "15% off your first order"


# ============================================================================
# TASK 7 — Deserialized CrawlBundle Dict -> Pipeline -> DB Adapter Round-Trip
# ============================================================================

def test_day16_deserialized_crawl_bundle_dict_pipeline_serialization_and_db_mapper() -> None:
    """Deserialized CrawlBundle dict flows through extract_store_data -> to_dict -> D1DatabaseMapper."""
    raw_json = json.dumps({
        "base_url": "https://json-obs.example.com",
        "records": [
            {
                "canonical_url": "https://json-obs.example.com/",
                "source_url": "https://json-obs.example.com/",
                "page_type": "homepage",
                "access_state": "Accessible",
                "fetch_timestamp": "2026-12-10T07:00:00Z",
                "rendered_html": "<html><head><title>JsonObs</title></head><body><footer>Newsletter</footer></body></html>",
                "visible_text": "Join our VIP club for 10% off your first order.",
                "observation_metadata": {
                    "newsletter_form": "observed",
                    "email_input": "observed",
                    "phone_input": "not_observed",
                    "promotional_popup": "not_observed",
                    "dialog_modal": "not_observed",
                    "cookie_banner": "not_observed",
                    "observed_form_actions": ["https://manage.kmail-lists.com/subscribe"],
                    "observed_input_labels": ["Email updates"],
                    "extra_signals": {
                        "page_readiness": {"strategy": "domcontentloaded_bounded_settle", "settle_wait_ms": 250},
                        "scroll_observation": {"window_complete": True, "scroll_attempts": 2},
                    },
                },
            }
        ],
    })
    bundle_dict = json.loads(raw_json)
    res = extract_store_data(bundle_dict)
    res_dict = res.to_dict()
    assert res_dict["has_email_popup"] == "found"
    assert res_dict["has_discount_offer"] == "found"
    assert res_dict["discount_text_sample"] == "10% off your first order"
    assert res_dict["observation_scope"]["coverage_complete"] is True
    assert res_dict["observation_scope"]["exhaustive_absence_claimed"] is False
    assert len(res_dict["observation_scope"]["page_observations"]) == 1
    assert res_dict["coverage"]["pages_seen"] == 1
    json.dumps(res_dict)

    payload = D1DatabaseMapper().map_result(res, crawl_bundle=bundle_dict)
    assert payload.store_profiles.has_email_popup == "found"
    assert payload.store_profiles.has_discount_offer == "found"
    assert payload.store_profiles.discount_text_sample == "10% off your first order"
    assert payload.metadata["email_popup_semantics"] == "all_email_signup_forms"
