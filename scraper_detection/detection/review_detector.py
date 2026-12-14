"""Review App Platform Detector (Developer 3 - Scraping & Detection, Day 9).

Deterministic review application detector for:
- Yotpo
- Okendo
- Stamped (Stamped.io)
- Judge.me

Uses observable public script URLs, widget containers, DOM classes, and data attributes.
Strictly adheres to the EvidenceRecord contract:
- Public script and widget markers represent detectable integration presence,
  NOT proof of active store configuration or active review collection.
- Output is evidence-qualified with conservative confidence scores.
- Generic occurrences of words like "yotpo", "okendo", "stamped" (e.g. "hand-stamped jewelry"),
  or "judge.me" in visible page text are strictly ignored to prevent false positives.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Sequence

from bs4 import BeautifulSoup

from scraper_detection.detection._utils import (
    extract_inline_js_text,
    extract_url_match_target,
    is_disabled_attr_value,
)
from scraper_detection.schemas.evidence import (
    DetectedTechnologyRecord,
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    confidence_to_tier,
    map_access_state,
    parse_iso_timestamp,
)

REVIEW_YOTPO = "Yotpo"
REVIEW_OKENDO = "Okendo"
REVIEW_STAMPED = "Stamped"
REVIEW_JUDGEME = "Judge.me"

ALL_REVIEW_PLATFORMS = (
    REVIEW_YOTPO,
    REVIEW_OKENDO,
    REVIEW_STAMPED,
    REVIEW_JUDGEME,
)

DETECTOR_VERSION = "1.0"
RULE_VERSION = "1.0"


@dataclass(frozen=True)
class ReviewFingerprintRule:
    """Definition of a review tool fingerprint rule."""

    platform: str
    signal_type: str  # "script_url", "dom_element", "dom_attribute", "inline_script"
    indicator_name: str
    pattern: str
    strength: str = "strong"  # "strong", "medium", "weak"
    is_regex: bool = True
    method: EvidenceMethod = EvidenceMethod.URL


@dataclass(frozen=True)
class ReviewFingerprintIndicator:
    """Represents a single matched review fingerprint indicator with full provenance."""

    platform: str
    signal_type: str
    indicator_name: str
    matched_value: str
    strength: str
    method: EvidenceMethod
    source_url: str = ""
    observed_at: datetime | None = None
    active_usage_proved: bool = False  # Client-side markers do not prove active campaign usage


# Structured rule definitions for Yotpo, Okendo, Stamped, Judge.me
REVIEW_RULES: tuple[ReviewFingerprintRule, ...] = (
    # =========================================================================
    # Yotpo Rules
    # =========================================================================
    ReviewFingerprintRule(
        REVIEW_YOTPO, "script_url", "yotpo_staticw2_script",
        r"(?:^|\.)staticw2\.yotpo\.com(?:/|$)",
    ),
    ReviewFingerprintRule(
        REVIEW_YOTPO, "script_url", "yotpo_widgetsrepository_script",
        r"(?:^|\.)cdn-widgetsrepository\.yotpo\.com(?:/|$)",
    ),
    ReviewFingerprintRule(
        REVIEW_YOTPO, "dom_element", "yotpo_widget_class",
        r"(?<![a-zA-Z0-9_-])yotpo-(?:reviews-widget|main-widget|bottomline|star-ratings-widget|widget-instance)(?![a-zA-Z0-9_-])",
        method=EvidenceMethod.DOM,
    ),
    ReviewFingerprintRule(
        REVIEW_YOTPO, "dom_attribute", "yotpo_data_attribute",
        r"data-yotpo-(?:product-id|instance-id|element-id|appkey)",
        method=EvidenceMethod.DOM,
    ),
    ReviewFingerprintRule(
        REVIEW_YOTPO, "inline_script", "yotpo_init_call",
        r"(?:yotpo\s*\.\s*(?:init|track)\b|yotpoTrack\b|window\s*\.\s*yotpo\b)",
        strength="medium",
        method=EvidenceMethod.REGEX,
    ),
    ReviewFingerprintRule(
        REVIEW_YOTPO, "dom_element", "yotpo_generic_class",
        r"(?<![a-zA-Z0-9_-])yotpo(?![a-zA-Z0-9_-])",
        strength="weak",
        method=EvidenceMethod.DOM,
    ),

    # =========================================================================
    # Okendo Rules
    # =========================================================================
    ReviewFingerprintRule(
        REVIEW_OKENDO, "script_url", "okendo_cdn_script",
        r"(?:^|\.)cdn\.okendo\.io(?:/|$)",
    ),
    ReviewFingerprintRule(
        REVIEW_OKENDO, "dom_element", "okendo_widget_class",
        r"(?<![a-zA-Z0-9_-])(?:okeReviews|oke-widget|oke-star-rating|okeReviews-widget-holder)(?![a-zA-Z0-9_-])",
        method=EvidenceMethod.DOM,
    ),
    ReviewFingerprintRule(
        REVIEW_OKENDO, "dom_attribute", "okendo_data_attribute",
        r"data-oke-(?:reviews-product-id|widget|reviews-version)",
        method=EvidenceMethod.DOM,
    ),
    ReviewFingerprintRule(
        REVIEW_OKENDO, "inline_script", "okendo_init_call",
        r"(?:okeWidgetApi\b|window\s*\.\s*okeReviews\b)",
        strength="medium",
        method=EvidenceMethod.REGEX,
    ),
    ReviewFingerprintRule(
        REVIEW_OKENDO, "dom_element", "okendo_generic_class",
        r"(?<![a-zA-Z0-9_-])oke-(?:reviews|widget|star|media|badge|rating)[a-z0-9_-]*(?![a-zA-Z0-9_-])",
        strength="weak",
        method=EvidenceMethod.DOM,
    ),

    # =========================================================================
    # Stamped Rules (Stamped.io)
    # =========================================================================
    ReviewFingerprintRule(
        REVIEW_STAMPED, "script_url", "stamped_cdn_script",
        r"(?:^|\.)(?:cdn1?\.)?stamped\.io/(?:files|js)/",
    ),
    ReviewFingerprintRule(
        REVIEW_STAMPED, "script_url", "stamped_azure_cdn",
        r"(?:^|\.)cdn-stamped-io\.azureedge\.net(?:/|$)",
    ),
    ReviewFingerprintRule(
        REVIEW_STAMPED, "dom_element", "stamped_widget_container",
        r"(?<![a-zA-Z0-9_-])stamped-(?:main-widget|reviews-widget|reviews-badge|carousel)(?![a-zA-Z0-9_-])|id=stamped-main-widget",
        method=EvidenceMethod.DOM,
    ),
    ReviewFingerprintRule(
        REVIEW_STAMPED, "dom_attribute", "stamped_data_attribute",
        r"data-stamped-(?:widget|badge|carousel)",
        method=EvidenceMethod.DOM,
    ),
    ReviewFingerprintRule(
        REVIEW_STAMPED, "inline_script", "stamped_init_call",
        r"(?:StampedFn\s*\.\s*init\b|window\s*\.\s*StampedFn\b)",
        strength="medium",
        method=EvidenceMethod.REGEX,
    ),
    ReviewFingerprintRule(
        REVIEW_STAMPED, "dom_element", "stamped_generic_class",
        r"(?<![a-zA-Z0-9_-])stamped(?![a-zA-Z0-9_-])",
        strength="weak",
        method=EvidenceMethod.DOM,
    ),

    # =========================================================================
    # Judge.me Rules
    # =========================================================================
    ReviewFingerprintRule(
        REVIEW_JUDGEME, "script_url", "judgeme_cdn_script",
        r"(?:^|\.)cdn\.judge\.me(?:/|$)",
    ),
    ReviewFingerprintRule(
        REVIEW_JUDGEME, "dom_element", "judgeme_widget_class",
        r"(?<![a-zA-Z0-9_-])jdgm-(?:widget|rev-widg|badge|all-reviews-widget|carousel)(?![a-zA-Z0-9_-])",
        method=EvidenceMethod.DOM,
    ),
    ReviewFingerprintRule(
        REVIEW_JUDGEME, "dom_attribute", "judgeme_data_attribute",
        r"data-jdgm-(?:installed|product-title)",
        method=EvidenceMethod.DOM,
    ),
    ReviewFingerprintRule(
        REVIEW_JUDGEME, "inline_script", "judgeme_init_call",
        r"(?:jdgmSettings\b|jdgm\s*\.\s*settings\b|window\s*\.\s*jdgm\b)",
        strength="medium",
        method=EvidenceMethod.REGEX,
    ),
    ReviewFingerprintRule(
        REVIEW_JUDGEME, "dom_element", "judgeme_generic_class",
        r"(?<![a-zA-Z0-9_-])jdgm(?![a-zA-Z0-9_-])",
        strength="weak",
        method=EvidenceMethod.DOM,
    ),
)


@dataclass
class ReviewDetectionResult:
    """Outcome of review app detection containing evidence and matched indicators."""

    evidence: EvidenceRecord
    detected_platforms: list[str] = field(default_factory=list)
    unverified_platforms: list[str] = field(default_factory=list)
    matched_indicators: list[ReviewFingerprintIndicator] = field(default_factory=list)
    confidence_breakdown: dict[str, Any] = field(default_factory=dict)
    records: dict[str, EvidenceRecord] = field(default_factory=dict)
    detected_technologies: list[DetectedTechnologyRecord] = field(default_factory=list)
    active_usage_proved: bool = False
    evidence_qualification: str = ""
    raw_indicators: list[ReviewFingerprintIndicator] = field(default_factory=list)
    detector_version: str = DETECTOR_VERSION
    rule_version: str = RULE_VERSION

    def to_evidence(self) -> EvidenceRecord:
        return self.evidence

    def to_evidence_list(self) -> list[EvidenceRecord]:
        return list(self.records.values())

    def to_detected_technologies(self) -> list[DetectedTechnologyRecord]:
        return list(self.detected_technologies)

    def get_technology(self, platform_name: str) -> DetectedTechnologyRecord | None:
        for tech in self.detected_technologies:
            if tech.name.lower() == platform_name.lower():
                return tech
        return None

    @property
    def is_found(self) -> bool:
        return self.evidence.status == EvidenceStatus.FOUND

    def is_platform_detected(self, platform_name: str) -> bool:
        return platform_name in self.detected_platforms


class ReviewAppDetector:
    """Deterministic, conservative review app detector for Yotpo, Okendo, Stamped, Judge.me."""

    def __init__(self, rules: Sequence[ReviewFingerprintRule] = REVIEW_RULES) -> None:
        self.rules = tuple(rules)

    def detect_from_html(
        self,
        html: str,
        source_url: str = "",
        observed_at: datetime | None = None,
        script_urls: Sequence[str] | None = None,
    ) -> ReviewDetectionResult:
        """Detect review apps from HTML and script URLs."""
        if observed_at is None:
            observed_at = datetime.now(timezone.utc)

        if not html or not html.strip():
            if not script_urls:
                return self._build_status_result(
                    EvidenceStatus.NOT_OBSERVED, source_url, observed_at,
                    "No content or signals available for inspection",
                )

        soup = BeautifulSoup(html or "", "html.parser")
        matched = self._collect_matched_indicators(
            soup=soup,
            raw_html=html or "",
            extra_script_urls=script_urls,
            source_url=source_url,
            observed_at=observed_at,
        )

        return self._evaluate_review_scores(
            matched_indicators=matched,
            source_url=source_url,
            observed_at=observed_at,
            raw_indicators=matched,
        )

    def detect_from_crawl_record(self, record: Any) -> ReviewDetectionResult:
        """Detect review apps from a D2 CrawlRecord object, dict, or duck-type."""
        now = datetime.now(timezone.utc)
        if record is None:
            return self._build_status_result(
                EvidenceStatus.NOT_OBSERVED, "", now,
                "No content or signals available for inspection",
            )

        access_state = getattr(record, "access_state", None)
        if access_state is None and isinstance(record, dict):
            access_state = record.get("access_state")

        source_url = getattr(record, "source_url", "") or getattr(record, "canonical_url", "")
        if not source_url and isinstance(record, dict):
            source_url = record.get("source_url") or record.get("canonical_url", "")

        fetch_ts = getattr(record, "fetch_timestamp", None)
        if fetch_ts is None and isinstance(record, dict):
            fetch_ts = record.get("fetch_timestamp")

        observed_at = parse_iso_timestamp(fetch_ts) or now

        # Inaccessible / non-accessible records yield their preserved status
        inaccessible_status = map_access_state(access_state)
        if inaccessible_status is not None:
            return self._build_status_result(
                inaccessible_status, source_url, observed_at,
                f"Page not accessible ({inaccessible_status.value})",
            )

        html = getattr(record, "rendered_html", "") or (record.get("rendered_html", "") if isinstance(record, dict) else "")
        script_urls = getattr(record, "script_urls", None) or (record.get("script_urls") if isinstance(record, dict) else None)

        return self.detect_from_html(
            html=html,
            source_url=source_url,
            observed_at=observed_at,
            script_urls=script_urls,
        )

    def detect_from_crawl_records(self, records: Iterable[Any]) -> ReviewDetectionResult:
        """Aggregate review app indicators across multiple CrawlRecords (e.g. CrawlBundle)."""
        all_matched_indicators: list[ReviewFingerprintIndicator] = []
        best_source_url = ""
        earliest_time: datetime | None = None
        now = datetime.now(timezone.utc)
        record_count = 0
        has_accessible = False
        has_blocked = False
        has_unavailable = False
        has_error = False

        for rec in records:
            record_count += 1
            access_state = getattr(rec, "access_state", None) or (rec.get("access_state") if isinstance(rec, dict) else None)
            fetch_ts = getattr(rec, "fetch_timestamp", None) or (rec.get("fetch_timestamp") if isinstance(rec, dict) else None)

            rec_dt = parse_iso_timestamp(fetch_ts)
            if rec_dt is not None:
                if earliest_time is None or rec_dt < earliest_time:
                    earliest_time = rec_dt

            inaccessible_status = map_access_state(access_state)
            if inaccessible_status is None:
                has_accessible = True
            elif inaccessible_status == EvidenceStatus.BLOCKED:
                has_blocked = True
            elif inaccessible_status == EvidenceStatus.UNAVAILABLE:
                has_unavailable = True
            elif inaccessible_status == EvidenceStatus.ERROR:
                has_error = True

            res = self.detect_from_crawl_record(rec)
            if not best_source_url and res.evidence.source_url:
                best_source_url = res.evidence.source_url
            if res.raw_indicators:
                all_matched_indicators.extend(res.raw_indicators)
            elif res.matched_indicators:
                all_matched_indicators.extend(res.matched_indicators)

        effective_time = earliest_time if earliest_time is not None else now

        # Priority when no records are accessible: Blocked > Unavailable > Error
        if record_count > 0 and not has_accessible and not all_matched_indicators:
            aggregate_status = (
                EvidenceStatus.BLOCKED if has_blocked
                else EvidenceStatus.UNAVAILABLE if has_unavailable
                else EvidenceStatus.ERROR
            )
            return self._build_status_result(
                aggregate_status, best_source_url, effective_time,
                f"Pages inaccessible ({aggregate_status.value})",
            )

        # Preserve every per-page observation (distinct source_url / signal / value)
        raw_seen_keys: set[tuple[str, str, str, str, str]] = set()
        raw_indicators: list[ReviewFingerprintIndicator] = []
        # Deduplicate indicators for scoring stability
        seen_keys: set[tuple[str, str, str]] = set()
        deduped: list[ReviewFingerprintIndicator] = []
        for ind in all_matched_indicators:
            raw_key = (
                ind.platform,
                ind.source_url,
                ind.signal_type,
                ind.indicator_name,
                ind.matched_value,
            )
            if raw_key not in raw_seen_keys:
                raw_seen_keys.add(raw_key)
                raw_indicators.append(ind)

            key = (ind.platform, ind.indicator_name, ind.matched_value)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped.append(ind)

        matched_source_url = next(
            (ind.source_url for ind in raw_indicators if ind.source_url),
            best_source_url,
        )

        return self._evaluate_review_scores(
            matched_indicators=deduped,
            source_url=matched_source_url,
            observed_at=effective_time,
            raw_indicators=raw_indicators,
        )

    def detect_from_crawl_bundle(self, crawl_bundle: Any) -> ReviewDetectionResult:
        """Detect review apps from a D2 CrawlBundle object or dict."""
        records = getattr(crawl_bundle, "records", None) or (crawl_bundle.get("records") if isinstance(crawl_bundle, dict) else None)
        if records is None and isinstance(crawl_bundle, (list, tuple)):
            records = crawl_bundle
        return self.detect_from_crawl_records(records or [])

    def _collect_matched_indicators(
        self,
        soup: BeautifulSoup,
        raw_html: str,
        extra_script_urls: Sequence[str] | None = None,
        source_url: str = "",
        observed_at: datetime | None = None,
    ) -> list[ReviewFingerprintIndicator]:
        """Inspect HTML, scripts, attributes against review fingerprint rules."""
        matched: list[ReviewFingerprintIndicator] = []

        # Script sources from DOM and extra passed scripts
        script_srcs = [s["src"].strip() for s in soup.find_all("script", src=True) if s.get("src")]
        if extra_script_urls:
            script_srcs.extend(s.strip() for s in extra_script_urls if s and s.strip())

        # Inline scripts (JavaScript only, comments stripped)
        inline_blob = extract_inline_js_text(soup)

        # DOM classes and IDs
        dom_elements = [
            f"id={el.get('id', '')} class={' '.join(el.get('class', [])) if isinstance(el.get('class'), list) else str(el.get('class', ''))}"
            for el in soup.find_all(lambda tag: tag.get("class") or tag.get("id"))
        ]

        # DOM data attributes (ignore explicit false/disabled values)
        dom_attrs: list[str] = []
        for tag in soup.find_all(True):
            for attr in tag.attrs:
                if (
                    attr.startswith("data-yotpo")
                    or attr.startswith("data-oke")
                    or attr.startswith("data-stamped")
                    or attr.startswith("data-jdgm")
                ):
                    attr_val = tag.attrs[attr]
                    if is_disabled_attr_value(attr_val):
                        continue
                    dom_attrs.append(f"{attr}={attr_val}")

        def add_indicator(rule: ReviewFingerprintRule, val: str):
            matched.append(
                ReviewFingerprintIndicator(
                    platform=rule.platform,
                    signal_type=rule.signal_type,
                    indicator_name=rule.indicator_name,
                    matched_value=val,
                    strength=rule.strength,
                    method=rule.method,
                    source_url=source_url,
                    observed_at=observed_at,
                    active_usage_proved=False,
                )
            )

        for rule in self.rules:
            if rule.signal_type == "script_url":
                for src in script_srcs:
                    if self._matches_pattern(extract_url_match_target(src), rule.pattern, rule.is_regex):
                        add_indicator(rule, src)
                        break
            elif rule.signal_type == "dom_element":
                for el_str in dom_elements:
                    if self._matches_pattern(el_str, rule.pattern, rule.is_regex):
                        add_indicator(rule, el_str.strip())
                        break
            elif rule.signal_type == "dom_attribute":
                for attr_str in dom_attrs:
                    if self._matches_pattern(attr_str, rule.pattern, rule.is_regex):
                        add_indicator(rule, attr_str.strip())
                        break
            elif rule.signal_type == "inline_script":
                if inline_blob and self._matches_pattern(inline_blob, rule.pattern, rule.is_regex):
                    add_indicator(rule, rule.pattern)

        return matched

    def _evaluate_review_scores(
        self,
        matched_indicators: list[ReviewFingerprintIndicator],
        source_url: str,
        observed_at: datetime,
        raw_indicators: list[ReviewFingerprintIndicator] | None = None,
    ) -> ReviewDetectionResult:
        """Evaluate matched indicators for review apps and construct evidence-qualified records."""
        effective_raw = raw_indicators if raw_indicators is not None else matched_indicators
        by_platform: dict[str, list[ReviewFingerprintIndicator]] = {
            p: [] for p in ALL_REVIEW_PLATFORMS
        }
        raw_by_platform: dict[str, list[ReviewFingerprintIndicator]] = {
            p: [] for p in ALL_REVIEW_PLATFORMS
        }
        for ind in matched_indicators:
            if ind.platform in by_platform:
                by_platform[ind.platform].append(ind)
        for ind in effective_raw:
            if ind.platform in raw_by_platform:
                raw_by_platform[ind.platform].append(ind)

        detected_platforms: list[str] = []
        unverified_platforms: list[str] = []
        confidence_breakdown: dict[str, Any] = {}
        detected_technologies: list[DetectedTechnologyRecord] = []
        best_conf = 0.0
        best_method = EvidenceMethod.DOM

        for platform_name in ALL_REVIEW_PLATFORMS:
            inds = by_platform[platform_name]
            raw_inds = raw_by_platform[platform_name] or inds

            if not inds:
                confidence_breakdown[platform_name] = {
                    "detected": False, "confidence": 0.0, "indicators_count": 0,
                    "active_usage_proved": False, "qualification": "Not observed on analyzed pages",
                }
                continue

            has_strong_script = any(i.signal_type == "script_url" and i.strength == "strong" for i in inds)
            has_strong_dom = any(i.signal_type in ("dom_element", "dom_attribute") and i.strength == "strong" for i in inds)
            has_medium = any(i.strength == "medium" for i in inds)
            has_weak_only = all(i.strength == "weak" for i in inds)

            if has_strong_script and has_strong_dom:
                conf = 0.85
                qualification = "Public script and widget embed detected (presence verified; active store review collection not proved)"
                method = EvidenceMethod.URL
                status = EvidenceStatus.FOUND
            elif has_strong_script:
                conf = 0.75
                qualification = "Public vendor script marker detected (presence verified; active store review collection not proved)"
                method = EvidenceMethod.URL
                status = EvidenceStatus.FOUND
            elif has_strong_dom:
                conf = 0.75
                qualification = "Public widget element/attribute detected (presence verified; active store review collection not proved)"
                method = EvidenceMethod.DOM
                status = EvidenceStatus.FOUND
            elif has_medium:
                conf = 0.60
                qualification = "Inline script/global reference detected (unverified/possible presence; active usage not proved)"
                method = inds[0].method
                status = EvidenceStatus.UNVERIFIED
            elif has_weak_only:
                conf = 0.40
                qualification = "Generic/weak marker detected (unverified/inconclusive)"
                method = inds[0].method
                status = EvidenceStatus.UNVERIFIED
            else:
                conf = 0.50
                qualification = "Ambiguous marker detected"
                method = inds[0].method
                status = EvidenceStatus.UNVERIFIED

            platform_source_urls = list(
                dict.fromkeys(i.source_url for i in raw_inds if i.source_url)
            )
            tech_source_url = platform_source_urls[0] if platform_source_urls else source_url

            if status == EvidenceStatus.FOUND:
                detected_platforms.append(platform_name)
                tech_evidence = "; ".join(
                    f"{i.signal_type}:{i.indicator_name}={i.matched_value}" for i in inds
                )[:500]
                detected_technologies.append(
                    DetectedTechnologyRecord(
                        category="review",
                        name=platform_name,
                        confidence=confidence_to_tier(conf),
                        evidence=tech_evidence or qualification,
                        source_url=tech_source_url,
                    )
                )
            else:
                unverified_platforms.append(platform_name)

            if conf > best_conf:
                best_conf = conf
                best_method = method

            confidence_breakdown[platform_name] = {
                "detected": status == EvidenceStatus.FOUND,
                "confidence": conf,
                "status": status.value,
                "indicators": [i.indicator_name for i in inds],
                "active_usage_proved": False,
                "qualification": qualification,
                "source_url": tech_source_url,
                "source_urls": platform_source_urls,
            }

        if detected_platforms:
            primary_val = ", ".join(detected_platforms)
            primary_status = EvidenceStatus.FOUND
            primary_conf = best_conf
            primary_method = best_method
            qualification_str = f"Detected public markers for {primary_val} (presence only; active store usage not proved)"
        elif unverified_platforms:
            primary_val = None
            primary_status = EvidenceStatus.UNVERIFIED
            primary_conf = best_conf
            primary_method = best_method
            qualification_str = f"Possible unverified markers for {', '.join(unverified_platforms)} (inconclusive)"
        else:
            primary_val = None
            primary_status = EvidenceStatus.NOT_OBSERVED
            primary_conf = 1.0
            primary_method = EvidenceMethod.DOM
            qualification_str = "No public review app markers observed on analyzed pages"

        summary = EvidenceRecord(
            field="detected_technologies",
            value=primary_val,
            status=primary_status,
            source_url=source_url,
            observed_at=observed_at,
            method=primary_method,
            confidence=primary_conf,
        )

        return ReviewDetectionResult(
            evidence=summary,
            detected_platforms=detected_platforms,
            unverified_platforms=unverified_platforms,
            matched_indicators=matched_indicators,
            confidence_breakdown=confidence_breakdown,
            records={},
            detected_technologies=detected_technologies,
            active_usage_proved=False,
            evidence_qualification=qualification_str,
            raw_indicators=list(effective_raw),
            detector_version=DETECTOR_VERSION,
            rule_version=RULE_VERSION,
        )

    def _build_status_result(
        self,
        status: EvidenceStatus,
        source_url: str,
        observed_at: datetime,
        qualification: str,
    ) -> ReviewDetectionResult:
        """Construct a clean, schema-adhering result for empty or non-accessible states."""
        summary = EvidenceRecord(
            field="detected_technologies",
            value=None,
            status=status,
            source_url=source_url,
            observed_at=observed_at,
            method=EvidenceMethod.DOM,
            confidence=1.0,
        )
        return ReviewDetectionResult(
            evidence=summary,
            detected_platforms=[],
            unverified_platforms=[],
            matched_indicators=[],
            confidence_breakdown={"status": status.value},
            records={},
            detected_technologies=[],
            active_usage_proved=False,
            evidence_qualification=qualification,
            raw_indicators=[],
            detector_version=DETECTOR_VERSION,
            rule_version=RULE_VERSION,
        )

    @staticmethod
    def _matches_pattern(text: str, pattern: str, is_regex: bool) -> bool:
        """Helper to match text using exact substring or regex case-insensitively."""
        if not text:
            return False
        if is_regex:
            return bool(re.search(pattern, text, flags=re.IGNORECASE))
        return pattern.lower() in text.lower()


def detect_review_apps(crawl_bundle: Any) -> ReviewDetectionResult:
    """Convenience functional helper to detect review apps across a crawl bundle."""
    return ReviewAppDetector().detect_from_crawl_bundle(crawl_bundle)
