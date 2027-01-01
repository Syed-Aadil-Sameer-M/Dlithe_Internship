"""Shared internal helpers for deterministic technology detectors."""

from __future__ import annotations

import re
from typing import Any, Sequence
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


def collect_dom_signals(
    soup: BeautifulSoup,
    *,
    extra_script_urls: Sequence[str] | None = None,
    extra_form_actions: Sequence[str] | None = None,
    attr_prefixes: tuple[str, ...] = (),
) -> tuple[list[str], list[str], str, list[str], list[str]]:
    """Collect script URLs, form actions, inline JS, class/id descriptors, and data attrs in 1 DOM pass."""
    script_srcs: list[str] = []
    form_actions: list[str] = []
    inline_chunks: list[str] = []
    dom_elements: list[str] = []
    dom_attrs: list[str] = []

    for tag in soup.find_all(True):
        tag_name = tag.name
        if tag_name == "script":
            src_attr = tag.get("src")
            if src_attr:
                stripped_src = str(src_attr).strip()
                if stripped_src:
                    script_srcs.append(stripped_src)
            else:
                script_type = str(tag.get("type") or "").strip().lower()
                if script_type not in _NON_JS_SCRIPT_TYPES:
                    raw_js = tag.string or tag.get_text()
                    if raw_js and raw_js.strip():
                        stripped_js = _BLOCK_COMMENT_RE.sub(" ", raw_js)
                        stripped_js = _LINE_COMMENT_RE.sub("", stripped_js)
                        if stripped_js.strip():
                            inline_chunks.append(stripped_js)
        elif tag_name == "form":
            action_attr = tag.get("action")
            if action_attr:
                stripped_action = str(action_attr).strip()
                if stripped_action:
                    form_actions.append(stripped_action)

        el_id = tag.get("id", "")
        el_cls = tag.get("class")
        if el_cls or el_id:
            cls_str = " ".join(el_cls) if isinstance(el_cls, list) else str(el_cls or "")
            dom_elements.append(f"id={el_id} class={cls_str}")

        if attr_prefixes:
            for attr, attr_val in tag.attrs.items():
                if attr.startswith(attr_prefixes) and not is_disabled_attr_value(attr_val):
                    dom_attrs.append(f"{attr}={attr_val}")

    if extra_script_urls:
        script_srcs.extend(s.strip() for s in extra_script_urls if s and s.strip())
    if extra_form_actions:
        form_actions.extend(a.strip() for a in extra_form_actions if a and a.strip())

    return script_srcs, form_actions, "\n".join(inline_chunks), dom_elements, dom_attrs
