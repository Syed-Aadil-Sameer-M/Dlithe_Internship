"""Developer 3 — Day 22 Parser, Detector & Edge-Case Regression Suite.

Exercises frozen D3 behavior across Tasks 3–5 without introducing new features:
- Missing/malformed JSON-LD
- Missing HTML and visible text on Accessible records
- Invalid URLs and missing source URLs
- Incomplete crawl observations (scroll_observation, deadline_timeout, crawl_error)
- Blocked, Unavailable, and Error access states (single & mixed bundles)
- Misleading technology signals & cross-category boundaries
- Multi-page aggregation & duplicate evidence deduplication
- Unicode/currency symbols and ISO timestamp normalization
- Preservation of all six EvidenceStatus values
- JSON-serializability & expected values of ObservationScope and ExtractionCoverage
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from scraper_detection import (
    D1DatabaseMapper,
    EvidenceStatus,
    ExtractionCoverage,
    ObservationScope,
    extract_store_data,
    map_extraction_result_to_db,
    parse_iso_timestamp,
    status_to_db_value,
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
    canonical_url: str = ""
    source_url: str = ""
    page_type: str = "homepage"
    access_state: str = "Accessible"
    fetch_timestamp: str = "2026-12-08T10:00:00Z"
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


FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_day22_missing_and_malformed_json_ld_with_and_without_dom_fallback() -> None:
    """Broken JSON-LD falls back to DOM when cards exist, and preserves ERROR when 0 products recover."""
    broken_with_dom = _Bundle(
        base_url="https://fallback-store.example.com",
        records=[
            _Record(
                canonical_url="https://fallback-store.example.com/",
                source_url="https://fallback-store.example.com/",
                page_type="collection",
                rendered_html="""
                <html><head>
                    <title>Fallback Store</title>
                    <script type="application/ld+json">{broken: json</script>
                </head><body>
                    <div class="product-card">
                        <h3 class="product-title">Fallback Jacket</h3>
                        <a href="/products/jacket">View</a>
                        <span class="price">₹2,499.00</span>
                    </div>
                </body></html>
                """,
                observation_metadata=_ObsMeta(),
            )
        ],
    )
    res_dom = extract_store_data(broken_with_dom)
    assert len(res_dom.products) == 1
    assert res_dom.products[0].get("product.currency") == "INR"
    assert res_dom.statistics.price_min == 2499.0
    assert res_dom.statistics.price_currency == "INR"
    assert res_dom.coverage.parse_error_count >= 1

    # Broken JSON-LD with NO DOM fallback must not claim NOT_OBSERVED
    broken_no_dom = _Bundle(
        base_url="https://broken-only.example.com",
        records=[
            _Record(
                canonical_url="https://broken-only.example.com/products/x",
                source_url="https://broken-only.example.com/products/x",
                page_type="product",
                rendered_html='<html><head><script type="application/ld+json">{"@type":"Product", BAD</script></head><body><p>Item</p></body></html>',
                visible_text="Item",
                observation_metadata=_ObsMeta(),
            )
        ],
    )
    res_err = extract_store_data(broken_no_dom)
    assert res_err.statistics.get_record("price_min").status == EvidenceStatus.ERROR
    assert res_err.coverage.fields_error >= 1


def test_day22_missing_html_and_visible_text_never_false_negative() -> None:
    """Empty rendered_html + empty visible_text on Accessible records preserves UNAVAILABLE."""
    bundle = _Bundle(
        base_url="https://empty-body.example.com",
        records=[
            _Record(
                canonical_url="https://empty-body.example.com/",
                source_url="https://empty-body.example.com/",
                access_state="Accessible",
                rendered_html="",
                visible_text="   ",
                observation_metadata=None,
            )
        ],
    )
    res = extract_store_data(bundle)
    assert res.store.get_record("store.name").status == EvidenceStatus.UNAVAILABLE
    assert res.contact_social.get_record("contact_email").status == EvidenceStatus.UNAVAILABLE
    assert res.observations.get_record("has_email_popup").status == EvidenceStatus.UNAVAILABLE
    assert res.statistics.get_record("price_min").status == EvidenceStatus.UNAVAILABLE
    assert res.coverage.pages_missing_html == 1


def test_day22_invalid_and_missing_urls_regression() -> None:
    """Empty/invalid source_url uses valid base_url fallback; invalid base_url raises ValueError."""
    # Missing source_url on record with valid base_url -> resolved safely
    missing_src_bundle = _Bundle(
        base_url="https://valid-fallback.example.com",
        records=[
            _Record(
                canonical_url="",
                source_url="",
                rendered_html='<html><head><title>Valid Fallback</title></head><body><a href="mailto:hi@valid-fallback.example.com">Email</a></body></html>',
                observation_metadata=_ObsMeta(newsletter_form="observed"),
            )
        ],
    )
    res_ok = extract_store_data(missing_src_bundle)
    payload_ok = map_extraction_result_to_db(res_ok, crawl_bundle=missing_src_bundle)
    assert payload_ok.stores.domain == "valid-fallback.example.com"
    assert all(ev.source_url == "https://valid-fallback.example.com" for ev in payload_ok.evidence_records)

    # Invalid base_url rejected explicitly by adapter
    bad_bundle = _Bundle(
        base_url="not-a-valid-url",
        records=[
            _Record(
                canonical_url="",
                source_url="",
                rendered_html="<html><body><p>Hello</p></body></html>",
            )
        ],
    )
    res_bad = extract_store_data(bad_bundle)
    with pytest.raises(ValueError):
        D1DatabaseMapper().map_result(res_bad)


def test_day22_incomplete_crawl_observations_and_access_states() -> None:
    """Incomplete diagnostic signals keep non-positives UNVERIFIED; access states never collapse."""
    incomplete_bundle = _Bundle(
        base_url="https://timeout-store.example.com",
        records=[
            _Record(
                canonical_url="https://timeout-store.example.com/",
                source_url="https://timeout-store.example.com/",
                access_state="Accessible",
                rendered_html="<html><body><h1>Timeout Store</h1></body></html>",
                observation_metadata=_ObsMeta(
                    newsletter_form="not_observed",
                    promotional_popup="not_observed",
                    extra_signals={
                        "deadline_timeout": True,
                        "page_readiness": "interactive",
                        "scroll_observation": {"window_complete": False},
                    },
                ),
            ),
            _Record(
                canonical_url="https://timeout-store.example.com/shop",
                source_url="https://timeout-store.example.com/shop",
                access_state="Blocked",
                fetch_timestamp="2026-12-08T09:00:00Z",
            ),
        ],
        manifest=_Manifest(
            base_url="https://timeout-store.example.com",
            total_discovered=3,
            selected_urls=[
                "https://timeout-store.example.com/",
                "https://timeout-store.example.com/shop",
            ],
            failed_urls=[{"url": "https://timeout-store.example.com/shop", "reason": "403"}],
        ),
    )
    res = extract_store_data(incomplete_bundle)
    assert res.observations.get_record("has_email_popup").status == EvidenceStatus.UNVERIFIED
    assert res.observations.get_record("has_discount_offer").status == EvidenceStatus.UNVERIFIED
    assert res.observations.scope is not None
    assert res.observations.scope.coverage_complete is False
    assert res.observations.scope.exhaustive_absence_claimed is False
    assert res.coverage.pages_accessible == 1
    assert res.coverage.pages_blocked == 1
    assert res.coverage.parse_error_count >= 1

    # Purely Blocked / Unavailable / Error bundles preserve exact aggregate status
    for acc_state, expected_status in (
        ("Blocked", EvidenceStatus.BLOCKED),
        ("Unavailable", EvidenceStatus.UNAVAILABLE),
        ("Error", EvidenceStatus.ERROR),
    ):
        b = _Bundle(
            base_url="https://status-check.example.com",
            records=[
                _Record(
                    canonical_url="https://status-check.example.com/",
                    source_url="https://status-check.example.com/",
                    access_state=acc_state,
                )
            ],
        )
        r = extract_store_data(b)
        assert r.platform.evidence.status == expected_status
        assert r.store.get_record("store.name").status == expected_status
        assert r.contact_social.get_record("contact_email").status == expected_status
        assert r.observations.get_record("has_email_popup").status == expected_status
        assert r.statistics.get_record("price_min").status == expected_status


def test_day22_misleading_tech_signals_and_cross_category_boundaries() -> None:
    """Misleading fixtures produce zero false positives; SMSBump does not bleed into Yotpo Reviews."""
    misleading_plat = (FIXTURES_DIR / "fp_platform_misleading.html").read_text(encoding="utf-8")
    misleading_mkt = (FIXTURES_DIR / "fp_marketing_sms_reviews_misleading.html").read_text(encoding="utf-8")
    smsbump_only = (FIXTURES_DIR / "fp_smsbump_only_yotpo_boundary.html").read_text(encoding="utf-8")

    b_false = _Bundle(
        base_url="https://false-tech.example.com",
        records=[
            _Record("https://false-tech.example.com/p1", "https://false-tech.example.com/p1", rendered_html=misleading_plat),
            _Record("https://false-tech.example.com/p2", "https://false-tech.example.com/p2", rendered_html=misleading_mkt),
        ],
    )
    res_false = extract_store_data(b_false)
    assert res_false.platform.platform is None
    assert res_false.marketing.detected_platforms == []
    assert res_false.sms.detected_platforms == []
    assert res_false.reviews.detected_platforms == []

    b_boundary = _Bundle(
        base_url="https://boundary.example.com",
        records=[
            _Record("https://boundary.example.com/", "https://boundary.example.com/", rendered_html=smsbump_only),
        ],
    )
    res_boundary = extract_store_data(b_boundary)
    assert "SMSBump" in res_boundary.sms.detected_platforms
    assert "Yotpo" not in res_boundary.reviews.detected_platforms


def test_day22_multi_page_duplicate_evidence_unicode_timestamps_and_serialization() -> None:
    """Multi-page duplicate products deduplicate, earliest UTC timestamp wins, and all 6 statuses + JSON serialize."""
    shared_product_html = """
    <html><head>
        <title>Unicode Crafts — Ceramics &amp; Home Decor</title>
        <meta name="description" content="Explore Unicode Crafts ceramic mugs and home decor.">
        <meta property="og:site_name" content="Unicode Crafts">
        <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Product","name":"Kintsugi Mug €24","url":"https://multi.example.com/products/mug","offers":{"@type":"Offer","price":"24.50","priceCurrency":"EUR"}}
        </script>
    </head><body>
        <address>Unter den Linden 10, Berlin, Germany</address>
    </body></html>
    """
    bundle = _Bundle(
        base_url="https://multi.example.com",
        records=[
            _Record(
                canonical_url="https://multi.example.com/p2",
                source_url="https://multi.example.com/p2",
                page_type="product",
                fetch_timestamp="2026-12-08T15:00:00+02:00",  # 13:00Z
                rendered_html=shared_product_html,
                observation_metadata=_ObsMeta(newsletter_form="observed", phone_input="observed"),
            ),
            _Record(
                canonical_url="https://multi.example.com/",
                source_url="https://multi.example.com/",
                page_type="homepage",
                fetch_timestamp="2026-12-08T11:30:00",  # naive -> 11:30Z earliest
                rendered_html=shared_product_html,
                observation_metadata=_ObsMeta(newsletter_form="not_observed"),
            ),
        ],
    )
    res = extract_store_data(bundle)
    # Duplicate product across 2 pages deduplicated to 1
    assert len(res.products) == 1
    assert res.coverage.products_sampled == 1
    assert res.coverage.priced_products_sampled == 1
    assert res.statistics.price_currency == "EUR"
    assert res.store.get("country_code") == "DE"
    assert res.store.get("category") == "home & garden"

    # Earliest timestamp propagated cleanly in UTC
    expected_earliest = datetime(2026, 12, 8, 11, 30, 0, tzinfo=timezone.utc)
    assert parse_iso_timestamp("2026-12-08T11:30:00") == expected_earliest
    assert res.get_evidence("has_email_popup").observed_at == expected_earliest

    # Verify JSON-serializability & structure of ObservationScope and ExtractionCoverage
    serialized_str = json.dumps(res.to_dict())
    decoded = json.loads(serialized_str)
    scope_dict = decoded["observation_scope"]
    cov_dict = decoded["coverage"]

    assert isinstance(res.observations.scope, ObservationScope)
    assert isinstance(res.coverage, ExtractionCoverage)
    assert scope_dict["scope_type"] == "observed_pages"
    assert scope_dict["exhaustive_absence_claimed"] is False
    assert set(scope_dict["inspected_page_urls"]) == {
        "https://multi.example.com/",
        "https://multi.example.com/p2",
    }
    assert cov_dict["pages_seen"] == 2
    assert cov_dict["pages_accessible"] == 2
    assert cov_dict["products_sampled"] == 1
    assert cov_dict["parse_error_count"] == 0
    assert cov_dict["fields_found"] == res.coverage.fields_found

    # All 6 EvidenceStatus values map cleanly through status_to_db_value
    assert {s: status_to_db_value(s) for s in EvidenceStatus} == {
        EvidenceStatus.FOUND: "found",
        EvidenceStatus.NOT_OBSERVED: "not_observed",
        EvidenceStatus.UNAVAILABLE: "unavailable",
        EvidenceStatus.UNVERIFIED: "unverified",
        EvidenceStatus.BLOCKED: "blocked",
        EvidenceStatus.ERROR: "error",
    }
