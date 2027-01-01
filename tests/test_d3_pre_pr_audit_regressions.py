"""Regression tests for bugs and hardening items uncovered during D3 pre-PR audit."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import pytest

from scraper_detection import (
    D1DatabaseMapper,
    DOMProductExtractor,
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    JSONLDProductExtractor,
    MarketingDetector,
    ObservationExtractor,
    PlatformDetector,
    ReviewAppDetector,
    SMSDetector,
    SocialLinkRecord,
    StoreExtractionResult,
    extract_contact_and_social,
    extract_store_data,
    map_extraction_result_to_db,
    normalize_technology_name,
    status_to_db_value,
)
from scraper_detection.detection.platform_detector import PlatformDetectionResult
from scraper_detection.extraction.contact_social_extractor import ExtractedContactSocial
from scraper_detection.extraction.store_extractor import ExtractedStoreDetails
from scraper_detection.schemas.evidence import parse_http_url


@dataclass
class _Record:
    canonical_url: str = ""
    source_url: str = ""
    page_type: str = "homepage"
    access_state: str = "Accessible"
    fetch_timestamp: str = "2026-12-10T10:00:00Z"
    rendered_html: str = ""
    visible_text: str = ""
    script_urls: list[str] = field(default_factory=list)
    observation_metadata: Any = None


def test_button_swatch_numbers_and_script_text_never_become_contact_phone() -> None:
    """Adjacent swatch buttons (256/512/1024) and JS/CSS text must not leak into contact_phone."""
    html = """
    <html>
    <head>
        <script>
            var cfg = { debugPhone: "800-555-9999", email: "debug@store.example.com" };
        </script>
        <style>/* 555-234-5678 */</style>
    </head>
    <body>
        <div class="product-detail">
            <label>HDD:</label>
            <div class="swatches">
                <button type="button" value="128">128</button>
                <button type="button" value="256">256</button>
                <button type="button" value="512">512</button>
                <button type="button" value="1024">1024</button>
            </div>
            <p>SKU group: 256 512 1024</p>
        </div>
    </body>
    </html>
    """
    res = extract_contact_and_social(html, source_url="https://laptops.example.com/product/112")
    assert res.get_record("contact_phone").status == EvidenceStatus.NOT_OBSERVED
    assert res.get("contact_phone") is None
    assert res.get_record("contact_email").status == EvidenceStatus.NOT_OBSERVED
    assert res.get("contact_email") is None


def test_labeled_and_formatted_phones_still_extract_cleanly() -> None:
    """Legitimate formatted and labeled phone numbers continue to extract cleanly."""
    html_labeled = "<html><body><div class='contact'><p>Phone: 555 234 5678</p></div></body></html>"
    res1 = extract_contact_and_social(html_labeled, source_url="https://shop.example.com/contact")
    assert res1.get("contact_phone") == "555 234 5678"

    html_dotted = "<html><body><footer><p>212.555.0189</p></footer></body></html>"
    res2 = extract_contact_and_social(html_dotted, source_url="https://shop.example.com/")
    assert res2.get("contact_phone") == "212.555.0189"


def test_smsbump_hyphenated_yotpo_script_isolated_from_yotpo_reviews() -> None:
    """Script-only https://sms-bump.yotpo.com/... detects SMSBump and never leaks to Yotpo Reviews."""
    html = """
    <html><head>
        <script src="https://sms-bump.yotpo.com/js/smsbump-embed.js"></script>
    </head><body><h1>Store</h1></body></html>
    """
    sms_res = SMSDetector().detect_from_html(html, source_url="https://shop.example.com/")
    assert sms_res.detected_platforms == ["SMSBump"]
    assert sms_res.evidence.status == EvidenceStatus.FOUND
    assert sms_res.active_usage_proved is False

    rev_res = ReviewAppDetector().detect_from_html(html, source_url="https://shop.example.com/")
    assert rev_res.detected_platforms == []
    assert rev_res.evidence.status == EvidenceStatus.NOT_OBSERVED

    assert normalize_technology_name("sms-bump.yotpo.com") == ("SMSBump", "sms")
    assert normalize_technology_name("https://sms-bump.yotpo.com/js/smsbump-embed.js") == ("SMSBump", "sms")


