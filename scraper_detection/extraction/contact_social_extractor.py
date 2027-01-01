"""Contact and Social Profile Extractor (Developer 3 - Scraping & Detection).

Deterministic extraction of public business contact details (email, phone)
and official social profile links (Instagram, Facebook, YouTube, X/Twitter, LinkedIn)
using BeautifulSoup4, Python re, and urllib.parse.
Strictly adheres to the EvidenceRecord contract and never invents or guesses facts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from scraper_detection._html_utils import (
    BLOCK_SEPARATOR_TAGS,
    DEFAULT_NON_VISIBLE_TAGS,
    extract_text_excluding_tags,
    get_record_field,
    get_record_url,
    parse_json_ld_blocks,
)
from scraper_detection.schemas.evidence import (
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    SocialLinkRecord,
    map_access_state,
    parse_http_url,
    parse_iso_timestamp,
)

SUPPORTED_CONTACT_FIELDS: tuple[str, ...] = (
    "contact_email",
    "contact_name",
    "contact_phone",
)

SOCIAL_PLATFORMS: tuple[str, ...] = (
    "instagram",
    "facebook",
    "youtube",
    "twitter",
    "linkedin",
)

GENERIC_CONTACT_NAME_NOISE: frozenset[str] = frozenset({
    "customer service",
    "customer support",
    "customer care",
    "support team",
    "sales team",
    "technical support",
    "billing support",
    "general inquiries",
    "contact us",
    "help desk",
    "support",
    "sales",
    "info",
    "admin",
    "team",
    "privacy policy",
    "terms of service",
})

# Obvious noise domains and dummy emails to exclude
DISALLOWED_EMAIL_DOMAINS: set[str] = {
    "example.com",
    "example.org",
    "example.net",
    "domain.com",
    "yoursite.com",
    "email.com",
    "test.com",
    "sample.com",
    "dummy.com",
    "myshopify.com",
    "sentry.io",
    "wixpress.com",
    "github.com",
    "schema.org",
    "w3.org",
}

# Image / code asset extensions mistakenly matching email regex (e.g. icon@2x.png)
DISALLOWED_EMAIL_EXTENSIONS: tuple[str, ...] = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".css",
    ".js",
    ".ico",
    ".woff",
    ".woff2",
    ".ttf",
)

# Prioritized business email prefixes
PREFERRED_EMAIL_PREFIXES: tuple[str, ...] = (
    "support@",
    "info@",
    "contact@",
    "sales@",
    "hello@",
    "care@",
    "help@",
    "orders@",
    "service@",
    "inquiry@",
    "billing@",
)

# Known social domains
SOCIAL_DOMAINS: dict[str, str] = {
    "instagram": "instagram",
    "facebook": "facebook",
    "youtube": "youtube",
    "twitter": "twitter",
    "x": "twitter",
    "linkedin": "linkedin",
}


@dataclass
class ExtractedContactSocial:
    """Represents extracted contact EvidenceRecords and DB-compatible social links."""

    records: dict[str, EvidenceRecord] = field(default_factory=dict)
    social_links: list[SocialLinkRecord] = field(default_factory=list)
    internal_social_records: dict[str, EvidenceRecord] = field(default_factory=dict)

    def get(self, field_name: str, default: Any = None) -> Any:
        record = self.records.get(field_name)
        if record and record.status == EvidenceStatus.FOUND:
            return record.value
        return default

    def get_record(self, field_name: str) -> EvidenceRecord | None:
        return self.records.get(field_name)

    def get_social_link(self, platform: str) -> SocialLinkRecord | None:
        target = platform.strip().lower()
        for link in self.social_links:
            if link.platform.lower() == target:
                return link
        return None

    def get_social_record(self, platform: str) -> EvidenceRecord | None:
        return self.internal_social_records.get(platform.strip().lower())

    def is_found(self, field_name: str) -> bool:
        record = self.records.get(field_name)
        return bool(record and record.status == EvidenceStatus.FOUND)

    def to_evidence_list(self) -> list[EvidenceRecord]:
        return list(self.records.values())

    def to_social_links(self) -> list[SocialLinkRecord]:
        return list(self.social_links)

    def __getitem__(self, field_name: str) -> EvidenceRecord:
        return self.records[field_name]

    def __contains__(self, field_name: str) -> bool:
        return field_name in self.records


_EMAIL_CANDIDATE_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

_COMPILED_PHONE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Explicit prefix like Phone:, Tel:, Call our office:
    re.compile(
        r"(?:phone|tel|call|contact|toll[- ]?free|helpline|mobile|ph)[^0-9+()\n]{0,25}?([+]?[0-9 \t().-]{7,25})",
        re.IGNORECASE,
    ),
    # Standard international with plus
    re.compile(
        r"(?<!\w)(\+[0-9]{1,4}[ \t.-]?\(?[0-9]{1,4}\)?[ \t.-]?[0-9]{2,5}[ \t.-]?[0-9]{3,5})"
    ),
    # Toll free 1-800 or 1800
    re.compile(r"(?<!\w)(1[- ]?800[- ][0-9]{3}[- ][0-9]{4})\b"),
    re.compile(r"(?<!\w)(1800[ \t.-]?[0-9]{3}[ \t.-]?[0-9]{3,4})\b"),
    # US with area code and phone punctuation (avoids unformatted digit lists like "256 512 1024")
    re.compile(
        r"(?<!\w)(\([2-9][0-9]{2}\)[ \t.-]?[0-9]{3}[ \t.-]?[0-9]{4}|[2-9][0-9]{2}[.-][0-9]{3}[.-][0-9]{4})\b"
    ),
)

_CONTACT_NAME_LABEL_RE = re.compile(
    r"(?im)^[ \t]*(?:contact\s+(?:person|name)|attn|representative|founder|co-founder|owner)\s*[:\-]\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){0,3})[ \t]*$"
)
_CONTACT_NAME_INLINE_RE = re.compile(
    r"(?i)\b(?:contact\s+(?:person|name)|attn)\s*[:\-]\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,3})\b"
)


class ContactSocialExtractor:
    """Extracts business contact info and social links deterministically."""

    def __init__(self, confidence: float = 0.85) -> None:
        self.confidence = confidence

    def extract_from_html(
        self,
        html: str,
        source_url: str = "",
        observed_at: datetime | None = None,
        *,
        _soup: BeautifulSoup | None = None,
        _dom_index: Any = None,
    ) -> ExtractedContactSocial:
        """Extract contact (email, phone) and social profiles from HTML string."""
        if observed_at is None:
            observed_at = datetime.now(timezone.utc)

        if not html or not html.strip():
            return self._build_empty_result(source_url, observed_at)

        soup = _soup if _soup is not None else BeautifulSoup(html, "html.parser")
        cached_page_text: str | None = None

        def get_page_text() -> str:
            nonlocal cached_page_text
            if cached_page_text is None:
                cached_page_text = extract_text_excluding_tags(
                    soup,
                    exclude_tags=DEFAULT_NON_VISIBLE_TAGS,
                    block_tags=BLOCK_SEPARATOR_TAGS,
                )
            return cached_page_text

        # 1. Business Email Extraction
        email, email_method, email_conf = self._extract_business_email(
            soup, _dom_index=_dom_index, _get_page_text=get_page_text
        )

        # 2. Business Contact Name Extraction
        contact_name, name_method, name_conf = self._extract_contact_name(
            soup, _dom_index=_dom_index, _get_page_text=get_page_text
        )

        # 3. Business Phone Extraction
        phone, phone_method, phone_conf = self._extract_business_phone(
            soup, _dom_index=_dom_index, _get_page_text=get_page_text
        )

        # 4. Social Profile Links Extraction
        social_links_map = self._extract_social_links(soup, source_url, _dom_index=_dom_index)

        records: dict[str, EvidenceRecord] = {}

        # contact_email
        records["contact_email"] = EvidenceRecord(
            field="contact_email",
            value=email,
            status=EvidenceStatus.FOUND if email else EvidenceStatus.NOT_OBSERVED,
            source_url=source_url,
            observed_at=observed_at,
            method=email_method if email else EvidenceMethod.REGEX,
            confidence=email_conf if email else self.confidence,
        )

        # contact_name
        records["contact_name"] = EvidenceRecord(
            field="contact_name",
            value=contact_name,
            status=EvidenceStatus.FOUND if contact_name else EvidenceStatus.NOT_OBSERVED,
            source_url=source_url,
            observed_at=observed_at,
            method=name_method if contact_name else EvidenceMethod.DOM,
            confidence=name_conf if contact_name else self.confidence,
        )

        # contact_phone
        records["contact_phone"] = EvidenceRecord(
            field="contact_phone",
            value=phone,
            status=EvidenceStatus.FOUND if phone else EvidenceStatus.NOT_OBSERVED,
            source_url=source_url,
            observed_at=observed_at,
            method=phone_method if phone else EvidenceMethod.REGEX,
            confidence=phone_conf if phone else self.confidence,
        )

        # DB-compatible social links (platform, url, follower_count, source_url)
        social_links_list: list[SocialLinkRecord] = []
        internal_social_records: dict[str, EvidenceRecord] = {}
        for platform_key in SOCIAL_PLATFORMS:
            url_val = social_links_map.get(platform_key)
            if url_val:
                social_links_list.append(
                    SocialLinkRecord(
                        platform=platform_key,
                        url=url_val,
                        follower_count=None,
                        source_url=source_url,
                    )
                )
            internal_social_records[platform_key] = EvidenceRecord(
                field="social_links",
                value=url_val,
                status=EvidenceStatus.FOUND if url_val else EvidenceStatus.NOT_OBSERVED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM if url_val else EvidenceMethod.URL,
                confidence=0.95 if url_val else self.confidence,
            )

        return ExtractedContactSocial(
            records=records,
            social_links=social_links_list,
            internal_social_records=internal_social_records,
        )

    def extract_from_crawl_record(
        self,
        record: Any,
        *,
        _soup: BeautifulSoup | None = None,
        _dom_index: Any = None,
    ) -> ExtractedContactSocial:
        """Extract from a D2 CrawlRecord object, dict, or duck-type."""
        if record is None:
            return self._build_empty_result("", datetime.now(timezone.utc))

        access_state = get_record_field(record, "access_state")
        source_url = get_record_url(record)
        observed_at = parse_iso_timestamp(get_record_field(record, "fetch_timestamp")) or datetime.now(timezone.utc)

        # Inaccessible / non-accessible records preserve their access status
        inaccessible_status = map_access_state(access_state)
        if inaccessible_status is not None:
            return self._build_status_result(inaccessible_status, source_url, observed_at)

        html = get_record_field(record, "rendered_html", "") or ""
        visible_text = get_record_field(record, "visible_text", "") or ""

        # Day 18: Missing HTML and missing visible text on an Accessible record must not
        # become a false-negative NOT_OBSERVED; preserve UNAVAILABLE.
        if (not isinstance(html, str) or not html.strip()) and (
            not isinstance(visible_text, str) or not visible_text.strip()
        ):
            return self._build_status_result(EvidenceStatus.UNAVAILABLE, source_url, observed_at)

        return self.extract_from_html(
            html=html,
            source_url=source_url,
            observed_at=observed_at,
            _soup=_soup,
            _dom_index=_dom_index,
        )

    def extract_from_crawl_records(
        self,
        records: Iterable[Any],
        *,
        _soups: dict[int, BeautifulSoup] | None = None,
        _dom_indices: dict[int, Any] | None = None,
    ) -> ExtractedContactSocial:
        """Aggregate contact details and social links across multiple crawled pages."""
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

        for fld in SUPPORTED_CONTACT_FIELDS:
            combined_records[fld] = EvidenceRecord(
                field=fld,
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url="",
                observed_at=now,
                method=EvidenceMethod.DOM,
                confidence=self.confidence,
            )

        combined_social_records: dict[str, EvidenceRecord] = {
            plat: EvidenceRecord(
                field="social_links",
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url="",
                observed_at=now,
                method=EvidenceMethod.URL,
                confidence=self.confidence,
            )
            for plat in SOCIAL_PLATFORMS
        }
        combined_social_links: dict[str, SocialLinkRecord] = {}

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
            for fld in SUPPORTED_CONTACT_FIELDS:
                # Update if current aggregated field is not found and page has evidence
                if combined_records[fld].value is None and extracted.is_found(fld):
                    combined_records[fld] = extracted[fld]

            for s_link in extracted.social_links:
                if s_link.platform not in combined_social_links:
                    combined_social_links[s_link.platform] = s_link
            for plat in SOCIAL_PLATFORMS:
                s_rec = extracted.internal_social_records.get(plat)
                if (
                    combined_social_records[plat].value is None
                    and s_rec is not None
                    and s_rec.status == EvidenceStatus.FOUND
                ):
                    combined_social_records[plat] = s_rec

        effective_time = earliest_time if earliest_time is not None else now

        # If no records had accessible parseable content, aggregate by priority:
        # Blocked > Unavailable > Error (with empty accessible capture treated as Unavailable)
        if record_count > 0 and (not has_accessible or not has_accessible_content):
            if has_blocked:
                aggregate_status = EvidenceStatus.BLOCKED
            elif has_unavailable or has_accessible:
                aggregate_status = EvidenceStatus.UNAVAILABLE
            else:
                aggregate_status = EvidenceStatus.ERROR

            return self._build_status_result(aggregate_status, first_source_url, effective_time)
        elif first_source_url:
            for fld in SUPPORTED_CONTACT_FIELDS:
                if not combined_records[fld].source_url:
                    combined_records[fld].source_url = first_source_url
            for plat in SOCIAL_PLATFORMS:
                if not combined_social_records[plat].source_url:
                    combined_social_records[plat].source_url = first_source_url

        if earliest_time is not None:
            for fld in SUPPORTED_CONTACT_FIELDS:
                combined_records[fld].observed_at = earliest_time
            for plat in SOCIAL_PLATFORMS:
                combined_social_records[plat].observed_at = earliest_time

        ordered_social_links = [
            combined_social_links[plat]
            for plat in SOCIAL_PLATFORMS
            if plat in combined_social_links
        ]
        return ExtractedContactSocial(
            records=combined_records,
            social_links=ordered_social_links,
            internal_social_records=combined_social_records,
        )

    def _extract_business_email(
        self,
        soup: BeautifulSoup,
        *,
        _dom_index: Any = None,
        _get_page_text: Any = None,
    ) -> tuple[str | None, EvidenceMethod, float]:
        """Extract public business email using mailto: links and text regex."""
        # 1. Search mailto: links
        mailto_links = (
            _dom_index.mailto_links
            if _dom_index is not None
            else soup.find_all("a", href=lambda h: h and h.lower().startswith("mailto:"))
        )
        for link in mailto_links:
            raw_href = link["href"].strip()
            # Strip mailto: and query parameters (?subject=...)
            email_part = re.sub(r"(?i)^mailto:", "", raw_href)
            email_part = email_part.split("?")[0].strip()
            if self._is_valid_business_email(email_part):
                return email_part, EvidenceMethod.DOM, 0.95

        # 2. Prioritize footer and contact sections (exclude script/style/svg)
        contact_containers = (
            _dom_index.contact_email_containers
            if _dom_index is not None
            else soup.find_all(
                attrs={"class": lambda c: c and any(w in c.lower() for w in ("contact", "footer", "support", "help"))}
            )
        )
        for container in contact_containers:
            text = extract_text_excluding_tags(
                container,
                exclude_tags=DEFAULT_NON_VISIBLE_TAGS,
                block_tags=BLOCK_SEPARATOR_TAGS,
            )
            candidates = self._find_emails_in_text(text)
            if candidates:
                return candidates[0], EvidenceMethod.REGEX, 0.90

        # 3. Scan whole visible page text (excluding script/style/svg)
        page_text = (
            _get_page_text()
            if _get_page_text is not None
            else extract_text_excluding_tags(
                soup,
                exclude_tags=DEFAULT_NON_VISIBLE_TAGS,
                block_tags=BLOCK_SEPARATOR_TAGS,
            )
        )
        candidates = self._find_emails_in_text(page_text)
        if candidates:
            return candidates[0], EvidenceMethod.REGEX, 0.85

        return None, EvidenceMethod.REGEX, self.confidence

    def _find_emails_in_text(self, text: str) -> list[str]:
        """Use Python re to find and filter valid business email candidates."""
        if not text:
            return []

        raw_matches = _EMAIL_CANDIDATE_RE.findall(text)

        valid_emails: list[str] = []
        for em in raw_matches:
            cleaned = em.strip()
            if self._is_valid_business_email(cleaned):
                valid_emails.append(cleaned)

        # Sort: prefer business prefixes like support@, info@, contact@
        def sort_key(email: str) -> int:
            lower = email.lower()
            for idx, pfx in enumerate(PREFERRED_EMAIL_PREFIXES):
                if lower.startswith(pfx):
                    return idx
            return 99

        valid_emails.sort(key=sort_key)
        return valid_emails

    def _is_valid_business_email(self, email: str) -> bool:
        """Deterministically validate email format and reject noise/placeholders."""
        if not email or len(email) < 6 or "@" not in email:
            return False

        lower = email.lower().strip()

        # Check for asset file extensions (e.g. icon@2x.png)
        for ext in DISALLOWED_EMAIL_EXTENSIONS:
            if lower.endswith(ext):
                return False

        # Split user and domain
        parts = lower.split("@", 1)
        if len(parts) != 2:
            return False
        user, domain = parts

        # Reject generic dummy/noise user parts
        if user in ("user", "yourname", "name", "username", "someone", "email", "test"):
            return False

        # Reject disallowed domains
        if domain in DISALLOWED_EMAIL_DOMAINS:
            return False

        # Domain must have at least one period and valid TLD length
        domain_parts = domain.split(".")
        if len(domain_parts) < 2:
            return False
        if len(domain_parts[-1]) < 2 or len(domain_parts[-1]) > 12:
            return False

        return True

    def _extract_business_phone(
        self,
        soup: BeautifulSoup,
        *,
        _dom_index: Any = None,
        _get_page_text: Any = None,
    ) -> tuple[str | None, EvidenceMethod, float]:
        """Extract public business phone from tel: links and text regex."""
        # 1. Search tel: links
        tel_links = (
            _dom_index.tel_links
            if _dom_index is not None
            else soup.find_all("a", href=lambda h: h and h.lower().startswith("tel:"))
        )
        for link in tel_links:
            raw_href = link["href"].strip()
            phone_part = re.sub(r"(?i)^tel:", "", raw_href)
            phone_part = phone_part.split("?")[0].strip()
            norm_phone = self._normalize_phone(phone_part)
            if self._is_valid_phone(norm_phone):
                return norm_phone, EvidenceMethod.DOM, 0.95

        # 2. Prioritize footer and contact sections (exclude script/style/svg, isolate blocks)
        contact_containers = (
            _dom_index.contact_phone_containers
            if _dom_index is not None
            else soup.find_all(
                attrs={"class": lambda c: c and any(w in c.lower() for w in ("contact", "footer", "support", "help", "phone", "header"))}
            )
        )
        for container in contact_containers:
            text = extract_text_excluding_tags(
                container,
                exclude_tags=DEFAULT_NON_VISIBLE_TAGS,
                block_tags=BLOCK_SEPARATOR_TAGS,
            )
            candidates = self._find_phones_in_text(text)
            if candidates:
                return candidates[0], EvidenceMethod.REGEX, 0.90

        # 3. Scan whole visible page text (excluding script/style/svg, isolate blocks)
        page_text = (
            _get_page_text()
            if _get_page_text is not None
            else extract_text_excluding_tags(
                soup,
                exclude_tags=DEFAULT_NON_VISIBLE_TAGS,
                block_tags=BLOCK_SEPARATOR_TAGS,
            )
        )
        candidates = self._find_phones_in_text(page_text)
        if candidates:
            return candidates[0], EvidenceMethod.REGEX, 0.80

        return None, EvidenceMethod.REGEX, self.confidence

    def _find_phones_in_text(self, text: str) -> list[str]:
        """Extract and validate phone number strings from visible text."""
        if not text:
            return []

        candidates: list[str] = []
        for pat in _COMPILED_PHONE_PATTERNS:
            for m in pat.finditer(text):
                raw_match = m.group(1) if m.groups() else m.group(0)
                norm = self._normalize_phone(raw_match)
                if self._is_valid_phone(norm):
                    candidates.append(norm)

        # Deduplicate while preserving order
        seen: set[str] = set()
        deduped: list[str] = []
        for c in candidates:
            if c not in seen:
                seen.add(c)
                deduped.append(c)
        return deduped

    def _normalize_phone(self, phone_str: str) -> str:
        """Conservatively clean whitespace and extraneous outer punctuation."""
        if not phone_str:
            return ""
        cleaned = re.sub(r"\s+", " ", phone_str).strip()
        cleaned = cleaned.strip(".,;:|/ ")
        return cleaned

    def _is_valid_phone(self, phone_str: str) -> bool:
        """Validate digit count and filter out dates, prices, and postal codes."""
        if not phone_str:
            return False

        digits_only = re.sub(r"[^0-9]", "", phone_str)
        num_digits = len(digits_only)

        # Phone numbers must have between 7 and 15 digits
        if num_digits < 7 or num_digits > 15:
            return False

        # Filter out common date patterns: YYYY-MM-DD or DD-MM-YYYY
        if re.match(r"^\d{4}[-/]\d{2}[-/]\d{2}$", phone_str) or re.match(r"^\d{2}[-/]\d{2}[-/]\d{4}$", phone_str):
            return False

        # Filter out prices or percentages
        if any(sym in phone_str for sym in ("$", "₹", "€", "£", "¥", "%")):
            return False

        return True

    def _extract_social_links(
        self,
        soup: BeautifulSoup,
        source_url: str,
        *,
        _dom_index: Any = None,
    ) -> dict[str, str]:
        """Detect and classify official social profile URLs using BeautifulSoup & urllib.parse."""
        profiles: dict[str, str] = {}

        anchor_tags = (
            _dom_index.a_href_tags
            if _dom_index is not None
            else soup.find_all("a", href=True)
        )
        for a in anchor_tags:
            raw_href = a["href"].strip()
            if not raw_href or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_href):
                continue
            if raw_href.lower().startswith(
                ("#", "javascript:", "mailto:", "tel:", "data:", "vbscript:")
            ):
                continue

            resolved_url = self._resolve_social_url(raw_href, source_url)
            if not resolved_url:
                continue
            validated_resolved = parse_http_url(resolved_url)
            if validated_resolved is None:
                continue

            parsed = urlparse(validated_resolved[0])
            netloc = parsed.netloc.lower()

            # Strip port and www. or m.
            if ":" in netloc:
                netloc = netloc.split(":")[0]
            if netloc.startswith("www."):
                netloc = netloc[4:]
            elif netloc.startswith("m."):
                netloc = netloc[2:]

            path = parsed.path.strip("/")

            candidate_platform: str | None = None
            candidate_url: str | None = None

            # 1. Instagram
            if netloc in ("instagram.com", "instagr.am"):
                if "instagram" not in profiles and self._is_valid_social_path("instagram", path):
                    candidate_platform = "instagram"
                    candidate_url = f"https://www.instagram.com/{path}/"

            # 2. Facebook
            elif netloc in ("facebook.com", "fb.com", "fb.me"):
                if "facebook" not in profiles and self._is_valid_social_path("facebook", path):
                    candidate_platform = "facebook"
                    candidate_url = f"https://www.facebook.com/{path}/"

            # 3. YouTube
            elif netloc in ("youtube.com", "youtu.be"):
                if "youtube" not in profiles and self._is_valid_social_path("youtube", path):
                    candidate_platform = "youtube"
                    candidate_url = f"https://www.youtube.com/{path}"

            # 4. Twitter / X
            elif netloc in ("twitter.com", "x.com"):
                if "twitter" not in profiles and self._is_valid_social_path("twitter", path):
                    candidate_platform = "twitter"
                    candidate_url = f"https://x.com/{path}"

            # 5. LinkedIn
            elif netloc == "linkedin.com":
                if "linkedin" not in profiles and self._is_valid_social_path("linkedin", path):
                    candidate_platform = "linkedin"
                    candidate_url = f"https://www.linkedin.com/{path}"

            if candidate_platform and candidate_url:
                validated_canonical = parse_http_url(candidate_url)
                if validated_canonical is not None:
                    profiles[candidate_platform] = validated_canonical[0]

        return profiles

    def _resolve_social_url(self, href: str, source_url: str) -> str | None:
        """Resolve protocol-relative, relative, or scheme-less social URLs."""
        cleaned = href.strip()
        if not cleaned:
            return None

        # Protocol-relative (//instagram.com/acme)
        if cleaned.startswith("//"):
            return f"https:{cleaned}"

        # Scheme-less social link (e.g. instagram.com/acme)
        for dom in ("instagram.com", "facebook.com", "youtube.com", "twitter.com", "x.com", "linkedin.com"):
            if cleaned.lower().startswith(dom) or cleaned.lower().startswith(f"www.{dom}"):
                return f"https://{cleaned}"

        # Resolve relative against source_url
        if source_url:
            return urljoin(source_url, cleaned)

        return cleaned

    def _is_valid_social_path(self, platform: str, path: str) -> bool:
        """Validate path is a genuine profile/channel and not a share link, login, or home page."""
        if not path:
            return False

        lower_path = path.lower()
        parts = lower_path.split("/")
        first_segment = parts[0]

        if platform == "instagram":
            # Filter non-profile routes
            if first_segment in ("p", "reels", "reel", "stories", "explore", "direct", "accounts", "about", "legal"):
                return False
            return True

        if platform == "facebook":
            if first_segment in ("sharer", "sharer.php", "share", "share.php", "dialog", "tr", "policies", "help", "login", "plugins"):
                return False
            return True

        if platform == "youtube":
            if first_segment in ("watch", "embed", "results", "feed", "share", "playlist"):
                return False
            return True

        if platform == "twitter":
            if first_segment in ("intent", "share", "search", "home", "explore", "notifications", "privacy", "tos", "i"):
                return False
            return True

        if platform == "linkedin":
            if first_segment in ("sharearticle", "sharing", "feed", "login", "signup", "legal"):
                return False
            # Expect company, in, or school
            if first_segment in ("company", "in", "school"):
                return len(parts) >= 2 and bool(parts[1])
            return True

        return True

    def _extract_contact_name(
        self,
        soup: BeautifulSoup,
        *,
        _dom_index: Any = None,
        _get_page_text: Any = None,
    ) -> tuple[str | None, EvidenceMethod, float]:
        """Conservatively extract an explicit public contact person name from JSON-LD or labeled DOM text."""
        # 1. JSON-LD ContactPoint / Person
        blocks = (
            _dom_index.json_ld_blocks
            if _dom_index is not None
            else parse_json_ld_blocks(soup)
        )
        for data in blocks:
            json_name = self._find_contact_name_in_json(data)
            if json_name:
                return json_name, EvidenceMethod.JSON_LD, 0.90

        # 2. Explicit labeled contact person in contact/footer/team sections or page text
        contact_containers = (
            _dom_index.contact_name_containers
            if _dom_index is not None
            else soup.find_all(
                attrs={
                    "class": lambda c: c
                    and any(w in (c if isinstance(c, str) else " ".join(c)).lower() for w in ("contact", "footer", "support", "help", "about", "team"))
                }
            )
        )
        search_texts = [
            extract_text_excluding_tags(
                el,
                exclude_tags=DEFAULT_NON_VISIBLE_TAGS,
                block_tags=BLOCK_SEPARATOR_TAGS,
            )
            for el in contact_containers
        ]
        if not search_texts:
            search_texts = [
                _get_page_text()
                if _get_page_text is not None
                else extract_text_excluding_tags(
                    soup,
                    exclude_tags=DEFAULT_NON_VISIBLE_TAGS,
                    block_tags=BLOCK_SEPARATOR_TAGS,
                )
            ]

        for text in search_texts:
            if not text:
                continue
            for pat in (_CONTACT_NAME_LABEL_RE, _CONTACT_NAME_INLINE_RE):
                for m in pat.finditer(text):
                    cand = re.sub(r"\s+", " ", m.group(1)).strip(" .,;:")
                    if self._is_valid_contact_name(cand):
                        return cand, EvidenceMethod.REGEX, 0.85

        return None, EvidenceMethod.DOM, self.confidence

    def _find_contact_name_in_json(self, data: Any) -> str | None:
        if isinstance(data, list):
            for item in data:
                found = self._find_contact_name_in_json(item)
                if found:
                    return found
        elif isinstance(data, dict):
            if "@graph" in data:
                found = self._find_contact_name_in_json(data["@graph"])
                if found:
                    return found

            raw_type = data.get("@type", "")
            type_list = raw_type if isinstance(raw_type, list) else [raw_type]
            norm_types = {
                str(t).strip().lower().replace("https://schema.org/", "").replace("http://schema.org/", "")
                for t in type_list
                if t
            }

            if "contactpoint" in norm_types or "person" in norm_types:
                raw_name = data.get("name")
                if isinstance(raw_name, str):
                    cleaned = re.sub(r"\s+", " ", raw_name).strip()
                    if self._is_valid_contact_name(cleaned):
                        return cleaned

            for nested_key in ("contactPoint", "founder"):
                if nested_key in data:
                    found = self._find_contact_name_in_json(data[nested_key])
                    if found:
                        return found
        return None

    def _is_valid_contact_name(self, name: str) -> bool:
        if not name or len(name) < 3 or len(name) > 60:
            return False
        if any(ch.isdigit() for ch in name) or "@" in name or "http" in name.lower():
            return False
        if name.lower().strip() in GENERIC_CONTACT_NAME_NOISE:
            return False
        words = name.split()
        if len(words) < 1 or len(words) > 4:
            return False
        return True

    def _build_empty_result(
        self,
        source_url: str,
        observed_at: datetime,
    ) -> ExtractedContactSocial:
        return self._build_status_result(EvidenceStatus.NOT_OBSERVED, source_url, observed_at)

    def _build_status_result(
        self,
        status: EvidenceStatus,
        source_url: str,
        observed_at: datetime,
    ) -> ExtractedContactSocial:
        records: dict[str, EvidenceRecord] = {}
        for fld in SUPPORTED_CONTACT_FIELDS:
            records[fld] = EvidenceRecord(
                field=fld,
                value=None,
                status=status,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=self.confidence,
            )
        internal_social_records: dict[str, EvidenceRecord] = {
            plat: EvidenceRecord(
                field="social_links",
                value=None,
                status=status,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=self.confidence,
            )
            for plat in SOCIAL_PLATFORMS
        }
        return ExtractedContactSocial(
            records=records,
            social_links=[],
            internal_social_records=internal_social_records,
        )


def extract_contact_and_social(
    html: str,
    source_url: str = "",
    observed_at: datetime | None = None,
    confidence: float = 0.85,
) -> ExtractedContactSocial:
    """Convenience helper to extract contact and social info from HTML."""
    extractor = ContactSocialExtractor(confidence=confidence)
    return extractor.extract_from_html(
        html=html,
        source_url=source_url,
        observed_at=observed_at,
    )
