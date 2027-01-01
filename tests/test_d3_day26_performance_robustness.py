"""Developer 3 — Day 26 Performance, Oversized DOM & Malformed-Encoding QA Suite.

Covers missing Day 26 robustness checks without duplicating existing Day 6/18/22
malformed JSON-LD or HTML tests:
- Bounded oversized HTML (~1.2 MB) with perf_counter runtime and tracemalloc peak memory checks
- Deeply nested and wide DOM trees without RecursionError
- Multi-page (~10 pages) batch throughput and memory bounds
- Unicode/encoding edge cases (BOM, U+FFFD replacement chars, NUL/control chars, mixed scripts)
- Malformed HTML entities, unclosed tags/attributes, and cross-page error isolation
"""

from __future__ import annotations

import json
import time
import tracemalloc
from dataclasses import dataclass, field
from typing import Any

from scraper_detection import (
    EvidenceStatus,
    extract_store_data,
    map_extraction_result_to_db,
)


@dataclass
class _Day26ObsMeta:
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
class _Day26Record:
    canonical_url: str
    source_url: str
    page_type: str = "homepage"
    access_state: str = "Accessible"
    fetch_timestamp: str = "2026-12-12T10:00:00Z"
    rendered_html: str = ""
    visible_text: str = ""
    script_urls: list[str] = field(default_factory=list)
    observation_metadata: _Day26ObsMeta | None = field(default_factory=_Day26ObsMeta)


@dataclass
class _Day26Bundle:
    base_url: str
    records: list[_Day26Record] = field(default_factory=list)
    manifest: Any = None


def _build_oversized_html(num_cards: int = 200, filler_kb: int = 900) -> str:
    """Build a bounded ~1 MB deterministic HTML document with repeated product cards and prose."""
    cards = "".join(
        (
            f'<div class="product-card">'
            f'<h3 class="product-title">Catalog Item {idx}</h3>'
            f'<a href="/products/item-{idx}">View</a>'
            f'<span class="price">${10 + (idx % 90)}.99</span>'
            f"</div>"
        )
        for idx in range(num_cards)
    )
    about_filler = ("Handcrafted botanical skincare made in small batches. " * 40)[:4000]
    noise_block = ("<p>Seasonal storefront catalog specification block.</p>\n" * 18000)[
        : filler_kb * 1024
    ]
    return (
        "<html><head>"
        "<title>Botanical Oversize Shop</title>"
        '<meta property="og:site_name" content="Botanical Oversize Shop">'
        '<script src="https://cdn.shopify.com/s/files/1/0001/assets/theme.js"></script>'
        "</head><body>"
        f'<div class="about-us">{about_filler}</div>'
        f'<div class="catalog-grid">{cards}</div>'
        f'<section class="catalog-notes">{noise_block}</section>'
        "</body></html>"
    )


def test_day26_oversized_html_runtime_and_peak_memory_bounds() -> None:
    """Process ~1 MB oversized HTML within generous latency and peak-memory bounds."""
    html = _build_oversized_html(num_cards=200, filler_kb=900)
    assert len(html) > 900_000

    bundle = _Day26Bundle(
        base_url="https://oversize-shop.example.com",
        records=[
            _Day26Record(
                canonical_url="https://oversize-shop.example.com/collections/all",
                source_url="https://oversize-shop.example.com/collections/all",
                page_type="collection",
                rendered_html=html,
            )
        ],
    )

    # 1. Measure wall-clock runtime without tracemalloc allocation hooks
    t0 = time.perf_counter()
    result = extract_store_data(bundle)
    payload = map_extraction_result_to_db(result, crawl_bundle=bundle)
    raw_elapsed_s = time.perf_counter() - t0

    # 2. Measure peak Python memory allocation separately under tracemalloc
    started_tracer = not tracemalloc.is_tracing()
    if started_tracer:
        tracemalloc.start()
    try:
        if not started_tracer:
            tracemalloc.reset_peak()
        extract_store_data(bundle)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        if started_tracer:
            tracemalloc.stop()

    assert raw_elapsed_s < 15.0
    assert peak_bytes < 100 * 1024 * 1024
    assert result.platform.platform == "Shopify"
    assert result.store.get("store.name") == "Botanical Oversize Shop"
    assert len(result.products) == 200
    assert result.statistics.price_min == 10.99
    assert result.statistics.price_max == 99.99
    about_text = result.store.get("store.about_text") or ""
    assert len(about_text) <= 1000
    assert payload.stores.domain == "oversize-shop.example.com"