def test_okendo_cdn_static_script_only_detected() -> None:
    """Script-only https://cdn-static.okendo.io/... must detect Okendo without DOM attributes."""
    html = """
    <html><head>
        <script src="https://cdn-static.okendo.io/reviews-widget-app/js/okendo-reviews.js"></script>
    </head><body><h1>Reviews</h1></body></html>
    """
    rev_res = ReviewAppDetector().detect_from_html(html, source_url="https://shop.example.com/")
    assert rev_res.detected_platforms == ["Okendo"]
    assert rev_res.evidence.status == EvidenceStatus.FOUND


def test_platform_detector_script_urls_only_and_meta_scope() -> None:
    """PlatformDetector honors script_urls when html is empty and ignores description meta text."""
    res_scripts = PlatformDetector().detect_from_html(
        "",
        source_url="https://shop.example.com/",
        script_urls=["https://cdn.shopify.com/s/files/1/0001/theme.js"],
    )
    assert res_scripts.platform == "Shopify"
    assert res_scripts.evidence.status == EvidenceStatus.FOUND

    # Misleading description meta mentioning shopify-digital-wallet must not match
    res_meta_fp = PlatformDetector().detect_from_html(
        '<html><head><meta name="description" content="How shopify-digital-wallet and shopify-checkout-api-token work"></head><body></body></html>',
        source_url="https://blog.example.com/",
    )
    assert res_meta_fp.platform is None
    assert res_meta_fp.evidence.status == EvidenceStatus.NOT_OBSERVED

    # Two script tags from cdn.shopify.com and 0 <link> tags must not double-count shopify_cdn_asset
    res_two_scripts = PlatformDetector().detect_from_html(
        """
        <html><head>
            <script src="https://cdn.shopify.com/s/files/1/theme.js"></script>
            <script src="https://cdn.shopify.com/shopifycloud/boomerang/shopify.js"></script>
        </head></html>
        """,
        source_url="https://shop.example.com/",
    )
    ind_names = [i.indicator_name for i in res_two_scripts.matched_indicators]
    assert "shopify_cdn_script" in ind_names
    assert "shopify_cdn_asset" not in ind_names


def test_missing_capture_accessible_record_returns_unavailable_across_all_detectors() -> None:
    """Day 18: Accessible record with empty HTML/text/scripts yields UNAVAILABLE across all modules."""
    empty_rec = _Record(
        canonical_url="https://empty.example.com/",
        source_url="https://empty.example.com/",
        access_state="Accessible",
        rendered_html="",
        visible_text="   ",
        script_urls=[],
        observation_metadata=None,
    )
    assert PlatformDetector().detect_from_crawl_record(empty_rec).evidence.status == EvidenceStatus.UNAVAILABLE
    assert MarketingDetector().detect_from_crawl_record(empty_rec).evidence.status == EvidenceStatus.UNAVAILABLE
    assert SMSDetector().detect_from_crawl_record(empty_rec).evidence.status == EvidenceStatus.UNAVAILABLE
    assert ReviewAppDetector().detect_from_crawl_record(empty_rec).evidence.status == EvidenceStatus.UNAVAILABLE

    full_res = extract_store_data({"base_url": "https://empty.example.com/", "records": [empty_rec]})
    assert all(ev.status == EvidenceStatus.UNAVAILABLE for ev in full_res.evidence_records)


