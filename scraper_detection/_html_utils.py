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
