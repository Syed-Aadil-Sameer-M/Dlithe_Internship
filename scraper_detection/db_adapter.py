"""Database Mapping Adapter Layer (Developer 3 -> Developer 1 Final Schema).

Converts D3 StoreExtractionResult outputs into table-aligned structures matching
Developer 1's `store_research_tool_final_schema.sql` without modifying existing
D3 extractors, detection rules, confidence thresholds, or EvidenceRecord values.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Sequence

from scraper_detection.pipeline import StoreExtractionResult
from scraper_detection.schemas.evidence import (
    DetectedTechnologyRecord,
    EvidenceRecord,
    EvidenceStatus,
    SocialLinkRecord,
    confidence_to_tier,
    parse_http_url,
    status_to_db_value,
)

# Canonical D3 emitted EvidenceRecord.field -> D1 (table, column) mapping reference.
# Derived platform columns (`platform_confidence`, `platform_evidence`) are computed in
# `D1DatabaseMapper.map_result()` from `result.platform` rather than emitted as separate
# EvidenceRecord fields. `store.about_text` is intentionally evidence-only with no dedicated
# `stores` or `store_profiles` column and stays in `payload.evidence_records`.
D3_TO_D1_FIELD_MAP: dict[str, tuple[str, str]] = {
    "platform": ("stores", "platform"),
    "store.name": ("stores", "name"),
    "country_code": ("stores", "country_code"),
    "category": ("stores", "category"),
    "product_count_estimate": ("store_profiles", "product_count_estimate"),
    "price_min": ("store_profiles", "price_min"),
    "price_max": ("store_profiles", "price_max"),
    "price_currency": ("store_profiles", "price_currency"),
    "has_email_popup": ("store_profiles", "has_email_popup"),
    "has_sms_optin": ("store_profiles", "has_sms_optin"),
    "has_discount_offer": ("store_profiles", "has_discount_offer"),
    "discount_text_sample": ("store_profiles", "discount_text_sample"),
    "contact_email": ("store_profiles", "contact_email"),
    "contact_name": ("store_profiles", "contact_name"),
    "contact_phone": ("store_profiles", "contact_phone"),
}

ALLOWED_DB_PLATFORMS: frozenset[str] = frozenset({
    "shopify",
    "woocommerce",
    "magento",
})


@dataclass(frozen=True)
class D1StoreRow:
    """Mapped row payload for the D1 `stores` table."""

    domain: str
    input_url: str
    name: str | None
    category: str | None
    country_code: str | None
    platform: str
    platform_confidence: str
    platform_evidence: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "input_url": self.input_url,
            "name": self.name,
            "category": self.category,
            "country_code": self.country_code,
            "platform": self.platform,
            "platform_confidence": self.platform_confidence,
            "platform_evidence": self.platform_evidence,
        }


@dataclass(frozen=True)
class D1StoreProfileRow:
    """Mapped row payload for the D1 `store_profiles` table."""

    product_count_estimate: int | None
    price_min: float | None
    price_max: float | None
    price_currency: str | None
    has_email_popup: str
    has_sms_optin: str
    has_discount_offer: str
    discount_text_sample: str | None
    contact_email: str | None
    contact_name: str | None
    contact_phone: str | None
    source_pages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_count_estimate": self.product_count_estimate,
            "price_min": self.price_min,
            "price_max": self.price_max,
            "price_currency": self.price_currency,
            "has_email_popup": self.has_email_popup,
            "has_sms_optin": self.has_sms_optin,
            "has_discount_offer": self.has_discount_offer,
            "discount_text_sample": self.discount_text_sample,
            "contact_email": self.contact_email,
            "contact_name": self.contact_name,
            "contact_phone": self.contact_phone,
            "source_pages": list(self.source_pages),
        }


@dataclass(frozen=True)
class D1DetectedTechnologyRow:
    """Mapped row payload for the D1 `detected_technologies` table."""

    category: str
    name: str
    confidence: str
    evidence: str
    source_url: str

    def to_dict(self) -> dict[str, str]:
        return {
            "category": self.category,
            "name": self.name,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "source_url": self.source_url,
        }


@dataclass(frozen=True)
class D1SocialLinkRow:
    """Mapped row payload for the D1 `social_links` table."""

    platform: str
    url: str
    follower_count: int | None
    source_url: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "url": self.url,
            "follower_count": self.follower_count,
            "source_url": self.source_url,
        }


@dataclass(frozen=True)
class D1DatabasePayload:
    """Complete D1 database-mapped bundle paired with preserved D3 evidence."""

    stores: D1StoreRow
    store_profiles: D1StoreProfileRow
    detected_technologies: list[D1DetectedTechnologyRow] = field(default_factory=list)
    social_links: list[D1SocialLinkRow] = field(default_factory=list)
    evidence_records: list[EvidenceRecord] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize mapped table payloads while retaining original EvidenceRecord details."""
        return {
            "stores": self.stores.to_dict(),
            "store_profiles": self.store_profiles.to_dict(),
            "detected_technologies": [t.to_dict() for t in self.detected_technologies],
            "social_links": [s.to_dict() for s in self.social_links],
            "evidence_records": [
                {
                    "field": ev.field,
                    "value": ev.value,
                    "status": ev.status.value,
                    "db_status": status_to_db_value(ev.status),
                    "source_url": ev.source_url,
                    "observed_at": ev.observed_at.isoformat(),
                    "method": (
                        ev.method.value
                        if isinstance(ev.method, Enum)
                        else str(ev.method)
                    ),
                    "confidence": ev.confidence,
                }
                for ev in self.evidence_records
            ],
            "metadata": dict(self.metadata),
        }

    def to_flat_db_dict(self) -> dict[str, Any]:
        """Return a flat column-named dictionary across `stores` and `store_profiles`."""
        return {
            **self.stores.to_dict(),
            **self.store_profiles.to_dict(),
            "detected_technologies": [t.to_dict() for t in self.detected_technologies],
            "social_links": [s.to_dict() for s in self.social_links],
        }