def test_negated_free_shipping_never_becomes_found_discount_offer() -> None:
    """Explicit negation of free shipping must remain NOT_OBSERVED."""
    obs = ObservationExtractor().extract_from_crawl_record(
        _Record(
            canonical_url="https://shop.example.com/",
            source_url="https://shop.example.com/",
            page_type="homepage",
            rendered_html="<html><body><p>We do not offer free shipping on international orders.</p></body></html>",
            visible_text="We do not offer free shipping on international orders.\nNo free shipping available.",
            observation_metadata={"newsletter_form": "not_observed", "promotional_popup": "not_observed"},
        )
    )
    assert obs.get_record("has_discount_offer").status == EvidenceStatus.NOT_OBSERVED
    assert obs.discount_text_sample is None


def test_json_ld_numeric_bool_comma_decimal_and_relative_offer_url() -> None:
    """JSON-LD parser rejects bool/NaN prices, handles comma decimals, and resolves relative offer URL."""
    extractor = JSONLDProductExtractor()
    assert extractor._parse_numeric(True) is None
    assert extractor._parse_numeric(False) is None
    assert extractor._parse_numeric(float("nan")) is None
    assert extractor._parse_numeric(float("inf")) is None
    assert extractor._parse_numeric("19,99") == 19.99
    assert extractor._parse_numeric("1.299,50") == 1299.5
    assert extractor._parse_numeric("1,299.50") == 1299.5

    html = """
    <html><head><script type="application/ld+json">
    {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Nordic Lamp",
        "offers": {
            "@type": "Offer",
            "price": "49,90",
            "priceCurrency": "EUR",
            "url": "/products/nordic-lamp"
        }
    }
    </script></head></html>
    """
    products = extractor.extract_from_html(html, source_url="https://nordic.example.com/shop")
    assert len(products) == 1
    assert products[0].get("product.price") == 49.90
    assert products[0].get("product.url") == "https://nordic.example.com/products/nordic-lamp"