def test_day26_deep_and_wide_dom_without_recursion_error() -> None:
    """Deeply nested wrappers (~120 levels) and wide siblings parse cleanly without RecursionError."""
    depth = 120
    opening = "".join(f'<div class="wrapper-level-{i}">' for i in range(depth))
    closing = "</div>" * depth
    wide_siblings = "".join(f"<span>tag-{i}</span>" for i in range(400))

    html = (
        "<html><head>"
        "<title>Deep DOM Store</title>"
        '<meta property="og:site_name" content="Deep DOM Store">'
        "</head><body>"
        f"{opening}"
        '<div class="product-card">'
        '<h2 class="product-title">Deeply Nested Mug</h2>'
        '<a href="/products/deep-mug">Buy</a>'
        '<span class="price">$28.50</span>'
        "</div>"
        '<a href="mailto:support@deep-dom.example.com">Email</a>'
        f"{wide_siblings}"
        f"{closing}"
        "</body></html>"
    )
    bundle = _Day26Bundle(
        base_url="https://deep-dom.example.com",
        records=[
            _Day26Record(
                canonical_url="https://deep-dom.example.com/collections/featured",
                source_url="https://deep-dom.example.com/collections/featured",
                page_type="collection",
                rendered_html=html,
            )
        ],
    )

    t0 = time.perf_counter()
    result = extract_store_data(bundle)
    elapsed_s = time.perf_counter() - t0

    assert elapsed_s < 5.0
    assert result.store.get("store.name") == "Deep DOM Store"
    assert result.contact_social.get("contact_email") == "support@deep-dom.example.com"
    assert len(result.products) == 1
    assert result.products[0].get("product.title") == "Deeply Nested Mug"
    assert result.products[0].get("product.price") == 28.50


def test_day26_multipage_batch_performance_and_memory() -> None:
    """Process a 10-page (~100 KB/page) crawl bundle within generous runtime and memory budgets."""
    filler_p = "<p>Deterministic multi-page catalog entry description text.</p>" * 1200
    records = []
    for idx in range(10):
        page_type = "homepage" if idx == 0 else "collection"
        url = (
            "https://batch-perf.example.com/"
            if idx == 0
            else f"https://batch-perf.example.com/collections/page-{idx}"
        )
        records.append(
            _Day26Record(
                canonical_url=url,
                source_url=url,
                page_type=page_type,
                rendered_html=(
                    "<html><head>"
                    "<title>Batch Perf Goods</title>"
                    '<meta property="og:site_name" content="Batch Perf Goods">'
                    '<script src="https://static.klaviyo.com/onsite/js/klaviyo.js"></script>'
                    "</head><body>"
                    f'<div class="product-card"><h3 class="product-title">Batch Product {idx}</h3>'
                    f'<a href="/products/batch-{idx}">View</a><span class="price">${20 + idx}.00</span></div>'
                    f"{filler_p}</body></html>"
                ),
            )
        )

    bundle = _Day26Bundle(base_url="https://batch-perf.example.com", records=records)

    # 1. Measure wall-clock runtime without tracemalloc allocation hooks
    t0 = time.perf_counter()
    result = extract_store_data(bundle)
    payload = map_extraction_result_to_db(result, crawl_bundle=bundle)
    raw_elapsed_s = time.perf_counter() - t0

    # 2. Measure peak Python memory allocation separately under tracemalloc
    started_tracer = not tracemalloc.is_tracing()
    if started_tracer:
        tracemalloc.start()
    try:
        if not started_tracer:
            tracemalloc.reset_peak()
        extract_store_data(bundle)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        if started_tracer:
            tracemalloc.stop()

    assert raw_elapsed_s < 15.0
    assert peak_bytes < 100 * 1024 * 1024
    assert result.coverage is not None
    assert result.coverage.pages_seen == 10
    assert result.coverage.pages_accessible == 10
    assert len(result.products) == 10
    assert any(t.name == "Klaviyo" for t in payload.detected_technologies)


