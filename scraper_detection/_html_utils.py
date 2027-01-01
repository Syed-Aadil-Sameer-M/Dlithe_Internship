"""Shared internal HTML, JSON-LD, regex, and CrawlRecord utilities for D3 modules."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag
from bs4.element import Comment, Declaration, Doctype, NavigableString, ProcessingInstruction

from scraper_detection.schemas.evidence import parse_http_url

_SKIP_COMMENT_TYPES = (Comment, ProcessingInstruction, Declaration, Doctype)

DEFAULT_NON_VISIBLE_TAGS: frozenset[str] = frozenset(
    {"script", "style", "noscript", "template", "svg"}
)

BLOCK_SEPARATOR_TAGS: frozenset[str] = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "button",
        "dd",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "option",
        "p",
        "pre",
        "section",
        "select",
        "table",
        "tbody",
        "td",
        "textarea",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    }
)


@lru_cache(maxsize=512)
def compile_regex_ci(pattern: str) -> re.Pattern[str]:
    """Compile and cache a case-insensitive regex pattern."""
    return re.compile(pattern, flags=re.IGNORECASE)


def matches_pattern(text: str, pattern: str, is_regex: bool) -> bool:
    """Match pattern against text deterministically (case-insensitive)."""
    if not text:
        return False
    if is_regex:
        return bool(compile_regex_ci(pattern).search(text))
    return pattern.lower() in text.lower()


def extract_text_excluding_tags(
    root: Tag,
    *,
    exclude_tags: frozenset[str] = DEFAULT_NON_VISIBLE_TAGS,
    exclude_element_ids: frozenset[int] = frozenset(),
    block_tags: frozenset[str] = frozenset(),
) -> str:
    """Extract text from a BeautifulSoup Tag without mutating the DOM tree."""
    chunks: list[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, Tag):
            if id(node) in exclude_element_ids:
                return
            tag_name = (node.name or "").lower()
            if tag_name in exclude_tags:
                return
            is_block = tag_name in block_tags
            if is_block and chunks and chunks[-1] != "\n":
                chunks.append("\n")
            for child in node.children:
                _walk(child)
            if is_block and chunks and chunks[-1] != "\n":
                chunks.append("\n")
        elif isinstance(node, NavigableString) and not isinstance(node, _SKIP_COMMENT_TYPES):
            text = str(node)
            if text:
                chunks.append(text)

    _walk(root)

    if not block_tags:
        return " ".join(chunks)

    # Join inline chunks with spaces while preserving explicit block newlines
    lines: list[str] = []
    current_parts: list[str] = []
    for chunk in chunks:
        if chunk == "\n":
            if current_parts:
                line = " ".join(current_parts).strip()
                if line:
                    lines.append(line)
                current_parts.clear()
        else:
            stripped = chunk.strip()
            if stripped:
                current_parts.append(stripped)
    if current_parts:
        line = " ".join(current_parts).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def parse_json_ld_blocks(
    soup: BeautifulSoup,
    *,
    stage: str = "",
    source_url: str = "",
    parse_errors_out: list[dict[str, str]] | None = None,
) -> list[Any]:
    """Parse all application/ld+json script blocks in a soup tree once."""
    blocks: list[Any] = []
    scripts = soup.find_all(
        "script",
        type=lambda t: t and "application/ld+json" in t.lower(),
    )
    for script in scripts:
        content = script.string or script.get_text()
        if not content or not content.strip():
            continue
        try:
            blocks.append(json.loads(content))
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            if parse_errors_out is not None:
                parse_errors_out.append(
                    {"stage": stage, "source_url": source_url, "error": str(exc)}
                )
    return blocks


from dataclasses import dataclass, field as _dc_field
from bs4 import Tag as _Bs4Tag

_PRODUCT_CARD_CLASS_SUBSTRINGS: tuple[str, ...] = (
    "product-card",
    "product-item",
    "product_card",
    "product_item",
    "productCard",
    "productItem",
    "product-grid-item",
    "grid-product",
    "product-box",
    "product-tile",
    "product-teaser",
    "product-entry",
    "woocommerce-loop-product",
    "card-product",
)

_POPUP_CLASS_ID_TOKENS: tuple[str, ...] = ("popup", "promo", "announcement")
_DETAIL_INDICATOR_TOKENS: tuple[str, ...] = (
    "product-single",
    "product-detail",
    "product-main",
)
_DETAIL_ALT_CONTAINER_TOKENS: tuple[str, ...] = (
    "product-single",
    "product-main",
    "product-info-main",
    "type-product",
)


@dataclass
class PageDOMIndex:
    """Single-pass per-page index over a BeautifulSoup tree for DEV3 extractors.

    Read-only consumer contract: indexed tag lists and parsed JSON-LD blocks are
    shared across extractors for a single page and must not be mutated.
    """

    meta_tags: list[_Bs4Tag] = _dc_field(default_factory=list)
    title_tag: _Bs4Tag | None = None
    header_or_nav: _Bs4Tag | None = None
    main_or_article: _Bs4Tag | None = None
    main_tag: _Bs4Tag | None = None
    role_main: _Bs4Tag | None = None
    body_tag: _Bs4Tag | None = None
    a_href_tags: list[_Bs4Tag] = _dc_field(default_factory=list)
    mailto_links: list[_Bs4Tag] = _dc_field(default_factory=list)
    tel_links: list[_Bs4Tag] = _dc_field(default_factory=list)
    address_tags: list[_Bs4Tag] = _dc_field(default_factory=list)
    location_footer_tags: list[_Bs4Tag] = _dc_field(default_factory=list)
    popup_banner_tags: list[_Bs4Tag] = _dc_field(default_factory=list)
    category_itemprop_tags: list[_Bs4Tag] = _dc_field(default_factory=list)
    category_data_attr_tags: list[_Bs4Tag] = _dc_field(default_factory=list)
    category_store_cls_tags: list[_Bs4Tag] = _dc_field(default_factory=list)
    category_merchant_cls_tags: list[_Bs4Tag] = _dc_field(default_factory=list)
    breadcrumb_tags: list[_Bs4Tag] = _dc_field(default_factory=list)
    about_buckets: dict[str, list[_Bs4Tag]] = _dc_field(default_factory=dict)
    product_card_candidates: list[_Bs4Tag] = _dc_field(default_factory=list)
    has_explicit_product_container: bool = False
    detail_container_alt: _Bs4Tag | None = None
    contact_email_containers: list[_Bs4Tag] = _dc_field(default_factory=list)
    contact_phone_containers: list[_Bs4Tag] = _dc_field(default_factory=list)
    contact_name_containers: list[_Bs4Tag] = _dc_field(default_factory=list)
    json_ld_blocks: list[Any] = _dc_field(default_factory=list)
    json_ld_errors: list[str] = _dc_field(default_factory=list)


def build_page_dom_index(soup: BeautifulSoup) -> PageDOMIndex:
    """Walk ``soup.descendants`` once in document order to build a PageDOMIndex."""
    idx = PageDOMIndex()
    about_buckets: dict[str, list[_Bs4Tag]] = {
        "cls_about_us": [],
        "id_about_us": [],
        "cls_our_story": [],
        "id_our_story": [],
        "cls_about_content": [],
        "cls_about_text": [],
        "cls_about_section": [],
        "id_about": [],
        "cls_about": [],
        "itemprop_desc": [],
        "cls_contact_info": [],
        "id_contact_info": [],
        "cls_contact_us": [],
        "id_contact_us": [],
        "cls_contact_details": [],
    }
    idx.about_buckets = about_buckets

    for el in soup.descendants:
        if not isinstance(el, _Bs4Tag):
            continue

        name = el.name
        attrs = el.attrs

        if name == "meta":
            idx.meta_tags.append(el)
        elif name == "title":
            if idx.title_tag is None:
                idx.title_tag = el
        elif name == "script":
            t_attr = attrs.get("type")
            if t_attr:
                t_str = t_attr if isinstance(t_attr, str) else " ".join(t_attr)
                if "application/ld+json" in t_str.lower():
                    content = el.string or el.get_text()
                    if content and content.strip():
                        try:
                            idx.json_ld_blocks.append(json.loads(content))
                        except (json.JSONDecodeError, TypeError, ValueError) as exc:
                            idx.json_ld_errors.append(str(exc))
            continue

        if name in ("header", "nav") and idx.header_or_nav is None:
            idx.header_or_nav = el
        if name in ("main", "article") and idx.main_or_article is None:
            idx.main_or_article = el
        if name == "main" and idx.main_tag is None:
            idx.main_tag = el
        if name == "body" and idx.body_tag is None:
            idx.body_tag = el

        role_val = attrs.get("role")
        if role_val == "main" and idx.role_main is None:
            idx.role_main = el

        raw_cls = attrs.get("class")
        if isinstance(raw_cls, list):
            cls_list = raw_cls
            cls_str = " ".join(raw_cls)
        elif isinstance(raw_cls, str):
            cls_str = raw_cls
            cls_list = raw_cls.split()
        else:
            cls_list = ()
            cls_str = ""
        cls_lower = cls_str.lower() if cls_str else ""

        raw_id = attrs.get("id")
        if isinstance(raw_id, list):
            id_str = " ".join(raw_id)
        elif isinstance(raw_id, str):
            id_str = raw_id
        else:
            id_str = ""
        id_lower = id_str.lower() if id_str else ""

        if name == "a" and "href" in attrs and attrs["href"] is not None:
            idx.a_href_tags.append(el)
            href = attrs["href"]
            if isinstance(href, str):
                href_lower = href.lower()
                if href_lower.startswith("mailto:"):
                    idx.mailto_links.append(el)
                elif href_lower.startswith("tel:"):
                    idx.tel_links.append(el)

        if name == "address":
            idx.address_tags.append(el)

        if (
            name == "footer"
            or "contact-info" in cls_str
            or "store-address" in cls_str
            or "company-address" in cls_str
        ):
            idx.location_footer_tags.append(el)

        if (
            name == "dialog"
            or role_val in ("dialog", "alertdialog")
            or attrs.get("aria-modal") == "true"
            or (cls_lower and any(tok in cls_lower for tok in _POPUP_CLASS_ID_TOKENS))
            or (id_lower and any(tok in id_lower for tok in _POPUP_CLASS_ID_TOKENS))
        ):
            idx.popup_banner_tags.append(el)

        itemprop_val = attrs.get("itemprop")
        if itemprop_val == "category":
            idx.category_itemprop_tags.append(el)
        elif itemprop_val == "description":
            about_buckets["itemprop_desc"].append(el)

        if "data-store-category" in attrs:
            idx.category_data_attr_tags.append(el)
        if "store-category" in cls_str:
            idx.category_store_cls_tags.append(el)
        if "merchant-category" in cls_str:
            idx.category_merchant_cls_tags.append(el)

        raw_itemtype = attrs.get("itemtype")
        if isinstance(raw_itemtype, list):
            itemtype_str = " ".join(raw_itemtype)
        elif isinstance(raw_itemtype, str):
            itemtype_str = raw_itemtype
        else:
            itemtype_str = ""
        itemtype_lower = itemtype_str.lower() if itemtype_str else ""

        aria_label = attrs.get("aria-label")
        if (
            "BreadcrumbList" in itemtype_str
            or (name == "nav" and isinstance(aria_label, str) and "breadcrumb" in aria_label.lower())
            or "breadcrumb" in cls_list
            or "breadcrumbs" in cls_list
        ):
            idx.breadcrumb_tags.append(el)

        if cls_str:
            if "about-us" in cls_str:
                about_buckets["cls_about_us"].append(el)
            if "our-story" in cls_str:
                about_buckets["cls_our_story"].append(el)
            if "about-content" in cls_str:
                about_buckets["cls_about_content"].append(el)
            if "about_text" in cls_str:
                about_buckets["cls_about_text"].append(el)
            if "about-section" in cls_str:
                about_buckets["cls_about_section"].append(el)
            if "about" in cls_list:
                about_buckets["cls_about"].append(el)
            if "contact-info" in cls_str:
                about_buckets["cls_contact_info"].append(el)
            if "contact-us" in cls_str:
                about_buckets["cls_contact_us"].append(el)
            if "contact-details" in cls_str:
                about_buckets["cls_contact_details"].append(el)

        if cls_lower and any(
            w in cls_lower
            for w in ("contact", "footer", "support", "help", "phone", "header", "about", "team")
        ):
            if any(w in cls_lower for w in ("contact", "footer", "support", "help")):
                idx.contact_email_containers.append(el)
                idx.contact_phone_containers.append(el)
                idx.contact_name_containers.append(el)
            else:
                if "phone" in cls_lower or "header" in cls_lower:
                    idx.contact_phone_containers.append(el)
                if "about" in cls_lower or "team" in cls_lower:
                    idx.contact_name_containers.append(el)

        if id_str:
            if "about-us" in id_str:
                about_buckets["id_about_us"].append(el)
            if "our-story" in id_str:
                about_buckets["id_our_story"].append(el)
            if id_str == "about":
                about_buckets["id_about"].append(el)
            if "contact-info" in id_str:
                about_buckets["id_contact_info"].append(el)
            if "contact-us" in id_str:
                about_buckets["id_contact_us"].append(el)

        if (
            "schema.org/Product" in itemtype_str
            or (cls_str and any(k in cls_str for k in _PRODUCT_CARD_CLASS_SUBSTRINGS))
            or "data-product-id" in attrs
            or "data-product" in attrs
            or (name in ("article", "li") and "product" in cls_list)
        ):
            idx.product_card_candidates.append(el)

        if not idx.has_explicit_product_container and (
            (cls_lower and any(k in cls_lower for k in _DETAIL_INDICATOR_TOKENS))
            or "schema.org/product" in itemtype_lower
        ):
            idx.has_explicit_product_container = True

        if idx.detail_container_alt is None and cls_lower and any(
            k in cls_lower for k in _DETAIL_ALT_CONTAINER_TOKENS
        ):
            idx.detail_container_alt = el

    return idx


def get_record_field(record: Any, name: str, default: Any = None) -> Any:
    """Safely read an attribute from a CrawlRecord object or dictionary."""
    if record is None:
        return default
    if isinstance(record, dict):
        return record.get(name, default)
    return getattr(record, name, default)


def get_record_url(record: Any, *, prefer_canonical: bool = False) -> str:
    """Extract source_url / canonical_url from a CrawlRecord object or dictionary."""
    first_key, second_key = (
        ("canonical_url", "source_url")
        if prefer_canonical
        else ("source_url", "canonical_url")
    )
    val = get_record_field(record, first_key, "") or get_record_field(record, second_key, "")
    return str(val or "")


def has_accessible_capture(record: Any, *, include_scripts: bool = False) -> bool:
    """Return True if an Accessible record carries usable HTML, visible text, or scripts."""
    html = get_record_field(record, "rendered_html", "")
    vtext = get_record_field(record, "visible_text", "")
    has_html = isinstance(html, str) and bool(html.strip())
    has_text = isinstance(vtext, str) and bool(vtext.strip())
    if has_html or has_text:
        return True
    if include_scripts:
        scripts = get_record_field(record, "script_urls", None)
        if scripts and any(isinstance(s, str) and s.strip() for s in scripts):
            return True
    return False


_UNSAFE_URL_SCHEMES: tuple[str, ...] = (
    "javascript:",
    "data:",
    "vbscript:",
    "mailto:",
    "tel:",
)


def sanitize_http_url(raw_url: Any, source_url: str = "") -> str | None:
    """Resolve and validate an HTTP/HTTPS (or relative when unanchored) URL safely."""
    if not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if not cleaned or cleaned.startswith(("#", "_:")):
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in cleaned):
        return None
    if cleaned.lower().startswith(_UNSAFE_URL_SCHEMES):
        return None

    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None

    if parsed.scheme:
        if parsed.scheme.lower() not in ("http", "https"):
            return None
        validated = parse_http_url(cleaned)
        return validated[0] if validated is not None else None

    if source_url and parse_http_url(source_url) is not None:
        resolved = urljoin(source_url, cleaned)
        validated = parse_http_url(resolved)
        return validated[0] if validated is not None else None

    return cleaned
