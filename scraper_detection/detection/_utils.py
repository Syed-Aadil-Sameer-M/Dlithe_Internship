"""Shared internal helpers for deterministic technology detectors."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup

_NON_JS_SCRIPT_TYPES: frozenset[str] = frozenset(
    {
        "application/json",
        "application/ld+json",
        "text/x-magento-init",
        "text/template",
        "text/html",
        "text/plain",
        "importmap",
        "speculationrules",
    }
)

_DISABLED_ATTR_VALUES: frozenset[str] = frozenset(
    {"false", "0", "off", "no", "disabled"}
)

_BLOCK_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_LINE_COMMENT_RE = re.compile(r"(?:^|[ \t;])//[^\n]*", flags=re.MULTILINE)


def extract_url_match_target(raw_url: str) -> str:
    """Extract normalized host + path (without query string or fragment) from a URL."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return ""
    if "://" in cleaned or cleaned.startswith("//"):
        parsed = urlparse(cleaned if "://" in cleaned else f"https:{cleaned}")
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""
        return f"{host}{path}"
    # Relative path without scheme/host: strip query string and fragment
    no_frag = cleaned.split("#", 1)[0]
    no_query = no_frag.split("?", 1)[0]
    return no_query


def extract_inline_js_text(soup: BeautifulSoup) -> str:
    """Collect JavaScript code from inline <script> tags, excluding JSON/templates and comments."""
    chunks: list[str] = []
    for tag in soup.find_all("script"):
        if tag.get("src"):
            continue
        script_type = str(tag.get("type") or "").strip().lower()
        if script_type in _NON_JS_SCRIPT_TYPES:
            continue
        raw = tag.string or tag.get_text()
        if not raw or not raw.strip():
            continue
        stripped = _BLOCK_COMMENT_RE.sub(" ", raw)
        stripped = _LINE_COMMENT_RE.sub("", stripped)
        if stripped.strip():
            chunks.append(stripped)
    return "\n".join(chunks)


def is_disabled_attr_value(value: Any) -> bool:
    """Return True if an HTML attribute value explicitly indicates disabled/false state."""
    if isinstance(value, list):
        joined = " ".join(str(v) for v in value).strip().lower()
    elif value is None:
        joined = ""
    else:
        joined = str(value).strip().lower()
    return joined in _DISABLED_ATTR_VALUES