def _validate_base_url(base_url: Any) -> tuple[str, str]:
    """Validate base_url and return (cleaned_base_url, normalized_domain)."""
    parsed = parse_http_url(base_url)
    if parsed is None:
        raise ValueError(
            "base_url must be a non-empty, valid HTTP or HTTPS URL with a host"
        )
    return parsed


def _resolve_required_source_url(
    raw_url: Any,
    fallback_base_url: str,
    *,
    context: str,
) -> str:
    """Preserve a valid HTTP/HTTPS source_url, fall back only when missing, else reject."""
    if raw_url is None or (isinstance(raw_url, str) and not raw_url.strip()):
        parsed_fallback = parse_http_url(fallback_base_url)
        if parsed_fallback is None:
            raise ValueError(f"Missing valid source_url and base_url for {context}")
        return parsed_fallback[0]

    parsed = parse_http_url(raw_url)
    if parsed is None:
        raise ValueError(f"Invalid source_url for {context}: {raw_url!r}")
    return parsed[0]


def _resolve_evidence_record_source_url(
    ev: EvidenceRecord,
    fallback_base_url: str,
) -> EvidenceRecord:
    """Validate and resolve source_url on an EvidenceRecord without altering status or timestamps."""
    resolved_url = _resolve_required_source_url(
        ev.source_url,
        fallback_base_url,
        context=f"evidence field '{ev.field}'",
    )
    if resolved_url == ev.source_url:
        return ev
    return EvidenceRecord(
        field=ev.field,
        value=ev.value,
        status=ev.status,
        source_url=resolved_url,
        observed_at=ev.observed_at,
        method=ev.method,
        confidence=ev.confidence,
    )


def _found_value(records: dict[str, EvidenceRecord], key: str) -> Any:
    rec = records.get(key)
    if rec is not None and rec.status == EvidenceStatus.FOUND:
        return rec.value
    return None


def _observation_db_status(
    records: dict[str, EvidenceRecord] | None,
    key: str,
) -> str:
    if not records or key not in records:
        return "not_observed"
    return status_to_db_value(records[key].status)


def _format_platform_evidence(result: StoreExtractionResult) -> str | None:
    platform_res = result.platform
    if platform_res is None:
        return None
    plat_ev = platform_res.evidence
    if plat_ev is None:
        return None

    # Only emit platform evidence from matched indicators (never invent for empty/inaccessible)
    if plat_ev.status == EvidenceStatus.FOUND and platform_res.detected_technologies:
        ev_text = platform_res.detected_technologies[0].evidence
        if ev_text:
            return ev_text

    indicators = platform_res.matched_indicators or platform_res.raw_indicators
    if indicators and plat_ev.status in (EvidenceStatus.FOUND, EvidenceStatus.UNVERIFIED):
        summary = "; ".join(
            f"{ind.signal_type}:{ind.indicator_name}={ind.matched_value}"
            for ind in indicators
        )[:500]
        return summary or None

    return None