def test_evidence_and_adapter_validation_hardening() -> None:
    """Verify status_to_db_value, bool/NaN confidence rejection, URL control-char guard, and social URL check."""
    assert status_to_db_value("Not found") == "not_observed"
    assert status_to_db_value("not_found") == "not_observed"
    assert status_to_db_value("not-observed") == "not_observed"

    with pytest.raises(ValueError):
        EvidenceRecord("store.name", "X", EvidenceStatus.FOUND, "https://a.com", datetime.now(timezone.utc), EvidenceMethod.DOM, True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        EvidenceRecord("store.name", "X", EvidenceStatus.FOUND, "https://a.com", datetime.now(timezone.utc), EvidenceMethod.DOM, float("nan"))

    assert parse_http_url("https://a.com/\x00evil") is None

    ts = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
    bad_social_result = StoreExtractionResult(
        base_url="https://valid.example.com",
        records_analyzed=1,
        platform=PlatformDetectionResult(
            evidence=EvidenceRecord("platform", None, EvidenceStatus.NOT_OBSERVED, "https://valid.example.com", ts, EvidenceMethod.DOM, 1.0),
            platform=None,
        ),
        store=ExtractedStoreDetails(),
        contact_social=ExtractedContactSocial(),
        products=[],
        social_links=[SocialLinkRecord("instagram", "javascript:alert(1)", None, "https://valid.example.com")],
    )
    with pytest.raises(ValueError, match="social link URL"):
        map_extraction_result_to_db(bad_social_result)


def test_pipeline_list_input_falls_back_to_later_record_url_and_d2_dict_contract() -> None:
    """List-of-records base_url skips empty first record URL; D2 dict bundle maps cleanly to D1."""
    r_empty_url = _Record(
        canonical_url="",
        source_url="",
        access_state="Unavailable",
    )
    r_valid = {
        "canonical_url": "https://d2dict.example.com/",
        "source_url": "https://d2dict.example.com/",
        "page_type": "homepage",
        "http_status": 200,
        "content_type": "text/html",
        "access_state": "Accessible",
        "fetch_timestamp": "2026-12-10T10:00:00Z",
        "rendered_html": "<html><head><title>D2 Dict Store</title></head><body><p>Welcome</p></body></html>",
        "visible_text": "Welcome",
        "script_urls": ["https://static.klaviyo.com/onsite/js/klaviyo.js"],
        "observation_metadata": {
            "newsletter_form": "observed",
            "email_input": "observed",
            "phone_input": "not_observed",
            "promotional_popup": "not_observed",
            "dialog_modal": "not_observed",
            "cookie_banner": "observed",
            "observed_form_actions": ["https://manage.kmail-lists.com/subscriptions/subscribe"],
            "observed_input_labels": ["Subscribe for updates"],
            "extra_signals": {
                "scroll_observation": {
                    "scroll_attempts": 2,
                    "rechecks_completed": 2,
                    "window_complete": True,
                    "signals": {"newsletter_form": "observed_before_scroll"},
                }
            },
        },
    }

    res_list = extract_store_data([r_empty_url, r_valid])
    assert res_list.base_url == "https://d2dict.example.com/"

    bundle_dict = {
        "base_url": "https://d2dict.example.com",
        "records": [r_valid],
        "manifest": {
            "base_url": "https://d2dict.example.com",
            "total_discovered": 1,
            "discovered_urls": ["https://d2dict.example.com/"],
            "selected_urls": ["https://d2dict.example.com/"],
            "skipped_urls": [],
            "failed_urls": [],
        },
    }
    res_bundle = extract_store_data(bundle_dict)
    mapped = map_extraction_result_to_db(res_bundle, crawl_bundle=bundle_dict)
    assert mapped.stores.domain == "d2dict.example.com"
    assert mapped.stores.name == "D2 Dict Store"
    assert mapped.store_profiles.has_email_popup == "found"
    assert [(t.category, t.name) for t in mapped.detected_technologies] == [("marketing", "Klaviyo")]


def test_untrusted_non_http_product_urls_rejected_in_jsonld_and_dom() -> None:
    """Mixed-case javascript:/data:/vbscript: product URLs must be rejected; relative HTTP(S) resolve."""
    jsonld_html = """
    <html><head>
        <script type="application/ld+json">
        [
            {"@type": "Product", "name": "Bad JS", "url": "JavaScript:alert(1)", "offers": {"price": "10.00", "priceCurrency": "USD"}},
            {"@type": "Product", "name": "Bad Data", "offers": {"price": "12.00", "priceCurrency": "USD", "url": "data:text/html,evil"}},
            {"@type": "Product", "name": "Good Rel", "url": "/products/good-rel", "offers": {"price": "15.00", "priceCurrency": "USD"}}
        ]
        </script>
    </head></html>
    """
    j_prods = JSONLDProductExtractor().extract_from_html(jsonld_html, source_url="https://shop.example.com/")
    assert len(j_prods) == 3
    by_title = {p.get("product.title"): p.get("product.url") for p in j_prods}
    assert by_title["Bad JS"] is None
    assert by_title["Bad Data"] is None
    assert by_title["Good Rel"] == "https://shop.example.com/products/good-rel"

    dom_html = """
    <html><body>
        <div class="product-card">
            <a href="JavaScript:void(0)"><h2 class="product-title">DOM JS Card</h2></a>
            <span class="price">$20.00</span>
        </div>
        <div class="product-card">
            <a href="vbscript:msgbox(1)"><h2 class="product-title">DOM VBS Card</h2></a>
            <span class="price">$22.00</span>
        </div>
        <div class="product-card">
            <a href="/products/dom-valid"><h2 class="product-title">DOM Valid Card</h2></a>
            <span class="price">$25.00</span>
        </div>
    </body></html>
    """
    d_prods = DOMProductExtractor().extract_from_html(dom_html, source_url="https://shop.example.com/")
    assert len(d_prods) == 3
    d_by_title = {p.get("product.title"): p.get("product.url") for p in d_prods}
    assert d_by_title["DOM JS Card"] is None
    assert d_by_title["DOM VBS Card"] is None
    assert d_by_title["DOM Valid Card"] == "https://shop.example.com/products/dom-valid"


def test_cross_page_product_dedup_recovers_detail_url_and_upgrades_truncated_titles() -> None:
    """Homepage cards merge with detail pages (schema.org/Product card without self-link) and upgrade truncated titles."""
    home_html = """
    <html><head><title>Laptop Demo</title></head><body>
        <div class="card thumbnail">
            <a class="title" href="/test-sites/e-commerce/allinone/product/78">Acer Aspire 3...</a>
            <span class="price">$436.29</span>
        </div>
        <div class="card thumbnail">
            <a class="title" href="/test-sites/e-commerce/allinone/product/88">Acer Aspire ES\u2026</a>
            <span class="price">$485.90</span>
        </div>
        <div class="card thumbnail">
            <a class="title" href="/test-sites/e-commerce/allinone/product/112">Dell Latitude...</a>
            <span class="price">$1144.40</span>
        </div>
    </body></html>
    """
    prod_78_html = """
    <html><body>
        <div class="card thumbnail" itemtype="https://schema.org/Product">
            <h4 class="title">Acer Aspire 3 A315-51</h4>
            <span class="price">$436.29</span>
        </div>
    </body></html>
    """
    prod_112_html = """
    <html><head>
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": "Dell Latitude 5580",
            "description": "15.6 inch business laptop",
            "url": "https://webscraper.io/test-sites/e-commerce/allinone/product/112",
            "offers": {
                "@type": "Offer",
                "price": "1144.40",
                "priceCurrency": "USD",
                "availability": "https://schema.org/InStock"
            }
        }
        </script>
    </head><body></body></html>
    """
    records = [
        _Record(
            canonical_url="https://webscraper.io/test-sites/e-commerce/allinone",
            source_url="https://webscraper.io/test-sites/e-commerce/allinone",
            page_type="homepage",
            rendered_html=home_html,
        ),
        _Record(
            canonical_url="https://webscraper.io/test-sites/e-commerce/allinone/product/78",
            source_url="https://webscraper.io/test-sites/e-commerce/allinone/product/78",
            page_type="product",
            rendered_html=prod_78_html,
        ),
        _Record(
            canonical_url="https://webscraper.io/test-sites/e-commerce/allinone/product/112",
            source_url="https://webscraper.io/test-sites/e-commerce/allinone/product/112",
            page_type="product",
            rendered_html=prod_112_html,
        ),
    ]
    res = extract_store_data({"base_url": "https://webscraper.io/test-sites/e-commerce/allinone", "records": records})
    assert len(res.products) == 3
    assert res.statistics.sample_size == 3
    assert res.statistics.priced_sample_size == 3
    assert res.statistics.price_min == 436.29
    assert res.statistics.price_max == 1144.40

    by_url = {p.get("product.url"): p for p in res.products}
    p78 = by_url["https://webscraper.io/test-sites/e-commerce/allinone/product/78"]
    p78_title = p78.get_record("product.title")
    p78_url = p78.get_record("product.url")
    assert p78_title.value == "Acer Aspire 3 A315-51"
    assert p78_title.status == EvidenceStatus.FOUND
    assert p78_title.method == EvidenceMethod.DOM
    assert p78_title.confidence == 0.8
    assert p78_title.source_url == "https://webscraper.io/test-sites/e-commerce/allinone/product/78"
    assert p78_url.source_url == "https://webscraper.io/test-sites/e-commerce/allinone"

    p88 = by_url["https://webscraper.io/test-sites/e-commerce/allinone/product/88"]
    assert p88.get("product.title") == "Acer Aspire ES\u2026"
    assert p88.get_record("product.title").source_url == "https://webscraper.io/test-sites/e-commerce/allinone"

    p112 = by_url["https://webscraper.io/test-sites/e-commerce/allinone/product/112"]
    p112_title = p112.get_record("product.title")
    p112_price = p112.get_record("product.price")
    p112_desc = p112.get_record("product.description")
    assert p112_title.value == "Dell Latitude 5580"
    assert p112_title.status == EvidenceStatus.FOUND
    assert p112_title.method == EvidenceMethod.JSON_LD
    assert p112_title.confidence == 1.0
    assert p112_title.source_url == "https://webscraper.io/test-sites/e-commerce/allinone/product/112"
    assert p112_price.method == EvidenceMethod.JSON_LD
    assert p112_price.confidence == 1.0
    assert p112_desc.value == "15.6 inch business laptop"
    assert p112_desc.method == EvidenceMethod.JSON_LD
    assert p112_desc.source_url == "https://webscraper.io/test-sites/e-commerce/allinone/product/112"
    assert p112.get("product.availability") == "https://schema.org/InStock"

    # Reverse order: detail page first, truncated homepage card second must NOT overwrite full detail fields
    res_rev = extract_store_data({"base_url": "https://webscraper.io/test-sites/e-commerce/allinone", "records": list(reversed(records))})
    assert len(res_rev.products) == 3
    by_url_rev = {p.get("product.url"): p for p in res_rev.products}
    assert by_url_rev["https://webscraper.io/test-sites/e-commerce/allinone/product/78"].get("product.title") == "Acer Aspire 3 A315-51"
    assert by_url_rev["https://webscraper.io/test-sites/e-commerce/allinone/product/78"].get_record("product.title").source_url == "https://webscraper.io/test-sites/e-commerce/allinone/product/78"
    p112_rev = by_url_rev["https://webscraper.io/test-sites/e-commerce/allinone/product/112"]
    assert p112_rev.get("product.title") == "Dell Latitude 5580"
    assert p112_rev.get_record("product.title").method == EvidenceMethod.JSON_LD
    assert p112_rev.get_record("product.title").confidence == 1.0
    assert p112_rev.get("product.description") == "15.6 inch business laptop"


def test_cross_page_dedup_keeps_distinct_urls_queries_and_no_url_cards_separate() -> None:
    """Distinct URLs, query parameters, similar titles, and distinct no-URL cards must never merge."""
    # 1. Similar titles on different URLs + query-parameterized variants
    collection_html = """
    <html><body>
        <div class="product-card">
            <a class="product-title" href="/products/laptop?variant=1">Pro Laptop 14</a>
            <span class="price">$999.00</span>
        </div>
        <div class="product-card">
            <a class="product-title" href="/products/laptop?variant=2">Pro Laptop 14</a>
            <span class="price">$1099.00</span>
        </div>
        <div class="product-card">
            <a class="product-title" href="/products/laptop-15">Pro Laptop 15</a>
            <span class="price">$999.00</span>
        </div>
        <div class="product-card">
            <span class="product-title">Offline Voucher</span>
            <span class="price">$25.00</span>
        </div>
        <div class="product-card">
            <span class="product-title">Offline Voucher</span>
            <span class="price">$50.00</span>
        </div>
        <div class="product-card">
            <span class="product-title">Gift Box</span>
            <span class="price">$25.00</span>
        </div>
    </body></html>
    """
    res = extract_store_data(
        {
            "base_url": "https://variants.example.com",
            "records": [
                _Record(
                    canonical_url="https://variants.example.com/collections/all",
                    source_url="https://variants.example.com/collections/all",
                    page_type="collection",
                    rendered_html=collection_html,
                ),
            ],
        }
    )
    assert len(res.products) == 6
    urls = [p.get("product.url") for p in res.products if p.get("product.url")]
    assert urls == [
        "https://variants.example.com/products/laptop?variant=1",
        "https://variants.example.com/products/laptop?variant=2",
        "https://variants.example.com/products/laptop-15",
    ]
    no_url_items = [(p.get("product.title"), p.get("product.price")) for p in res.products if not p.get("product.url")]
    assert no_url_items == [
        ("Offline Voucher", 25.0),
        ("Offline Voucher", 50.0),
        ("Gift Box", 25.0),
    ]


def test_cross_page_offer_enrichment_keeps_price_currency_discount_coherent() -> None:
    """Offer fields merge atomically across pages so price, currency, and discount never desynchronize."""
    ts_card = "2026-12-10T10:00:00Z"
    ts_detail = "2026-12-10T10:05:00Z"
    dt_card = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
    dt_detail = datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc)

    # 1. DOM FOUND price+currency followed by JSON-LD currency-only (no price) -> keep DOM offer intact
    dom_found_card = """
    <div class="product-card">
        <a class="product-title" href="/products/lamp">Desk Lamp</a>
        <span class="price">$100.00</span>
    </div>
    """
    jsonld_currency_only = """
    <html><head><script type="application/ld+json">
    {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Desk Lamp",
        "url": "https://offer-shop.example.com/products/lamp",
        "offers": {"@type": "Offer", "priceCurrency": "EUR"}
    }
    </script></head><body></body></html>
    """
    r_dom = _Record("https://offer-shop.example.com/", "https://offer-shop.example.com/", "homepage", rendered_html=dom_found_card, fetch_timestamp=ts_card)
    r_jld_curr = _Record("https://offer-shop.example.com/products/lamp", "https://offer-shop.example.com/products/lamp", "product", rendered_html=jsonld_currency_only, fetch_timestamp=ts_detail)

    for ordered in ([r_dom, r_jld_curr], [r_jld_curr, r_dom]):
        res = extract_store_data({"base_url": "https://offer-shop.example.com", "records": ordered})
        assert len(res.products) == 1
        p = res.products[0]
        assert p.get("product.price") == 100.0
        assert p.get("product.currency") == "USD"
        assert p.get_record("product.price").method == EvidenceMethod.DOM
        assert p.get_record("product.currency").method == EvidenceMethod.DOM
        assert p.get_record("product.currency").source_url == "https://offer-shop.example.com/"
        assert p.get_record("product.currency").observed_at == dt_card
        assert res.statistics.price_min == 100.0
        assert res.statistics.price_currency == "USD"

    # 2. UNVERIFIED currency ("kr") + price 450 followed by FOUND price 499 + FOUND currency "SEK"
    #    -> atomically adopt BOTH 499 and SEK (never pair 450 with SEK)
    dom_unverified_card = """
    <div class="product-card">
        <a class="product-title" href="/products/chair">Nordic Chair</a>
        <span class="price">kr 450</span>
    </div>
    """
    dom_found_detail = """
    <html><head><meta itemprop="priceCurrency" content="SEK"></head><body>
    <div class="product-card">
        <h2 class="product-title">Nordic Chair</h2>
        <span class="price">kr 499</span>
    </div>
    </body></html>
    """
    r_unv = _Record("https://offer-shop.example.com/col", "https://offer-shop.example.com/col", "collection", rendered_html=dom_unverified_card, fetch_timestamp=ts_card)
    r_found = _Record("https://offer-shop.example.com/products/chair", "https://offer-shop.example.com/products/chair", "product", rendered_html=dom_found_detail, fetch_timestamp=ts_detail)

    for ordered in ([r_unv, r_found], [r_found, r_unv]):
        res2 = extract_store_data({"base_url": "https://offer-shop.example.com", "records": ordered})
        assert len(res2.products) == 1
        p2 = res2.products[0]
        assert p2.get("product.price") == 499.0
        assert p2.get("product.currency") == "SEK"
        assert p2.get_record("product.price").source_url == "https://offer-shop.example.com/products/chair"
        assert p2.get_record("product.price").observed_at == dt_detail
        assert p2.get_record("product.currency").status == EvidenceStatus.FOUND
        assert p2.get_record("product.currency").source_url == "https://offer-shop.example.com/products/chair"
        assert res2.statistics.price_min == 499.0
        assert res2.statistics.price_currency == "SEK"

    # 3. Existing DOM price + original_price + discount_price followed by JSON-LD price without original/discount
    #    -> atomic upgrade removes stale DOM discount fields instead of leaving contradictory amounts
    dom_sale_card = """
    <div class="product-card">
        <a class="product-title" href="/products/coat">Wool Coat</a>
        <del>$120.00</del>
        <span class="sale-price">$99.00</span>
    </div>
    """
    jsonld_full_offer = """
    <html><head><script type="application/ld+json">
    {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Wool Coat",
        "url": "https://offer-shop.example.com/products/coat",
        "offers": {"@type": "Offer", "price": "110.00", "priceCurrency": "USD"}
    }
    </script></head><body></body></html>
    """
    r_sale = _Record("https://offer-shop.example.com/", "https://offer-shop.example.com/", "homepage", rendered_html=dom_sale_card, fetch_timestamp=ts_card)
    r_jld_price = _Record("https://offer-shop.example.com/products/coat", "https://offer-shop.example.com/products/coat", "product", rendered_html=jsonld_full_offer, fetch_timestamp=ts_detail)

    for ordered in ([r_sale, r_jld_price], [r_jld_price, r_sale]):
        res3 = extract_store_data({"base_url": "https://offer-shop.example.com", "records": ordered})
        assert len(res3.products) == 1
        p3 = res3.products[0]
        assert p3.get("product.price") == 110.0
        assert p3.get("product.currency") == "USD"
        assert p3.get_record("product.price").method == EvidenceMethod.JSON_LD
        assert p3.get_record("product.price").confidence == 1.0
        assert p3.get_record("product.price").source_url == "https://offer-shop.example.com/products/coat"
        assert p3.get("product.original_price") is None
        assert p3.get_record("product.original_price").status == EvidenceStatus.NOT_OBSERVED
        assert p3.get("product.discount_price") is None
        assert p3.get_record("product.discount_price").status == EvidenceStatus.NOT_OBSERVED


