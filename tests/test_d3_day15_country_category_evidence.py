"""Focused Day 15 Verification Tests — Country and Category Evidence Rules (Developer 3).

Covers all verified audit gaps cleanly without weakening extraction contracts:
- Task 1: DOM country container precedence fix (<address> without country + footer/contact-info)
- Task 2: Supported DOM location phrases ("Based in", "Located in", "Ships from") and negatives
- Task 3: Isolated structured currency weak clues (JSON-LD & Meta, DOM symbols, conflicts)
- Task 4: Standalone category rules (<title> only, about_text, [itemprop="category"],
          [data-store-category], conflicts, store-name-only, missing)
- Task 5: CATEGORY_KEYWORD_TAXONOMY additions ("shoes", "laptop", "bookshop") and bare "book" exclusion
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from scraper_detection import (
    EvidenceMethod,
    EvidenceStatus,
    extract_store_data,
    extract_store_details,
)


@dataclass
class _Record:
    canonical_url: str
    source_url: str
    page_type: str = "homepage"
    access_state: str = "Accessible"
    fetch_timestamp: str = "2026-12-10T10:00:00Z"
    rendered_html: str = ""
    visible_text: str = ""
    observation_metadata: Any = None


@dataclass
class _Bundle:
    base_url: str
    records: list[_Record] = field(default_factory=list)
    manifest: Any = None


# ============================================================================
# TASK 1 — DOM Country Extraction Container Fixes
# ============================================================================

def test_day15_address_without_country_does_not_mask_footer_or_contact_info() -> None:
    """An <address> tag lacking a country must not mask explicit country evidence in <footer>."""
    html = """
    <html><head><title>Kensington Goods</title></head><body>
        <main><address>221B Baker Street, Suite 4</address></main>
        <footer><p>10 Downing St, London, United Kingdom</p></footer>
    </body></html>
    """
    src_url = "https://kensingtongoods.com/about"
    details = extract_store_details(html, source_url=src_url)
    rec = details.get_record("country_code")
    assert rec is not None
    assert rec.value == "GB"
    assert rec.status == EvidenceStatus.FOUND
    assert rec.method == EvidenceMethod.DOM
    assert rec.confidence == 0.85
    assert rec.source_url == src_url


def test_day15_dom_country_containers_and_conflict_deduplication() -> None:
    """Verify <address>, footer-only, contact-info-only, conflicts, and duplicate deduplication."""
    # 1. <address> with explicit country
    addr_html = "<html><body><address>100 Market St, San Francisco, CA, USA</address></body></html>"
    res_addr = extract_store_details(addr_html, source_url="https://baystore.com/contact")
    assert res_addr.get("country_code") == "US"
    assert res_addr.get_record("country_code").confidence == 0.85

    # 2. Footer-only explicit country
    footer_html = "<html><body><footer><p>Registered office: Rue de Rivoli, Paris, France</p></footer></body></html>"
    res_footer = extract_store_details(footer_html, source_url="https://maisonstore.com/")
    assert res_footer.get("country_code") == "FR"
    assert res_footer.get_record("country_code").status == EvidenceStatus.FOUND
    assert res_footer.get_record("country_code").confidence == 0.85

    # 3. Contact-info-only explicit country
    contact_html = '<html><body><div class="contact-info">12 MG Road, Bengaluru, India</div></body></html>'
    res_contact = extract_store_details(contact_html, source_url="https://craftstore.com/contact")
    assert res_contact.get("country_code") == "IN"
    assert res_contact.get_record("country_code").status == EvidenceStatus.FOUND
    assert res_contact.get_record("country_code").confidence == 0.85

    # 4. Conflicting explicit country signals across <address> and <footer> -> UNVERIFIED (0.50)
    conflict_html = """
    <html><body>
        <address>500 Fifth Ave, New York, USA</address>
        <footer><p>Friedrichstrasse 40, Berlin, Germany</p></footer>
    </body></html>
    """
    res_conflict = extract_store_details(conflict_html, source_url="https://dualmarket.com/")
    conf_rec = res_conflict.get_record("country_code")
    assert conf_rec is not None
    assert conf_rec.value is None
    assert conf_rec.status == EvidenceStatus.UNVERIFIED
    assert conf_rec.confidence == 0.50

    # 5. Duplicate matching country signals across <address>, <footer>, contact-info -> 1 EvidenceRecord
    dup_html = """
    <html><head><title>Berlin House</title></head><body>
        <address>Friedrichstrasse 40, Berlin, Germany</address>
        <div class="contact-info">Located in Germany</div>
        <footer><p>Ships from Germany</p></footer>
    </body></html>
    """
    bundle = _Bundle(
        base_url="https://berlinhouse.com",
        records=[_Record("https://berlinhouse.com/", "https://berlinhouse.com/", rendered_html=dup_html)],
    )
    pipeline_res = extract_store_data(bundle)
    country_records = [ev for ev in pipeline_res.evidence_records if ev.field == "country_code"]
    assert len(country_records) == 1
    assert country_records[0].value == "DE"
    assert country_records[0].status == EvidenceStatus.FOUND
    assert country_records[0].confidence == 0.85


# ============================================================================
# TASK 2 — Country Location Phrases
# ============================================================================

def test_day15_country_location_phrases_positive_and_ambiguous() -> None:
    """Verify supported DOM location phrases and conservative rejection of ambiguous phrases."""
    cases = [
        ("<footer><p>Based in Canada</p></footer>", "CA", "https://northcraft.com/"),
        ("<footer><p>Located in Germany</p></footer>", "DE", "https://holzwerk.com/"),
        ('<div class="contact-info">Ships from Japan</div>', "JP", "https://kintsugi.com/"),
    ]
    for html, expected_iso, url in cases:
        res = extract_store_details(f"<html><body>{html}</body></html>", source_url=url)
        rec = res.get_record("country_code")
        assert rec is not None
        assert rec.value == expected_iso
        assert rec.status == EvidenceStatus.FOUND
        assert rec.method == EvidenceMethod.DOM
        assert rec.confidence == 0.85
        assert rec.source_url == url

    # Ambiguous or non-container phrases must NOT emit confirmed country
    ambiguous_cases = [
        "<html><body><footer><p>Based in Seattle, Pacific Northwest</p></footer></body></html>",
        "<html><body><footer><p>German-engineered knives shipped worldwide</p></footer></body></html>",
        "<html><body><section><p>Based in Brazil</p></section></body></html>",  # outside explicit address/footer/contact
    ]
    for html in ambiguous_cases:
        res = extract_store_details(html, source_url="https://ambigstore.com/")
        rec = res.get_record("country_code")
        assert rec is not None
        assert rec.value is None
        assert rec.status == EvidenceStatus.NOT_OBSERVED


# ============================================================================
# TASK 3 — Currency Weak Evidence
# ============================================================================

def test_day15_currency_weak_evidence_rules() -> None:
    """Isolated verification for JSON-LD, Meta, DOM symbol, conflict, and explicit override."""
    # 1. JSON-LD priceCurrency only (no <html lang>, no address, no ccTLD) -> UNVERIFIED (0.35)
    jsonld_curr_only = """
    <html><head>
        <title>Tea Shop</title>
        <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Product","name":"Matcha","offers":{"@type":"Offer","price":"2800","priceCurrency":"JPY"}}
        </script>
    </head><body><p>Fresh matcha tin.</p></body></html>
    """
    res_jcurr = extract_store_details(jsonld_curr_only, source_url="https://teashop.com/products/matcha")
    jrec = res_jcurr.get_record("country_code")
    assert jrec is not None
    assert jrec.value is None
    assert jrec.status == EvidenceStatus.UNVERIFIED
    assert jrec.method == EvidenceMethod.JSON_LD
    assert jrec.confidence == 0.35

    # 2. Meta priceCurrency only (no <html lang>, no address, no ccTLD) -> UNVERIFIED (0.35)
    meta_curr_only = """
    <html><head>
        <title>Spice Co</title>
        <meta itemprop="priceCurrency" content="INR">
    </head><body><p>Pure spices.</p></body></html>
    """
    res_mcurr = extract_store_details(meta_curr_only, source_url="https://spiceco.com/")
    mrec = res_mcurr.get_record("country_code")
    assert mrec is not None
    assert mrec.value is None
    assert mrec.status == EvidenceStatus.UNVERIFIED
    assert mrec.method == EvidenceMethod.META
    assert mrec.confidence == 0.35

    # 3. DOM currency symbols without explicit structured currency or country -> NOT_OBSERVED
    dom_symbol_only = """
    <html><head><title>Global Market</title></head>
    <body><div class="product-card"><span class="price">₹1,499.00</span></div></body></html>
    """
    res_dom_sym = extract_store_details(dom_symbol_only, source_url="https://globalmarket.com/")
    assert res_dom_sym.get("country_code") is None
    assert res_dom_sym.get_record("country_code").status == EvidenceStatus.NOT_OBSERVED

    # 4. Single-country currency + explicit country evidence -> explicit country wins cleanly
    explicit_plus_curr = """
    <html><head>
        <meta itemprop="priceCurrency" content="INR">
        <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Store","name":"Toronto Roasters","address":{"@type":"PostalAddress","addressCountry":"CA"}}
        </script>
    </head><body></body></html>
    """
    res_exp = extract_store_details(explicit_plus_curr, source_url="https://torontoroasters.com/")
    assert res_exp.get("country_code") == "CA"
    assert res_exp.get_record("country_code").status == EvidenceStatus.FOUND
    assert res_exp.get_record("country_code").confidence == 0.95

    # 5a. Conflicting structured single-country currencies -> UNVERIFIED (0.35, value=None)
    conf_curr = """
    <html><head>
        <meta itemprop="priceCurrency" content="INR">
        <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Product","name":"Mug","offers":{"@type":"Offer","price":"18","priceCurrency":"GBP"}}
        </script>
    </head><body></body></html>
    """
    res_ccurr = extract_store_details(conf_curr, source_url="https://worldcrafts.com/")
    assert res_ccurr.get("country_code") is None
    assert res_ccurr.get_record("country_code").status == EvidenceStatus.UNVERIFIED
    assert res_ccurr.get_record("country_code").confidence == 0.35

    # 5b. Multi-country currency (USD / EUR) -> never used to infer operating country
    usd_only = '<html><head><meta itemprop="priceCurrency" content="USD"></head><body></body></html>'
    res_usd = extract_store_details(usd_only, source_url="https://nomadshop.com/")
    assert res_usd.get("country_code") is None
    assert res_usd.get_record("country_code").status == EvidenceStatus.NOT_OBSERVED


# ============================================================================
# TASK 4 — Category Evidence Test Coverage
# ============================================================================

def test_day15_category_title_only_about_corroboration_and_selectors() -> None:
    """Verify <title>-only, about_text, [itemprop=category], [data-store-category], and conflicts."""
    # 1. <title> only -> UNVERIFIED (0.45, value=None)
    title_only_html = """
    <html><head>
        <meta property="og:site_name" content="Studio Minimal">
        <title>Studio Minimal — Handmade Ceramics &amp; Pottery</title>
    </head><body><p>Welcome.</p></body></html>
    """
    res_title = extract_store_details(title_only_html, source_url="https://studiominimal.com/")
    trec = res_title.get_record("category")
    assert trec is not None
    assert trec.value is None
    assert trec.status == EvidenceStatus.UNVERIFIED
    assert trec.confidence == 0.45

    # 2a. about_text only -> UNVERIFIED (0.45, value=None)
    about_only_html = """
    <html><head>
        <meta property="og:site_name" content="Loom &amp; Co">
        <title>Loom &amp; Co</title>
    </head><body>
        <section class="about-us"><p>We craft ethical knitwear and denim essentials in small batches.</p></section>
    </body></html>
    """
    res_about_only = extract_store_details(about_only_html, source_url="https://loomco.com/about", page_type="about")
    assert res_about_only.get("category") is None
    assert res_about_only.get_record("category").status == EvidenceStatus.UNVERIFIED
    assert res_about_only.get_record("category").confidence == 0.45

    # 2b. Corroborated <title> + about_text -> FOUND (0.70)
    about_corrob_html = """
    <html><head>
        <meta property="og:site_name" content="Loom &amp; Co">
        <title>Loom &amp; Co — Apparel &amp; Outerwear</title>
    </head><body>
        <section class="about-us"><p>We craft ethical knitwear and denim essentials in small batches.</p></section>
    </body></html>
    """
    res_about_corrob = extract_store_details(about_corrob_html, source_url="https://loomco.com/about", page_type="about")
    assert res_about_corrob.get("category") == "fashion"
    assert res_about_corrob.get_record("category").status == EvidenceStatus.FOUND
    assert res_about_corrob.get_record("category").confidence == 0.70

    # 3. [itemprop="category"] selector -> FOUND (0.75, DOM)
    itemprop_html = '<html><body><span itemprop="category" content="Pet Supplies">Pet Supplies</span></body></html>'
    res_ip = extract_store_details(itemprop_html, source_url="https://pawshop.com/")
    assert res_ip.get("category") == "pet supplies"
    assert res_ip.get_record("category").status == EvidenceStatus.FOUND
    assert res_ip.get_record("category").method == EvidenceMethod.DOM
    assert res_ip.get_record("category").confidence == 0.75

    # 4. [data-store-category] selector -> FOUND (0.75, DOM)
    data_cat_html = '<html><body><div data-store-category="Beauty > Skincare">Skincare</div></body></html>'
    res_dc = extract_store_details(data_cat_html, source_url="https://dewskin.com/")
    assert res_dc.get("category") == "beauty"
    assert res_dc.get_record("category").status == EvidenceStatus.FOUND
    assert res_dc.get_record("category").confidence == 0.75

    # 5. Store-name-only false positive -> NOT_OBSERVED
    name_only_html = """
    <html><head>
        <meta property="og:site_name" content="Golden Jewelry &amp; Watches">
        <title>Golden Jewelry &amp; Watches</title>
        <meta name="description" content="Official website of Golden Jewelry &amp; Watches.">
    </head><body><h1>Golden Jewelry &amp; Watches</h1></body></html>
    """
    res_name = extract_store_details(name_only_html, source_url="https://goldenwatches.com/")
    assert res_name.get("category") is None
    assert res_name.get_record("category").status == EvidenceStatus.NOT_OBSERVED

    # 6. Explicit structured category confidence hierarchy (0.95 > 0.90 > 0.80)
    json_store_html = '<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"JewelryStore","name":"GemHaus"}</script></head></html>'
    assert extract_store_details(json_store_html).get_record("category").confidence == 0.95
    meta_cat_html = '<html><head><meta name="category" content="Electronics"></head></html>'
    assert extract_store_details(meta_cat_html).get_record("category").confidence == 0.90
    prod_cat_html = '<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","name":"Mug","category":"Home & Garden"}</script></head></html>'
    assert extract_store_details(prod_cat_html).get_record("category").confidence == 0.80

    # 7. Conflicting category evidence -> UNVERIFIED (value=None)
    conf_title_desc = """
    <html><head>
        <meta property="og:site_name" content="Fusion">
        <title>Fusion — Handmade Jewelry</title>
        <meta name="description" content="Shop Fusion coffee roasters and specialty coffee beans.">
    </head></html>
    """
    res_conf = extract_store_details(conf_title_desc, source_url="https://fusion.com/")
    assert res_conf.get("category") is None
    assert res_conf.get_record("category").status == EvidenceStatus.UNVERIFIED
    assert res_conf.get_record("category").confidence == 0.45

    # 8. Missing category information -> NOT_OBSERVED (value=None)
    missing_html = "<html><head><title>Minimal Storefront</title></head><body><p>Welcome.</p></body></html>"
    res_missing = extract_store_details(missing_html, source_url="https://minimal.com/")
    assert res_missing.get("category") is None
    assert res_missing.get_record("category").status == EvidenceStatus.NOT_OBSERVED


# ============================================================================
# TASK 5 — Category Keyword Taxonomy Additions & Ambiguous Term Exclusions
# ============================================================================

def test_day15_taxonomy_additions_shoes_laptop_bookshop_and_book_exclusion() -> None:
    """Verify safe additions ('shoes', 'laptop', 'bookshop') and exclusion of ambiguous bare 'book'."""
    # Positive corroborated tests for 'shoes', 'laptop', 'bookshop'
    shoes_html = """
    <html><head>
        <meta property="og:site_name" content="Strider">
        <title>Strider — Leather Shoes &amp; Loafers</title>
        <meta name="description" content="Explore Strider handcrafted walking shoes and boots.">
    </head></html>
    """
    res_shoes = extract_store_details(shoes_html, source_url="https://strider.com/")
    assert res_shoes.get("category") == "footwear"
    assert res_shoes.get_record("category").status == EvidenceStatus.FOUND
    assert res_shoes.get_record("category").confidence == 0.70

    laptop_html = """
    <html><head>
        <meta property="og:site_name" content="VoltTech">
        <title>VoltTech — Workstations &amp; Laptop Accessories</title>
        <meta name="description" content="Shop VoltTech ultralight laptop docks and audio gear.">
    </head></html>
    """
    res_laptop = extract_store_details(laptop_html, source_url="https://volttech.com/")
    assert res_laptop.get("category") == "electronics"
    assert res_laptop.get_record("category").status == EvidenceStatus.FOUND
    assert res_laptop.get_record("category").confidence == 0.70

    bookshop_html = """
    <html><head>
        <meta property="og:site_name" content="Ink &amp; Leaf">
        <title>Ink &amp; Leaf — Independent Bookshop</title>
        <meta name="description" content="Browse curated novels and independent literature.">
    </head></html>
    """
    res_bookshop = extract_store_details(bookshop_html, source_url="https://inkandleaf.com/")
    assert res_bookshop.get("category") == "books"
    assert res_bookshop.get_record("category").status == EvidenceStatus.FOUND
    assert res_bookshop.get_record("category").confidence == 0.70

    # Store-name-only containing 'Shoes' or 'Laptop' must remain NOT_OBSERVED
    store_name_shoes = """
    <html><head>
        <meta property="og:site_name" content="Apex Shoes Hub">
        <title>Apex Shoes Hub</title>
        <meta name="description" content="Welcome to Apex Shoes Hub online.">
    </head></html>
    """
    assert extract_store_details(store_name_shoes).get_record("category").status == EvidenceStatus.NOT_OBSERVED

    # Negative test: bare verb 'book' ("book a consultation") must NOT infer category 'books'
    verb_book_html = """
    <html><head>
        <meta property="og:site_name" content="Atelier Studio">
        <title>Atelier Studio — Book a private consultation</title>
        <meta name="description" content="Book your free custom styling session with Atelier Studio today.">
    </head></html>
    """
    res_verb = extract_store_details(verb_book_html, source_url="https://atelierstudio.com/")
    assert res_verb.get("category") is None
    assert res_verb.get_record("category").status == EvidenceStatus.NOT_OBSERVED