def test_day26_encoding_bom_replacement_and_control_character_resilience() -> None:
    """Handle BOM prefixes, U+FFFD replacement chars, NUL/control chars, and conflicting meta charsets."""
    html = (
        "\ufeff<html><head>"
        '<meta charset="ISO-8859-1">'
        "<title>Café\x00 Étoile\ufffd Store</title>"
        '<meta property="og:site_name" content="Café Étoile">'
        '<script type="application/ld+json">'
        '{"@context":"https://schema.org","@type":"Product","name":"Tasse 日本語 ★","url":"/products/tasse\\u0007","offers":{"@type":"Offer","price":"34.00","priceCurrency":"EUR"}}'
        "</script>"
        "</head><body>"
        "<address>12 Rue Oberkampf\ufffd, Paris, France</address>"
        '<a href="https://instagram.com/cafeetoile">IG</a>'
        "</body></html>"
    )
    bundle = _Day26Bundle(
        base_url="https://cafe-etoile.example.com",
        records=[
            _Day26Record(
                canonical_url="https://cafe-etoile.example.com/products/tasse",
                source_url="https://cafe-etoile.example.com/products/tasse",
                page_type="product",
                rendered_html=html,
            )
        ],
    )

    result = extract_store_data(bundle)
    payload = map_extraction_result_to_db(result, crawl_bundle=bundle)

    assert result.store.get("store.name") == "Café Étoile"
    assert result.store.get("country_code") == "FR"
    assert len(result.products) == 1
    assert result.products[0].get("product.title") == "Tasse 日本語 ★"
    assert result.products[0].get("product.price") == 34.0
    assert result.products[0].get("product.currency") == "EUR"
    # Product URL with ASCII control char is rejected rather than persisted
    assert result.products[0].get("product.url") is None
    assert [s.url for s in payload.social_links] == ["https://www.instagram.com/cafeetoile/"]
    json.dumps(result.to_dict())
    json.dumps(payload.to_dict())


def test_day26_malformed_entities_unclosed_tags_and_per_page_isolation() -> None:
    """Malformed entities and broken unclosed markup on page 1 must not crash or spoil page 2."""
    corrupted_page = _Day26Record(
        canonical_url="https://isolated-store.example.com/broken",
        source_url="https://isolated-store.example.com/broken",
        page_type="product",
        rendered_html=(
            "<html><head>"
            "<title>Broken &amp &#99999999; &#xZZZZ; &madeupentity; Page</title>"
            '<script type="application/ld+json">{bad json: [1, 2, </script>'
            "<script>/* commented out window.Shopify = {}; */ // window.Shopify = {};\n</script>"
            "</head><body>"
            '<div class="product-card" data-broken="unclosed>'
            '<h2 class="product-title">Corrupt Entity &amp Widget &#99999999;</h2>'
            "<span class='price'>€45,50</span>"
            "</body></html>"
        ),
    )
    clean_page = _Day26Record(
        canonical_url="https://isolated-store.example.com/products/valid",
        source_url="https://isolated-store.example.com/products/valid",
        page_type="product",
        rendered_html=(
            "<html><head>"
            "<title>Isolated Store</title>"
            '<meta property="og:site_name" content="Isolated Store">'
            '<script type="application/ld+json">'
            '{"@context":"https://schema.org","@type":"Product","name":"Verified Leather Tote","url":"https://isolated-store.example.com/products/valid","offers":{"@type":"Offer","price":"120.00","priceCurrency":"USD"}}'
            "</script>"
            "</head><body>"
            '<a href="mailto:hello@isolated-store.example.com">Contact</a>'
            "</body></html>"
        ),
    )

    bundle = _Day26Bundle(
        base_url="https://isolated-store.example.com",
        records=[corrupted_page, clean_page],
    )
    result = extract_store_data(bundle)
    payload = map_extraction_result_to_db(result, crawl_bundle=bundle)

    assert result.coverage is not None
    assert result.coverage.pages_seen == 2
    assert result.coverage.pages_accessible == 2
    assert result.coverage.parse_error_count >= 1
    assert result.store.get("store.name") == "Isolated Store"
    assert result.contact_social.get("contact_email") == "hello@isolated-store.example.com"
    # Clean product recovered despite broken JSON-LD & malformed entities on page 1
    titles = [p.get("product.title") for p in result.products]
    assert "Verified Leather Tote" in titles
    # Unclosed comment on page 1 must NOT trigger Shopify false positive
    assert result.platform.platform is None
    assert result.platform.evidence.status in (EvidenceStatus.NOT_OBSERVED, EvidenceStatus.UNVERIFIED)
    assert payload.stores.domain == "isolated-store.example.com"