def _collect_source_pages(
    result: StoreExtractionResult,
    crawl_bundle: Any = None,
    source_pages: Sequence[str] | None = None,
) -> list[str]:
    if source_pages is not None:
        return list(dict.fromkeys(p.strip() for p in source_pages if isinstance(p, str) and p.strip()))

    pages: list[str] = []
    if crawl_bundle is not None:
        records = getattr(crawl_bundle, "records", None)
        if records is None and isinstance(crawl_bundle, dict):
            records = crawl_bundle.get("records")
        if records is None and isinstance(crawl_bundle, (list, tuple)):
            records = crawl_bundle

        for rec in records or []:
            acc = getattr(rec, "access_state", None)
            if acc is None and isinstance(rec, dict):
                acc = rec.get("access_state")
            acc_str = (acc.value if isinstance(acc, Enum) else str(acc or "")).strip().lower()
            if acc_str and acc_str != "accessible":
                continue
            url = getattr(rec, "canonical_url", "") or getattr(rec, "source_url", "")
            if not url and isinstance(rec, dict):
                url = rec.get("canonical_url") or rec.get("source_url", "")
            if isinstance(url, str) and url.strip():
                pages.append(url.strip())
        return list(dict.fromkeys(pages))

    for ev in result.evidence_records:
        if ev.status in (EvidenceStatus.BLOCKED, EvidenceStatus.UNAVAILABLE, EvidenceStatus.ERROR):
            continue
        if ev.source_url and ev.source_url.strip():
            pages.append(ev.source_url.strip())
    for tech in result.detected_technologies:
        if tech.source_url and tech.source_url.strip():
            pages.append(tech.source_url.strip())
    for link in result.social_links:
        if link.source_url and link.source_url.strip():
            pages.append(link.source_url.strip())

    return list(dict.fromkeys(pages))


