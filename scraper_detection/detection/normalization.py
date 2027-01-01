"""Technology Normalization & Evidence Provenance (Developer 3 - Day 12).

Provides deterministic technology alias resolution, observation provenance retention,
cross-page deduplication, and DB-compatible normalization without altering existing
detector confidence-combination rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence
from urllib.parse import urlparse

from scraper_detection.schemas.evidence import (
    DetectedTechnologyRecord,
    EvidenceMethod,
    EvidenceStatus,
    confidence_to_tier,
)

# Canonical alias -> (canonical_name, default_category)
# Note: smsbump.yotpo.com MUST resolve to SMSBump (sms), never Yotpo (review).
CANONICAL_TECHNOLOGY_ALIASES: dict[str, tuple[str, str]] = {
    # Ecommerce
    "shopify": ("Shopify", "ecommerce"),
    "cdn.shopify.com": ("Shopify", "ecommerce"),
    "woocommerce": ("WooCommerce", "ecommerce"),
    "magento": ("Magento", "ecommerce"),
    "adobe commerce": ("Magento", "ecommerce"),
    # Marketing
    "klaviyo": ("Klaviyo", "marketing"),
    "mailchimp": ("Mailchimp", "marketing"),
    # SMS
    "smsbump": ("SMSBump", "sms"),
    "smsbump.com": ("SMSBump", "sms"),
    "smsbump.yotpo.com": ("SMSBump", "sms"),
    "sms-bump.yotpo.com": ("SMSBump", "sms"),
    "yotpo smsbump": ("SMSBump", "sms"),
    "smsbump by yotpo": ("SMSBump", "sms"),
    # Reviews
    "yotpo": ("Yotpo", "review"),
    "okendo": ("Okendo", "review"),
    "stamped": ("Stamped", "review"),
    "stamped.io": ("Stamped", "review"),
    "stampedio": ("Stamped", "review"),
    "judge.me": ("Judge.me", "review"),
    "judgeme": ("Judge.me", "review"),
}


def _host_matches_domain(host: str, domain: str) -> bool:
    """Return True if host equals domain or is a direct subdomain of domain."""
    return host == domain or host.endswith(f".{domain}")


def normalize_technology_name(
    raw_name: str,
    category: str | None = None,
) -> tuple[str, str]:
    """Resolve a technology name or alias to (canonical_name, canonical_or_fallback_category).

    Known canonical technologies enforce their canonical category regardless of an
    explicit override so aliases never split across inconsistent categories. Domain
    matching checks exact hosts/subdomains and evaluates SMSBump before Yotpo so
    'smsbump.yotpo.com' never resolves to Yotpo.
    """
    cleaned = (raw_name or "").strip()
    if not cleaned:
        return "", (category or "other").strip().lower()

    lowered = cleaned.lower()
    if lowered in CANONICAL_TECHNOLOGY_ALIASES:
        canon_name, canon_cat = CANONICAL_TECHNOLOGY_ALIASES[lowered]
        return canon_name, canon_cat

    # Check if raw_name is a URL or host matching an explicit canonical domain.
    # Evaluate smsbump BEFORE yotpo so smsbump.yotpo.com never resolves to Yotpo.
    host = ""
    if "://" in lowered:
        host = (urlparse(lowered).hostname or "").strip(".")
    elif "/" in lowered:
        host = (urlparse(f"https://{lowered}").hostname or "").strip(".")
    elif "." in lowered and " " not in lowered:
        host = lowered.strip(".")

    if host:
        if (
            host == "smsbump"
            or _host_matches_domain(host, "smsbump.com")
            or _host_matches_domain(host, "smsbump.yotpo.com")
            or _host_matches_domain(host, "sms-bump.yotpo.com")
        ):
            return "SMSBump", "sms"
        if _host_matches_domain(host, "stamped.io"):
            return "Stamped", "review"
        if _host_matches_domain(host, "judge.me"):
            return "Judge.me", "review"
        if _host_matches_domain(host, "yotpo.com"):
            return "Yotpo", "review"

    return cleaned, (category or "other").strip().lower()


@dataclass(frozen=True)
class TechnologyObservation:
    """Single traceable technology observation retaining full page provenance."""

    source_url: str
    observed_at: datetime
    signal_type: str
    indicator_name: str
    method: EvidenceMethod
    strength: str
    evidence_snippet: str
    rule_version: str
    raw_name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_url": self.source_url,
            "observed_at": self.observed_at.isoformat(),
            "signal_type": self.signal_type,
            "indicator_name": self.indicator_name,
            "method": self.method.value if isinstance(self.method, EvidenceMethod) else str(self.method),
            "strength": self.strength,
            "evidence_snippet": self.evidence_snippet,
            "rule_version": self.rule_version,
            "raw_name": self.raw_name,
        }


def _normalize_url_token(url: str) -> str:
    return (url or "").strip()


def deduplicate_observations(
    canonical_name: str,
    observations: Sequence[TechnologyObservation],
) -> list[TechnologyObservation]:
    """Deduplicate identical observations while keeping genuinely independent signals and pages.

    Deduplication rules:
    1. Exact identity key: (canonical_name, source_url, signal_type, indicator_name, evidence_snippet).
    2. Platform script_url vs asset_url overlap on the same underlying URL & source_url:
       keep the stronger/more specific script_url observation and suppress the duplicate asset_url.
    """
    # First pass: collect (source_url, evidence_snippet) pairs matched by script_url
    script_url_pairs: set[tuple[str, str]] = {
        (_normalize_url_token(obs.source_url), obs.evidence_snippet.strip().lower())
        for obs in observations
        if obs.signal_type == "script_url" and obs.evidence_snippet.strip()
    }

    seen_keys: set[tuple[str, str, str, str, str]] = set()
    retained: list[TechnologyObservation] = []

    for obs in observations:
        norm_src = _normalize_url_token(obs.source_url)
        norm_snippet = obs.evidence_snippet.strip()

        # Suppress redundant asset_url if the exact same URL matched script_url on the same page
        if (
            obs.signal_type == "asset_url"
            and (norm_src, norm_snippet.lower()) in script_url_pairs
        ):
            continue

        identity_key = (
            canonical_name.lower(),
            norm_src,
            obs.signal_type,
            obs.indicator_name,
            norm_snippet,
        )
        if identity_key in seen_keys:
            continue
        seen_keys.add(identity_key)
        retained.append(obs)

    return retained


@dataclass
class NormalizedTechnology:
    """Normalized, deduplicated technology entry with full multi-page provenance."""

    category: str
    canonical_name: str
    aliases_matched: list[str] = field(default_factory=list)
    status: EvidenceStatus = EvidenceStatus.FOUND
    confidence: float = 0.0
    confidence_tier: str = "low"
    active_usage_proved: bool = False
    source_urls: list[str] = field(default_factory=list)
    evidence_summary: str = ""
    observations: list[TechnologyObservation] = field(default_factory=list)
    detector_version: str = "1.0"
    rule_version: str = "1.0"

    def to_detected_technology(self) -> DetectedTechnologyRecord:
        """Convert to a DB-compatible `detected_technologies` table record."""
        primary_url = self.source_urls[0] if self.source_urls else ""
        return DetectedTechnologyRecord(
            category=self.category,
            name=self.canonical_name,
            confidence=self.confidence_tier,
            evidence=self.evidence_summary or self.canonical_name,
            source_url=primary_url,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "canonical_name": self.canonical_name,
            "aliases_matched": list(self.aliases_matched),
            "status": self.status.value,
            "confidence": self.confidence,
            "confidence_tier": self.confidence_tier,
            "active_usage_proved": self.active_usage_proved,
            "source_urls": list(self.source_urls),
            "evidence_summary": self.evidence_summary,
            "observations": [o.to_dict() for o in self.observations],
            "detector_version": self.detector_version,
            "rule_version": self.rule_version,
        }


@dataclass
class NormalizedTechnologyProfile:
    """Consolidated normalized technology profile for a store crawl."""

    technologies: list[NormalizedTechnology] = field(default_factory=list)
    detector_versions: dict[str, str] = field(default_factory=dict)
    rule_versions: dict[str, str] = field(default_factory=dict)

    @property
    def confirmed_technologies(self) -> list[NormalizedTechnology]:
        return [t for t in self.technologies if t.status == EvidenceStatus.FOUND]

    def get(self, name_or_alias: str) -> NormalizedTechnology | None:
        canon_name, _ = normalize_technology_name(name_or_alias)
        for tech in self.technologies:
            if tech.canonical_name.lower() == canon_name.lower():
                return tech
        return None

    def get_by_category(self, category: str) -> list[NormalizedTechnology]:
        target = (category or "").strip().lower()
        return [t for t in self.technologies if t.category.lower() == target]

    def to_detected_technologies(self) -> list[DetectedTechnologyRecord]:
        return [t.to_detected_technology() for t in self.confirmed_technologies]

    def to_dict(self) -> dict[str, Any]:
        return {
            "technologies": [t.to_dict() for t in self.technologies],
            "detector_versions": dict(self.detector_versions),
            "rule_versions": dict(self.rule_versions),
        }

    def __len__(self) -> int:
        return len(self.technologies)

    def __iter__(self):
        return iter(self.technologies)

    def __contains__(self, name_or_alias: str) -> bool:
        return self.get(name_or_alias) is not None


@dataclass(frozen=True)
class RawTechnologyCandidate:
    """Internal input structure used to merge technology candidates across detectors/aliases."""

    raw_name: str
    category: str
    status: EvidenceStatus
    confidence: float
    active_usage_proved: bool
    observations: Sequence[TechnologyObservation]
    detector_version: str = "1.0"
    rule_version: str = "1.0"


def _status_priority(status: EvidenceStatus) -> int:
    if status == EvidenceStatus.FOUND:
        return 3
    if status == EvidenceStatus.UNVERIFIED:
        return 2
    return 1


def build_normalized_technology_profile(
    candidates: Iterable[RawTechnologyCandidate],
    fallback_source_url: str = "",
    detector_versions: dict[str, str] | None = None,
    rule_versions: dict[str, str] | None = None,
) -> NormalizedTechnologyProfile:
    """Normalize, alias-resolve, and deduplicate technology candidates into one profile.

    Does NOT alter existing detector confidence scores; preserves each candidate's
    existing detector confidence (taking the highest existing confidence when two aliases
    of the same canonical technology are merged).
    """
    grouped: dict[tuple[str, str], list[RawTechnologyCandidate]] = {}

    for cand in candidates:
        canon_name, norm_cat = normalize_technology_name(cand.raw_name, category=cand.category)
        if not canon_name:
            continue
        grouped.setdefault((norm_cat, canon_name), []).append(cand)

    normalized_list: list[NormalizedTechnology] = []

    for (category, canon_name), items in grouped.items():
        aliases_matched: list[str] = []
        raw_observations: list[TechnologyObservation] = []

        best_status = items[0].status
        best_confidence = items[0].confidence
        active_proved = any(it.active_usage_proved for it in items)
        det_version = items[0].detector_version
        rule_ver = items[0].rule_version

        for it in items:
            raw_clean = (it.raw_name or "").strip()
            if raw_clean and raw_clean not in aliases_matched:
                aliases_matched.append(raw_clean)
            for obs in it.observations:
                obs_alias = (obs.raw_name or raw_clean).strip()
                if obs_alias and obs_alias not in aliases_matched:
                    aliases_matched.append(obs_alias)
                src = obs.source_url or fallback_source_url
                obs_dt = obs.observed_at or datetime.now(timezone.utc)
                raw_observations.append(
                    TechnologyObservation(
                        source_url=src,
                        observed_at=obs_dt,
                        signal_type=obs.signal_type,
                        indicator_name=obs.indicator_name,
                        method=obs.method,
                        strength=obs.strength,
                        evidence_snippet=obs.evidence_snippet,
                        rule_version=obs.rule_version or rule_ver,
                        raw_name=obs_alias,
                    )
                )
            if _status_priority(it.status) > _status_priority(best_status):
                best_status = it.status
                best_confidence = it.confidence
            elif (
                _status_priority(it.status) == _status_priority(best_status)
                and it.confidence > best_confidence
            ):
                best_confidence = it.confidence

        deduped_obs = deduplicate_observations(canon_name, raw_observations)

        source_urls: list[str] = []
        for obs in deduped_obs:
            if obs.source_url and obs.source_url not in source_urls:
                source_urls.append(obs.source_url)
        if not source_urls and fallback_source_url:
            source_urls.append(fallback_source_url)

        evidence_summary = "; ".join(
            f"{o.signal_type}:{o.indicator_name}={o.evidence_snippet}"
            for o in deduped_obs
        )[:500] or canon_name

        normalized_list.append(
            NormalizedTechnology(
                category=category,
                canonical_name=canon_name,
                aliases_matched=aliases_matched or [canon_name],
                status=best_status,
                confidence=best_confidence,
                confidence_tier=confidence_to_tier(best_confidence),
                active_usage_proved=active_proved,
                source_urls=source_urls,
                evidence_summary=evidence_summary,
                observations=deduped_obs,
                detector_version=det_version,
                rule_version=rule_ver,
            )
        )

    return NormalizedTechnologyProfile(
        technologies=normalized_list,
        detector_versions=dict(detector_versions or {}),
        rule_versions=dict(rule_versions or {}),
    )