def test_step1_contact_social_caches_full_page_text_once(monkeypatch: Any) -> None:
    """Verify full-page text walk executes at most once across email/phone/contact-name fallbacks."""
    import scraper_detection.extraction.contact_social_extractor as cs_mod
    from bs4 import BeautifulSoup
    from scraper_detection._html_utils import build_page_dom_index

    html = (
        "<html><body><main>"
        "<p>Reach our store at hello@linen-craft.example.com</p>"
        "<p>Call: +1 (415) 555-0192</p>"
        "<p>Contact Person: Priya Nair</p>"
        "</main></body></html>"
    )
    soup = BeautifulSoup(html, "html.parser")
    dom_index = build_page_dom_index(soup)

    real_extract = cs_mod.extract_text_excluding_tags
    calls: list[str] = []

    def counting_extract(node: Any, **kwargs: Any) -> str:
        calls.append(getattr(node, "name", type(node).__name__))
        return real_extract(node, **kwargs)

    monkeypatch.setattr(cs_mod, "extract_text_excluding_tags", counting_extract)

    extractor = cs_mod.ContactSocialExtractor()
    res = extractor.extract_from_html(
        html,
        source_url="https://linen-craft.example.com/contact",
        _soup=soup,
        _dom_index=dom_index,
    )

    assert res.get("contact_email") == "hello@linen-craft.example.com"
    assert res.get("contact_phone") == "+1 (415) 555-0192"
    assert res.get("contact_name") == "Priya Nair"
    assert len(calls) == 1