class D1DatabaseMapper:
    """Maps D3 StoreExtractionResult into D1 final database table payloads."""

    def map_result(
        self,
        result: StoreExtractionResult,
        *,
        crawl_bundle: Any = None,
        source_pages: Sequence[str] | None = None,
        include_ecommerce_in_technologies: bool = False,
    ) -> D1DatabasePayload:
        """Convert StoreExtractionResult to D1DatabasePayload without mutating D3 state."""
        valid_base_url, domain = _validate_base_url(result.base_url)

        store_records = result.store.records if result.store else {}
        contact_records = result.contact_social.records if result.contact_social else {}
        obs_records = result.observations.records if result.observations else {}
        stats = result.statistics

        # 1. Platform -> stores.platform, stores.platform_confidence, stores.platform_evidence
        plat_res = result.platform
        plat_ev = plat_res.evidence if plat_res else None
        if (
            plat_ev is not None
            and plat_ev.status == EvidenceStatus.FOUND
            and plat_res.platform
        ):
            norm_plat = plat_res.platform.strip().lower()
            db_platform = norm_plat if norm_plat in ALLOWED_DB_PLATFORMS else "other"
            db_plat_conf = confidence_to_tier(plat_ev.confidence)
        elif plat_ev is not None and plat_ev.status == EvidenceStatus.UNVERIFIED:
            db_platform = "unknown"
            db_plat_conf = confidence_to_tier(plat_ev.confidence)
        else:
            db_platform = "unknown"
            db_plat_conf = "low"

        db_plat_evidence = _format_platform_evidence(result)

        country_raw = _found_value(store_records, "country_code")
        country_code = (
            country_raw.strip().upper()
            if isinstance(country_raw, str) and len(country_raw.strip()) == 2
            else None
        )

        store_row = D1StoreRow(
            domain=domain,
            input_url=valid_base_url,
            name=_found_value(store_records, "store.name"),
            category=_found_value(store_records, "category"),
            country_code=country_code,
            platform=db_platform,
            platform_confidence=db_plat_conf,
            platform_evidence=db_plat_evidence,
        )

        # 2. Evidence records -> validate/resolve source_url while preserving status & timestamps
        resolved_evidence = [
            _resolve_evidence_record_source_url(ev, valid_base_url)
            for ev in result.evidence_records
        ]

        # 3. Technology detectors (marketing, sms, review) -> detected_technologies
        tech_sources: list[DetectedTechnologyRecord] = []
        if include_ecommerce_in_technologies and plat_res is not None:
            tech_sources.extend(plat_res.detected_technologies)
        if result.marketing is not None:
            tech_sources.extend(result.marketing.detected_technologies)
        if result.sms is not None:
            tech_sources.extend(result.sms.detected_technologies)
        if result.reviews is not None:
            tech_sources.extend(result.reviews.detected_technologies)

        tech_rows: list[D1DetectedTechnologyRow] = []
        seen_tech_keys: set[tuple[str, str, str]] = set()
        for tech in tech_sources:
            src_url = _resolve_required_source_url(
                tech.source_url,
                valid_base_url,
                context=f"detected technology '{tech.name}'",
            )
            dedup_key = (tech.category, tech.name, src_url)
            if dedup_key in seen_tech_keys:
                continue
            seen_tech_keys.add(dedup_key)
            tech_rows.append(
                D1DetectedTechnologyRow(
                    category=tech.category,
                    name=tech.name,
                    confidence=tech.confidence,
                    evidence=tech.evidence,
                    source_url=src_url,
                )
            )

        # 4. Social links -> social_links
        social_rows: list[D1SocialLinkRow] = []
        seen_social_keys: set[tuple[str, str]] = set()
        for link in result.social_links:
            if not isinstance(link, SocialLinkRecord):
                continue
            parsed_social_url = parse_http_url(link.url)
            if parsed_social_url is None:
                raise ValueError(f"Invalid social link URL for '{link.platform}': {link.url!r}")
            src_url = _resolve_required_source_url(
                link.source_url,
                valid_base_url,
                context=f"social link '{link.platform}'",
            )
            dedup_key = (link.platform, parsed_social_url[0])
            if dedup_key in seen_social_keys:
                continue
            seen_social_keys.add(dedup_key)
            social_rows.append(
                D1SocialLinkRow(
                    platform=link.platform,
                    url=parsed_social_url[0],
                    follower_count=link.follower_count,
                    source_url=src_url,
                )
            )

        # 5. Statistics, observations, and contacts -> store_profiles
        discount_text = None
        if (
            "discount_text_sample" in obs_records
            and obs_records["discount_text_sample"].status == EvidenceStatus.FOUND
        ):
            discount_text = obs_records["discount_text_sample"].value

        profile_row = D1StoreProfileRow(
            product_count_estimate=(
                stats.authoritative_product_count if stats is not None else None
            ),
            price_min=stats.price_min if stats is not None else None,
            price_max=stats.price_max if stats is not None else None,
            price_currency=stats.price_currency if stats is not None else None,
            has_email_popup=_observation_db_status(obs_records, "has_email_popup"),
            has_sms_optin=_observation_db_status(obs_records, "has_sms_optin"),
            has_discount_offer=_observation_db_status(obs_records, "has_discount_offer"),
            discount_text_sample=discount_text,
            contact_email=_found_value(contact_records, "contact_email"),
            contact_name=_found_value(contact_records, "contact_name"),
            contact_phone=_found_value(contact_records, "contact_phone"),
            source_pages=_collect_source_pages(
                result, crawl_bundle=crawl_bundle, source_pages=source_pages
            ),
        )

        # 6. Preserve original numeric confidence, statuses, and provenance metadata
        resolved_plat_source_url = (
            _resolve_required_source_url(
                plat_ev.source_url,
                valid_base_url,
                context="evidence field 'platform'",
            )
            if plat_ev is not None
            else None
        )
        metadata: dict[str, Any] = {
            "platform_numeric_confidence": plat_ev.confidence if plat_ev else None,
            "platform_status": plat_ev.status.value if plat_ev else None,
            "platform_source_url": resolved_plat_source_url,
            "active_usage_proved": False,
            "email_popup_semantics": "all_email_signup_forms",
        }

        return D1DatabasePayload(
            stores=store_row,
            store_profiles=profile_row,
            detected_technologies=tech_rows,
            social_links=social_rows,
            evidence_records=resolved_evidence,
            metadata=metadata,
        )


def map_extraction_result_to_db(
    result: StoreExtractionResult,
    *,
    crawl_bundle: Any = None,
    source_pages: Sequence[str] | None = None,
    include_ecommerce_in_technologies: bool = False,
) -> D1DatabasePayload:
    """Convert a D3 StoreExtractionResult into D1 schema-aligned table payloads."""
    return D1DatabaseMapper().map_result(
        result,
        crawl_bundle=crawl_bundle,
        source_pages=source_pages,
        include_ecommerce_in_technologies=include_ecommerce_in_technologies,
    )