def test_cross_page_url_less_products_not_merged_and_url_case_preservation() -> None:
    """URL-less items on separate CrawlRecords stay separate; case-sensitive path/query distinctions survive."""
    page_a = """
    <div class="product-card">
        <span class="product-title">Gift Box</span>
        <span class="price">$25.00</span>
    </div>
    <div class="product-card">
        <a class="product-title" href="HTTPS://CaseShop.EXAMPLE.COM/Products/ItemA?sku=AbC">Upper Case SKU</a>
        <span class="price">$40.00</span>
    </div>
    """
    page_b = """
    <div class="product-card">
        <span class="product-title">Gift Box</span>
        <span class="price">$25.00</span>
    </div>
    <div class="product-card">
        <a class="product-title" href="/Products/ItemA?sku=abc">Lower Case Query</a>
        <span class="price">$42.00</span>
    </div>
    <div class="product-card">
        <a class="product-title" href="/products/itema?sku=AbC">Lower Case Path</a>
        <span class="price">$44.00</span>
    </div>
    <div class="product-card">
        <a class="product-title" href="https://caseshop.example.com/Products/ItemA?sku=AbC">Duplicate Host Case</a>
        <span class="price">$40.00</span>
    </div>
    """
    res = extract_store_data(
        {
            "base_url": "https://caseshop.example.com",
            "records": [
                _Record("https://caseshop.example.com/home", "https://caseshop.example.com/home", "homepage", rendered_html=page_a),
                _Record("https://caseshop.example.com/col", "https://caseshop.example.com/col", "collection", rendered_html=page_b),
            ],
        }
    )
    # 2 separate URL-less "Gift Box" records + 3 distinct URL variants (duplicate host-case merged cleanly)
    assert len(res.products) == 5
    no_url = [p for p in res.products if p.get("product.url") is None]
    assert len(no_url) == 2
    assert no_url[0].get_record("product.title").source_url == "https://caseshop.example.com/home"
    assert no_url[1].get_record("product.title").source_url == "https://caseshop.example.com/col"

    url_titles = [p.get("product.title") for p in res.products if p.get("product.url") is not None]
    assert url_titles == ["Upper Case SKU", "Lower Case Query", "Lower Case Path"]