def test_step1_and_step2_dom_index_matches_standalone_extractors() -> None:
    """Indexed pipeline reuse matches standalone unindexed extractors bit-for-bit."""
    from dataclasses import asdict
    from bs4 import BeautifulSoup
    from scraper_detection._html_utils import build_page_dom_index
    from scraper_detection.extraction.contact_social_extractor import ContactSocialExtractor
    from scraper_detection.extraction.dom_product_extractor import DOMProductExtractor
    from scraper_detection.extraction.observation_extractor import ObservationExtractor
    from scraper_detection.extraction.product_extractor import JSONLDProductExtractor
    from scraper_detection.extraction.statistics_extractor import ProductStatisticsExtractor
    from scraper_detection.extraction.store_extractor import StoreExtractor

    html = (
        "<html><head>"
        "<title>Amber &amp; Loom | Ceramics</title>"
        '<meta property="og:site_name" content="Amber & Loom">'
        '<meta name="geo.country" content="US">'
        '<meta name="category" content="Home & Garden">'
        '<script type="application/ld+json">{bad json</script>'
        "</head><body>"
        '<div class="Product-Card"><a href="/ignore-case">Case Sensitive Skip</a><span>$10.00</span></div>'
        '<div class="product-card">'
        '<h3 class="product-title">Stoneware Vase <span class="price">$48.00</span></h3>'
        '<a href="/products/stoneware-vase">Shop</a>'
        '<del>$60.00</del><span class="sale-price">$48.00</span>'
        "</div>"
        '<div class="about-us"><p>Short</p></div>'
        '<div class="about-us"><p>Second longer about us paragraph that must NOT override select_one behavior.</p></div>'
        '<div class="promo-popup">Use code WELCOME15 for 15% off your first order!</div>'
        '<div role="dialog" class="cookie-banner">We use cookies; save preferences.</div>'
        '<a href="mailto:team@amberloom.example.com">Email</a>'
        '<a href="https://instagram.com/amberloom">IG</a>'
        "<footer>123 Market St, Austin, USA</footer>"
        "</body></html>"
    )
    record = _Day26Record(
        canonical_url="https://amberloom.example.com/collections/ceramics",
        source_url="https://amberloom.example.com/collections/ceramics",
        page_type="collection",
        rendered_html=html,
    )
    soup = BeautifulSoup(html, "html.parser")
    dom_index = build_page_dom_index(soup)

    store_ext = StoreExtractor()
    st_plain = store_ext.extract_from_crawl_record(record)
    err_plain = list(store_ext.last_parse_errors)
    st_idx = store_ext.extract_from_crawl_record(record, _soup=soup, _dom_index=dom_index)
    err_idx = list(store_ext.last_parse_errors)
    assert st_plain.to_evidence_list() and len(st_plain.to_evidence_list()) == len(st_idx.to_evidence_list())
    assert [asdict(r) for r in st_plain.to_evidence_list()] == [asdict(r) for r in st_idx.to_evidence_list()]
    assert err_plain == err_idx

    cs_ext = ContactSocialExtractor()
    cs_plain = cs_ext.extract_from_crawl_record(record)
    cs_idx = cs_ext.extract_from_crawl_record(record, _soup=soup, _dom_index=dom_index)
    assert [asdict(r) for r in cs_plain.to_evidence_list()] == [asdict(r) for r in cs_idx.to_evidence_list()]
    assert [asdict(s) for s in cs_plain.to_social_links()] == [asdict(s) for s in cs_idx.to_social_links()]

    jld_ext = JSONLDProductExtractor()
    j_plain = jld_ext.extract_from_crawl_record(record)
    j_err_plain = list(jld_ext.last_parse_errors)
    j_idx = jld_ext.extract_from_crawl_record(
        record,
        _soup=soup,
        _json_ld_blocks=dom_index.json_ld_blocks,
        _json_ld_errors=dom_index.json_ld_errors,
    )
    j_err_idx = list(jld_ext.last_parse_errors)
    assert j_plain == j_idx == []
    assert j_err_plain == j_err_idx

    dom_ext = DOMProductExtractor()
    d_plain = dom_ext.extract_from_crawl_record(record)
    d_idx = dom_ext.extract_from_crawl_record(record, _soup=soup, _dom_index=dom_index)
    assert len(d_plain) == len(d_idx) == 1
    assert asdict(d_plain[0]) == asdict(d_idx[0])

    obs_ext = ObservationExtractor()
    o_plain = obs_ext.extract_from_crawl_record(record)
    o_idx = obs_ext.extract_from_crawl_record(record, _soup=soup, _dom_index=dom_index)
    assert asdict(o_plain) == asdict(o_idx)

    stat_ext = ProductStatisticsExtractor()
    s_plain = stat_ext.extract_statistics(d_plain, records=[record])
    s_idx = stat_ext.extract_statistics(
        d_idx,
        records=[record],
        _soups={id(record): soup},
        _json_ld_blocks_by_record={id(record): dom_index.json_ld_blocks},
    )
    assert asdict(s_plain) == asdict(s_idx)
