"""Store Details Extractor (Developer 3 - Scraping & Detection).

Deterministic extraction of public store details (business name, visible About/Contact text)
from HTML and D2 CrawlRecord / CrawlBundle models using BeautifulSoup4.
Strictly adheres to the EvidenceRecord contract and never invents or hallucinates facts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Sequence
from urllib.parse import urlparse

import soupsieve
from bs4 import BeautifulSoup, Tag

from scraper_detection._html_utils import (
    extract_text_excluding_tags,
    get_record_field,
    get_record_url,
    parse_json_ld_blocks,
)
from scraper_detection.schemas.evidence import (
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    map_access_state,
    parse_iso_timestamp,
)

SUPPORTED_STORE_FIELDS: tuple[str, ...] = (
    "store.name",
    "store.about_text",
    "country_code",
    "category",
)

# Common generic title suffixes or prefixes to strip when extracting clean store name
GENERIC_TITLE_NOISE: tuple[str, ...] = (
    "official store",
    "official website",
    "official online store",
    "online store",
    "online shopping",
    "home page",
    "homepage",
    "welcome",
    "buy online",
    "shop online",
)

# Canonical ISO 3166-1 alpha-2 country names and aliases (explicit/unambiguous only)
COUNTRY_NAME_TO_ISO2: dict[str, str] = {
    "UNITED STATES": "US",
    "UNITED STATES OF AMERICA": "US",
    "USA": "US",
    "U.S.A.": "US",
    "U.S.": "US",
    "UNITED KINGDOM": "GB",
    "GREAT BRITAIN": "GB",
    "ENGLAND": "GB",
    "SCOTLAND": "GB",
    "WALES": "GB",
    "UK": "GB",
    "U.K.": "GB",
    "INDIA": "IN",
    "CANADA": "CA",
    "AUSTRALIA": "AU",
    "GERMANY": "DE",
    "DEUTSCHLAND": "DE",
    "FRANCE": "FR",
    "JAPAN": "JP",
    "NEW ZEALAND": "NZ",
    "SINGAPORE": "SG",
    "IRELAND": "IE",
    "NETHERLANDS": "NL",
    "THE NETHERLANDS": "NL",
    "SPAIN": "ES",
    "ITALY": "IT",
    "SWEDEN": "SE",
    "NORWAY": "NO",
    "DENMARK": "DK",
    "SWITZERLAND": "CH",
    "AUSTRIA": "AT",
    "BELGIUM": "BE",
    "POLAND": "PL",
    "BRAZIL": "BR",
    "MEXICO": "MX",
    "SOUTH KOREA": "KR",
    "SOUTH AFRICA": "ZA",
    "UNITED ARAB EMIRATES": "AE",
    "UAE": "AE",
    "PORTUGAL": "PT",
    "FINLAND": "FI",
    "HONG KONG": "HK",
    "CHINA": "CN",
    "TAIWAN": "TW",
    "THAILAND": "TH",
    "VIETNAM": "VN",
    "INDONESIA": "ID",
    "MALAYSIA": "MY",
    "PHILIPPINES": "PH",
    "TURKEY": "TR",
    "GREECE": "GR",
    "CZECHIA": "CZ",
    "CZECH REPUBLIC": "CZ",
    "ROMANIA": "RO",
    "HUNGARY": "HU",
    "ISRAEL": "IL",
    "SAUDI ARABIA": "SA",
    "ARGENTINA": "AR",
    "CHILE": "CL",
    "COLOMBIA": "CO",
    "PERU": "PE",
}

# Full ISO 3166-1 alpha-2 country code set (249 standard codes)
VALID_ISO2_CODES: frozenset[str] = frozenset({
    "AD", "AE", "AF", "AG", "AI", "AL", "AM", "AO", "AQ", "AR", "AS", "AT", "AU",
    "AW", "AX", "AZ", "BA", "BB", "BD", "BE", "BF", "BG", "BH", "BI", "BJ", "BL",
    "BM", "BN", "BO", "BQ", "BR", "BS", "BT", "BV", "BW", "BY", "BZ", "CA", "CC",
    "CD", "CF", "CG", "CH", "CI", "CK", "CL", "CM", "CN", "CO", "CR", "CU", "CV",
    "CW", "CX", "CY", "CZ", "DE", "DJ", "DK", "DM", "DO", "DZ", "EC", "EE", "EG",
    "EH", "ER", "ES", "ET", "FI", "FJ", "FK", "FM", "FO", "FR", "GA", "GB", "GD",
    "GE", "GF", "GG", "GH", "GI", "GL", "GM", "GN", "GP", "GQ", "GR", "GS", "GT",
    "GU", "GW", "GY", "HK", "HM", "HN", "HR", "HT", "HU", "ID", "IE", "IL", "IM",
    "IN", "IO", "IQ", "IR", "IS", "IT", "JE", "JM", "JO", "JP", "KE", "KG", "KH",
    "KI", "KM", "KN", "KP", "KR", "KW", "KY", "KZ", "LA", "LB", "LC", "LI", "LK",
    "LR", "LS", "LT", "LU", "LV", "LY", "MA", "MC", "MD", "ME", "MF", "MG", "MH",
    "MK", "ML", "MM", "MN", "MO", "MP", "MQ", "MR", "MS", "MT", "MU", "MV", "MW",
    "MX", "MY", "MZ", "NA", "NC", "NE", "NF", "NG", "NI", "NL", "NO", "NP", "NR",
    "NU", "NZ", "OM", "PA", "PE", "PF", "PG", "PH", "PK", "PL", "PM", "PN", "PR",
    "PS", "PT", "PW", "PY", "QA", "RE", "RO", "RS", "RU", "RW", "SA", "SB", "SC",
    "SD", "SE", "SG", "SH", "SI", "SJ", "SK", "SL", "SM", "SN", "SO", "SR", "SS",
    "ST", "SV", "SX", "SY", "SZ", "TC", "TD", "TF", "TG", "TH", "TJ", "TK", "TL",
    "TM", "TN", "TO", "TR", "TT", "TV", "TW", "TZ", "UA", "UG", "UM", "US", "UY",
    "UZ", "VA", "VC", "VE", "VG", "VI", "VN", "VU", "WF", "WS", "YE", "YT", "ZA",
    "ZM", "ZW",
})

# High-signal ccTLD suffixes (weaker than explicit physical address evidence).
# Excludes generic/vanity TLDs (.com, .org, .net, .co, .io, .ai, .me, .tv).
CCTLD_TO_ISO2: tuple[tuple[str, str], ...] = (
    (".co.uk", "GB"),
    (".org.uk", "GB"),
    (".com.au", "AU"),
    (".co.nz", "NZ"),
    (".co.jp", "JP"),
    (".com.br", "BR"),
    (".com.mx", "MX"),
    (".co.za", "ZA"),
    (".uk", "GB"),
    (".in", "IN"),
    (".ca", "CA"),
    (".au", "AU"),
    (".de", "DE"),
    (".fr", "FR"),
    (".jp", "JP"),
    (".nz", "NZ"),
    (".sg", "SG"),
    (".ie", "IE"),
    (".nl", "NL"),
    (".dk", "DK"),
    (".ch", "CH"),
    (".pl", "PL"),
    (".pt", "PT"),
    (".fi", "FI"),
    (".hk", "HK"),
    (".cn", "CN"),
    (".tw", "TW"),
    (".br", "BR"),
    (".mx", "MX"),
    (".kr", "KR"),
    (".za", "ZA"),
    (".ae", "AE"),
)

# Domain-hack / ambiguous ccTLDs that frequently serve global or English-word brands
# and must NOT be treated as high-confidence operating-country proof without corroboration.
AMBIGUOUS_CCTLD_TO_ISO2: dict[str, str] = {
    ".it": "IT",
    ".be": "BE",
    ".at": "AT",
    ".es": "ES",
    ".no": "NO",
    ".se": "SE",
}

# Schema.org specialized Store / Business @type subtypes -> normalized category
SCHEMA_TYPE_TO_CATEGORY: dict[str, str] = {
    "clothingstore": "fashion",
    "mensclothingstore": "fashion",
    "shoestore": "footwear",
    "jewelrystore": "jewelry",
    "electronicsstore": "electronics",
    "computerstore": "electronics",
    "mobilephonestore": "electronics",
    "furniturestore": "home & furniture",
    "homegoodsstore": "home & furniture",
    "gardenstore": "home & garden",
    "florist": "home & garden",
    "bookstore": "books",
    "sportinggoodsstore": "sports & outdoors",
    "bikestore": "sports & outdoors",
    "toystore": "toys & games",
    "hobbyshop": "toys & games",
    "petstore": "pet supplies",
    "hardwarestore": "hardware",
    "grocerystore": "food & beverage",
    "bakery": "food & beverage",
    "liquorstore": "food & beverage",
    "healthandbeautybusiness": "beauty",
    "autopartsstore": "automotive",
    "tireshop": "automotive",
    "musicstore": "music",
    "officeequipmentstore": "office supplies",
}

GENERIC_CATEGORY_NOISE: frozenset[str] = frozenset({
    "store",
    "online store",
    "ecommerce",
    "e-commerce",
    "shop",
    "general",
    "all",
    "home",
    "homepage",
    "website",
    "products",
    "catalog",
    "collections",
    "featured",
    "new arrivals",
    "best sellers",
    "sale",
    "uncategorized",
    "other",
    "unknown",
})

# Single-country ISO-4217 currencies treated ONLY as weak UNVERIFIED clues (never FOUND).
# Multi-country currencies (USD, EUR, XOF, XAF, etc.) are intentionally excluded.
SINGLE_COUNTRY_CURRENCY_CLUES: dict[str, str] = {
    "INR": "IN",
    "JPY": "JP",
    "GBP": "GB",
    "CAD": "CA",
    "AUD": "AU",
    "NZD": "NZ",
    "CHF": "CH",
    "SEK": "SE",
    "NOK": "NO",
    "DKK": "DK",
    "PLN": "PL",
    "BRL": "BR",
    "MXN": "MX",
    "KRW": "KR",
    "ZAR": "ZA",
    "HKD": "HK",
    "SGD": "SG",
    "AED": "AE",
    "SAR": "SA",
    "TRY": "TR",
    "THB": "TH",
}

# Conservative keyword taxonomy for corroborating visible title, description, and about clues.
CATEGORY_KEYWORD_TAXONOMY: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("fashion", ("apparel", "clothing", "streetwear", "menswear", "womenswear", "knitwear", "outerwear", "denim", "activewear", "fashion")),
    ("footwear", ("footwear", "shoes", "sneakers", "boots", "loafers", "sandals")),
    ("jewelry", ("jewelry", "jewellery", "necklaces", "bracelets", "earrings", "rings", "fine jewelry")),
    ("beauty", ("skincare", "cosmetics", "beauty", "makeup", "fragrance", "serum", "haircare", "bodycare")),
    ("electronics", ("electronics", "headphones", "speakers", "smartphones", "laptop", "laptops", "cameras", "audio gear", "gadgets")),
    ("home & garden", ("home & garden", "home decor", "ceramic", "pottery", "planters", "bedding", "cookware", "kitchenware", "furniture", "lighting")),
    ("books", ("bookstore", "bookshop", "books", "novels", "literature", "paperbacks", "hardcovers", "publishing")),
    ("sports & outdoors", ("outdoor gear", "camping", "hiking", "cycling", "fitness gear", "sporting goods", "athleisure")),
    ("food & beverage", ("coffee roasters", "specialty coffee", "tea", "chocolate", "snacks", "pantry", "gourmet food", "bakery", "beverages")),
    ("pet supplies", ("pet supplies", "dog food", "cat toys", "pet accessories", "pet care")),
    ("toys & games", ("toys", "board games", "puzzles", "action figures")),
    ("health & wellness", ("supplements", "vitamins", "wellness", "protein powder", "nutrition")),
    ("art & crafts", ("art prints", "stationery", "craft supplies", "paintings", "yarn")),
)

DOM_EXPLICIT_UPPER_COUNTRY_CODES: dict[str, str] = {
    "USA": "US",
    "U.S.A.": "US",
    "UK": "GB",
    "U.K.": "GB",
    "UAE": "AE",
}

_EXCLUDED_ABOUT_TAGS: frozenset[str] = frozenset(
    {"script", "style", "form", "nav", "input", "button", "select"}
)

_DOM_COUNTRY_NAME_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (
        re.compile(
            rf"(?:,\s*|based\s+in\s+|located\s+in\s+|headquartered\s+in\s+|shipped\s+from\s+|ships\s+from\s+)\b{re.escape(country_name)}\b",
            re.I,
        ),
        iso,
    )
    for country_name, iso in COUNTRY_NAME_TO_ISO2.items()
    if len(country_name) > 3 and "." not in country_name
)

_DOM_UPPER_COUNTRY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (
        re.compile(
            rf"(?:,\s*|(?:based|located|headquartered|shipped|ships)\s+(?:in|from)\s+){re.escape(token)}(?=$|[\s,.;:])"
        ),
        iso,
    )
    for token, iso in DOM_EXPLICIT_UPPER_COUNTRY_CODES.items()
)

_CATEGORY_KEYWORD_PATTERNS: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = tuple(
    (
        canonical_cat,
        tuple(re.compile(rf"\b{re.escape(kw)}\b", re.I) for kw in keywords),
    )
    for canonical_cat, keywords in CATEGORY_KEYWORD_TAXONOMY
)


@dataclass
class ExtractedStoreDetails:
    """Represents extracted store metadata with field-level EvidenceRecord instances."""

    records: dict[str, EvidenceRecord] = field(default_factory=dict)

    def get(self, field_name: str, default: Any = None) -> Any:
        record = self.records.get(field_name)
        if record and record.status == EvidenceStatus.FOUND:
            return record.value
        return default

    def get_record(self, field_name: str) -> EvidenceRecord | None:
        return self.records.get(field_name)

    def is_found(self, field_name: str) -> bool:
        record = self.records.get(field_name)
        return bool(record and record.status == EvidenceStatus.FOUND)

    def to_evidence_list(self) -> list[EvidenceRecord]:
        return list(self.records.values())

    def __getitem__(self, field_name: str) -> EvidenceRecord:
        return self.records[field_name]

    def __contains__(self, field_name: str) -> bool:
        return field_name in self.records


_LOGO_SELECTORS_COMPILED: tuple[Any, ...] = tuple(
    soupsieve.compile(s)
    for s in (
        '[class*="site-title"]',
        '[class*="header__logo-text"]',
        '[class*="brand-name"]',
        '[class*="logo-text"]',
        '[class*="navbar-brand"]',
        "a.brand",
        "a.logo",
        ".site-header__logo",
        ".site-logo",
    )
)
_LOGO_IMG_COMPILED = soupsieve.compile(
    'img[class*="logo"], [class*="logo"] img, img[alt*="logo" i], .brand img'
)
_BREADCRUMB_ITEMS_COMPILED = soupsieve.compile("li, a, span")


class StoreExtractor:
    """Extracts public store name and About/Contact text deterministically using BeautifulSoup4."""

    def __init__(self, confidence: float = 0.85) -> None:
        self.confidence = confidence
        self.last_parse_errors: list[dict[str, str]] = []

    def extract_from_html(
        self,
        html: str,
        source_url: str = "",
        observed_at: datetime | None = None,
        page_type: str | None = None,
        *,
        _soup: BeautifulSoup | None = None,
        _dom_index: Any = None,
    ) -> ExtractedStoreDetails:
        """Extract store name and public About/Contact text from HTML string."""
        self.last_parse_errors = []
        if observed_at is None:
            observed_at = datetime.now(timezone.utc)

        if not html or not html.strip():
            return self._build_empty_result(source_url, observed_at)

        soup = _soup if _soup is not None else BeautifulSoup(html, "html.parser")
        if _dom_index is not None:
            json_ld_blocks = _dom_index.json_ld_blocks
            for err_msg in _dom_index.json_ld_errors:
                self.last_parse_errors.append(
                    {"stage": "store_json_ld", "source_url": source_url, "error": err_msg}
                )
        else:
            json_ld_blocks = parse_json_ld_blocks(
                soup,
                stage="store_json_ld",
                source_url=source_url,
                parse_errors_out=self.last_parse_errors,
            )

        # 1. Extract Store Name
        store_name, name_method, name_conf = self._extract_store_name(
            soup, source_url=source_url, json_ld_blocks=json_ld_blocks, _dom_index=_dom_index
        )

        # 2. Extract Public About / Contact Text
        about_text, about_method, about_conf = self._extract_about_text(
            soup, page_type=page_type, _dom_index=_dom_index
        )

        # 3. Extract Store Country (ISO 3166-1 alpha-2 when unambiguous)
        country_val, country_status, country_method, country_conf = self._extract_country(
            soup, source_url=source_url, json_ld_blocks=json_ld_blocks, _dom_index=_dom_index
        )

        # 4. Extract Store Category (from structured metadata / visible category / corroborated clues)
        cat_val, cat_status, cat_method, cat_conf = self._extract_category(
            soup,
            store_name=store_name,
            about_text=about_text,
            json_ld_blocks=json_ld_blocks,
            _dom_index=_dom_index,
        )

        records: dict[str, EvidenceRecord] = {}

        # store.name
        if store_name:
            records["store.name"] = EvidenceRecord(
                field="store.name",
                value=store_name,
                status=EvidenceStatus.FOUND,
                source_url=source_url,
                observed_at=observed_at,
                method=name_method,
                confidence=name_conf,
            )
        else:
            records["store.name"] = EvidenceRecord(
                field="store.name",
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=self.confidence,
            )

        # store.about_text
        if about_text:
            records["store.about_text"] = EvidenceRecord(
                field="store.about_text",
                value=about_text,
                status=EvidenceStatus.FOUND,
                source_url=source_url,
                observed_at=observed_at,
                method=about_method,
                confidence=about_conf,
            )
        else:
            records["store.about_text"] = EvidenceRecord(
                field="store.about_text",
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=self.confidence,
            )

        # country_code
        records["country_code"] = EvidenceRecord(
            field="country_code",
            value=country_val if country_status == EvidenceStatus.FOUND else None,
            status=country_status,
            source_url=source_url,
            observed_at=observed_at,
            method=country_method,
            confidence=country_conf,
        )

        # category
        records["category"] = EvidenceRecord(
            field="category",
            value=cat_val if cat_status == EvidenceStatus.FOUND else None,
            status=cat_status,
            source_url=source_url,
            observed_at=observed_at,
            method=cat_method,
            confidence=cat_conf,
        )

        return ExtractedStoreDetails(records=records)

    def extract_from_crawl_record(
        self,
        record: Any,
        *,
        _soup: BeautifulSoup | None = None,
        _dom_index: Any = None,
    ) -> ExtractedStoreDetails:
        """Extract store details from a D2 CrawlRecord object, dict, or duck-type."""
        self.last_parse_errors = []
        if record is None:
            return self._build_empty_result("", datetime.now(timezone.utc))

        access_state = get_record_field(record, "access_state")
        source_url = get_record_url(record)
        observed_at = parse_iso_timestamp(get_record_field(record, "fetch_timestamp")) or datetime.now(timezone.utc)

        # Inaccessible / non-accessible records preserve their access status
        inaccessible_status = map_access_state(access_state)
        if inaccessible_status is not None:
            records: dict[str, EvidenceRecord] = {}
            for fld in SUPPORTED_STORE_FIELDS:
                records[fld] = EvidenceRecord(
                    field=fld,
                    value=None,
                    status=inaccessible_status,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.DOM,
                    confidence=self.confidence,
                )
            return ExtractedStoreDetails(records=records)

        html = get_record_field(record, "rendered_html", "") or ""
        visible_text = get_record_field(record, "visible_text", "") or ""

        # Day 18: Missing HTML and missing visible text on an Accessible record must not
        # become a false-negative NOT_OBSERVED; mark fields UNAVAILABLE.
        if (not isinstance(html, str) or not html.strip()) and (
            not isinstance(visible_text, str) or not visible_text.strip()
        ):
            return self._build_empty_result(
                source_url, observed_at, status=EvidenceStatus.UNAVAILABLE
            )

        page_type = get_record_field(record, "page_type")
        page_type_str = (
            page_type.value if isinstance(page_type, Enum) else str(page_type or "")
        )

        return self.extract_from_html(
            html=html,
            source_url=source_url,
            observed_at=observed_at,
            page_type=page_type_str,
            _soup=_soup,
            _dom_index=_dom_index,
        )

    def extract_from_crawl_records(
        self,
        records: Iterable[Any],
        *,
        _soups: dict[int, BeautifulSoup] | None = None,
        _dom_indices: dict[int, Any] | None = None,
    ) -> ExtractedStoreDetails:
        """Aggregate store details across multiple crawled pages (e.g. CrawlBundle)."""
        combined_records: dict[str, EvidenceRecord] = {}
        now = datetime.now(timezone.utc)
        earliest_time: datetime | None = None
        record_count = 0
        first_source_url = ""
        has_accessible = False
        has_accessible_content = False
        has_blocked = False
        has_unavailable = False
        has_error = False
        accumulated_parse_errors: list[dict[str, str]] = []

        # Initialize defaults
        for fld in SUPPORTED_STORE_FIELDS:
            combined_records[fld] = EvidenceRecord(
                field=fld,
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url="",
                observed_at=now,
                method=EvidenceMethod.DOM,
                confidence=self.confidence,
            )

        country_candidates: list[EvidenceRecord] = []
        category_candidates: list[EvidenceRecord] = []

        for rec in records:
            record_count += 1
            access_state = getattr(rec, "access_state", None)
            if access_state is None and isinstance(rec, dict):
                access_state = rec.get("access_state")

            fetch_ts = getattr(rec, "fetch_timestamp", None)
            if fetch_ts is None and isinstance(rec, dict):
                fetch_ts = rec.get("fetch_timestamp")

            rec_dt = parse_iso_timestamp(fetch_ts)
            if rec_dt is not None:
                if earliest_time is None or rec_dt < earliest_time:
                    earliest_time = rec_dt

            inaccessible_status = map_access_state(access_state)
            if inaccessible_status is None:
                has_accessible = True
                rec_html = getattr(rec, "rendered_html", "") or (
                    rec.get("rendered_html", "") if isinstance(rec, dict) else ""
                )
                rec_vtext = getattr(rec, "visible_text", "") or (
                    rec.get("visible_text", "") if isinstance(rec, dict) else ""
                )
                if (isinstance(rec_html, str) and rec_html.strip()) or (
                    isinstance(rec_vtext, str) and rec_vtext.strip()
                ):
                    has_accessible_content = True
            elif inaccessible_status == EvidenceStatus.BLOCKED:
                has_blocked = True
            elif inaccessible_status == EvidenceStatus.UNAVAILABLE:
                has_unavailable = True
            elif inaccessible_status == EvidenceStatus.ERROR:
                has_error = True

            src = getattr(rec, "source_url", "") or getattr(rec, "canonical_url", "")
            if not src and isinstance(rec, dict):
                src = rec.get("source_url") or rec.get("canonical_url", "")
            if not first_source_url and src:
                first_source_url = src

            rec_soup = _soups.get(id(rec)) if _soups is not None else None
            rec_index = _dom_indices.get(id(rec)) if _dom_indices is not None else None
            extracted = self.extract_from_crawl_record(
                rec, _soup=rec_soup, _dom_index=rec_index
            )
            accumulated_parse_errors.extend(self.last_parse_errors)
            # Update store.name if not found yet or higher confidence
            if extracted.is_found("store.name"):
                if combined_records["store.name"].value is None or extracted["store.name"].confidence > combined_records["store.name"].confidence:
                    combined_records["store.name"] = extracted["store.name"]

            # Update store.about_text if not found yet or higher confidence
            if extracted.is_found("store.about_text"):
                if combined_records["store.about_text"].value is None or extracted["store.about_text"].confidence > combined_records["store.about_text"].confidence:
                    combined_records["store.about_text"] = extracted["store.about_text"]

            if inaccessible_status is None:
                if "country_code" in extracted:
                    country_candidates.append(extracted["country_code"])
                if "category" in extracted:
                    category_candidates.append(extracted["category"])

        self.last_parse_errors = accumulated_parse_errors

        if has_accessible and has_accessible_content:
            combined_records["country_code"] = self._aggregate_store_field(
                field_name="country_code",
                candidates=country_candidates,
                fallback_url=first_source_url,
                effective_time=earliest_time if earliest_time is not None else now,
            )
            combined_records["category"] = self._aggregate_store_field(
                field_name="category",
                candidates=category_candidates,
                fallback_url=first_source_url,
                effective_time=earliest_time if earliest_time is not None else now,
            )

        effective_time = earliest_time if earliest_time is not None else now

        # If no records had accessible parseable content, aggregate by priority:
        # Blocked > Unavailable > Error (with missing accessible content treated as Unavailable)
        if record_count > 0 and (not has_accessible or not has_accessible_content):
            if has_blocked:
                aggregate_status = EvidenceStatus.BLOCKED
            elif has_unavailable or has_accessible:
                aggregate_status = EvidenceStatus.UNAVAILABLE
            else:
                aggregate_status = EvidenceStatus.ERROR

            for fld in SUPPORTED_STORE_FIELDS:
                combined_records[fld] = EvidenceRecord(
                    field=fld,
                    value=None,
                    status=aggregate_status,
                    source_url=first_source_url,
                    observed_at=effective_time,
                    method=EvidenceMethod.DOM,
                    confidence=self.confidence,
                )
        elif first_source_url:
            for fld in SUPPORTED_STORE_FIELDS:
                if not combined_records[fld].source_url:
                    combined_records[fld].source_url = first_source_url

        if earliest_time is not None:
            for fld in SUPPORTED_STORE_FIELDS:
                combined_records[fld].observed_at = earliest_time

        return ExtractedStoreDetails(records=combined_records)

    def _extract_store_name(
        self,
        soup: BeautifulSoup,
        source_url: str = "",
        json_ld_blocks: Sequence[Any] | None = None,
        *,
        _dom_index: Any = None,
    ) -> tuple[str | None, EvidenceMethod, float]:
        """Extract public store name using hierarchy: JSON-LD -> Meta -> Header/Logo -> Title."""
        # 1. JSON-LD Organization / WebSite
        json_name = self._extract_json_ld_name(
            soup, source_url=source_url, json_ld_blocks=json_ld_blocks
        )
        if json_name:
            return json_name, EvidenceMethod.JSON_LD, 0.95

        # 2. Meta tags: og:site_name, application-name
        meta_name = self._extract_meta_name(soup, _dom_index=_dom_index)
        if meta_name:
            return meta_name, EvidenceMethod.META, 0.90

        # 3. Header / Logo text
        header_name = self._extract_header_logo_name(soup, _dom_index=_dom_index)
        if header_name:
            return header_name, EvidenceMethod.DOM, 0.85

        # 4. <title> tag
        title_name = self._extract_title_name(soup, _dom_index=_dom_index)
        if title_name:
            return title_name, EvidenceMethod.DOM, 0.80

        return None, EvidenceMethod.DOM, self.confidence

    def _extract_json_ld_name(
        self,
        soup: BeautifulSoup,
        source_url: str = "",
        json_ld_blocks: Sequence[Any] | None = None,
    ) -> str | None:
        """Inspect JSON-LD scripts for Organization, Store, LocalBusiness, or WebSite name."""
        blocks = (
            json_ld_blocks
            if json_ld_blocks is not None
            else parse_json_ld_blocks(
                soup,
                stage="store_json_ld",
                source_url=source_url,
                parse_errors_out=self.last_parse_errors,
            )
        )
        for data in blocks:
            candidates = self._find_name_in_json(data)
            if candidates:
                return candidates[0]
        return None

    def _find_name_in_json(self, data: Any) -> list[str]:
        names: list[str] = []
        if isinstance(data, list):
            for item in data:
                names.extend(self._find_name_in_json(item))
        elif isinstance(data, dict):
            if "@graph" in data:
                names.extend(self._find_name_in_json(data["@graph"]))

            raw_type = data.get("@type", "")
            type_list = raw_type if isinstance(raw_type, list) else [raw_type]
            norm_types = {str(t).lower().replace("https://schema.org/", "").replace("http://schema.org/", "") for t in type_list}

            target_types = {
                "organization",
                "store",
                "onlinestore",
                "localbusiness",
                "website",
                "brand",
                *SCHEMA_TYPE_TO_CATEGORY.keys(),
            }
            if norm_types.intersection(target_types):
                name_val = data.get("name") or data.get("legalName")
                if isinstance(name_val, str) and name_val.strip():
                    clean_name = self._clean_whitespace(name_val)
                    if clean_name and not self._is_generic_noise(clean_name):
                        names.append(clean_name)
        return names

    def _extract_meta_name(
        self,
        soup: BeautifulSoup,
        *,
        _dom_index: Any = None,
    ) -> str | None:
        """Inspect meta tags for og:site_name or application-name."""
        if _dom_index is not None:
            for meta in _dom_index.meta_tags:
                prop = meta.attrs.get("property")
                if isinstance(prop, str) and prop.lower() == "og:site_name" and meta.get("content"):
                    val = self._clean_whitespace(meta["content"])
                    if val and not self._is_generic_noise(val):
                        return val
            for meta in _dom_index.meta_tags:
                name_attr = meta.attrs.get("name")
                if isinstance(name_attr, str) and name_attr.lower() == "application-name" and meta.get("content"):
                    val = self._clean_whitespace(meta["content"])
                    if val and not self._is_generic_noise(val):
                        return val
            return None

        # 1. og:site_name
        og_tag = soup.find(
            "meta",
            property=lambda p: p and p.lower() == "og:site_name",
        )
        if og_tag and og_tag.get("content"):
            val = self._clean_whitespace(og_tag["content"])
            if val and not self._is_generic_noise(val):
                return val

        # 2. application-name
        app_tag = soup.find(
            "meta",
            attrs={"name": lambda n: n and n.lower() == "application-name"},
        )
        if app_tag and app_tag.get("content"):
            val = self._clean_whitespace(app_tag["content"])
            if val and not self._is_generic_noise(val):
                return val

        return None

    def _extract_header_logo_name(
        self,
        soup: BeautifulSoup,
        *,
        _dom_index: Any = None,
    ) -> str | None:
        """Extract brand text from header/navbar or logo img alt."""
        header = (
            _dom_index.header_or_nav
            if _dom_index is not None
            else soup.find(["header", "nav"])
        ) or soup

        # 1. Look for logo/brand text elements
        for sel in _LOGO_SELECTORS_COMPILED:
            for el in sel.select(header):
                text = self._clean_whitespace(el.get_text())
                if text and not self._is_generic_noise(text):
                    return text

        # 2. Look for logo img alt
        logo_img = _LOGO_IMG_COMPILED.select_one(header)
        if logo_img and logo_img.get("alt"):
            alt_text = self._clean_whitespace(logo_img["alt"])
            # Strip trailing/leading 'logo' (e.g. 'Acme Store Logo' -> 'Acme Store')
            cleaned_alt = re.sub(r"(?i)\s*logo$", "", alt_text).strip()
            if cleaned_alt and not self._is_generic_noise(cleaned_alt):
                return cleaned_alt

        return None

    def _extract_title_name(
        self,
        soup: BeautifulSoup,
        *,
        _dom_index: Any = None,
    ) -> str | None:
        """Extract store name from <title> tag by removing slogans and page qualifiers."""
        title_tag = _dom_index.title_tag if _dom_index is not None else soup.find("title")
        if not title_tag:
            return None

        raw_title = self._clean_whitespace(title_tag.get_text())
        if not raw_title:
            return None

        # Split on common title separators: |, —, –, -, •
        parts = re.split(r"\s*[|—–•]\s*", raw_title)
        if len(parts) > 1:
            for part in parts:
                p_clean = part.strip()
                if p_clean and not self._is_generic_noise(p_clean):
                    return p_clean

        # Hyphen split if meaningful
        hyphen_parts = re.split(r"\s+-\s+", raw_title)
        if len(hyphen_parts) > 1:
            for part in hyphen_parts:
                p_clean = part.strip()
                if p_clean and not self._is_generic_noise(p_clean):
                    return p_clean

        if not self._is_generic_noise(raw_title):
            return raw_title

        return None

    def _extract_about_text(
        self,
        soup: BeautifulSoup,
        page_type: str | None = None,
        *,
        _dom_index: Any = None,
    ) -> tuple[str | None, EvidenceMethod, float]:
        """Extract public About/Contact text from dedicated pages or sections."""
        is_about_page = bool(page_type and page_type.lower() in ("about", "contact"))

        # 1. Prioritize About-specific selectors
        if _dom_index is not None:
            about_buckets = _dom_index.about_buckets
            for key in (
                "cls_about_us",
                "id_about_us",
                "cls_our_story",
                "id_our_story",
                "cls_about_content",
                "cls_about_text",
                "cls_about_section",
            ):
                bucket = about_buckets.get(key)
                if bucket:
                    text = self._extract_clean_element_text(bucket[0])
                    if text and len(text) > 15:
                        return text, EvidenceMethod.DOM, 0.95
        else:
            about_selectors = (
                '[class*="about-us"]',
                '[id*="about-us"]',
                '[class*="our-story"]',
                '[id*="our-story"]',
                '[class*="about-content"]',
                '[class*="about_text"]',
                '[class*="about-section"]',
            )
            for sel in about_selectors:
                el = soup.select_one(sel)
                if el:
                    text = self._extract_clean_element_text(el)
                    if text and len(text) > 15:
                        return text, EvidenceMethod.DOM, 0.95

        # 2. If on an About or Contact page, inspect main/article
        if is_about_page:
            container = (
                (_dom_index.main_or_article or _dom_index.role_main)
                if _dom_index is not None
                else (soup.find(["main", "article"]) or soup.find(attrs={"role": "main"}))
            )
            if container:
                text = self._extract_clean_element_text(container)
                if text and len(text) > 20:
                    return text, EvidenceMethod.DOM, 0.90

        # 3. Fallback to Contact section selectors
        if _dom_index is not None:
            about_buckets = _dom_index.about_buckets
            for key in ("cls_contact_info", "cls_contact_us", "cls_contact_details"):
                bucket = about_buckets.get(key)
                if bucket:
                    text = self._extract_clean_element_text(bucket[0])
                    if text and len(text) > 15:
                        return text, EvidenceMethod.DOM, 0.80
        else:
            contact_selectors = (
                '[class*="contact-info"]',
                '[class*="contact-us"]',
                '[class*="contact-details"]',
            )
            for sel in contact_selectors:
                el = soup.select_one(sel)
                if el:
                    text = self._extract_clean_element_text(el)
                    if text and len(text) > 15:
                        return text, EvidenceMethod.DOM, 0.80

        return None, EvidenceMethod.DOM, self.confidence

    def _extract_clean_element_text(self, el: Tag) -> str:
        """Isolate readable text without mutating DOM, skipping scripts, forms, and nav."""
        raw = extract_text_excluding_tags(el, exclude_tags=_EXCLUDED_ABOUT_TAGS)
        cleaned = self._clean_whitespace(raw)
        # Cap text length to prevent excessively large blobs
        if len(cleaned) > 1000:
            cleaned = cleaned[:997].rsplit(" ", 1)[0] + "..."
        return cleaned

    def _aggregate_store_field(
        self,
        field_name: str,
        candidates: Sequence[EvidenceRecord],
        fallback_url: str,
        effective_time: datetime,
    ) -> EvidenceRecord:
        """Aggregate country_code or category conservatively across accessible pages."""
        found = [c for c in candidates if c.status == EvidenceStatus.FOUND and c.value]
        unverified = [c for c in candidates if c.status == EvidenceStatus.UNVERIFIED]

        if found:
            distinct_values = {str(c.value).strip() for c in found}
            if len(distinct_values) > 1:
                if field_name == "country_code":
                    # Never silently resolve conflicting operating-country claims across pages
                    return EvidenceRecord(
                        field=field_name,
                        value=None,
                        status=EvidenceStatus.UNVERIFIED,
                        source_url=found[0].source_url or fallback_url,
                        observed_at=effective_time,
                        method=found[0].method,
                        confidence=0.50,
                    )
                # For category, allow store-level JSON-LD/META (>= 0.90) to supersede
                # lower-confidence product-level fallback, else stay UNVERIFIED.
                max_conf = max(c.confidence for c in found)
                top = [c for c in found if c.confidence == max_conf]
                top_values = {str(c.value).strip() for c in top}
                if len(top_values) == 1 and max_conf >= 0.90:
                    best = top[0]
                    return best
                return EvidenceRecord(
                    field=field_name,
                    value=None,
                    status=EvidenceStatus.UNVERIFIED,
                    source_url=found[0].source_url or fallback_url,
                    observed_at=effective_time,
                    method=found[0].method,
                    confidence=0.50,
                )

            if field_name == "country_code" and unverified:
                # Preserve unresolved explicit page conflicts (confidence >= 0.50: JSON-LD/META/DOM
                # UNVERIFIED) and never let a URL-only FOUND country override an explicit conflict.
                # Low-confidence weak clues (< 0.50, e.g. single-country currency hints) do NOT
                # override a confirmed FOUND country from another page.
                significant_uv = [u for u in unverified if u.confidence >= 0.50]
                explicit_uv = [u for u in significant_uv if u.method != EvidenceMethod.URL]
                has_explicit_found = any(c.method != EvidenceMethod.URL for c in found)
                if explicit_uv or (significant_uv and not has_explicit_found):
                    conflict_uv = explicit_uv[0] if explicit_uv else significant_uv[0]
                    return EvidenceRecord(
                        field=field_name,
                        value=None,
                        status=EvidenceStatus.UNVERIFIED,
                        source_url=conflict_uv.source_url or fallback_url,
                        observed_at=effective_time,
                        method=conflict_uv.method,
                        confidence=0.50,
                    )

            best = max(found, key=lambda c: c.confidence)
            return best

        if unverified:
            best_uv = max(unverified, key=lambda u: u.confidence)
            return EvidenceRecord(
                field=field_name,
                value=None,
                status=EvidenceStatus.UNVERIFIED,
                source_url=best_uv.source_url or fallback_url,
                observed_at=effective_time,
                method=best_uv.method,
                confidence=best_uv.confidence,
            )

        return EvidenceRecord(
            field=field_name,
            value=None,
            status=EvidenceStatus.NOT_OBSERVED,
            source_url=(candidates[0].source_url if candidates else "") or fallback_url,
            observed_at=effective_time,
            method=EvidenceMethod.DOM,
            confidence=self.confidence,
        )

    def _extract_country(
        self,
        soup: BeautifulSoup,
        source_url: str = "",
        json_ld_blocks: Sequence[Any] | None = None,
        *,
        _dom_index: Any = None,
    ) -> tuple[str | None, EvidenceStatus, EvidenceMethod, float]:
        """Extract unambiguous ISO 3166-1 alpha-2 country code from verifiable evidence.

        Confidence hierarchy: JSON-LD (0.95) > META (0.90) > DOM address (0.85) > ccTLD (0.70).
        Conflicts between explicit page signals or between explicit signals and non-ambiguous
        ccTLDs are preserved as UNVERIFIED rather than silently selecting one country.
        Ambiguous domain-hack ccTLDs (.it, .be, .at, .es, .no, .se) remain UNVERIFIED unless
        corroborated by page-level evidence.
        """
        signals: list[tuple[str, EvidenceMethod, float]] = []
        had_unverified_explicit = False
        unverified_method = EvidenceMethod.DOM

        # 1. JSON-LD merchant/store PostalAddress.addressCountry
        json_countries, json_ambiguous = self._extract_json_ld_countries(
            soup, json_ld_blocks=json_ld_blocks
        )
        if len(json_countries) > 1 or (json_ambiguous and not json_countries):
            return None, EvidenceStatus.UNVERIFIED, EvidenceMethod.JSON_LD, 0.50
        if len(json_countries) == 1:
            signals.append((next(iter(json_countries)), EvidenceMethod.JSON_LD, 0.95))

        # 2. Geo / Business Country Meta Tags
        meta_country, meta_ambiguous, meta_conflict = self._extract_meta_country(
            soup, _dom_index=_dom_index
        )
        if meta_conflict:
            return None, EvidenceStatus.UNVERIFIED, EvidenceMethod.META, 0.50
        if meta_ambiguous and not meta_country:
            had_unverified_explicit = True
            unverified_method = EvidenceMethod.META
        elif meta_country:
            signals.append((meta_country, EvidenceMethod.META, 0.90))

        # 3. Explicit <address> / footer contact address text (stronger than URL/ccTLD)
        dom_countries = self._extract_dom_address_countries(soup, _dom_index=_dom_index)
        if len(dom_countries) > 1:
            return None, EvidenceStatus.UNVERIFIED, EvidenceMethod.DOM, 0.50
        if len(dom_countries) == 1:
            signals.append((next(iter(dom_countries)), EvidenceMethod.DOM, 0.85))

        # 4. ccTLD fallback / cross-check
        cctld_country, cctld_is_ambiguous = self._extract_cctld_country(source_url)
        if cctld_country and not cctld_is_ambiguous:
            signals.append((cctld_country, EvidenceMethod.URL, 0.70))

        # Check all non-ambiguous signals for consistency
        distinct_countries = {iso for iso, _, _ in signals}
        if len(distinct_countries) > 1:
            # Conflict (e.g. JSON-LD says DE while ccTLD says GB, or JSON-LD vs DOM)
            best_method = max(signals, key=lambda s: s[2])[1]
            return None, EvidenceStatus.UNVERIFIED, best_method, 0.50

        if len(signals) >= 1:
            best_iso, best_method, best_conf = max(signals, key=lambda s: s[2])
            return best_iso, EvidenceStatus.FOUND, best_method, best_conf

        if had_unverified_explicit:
            return None, EvidenceStatus.UNVERIFIED, unverified_method, 0.50

        if cctld_country and cctld_is_ambiguous:
            # Domain-hack ccTLD without corroboration -> UNVERIFIED
            return None, EvidenceStatus.UNVERIFIED, EvidenceMethod.URL, 0.50

        # 5. Structured single-country currency clue (weak clue ONLY -> UNVERIFIED, never FOUND).
        # Language tags (<html lang>, og:locale) are NEVER used to infer operating country.
        currency_clue_method = self._extract_weak_currency_country(
            soup, json_ld_blocks=json_ld_blocks, _dom_index=_dom_index
        )
        if currency_clue_method is not None:
            return None, EvidenceStatus.UNVERIFIED, currency_clue_method, 0.35

        return None, EvidenceStatus.NOT_OBSERVED, EvidenceMethod.DOM, self.confidence

    def _extract_json_ld_countries(
        self,
        soup: BeautifulSoup,
        json_ld_blocks: Sequence[Any] | None = None,
    ) -> tuple[set[str], bool]:
        countries: set[str] = set()
        ambiguous = False
        blocks = json_ld_blocks if json_ld_blocks is not None else parse_json_ld_blocks(soup)
        for data in blocks:
            found_raw = self._collect_address_countries(data)
            for raw in found_raw:
                iso = self._normalize_country_to_iso2(raw)
                if iso:
                    countries.add(iso)
                else:
                    ambiguous = True
        return countries, ambiguous

    def _collect_address_countries(self, data: Any) -> list[str]:
        raw_values: list[str] = []
        if isinstance(data, list):
            for item in data:
                raw_values.extend(self._collect_address_countries(item))
        elif isinstance(data, dict):
            if "@graph" in data:
                raw_values.extend(self._collect_address_countries(data["@graph"]))

            raw_type = data.get("@type", "")
            type_list = raw_type if isinstance(raw_type, list) else [raw_type]
            norm_types = {
                str(t).strip().lower().replace("https://schema.org/", "").replace("http://schema.org/", "")
                for t in type_list
                if t
            }

            # Do NOT recurse into Product / ProductGroup / Brand / Offer objects so product
            # manufacturer or brand addresses never leak into the store's operating country.
            product_or_brand_types = {"product", "productgroup", "brand", "offer", "aggregateoffer"}
            if norm_types and norm_types.intersection(product_or_brand_types):
                return raw_values

            if "addressCountry" in data:
                ac = data["addressCountry"]
                if isinstance(ac, dict):
                    val = ac.get("name") or ac.get("identifier")
                    if isinstance(val, str) and val.strip():
                        raw_values.append(val.strip())
                elif isinstance(ac, str) and ac.strip():
                    raw_values.append(ac.strip())

            for nested_key in ("address", "location", "headquarters", "publisher"):
                if nested_key in data and isinstance(data[nested_key], (dict, list)):
                    raw_values.extend(self._collect_address_countries(data[nested_key]))
        return raw_values

    def _extract_meta_country(
        self,
        soup: BeautifulSoup,
        *,
        _dom_index: Any = None,
    ) -> tuple[str | None, bool, bool]:
        """Extract country from all matching geo/business meta tags without hiding conflicts.

        Returns:
            (iso2_country_or_None, had_unparseable_token, had_conflicting_countries)
        """
        meta_specs = (
            ("name", "geo.country"),
            ("property", "og:country-name"),
            ("property", "business:contact_data:country_name"),
            ("name", "geo.region"),
        )
        countries: set[str] = set()
        ambiguous = False
        for attr_key, attr_val in meta_specs:
            if _dom_index is not None:
                tags = [
                    m
                    for m in _dom_index.meta_tags
                    if isinstance(m.attrs.get(attr_key), str)
                    and m.attrs[attr_key].strip().lower() == attr_val
                ]
            else:
                tags = soup.find_all(
                    "meta",
                    attrs={attr_key: lambda v, target=attr_val: v and v.strip().lower() == target},
                )
            for tag in tags:
                content = tag.get("content")
                if not content:
                    continue
                raw = str(content).strip()
                if not raw:
                    continue
                if attr_val == "geo.region" and "-" in raw:
                    raw = raw.split("-", 1)[0].strip()
                iso = self._normalize_country_to_iso2(raw)
                if iso:
                    countries.add(iso)
                else:
                    ambiguous = True

        if len(countries) > 1:
            return None, True, True
        if len(countries) == 1:
            return next(iter(countries)), ambiguous, False
        if ambiguous:
            return None, True, False
        return None, False, False

    def _extract_dom_address_countries(
        self,
        soup: BeautifulSoup,
        *,
        _dom_index: Any = None,
    ) -> set[str]:
        countries: set[str] = set()
        # Inspect all explicit address, footer, and contact/location containers so an
        # <address> tag lacking country text never masks country evidence in footer/contact.
        seen_ids: set[int] = set()
        containers: list[Any] = []
        raw_iter = (
            (*_dom_index.address_tags, *_dom_index.location_footer_tags)
            if _dom_index is not None
            else (
                *soup.find_all("address"),
                *soup.select(
                    'footer, [class*="contact-info"], [class*="store-address"], [class*="company-address"]'
                ),
            )
        )
        for el in raw_iter:
            el_id = id(el)
            if el_id not in seen_ids:
                seen_ids.add(el_id)
                containers.append(el)

        for el in containers:
            text = self._clean_whitespace(el.get_text(" ", strip=True))
            if not text:
                continue
            for pattern, iso in _DOM_COUNTRY_NAME_PATTERNS:
                if pattern.search(text):
                    countries.add(iso)

            # Explicit uppercase postal country abbreviations (USA, UK, U.S.A., U.K., UAE)
            # matched case-sensitively after address separators or explicit location phrases
            # so lowercase words never match falsely.
            for upper_pat, iso in _DOM_UPPER_COUNTRY_PATTERNS:
                if upper_pat.search(text):
                    countries.add(iso)
        return countries

    def _extract_weak_currency_country(
        self,
        soup: BeautifulSoup,
        json_ld_blocks: Sequence[Any] | None = None,
        *,
        _dom_index: Any = None,
    ) -> EvidenceMethod | None:
        """Detect structured single-country currency metadata as a weak UNVERIFIED clue.

        Returns the EvidenceMethod (META or JSON_LD) when an unambiguous single-country
        currency (e.g., INR, JPY, GBP) is present in structured metadata, or None.
        Never reads language tags or body prose; multi-country currencies (USD, EUR) return None.
        """
        # 1. Explicit HTML currency meta tags
        meta_tags = _dom_index.meta_tags if _dom_index is not None else soup.find_all("meta")
        for tag in meta_tags:
            itemprop = str(tag.get("itemprop") or "").strip().lower()
            prop = str(tag.get("property") or "").strip().lower()
            name = str(tag.get("name") or "").strip().lower()
            if itemprop == "pricecurrency" or prop in ("og:price:currency", "product:price:currency") or name == "currency":
                curr = str(tag.get("content") or "").strip().upper()
                if curr in SINGLE_COUNTRY_CURRENCY_CLUES:
                    return EvidenceMethod.META

        # 2. JSON-LD Offer.priceCurrency
        blocks = json_ld_blocks if json_ld_blocks is not None else parse_json_ld_blocks(soup)
        for data in blocks:
            if self._json_has_single_country_currency(data):
                return EvidenceMethod.JSON_LD

        return None

    def _json_has_single_country_currency(self, data: Any) -> bool:
        if isinstance(data, list):
            return any(self._json_has_single_country_currency(item) for item in data)
        if isinstance(data, dict):
            curr = data.get("priceCurrency")
            if isinstance(curr, str) and curr.strip().upper() in SINGLE_COUNTRY_CURRENCY_CLUES:
                return True
            return any(self._json_has_single_country_currency(v) for v in data.values())
        return False

    def _extract_cctld_country(self, source_url: str) -> tuple[str | None, bool]:
        """Return (iso2_code_or_None, is_ambiguous_domain_hack_cctld)."""
        if not source_url:
            return None, False
        host = (urlparse(source_url).hostname or "").lower().rstrip(".")
        if not host or "." not in host:
            return None, False
        for suffix, iso in CCTLD_TO_ISO2:
            if host.endswith(suffix):
                return iso, False
        for suffix, iso in AMBIGUOUS_CCTLD_TO_ISO2.items():
            if host.endswith(suffix):
                return iso, True
        return None, False

    def _normalize_country_to_iso2(self, raw: str | None) -> str | None:
        if not raw or not isinstance(raw, str):
            return None
        cleaned = re.sub(r"\s+", " ", raw).strip().upper()
        if not cleaned:
            return None
        if cleaned == "UK":
            return "GB"
        if len(cleaned) == 2 and cleaned in VALID_ISO2_CODES:
            return cleaned
        return COUNTRY_NAME_TO_ISO2.get(cleaned)

    def _extract_category(
        self,
        soup: BeautifulSoup,
        store_name: str | None = None,
        about_text: str | None = None,
        json_ld_blocks: Sequence[Any] | None = None,
        *,
        _dom_index: Any = None,
    ) -> tuple[str | None, EvidenceStatus, EvidenceMethod, float]:
        """Extract store category from structured, visible category, and title/description evidence.

        Never infers category from store_name alone. Weak or uncorroborated clues stay UNVERIFIED.
        """
        # 1. JSON-LD Store/Organization @type subtypes and explicit store category/industry
        store_cats, product_cats = self._extract_json_ld_categories(
            soup, json_ld_blocks=json_ld_blocks
        )
        if len(store_cats) > 1:
            return None, EvidenceStatus.UNVERIFIED, EvidenceMethod.JSON_LD, 0.50
        if len(store_cats) == 1:
            return next(iter(store_cats)), EvidenceStatus.FOUND, EvidenceMethod.JSON_LD, 0.95

        # 2. Explicit HTML Category Meta Tags
        meta_cat = self._extract_meta_category(soup, _dom_index=_dom_index)
        if meta_cat:
            return meta_cat, EvidenceStatus.FOUND, EvidenceMethod.META, 0.90

        # 3. Consensus from JSON-LD Product.category properties
        if len(product_cats) > 1:
            return None, EvidenceStatus.UNVERIFIED, EvidenceMethod.JSON_LD, 0.50
        if len(product_cats) == 1:
            return next(iter(product_cats)), EvidenceStatus.FOUND, EvidenceMethod.JSON_LD, 0.80

        # 4. Visible DOM category / breadcrumb evidence
        dom_cats = self._extract_visible_dom_categories(soup, _dom_index=_dom_index)
        if len(dom_cats) > 1:
            return None, EvidenceStatus.UNVERIFIED, EvidenceMethod.DOM, 0.50
        if len(dom_cats) == 1:
            return next(iter(dom_cats)), EvidenceStatus.FOUND, EvidenceMethod.DOM, 0.75

        # 5. Title, meta description, and public about-text category evidence (never store_name)
        return self._extract_title_description_category(
            soup,
            store_name=store_name,
            about_text=about_text,
            _dom_index=_dom_index,
        )

    def _extract_visible_dom_categories(
        self,
        soup: BeautifulSoup,
        *,
        _dom_index: Any = None,
    ) -> set[str]:
        """Extract explicit visible store/breadcrumb category labels from DOM."""
        categories: set[str] = set()

        # Explicit DOM category markers
        if _dom_index is not None:
            explicit_lists = (
                _dom_index.category_itemprop_tags,
                _dom_index.category_data_attr_tags,
                _dom_index.category_store_cls_tags,
                _dom_index.category_merchant_cls_tags,
            )
            for tag_list in explicit_lists:
                for el in tag_list:
                    raw = str(el.get("data-store-category") or el.get("content") or el.get_text(" ", strip=True) or "")
                    norm = self._normalize_category_text(raw)
                    if norm:
                        categories.add(norm)
            bc_containers = _dom_index.breadcrumb_tags
        else:
            explicit_selectors = (
                '[itemprop="category"]',
                "[data-store-category]",
                '[class*="store-category"]',
                '[class*="merchant-category"]',
            )
            for sel in explicit_selectors:
                for el in soup.select(sel):
                    raw = str(el.get("data-store-category") or el.get("content") or el.get_text(" ", strip=True) or "")
                    norm = self._normalize_category_text(raw)
                    if norm:
                        categories.add(norm)

            # Structured breadcrumb top-level non-generic segment (e.g. Home > Electronics > Audio)
            bc_containers = soup.select(
                '[itemtype*="BreadcrumbList"], nav[aria-label*="breadcrumb" i], .breadcrumb, .breadcrumbs'
            )

        for bc in bc_containers:
            # Split breadcrumbs cleanly by list items / links / spans / separators
            items = [self._clean_whitespace(el.get_text(" ", strip=True)) for el in _BREADCRUMB_ITEMS_COMPILED.select(bc)]
            if not items:
                raw_text = self._clean_whitespace(bc.get_text(" ", strip=True))
                items = [seg.strip() for seg in re.split(r"\s*[>/|»›]\s*", raw_text) if seg.strip()]

            for seg in items:
                norm = self._normalize_category_text(seg)
                if norm:
                    categories.add(norm)
                    break  # Top-level category in breadcrumb trail is sufficient

        return categories

    def _extract_title_description_category(
        self,
        soup: BeautifulSoup,
        store_name: str | None = None,
        about_text: str | None = None,
        *,
        _dom_index: Any = None,
    ) -> tuple[str | None, EvidenceStatus, EvidenceMethod, float]:
        """Match category clues from title, meta description, and about_text.

        Requires >= 2 independent sources to agree on a single canonical category for FOUND
        (0.70). A single uncorroborated source or conflicting categories stay UNVERIFIED (0.45).
        """
        def strip_store_name(text: str) -> str:
            cleaned = text
            if store_name and len(store_name.strip()) >= 2:
                cleaned = re.sub(re.escape(store_name.strip()), " ", cleaned, flags=re.I)
            return self._clean_whitespace(cleaned)

        def match_categories(text: str) -> set[str]:
            found_cats: set[str] = set()
            if not text:
                return found_cats
            for canonical_cat, kw_patterns in _CATEGORY_KEYWORD_PATTERNS:
                for kw_pat in kw_patterns:
                    if kw_pat.search(text):
                        found_cats.add(canonical_cat)
                        break
            return found_cats

        sources: list[tuple[EvidenceMethod, set[str]]] = []

        # Title text (excluding store_name)
        title_tag = _dom_index.title_tag if _dom_index is not None else soup.find("title")
        if title_tag:
            title_clean = strip_store_name(title_tag.get_text(" ", strip=True))
            title_cats = match_categories(title_clean)
            if title_cats:
                sources.append((EvidenceMethod.DOM, title_cats))

        # Meta description / og:description
        desc_parts: list[str] = []
        meta_tags = _dom_index.meta_tags if _dom_index is not None else soup.find_all("meta")
        for meta in meta_tags:
            m_name = str(meta.get("name") or "").strip().lower()
            m_prop = str(meta.get("property") or "").strip().lower()
            if (m_name == "description" or m_prop == "og:description") and meta.get("content"):
                desc_parts.append(str(meta["content"]))
        if desc_parts:
            desc_clean = strip_store_name(" ".join(desc_parts))
            desc_cats = match_categories(desc_clean)
            if desc_cats:
                sources.append((EvidenceMethod.META, desc_cats))

        # Visible About / hero description text
        if about_text:
            about_clean = strip_store_name(about_text)
            about_cats = match_categories(about_clean)
            if about_cats:
                sources.append((EvidenceMethod.DOM, about_cats))

        if not sources:
            return None, EvidenceStatus.NOT_OBSERVED, EvidenceMethod.DOM, self.confidence

        all_cats = {cat for _, cats in sources for cat in cats}
        if len(all_cats) == 1 and len(sources) >= 2:
            chosen_method = EvidenceMethod.META if any(m == EvidenceMethod.META for m, _ in sources) else EvidenceMethod.DOM
            return next(iter(all_cats)), EvidenceStatus.FOUND, chosen_method, 0.70

        # Weak uncorroborated clue (single source) or conflicting categories -> UNVERIFIED
        first_method = sources[0][0]
        return None, EvidenceStatus.UNVERIFIED, first_method, 0.45

    def _extract_json_ld_categories(
        self,
        soup: BeautifulSoup,
        json_ld_blocks: Sequence[Any] | None = None,
    ) -> tuple[set[str], set[str]]:
        store_cats: set[str] = set()
        product_cats: set[str] = set()
        blocks = json_ld_blocks if json_ld_blocks is not None else parse_json_ld_blocks(soup)
        for data in blocks:
            self._collect_json_ld_categories(data, store_cats, product_cats)
        return store_cats, product_cats

    def _collect_json_ld_categories(
        self,
        data: Any,
        store_cats: set[str],
        product_cats: set[str],
    ) -> None:
        if isinstance(data, list):
            for item in data:
                self._collect_json_ld_categories(item, store_cats, product_cats)
        elif isinstance(data, dict):
            if "@graph" in data:
                self._collect_json_ld_categories(data["@graph"], store_cats, product_cats)

            raw_type = data.get("@type", "")
            type_list = raw_type if isinstance(raw_type, list) else [raw_type]
            norm_types = {
                str(t).strip().lower().replace("https://schema.org/", "").replace("http://schema.org/", "")
                for t in type_list
            }

            for t in norm_types:
                if t in SCHEMA_TYPE_TO_CATEGORY:
                    store_cats.add(SCHEMA_TYPE_TO_CATEGORY[t])

            store_entity_types = {"organization", "store", "onlinestore", "localbusiness", "website", "brand"}
            if norm_types.intersection(store_entity_types) or norm_types.intersection(SCHEMA_TYPE_TO_CATEGORY):
                raw_cat = data.get("category") or data.get("industry")
                if isinstance(raw_cat, str):
                    norm = self._normalize_category_text(raw_cat)
                    if norm:
                        store_cats.add(norm)

            if "product" in norm_types or "productgroup" in norm_types:
                raw_pcat = data.get("category")
                if isinstance(raw_pcat, str):
                    norm = self._normalize_category_text(raw_pcat)
                    if norm:
                        product_cats.add(norm)

    def _extract_meta_category(
        self,
        soup: BeautifulSoup,
        *,
        _dom_index: Any = None,
    ) -> str | None:
        meta_specs = (
            ("name", "category"),
            ("property", "og:category"),
            ("name", "store:category"),
        )
        for attr_key, attr_val in meta_specs:
            if _dom_index is not None:
                tag = next(
                    (
                        m
                        for m in _dom_index.meta_tags
                        if isinstance(m.attrs.get(attr_key), str)
                        and m.attrs[attr_key].strip().lower() == attr_val
                    ),
                    None,
                )
            else:
                tag = soup.find(
                    "meta",
                    attrs={attr_key: lambda v, target=attr_val: v and v.strip().lower() == target},
                )
            if tag and tag.get("content"):
                norm = self._normalize_category_text(str(tag["content"]))
                if norm:
                    return norm
        return None

    def _normalize_category_text(self, raw: str | None) -> str | None:
        if not raw or not isinstance(raw, str):
            return None
        # For hierarchical paths like "Apparel & Accessories > Knitwear", take top-level category
        top_segment = re.split(r"\s*[>/|]\s*", raw.strip())[0]
        cleaned = re.sub(r"\s+", " ", top_segment).strip().lower()
        if not cleaned or len(cleaned) < 2 or cleaned in GENERIC_CATEGORY_NOISE:
            return None
        return cleaned

    def _clean_whitespace(self, text: str | None) -> str:
        if not text:
            return ""
        return re.sub(r"\s+", " ", text).strip()

    def _is_generic_noise(self, text: str) -> bool:
        lower = text.lower().strip()
        if not lower:
            return True
        for noise in GENERIC_TITLE_NOISE:
            if lower == noise or lower.startswith(noise):
                return True
        return False

    def _build_empty_result(
        self,
        source_url: str,
        observed_at: datetime,
        status: EvidenceStatus = EvidenceStatus.NOT_OBSERVED,
    ) -> ExtractedStoreDetails:
        records: dict[str, EvidenceRecord] = {}
        for fld in SUPPORTED_STORE_FIELDS:
            records[fld] = EvidenceRecord(
                field=fld,
                value=None,
                status=status,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=self.confidence,
            )
        return ExtractedStoreDetails(records=records)


def extract_store_details(
    html: str,
    source_url: str = "",
    observed_at: datetime | None = None,
    page_type: str | None = None,
    confidence: float = 0.85,
) -> ExtractedStoreDetails:
    """Convenience helper to extract store details from HTML."""
    extractor = StoreExtractor(confidence=confidence)
    return extractor.extract_from_html(
        html=html,
        source_url=source_url,
        observed_at=observed_at,
        page_type=page_type,
    )
