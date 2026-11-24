"""SMS Platform Detector (Developer 3 - Scraping & Detection, Day 9).

Deterministic SMS marketing platform detection for SMSBump using observable
public script URLs, DOM elements, data attributes, and embed markers.
Strictly adheres to the EvidenceRecord contract:
- Public script and embed markers represent detectable integration presence,
  NOT proof of active store configuration or active SMS campaign usage.
- Output is evidence-qualified with conservative confidence scores.
- Generic occurrences of words like "sms" or "smsbump" in arbitrary page text
  are strictly ignored to prevent false positives.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Sequence

from bs4 import BeautifulSoup

from scraper_detection.schemas.evidence import (
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    map_access_state,
    parse_iso_timestamp,
)

SMS_SMSBUMP = "SMSBump"


@dataclass(frozen=True)
class SMSFingerprintRule:
    """Definition of an SMS tool fingerprint rule."""

    platform: str
    signal_type: str  # "script_url", "dom_element", "inline_script", "dom_attribute"
    indicator_name: str
    pattern: str
    strength: str = "strong"  # "strong", "medium", "weak"
    is_regex: bool = True
    method: EvidenceMethod = EvidenceMethod.URL


@dataclass(frozen=True)
class SMSFingerprintIndicator:
    """Represents a single matched SMS fingerprint indicator with full provenance."""

    platform: str
    signal_type: str
    indicator_name: str
    matched_value: str
    strength: str
    method: EvidenceMethod
    source_url: str = ""
    active_usage_proved: bool = False  # Client-side markers do not prove active campaign usage


# Structured rule definitions for SMSBump
SMS_RULES: tuple[SMSFingerprintRule, ...] = (
    # Script URL markers
    SMSFingerprintRule(
        SMS_SMSBUMP, "script_url", "smsbump_cdn_script",
        r"(?:cdn\.)?smsbump\.com/(?:shopify|assets|view|widget|js)/",
    ),
    SMSFingerprintRule(
        SMS_SMSBUMP, "script_url", "smsbump_vendor_script",
        r"(?:cdn\.)?smsbump\.com",
    ),
    SMSFingerprintRule(
        SMS_SMSBUMP, "script_url", "smsbump_yotpo_script",
        r"smsbump\.yotpo\.com",
    ),
    # DOM Element / Container markers
    SMSFingerprintRule(
        SMS_SMSBUMP, "dom_element", "smsbump_form_widget",
        r"\bsmsbump-(?:subscription-form|checkout|widget|embed-form|floating-widget)\b",
        method=EvidenceMethod.DOM,
    ),
    SMSFingerprintRule(
        SMS_SMSBUMP, "dom_attribute", "smsbump_data_attribute",
        r"data-smsbump(?:-[a-z0-9_-]+)?",
        method=EvidenceMethod.DOM,
    ),
    # Inline scripts / Global variables
    SMSFingerprintRule(
        SMS_SMSBUMP, "inline_script", "smsbump_init_call",
        r"(?:smsbump\s*\.\s*(?:init|track|showForm)\b|window\s*\.\s*smsbump\b|SMSBump\s*\.\s*init\b)",
        strength="medium",
        method=EvidenceMethod.REGEX,
    ),
    # Weak DOM markers
    SMSFingerprintRule(
        SMS_SMSBUMP, "dom_element", "smsbump_generic_class",
        r"\bsmsbump\b",
        strength="weak",
        method=EvidenceMethod.DOM,
    ),
)


@dataclass
class SMSDetectionResult:
    """Outcome of SMS platform detection containing evidence and matched indicators."""

    evidence: EvidenceRecord
    detected_platforms: list[str] = field(default_factory=list)
    unverified_platforms: list[str] = field(default_factory=list)
    matched_indicators: list[SMSFingerprintIndicator] = field(default_factory=list)
    confidence_breakdown: dict[str, Any] = field(default_factory=dict)
    records: dict[str, EvidenceRecord] = field(default_factory=dict)
    active_usage_proved: bool = False
    evidence_qualification: str = ""

    def to_evidence(self) -> EvidenceRecord:
        return self.evidence

    def to_evidence_list(self) -> list[EvidenceRecord]:
        return list(self.records.values())

    @property
    def is_found(self) -> bool:
        return self.evidence.status == EvidenceStatus.FOUND

    def is_platform_detected(self, platform_name: str) -> bool:
        return platform_name in self.detected_platforms


class SMSDetector:
    """Deterministic, conservative SMS platform detector for SMSBump."""

    def __init__(self, rules: Sequence[SMSFingerprintRule] = SMS_RULES) -> None:
        self.rules = tuple(rules)

    def detect_from_html(
        self,
        html: str,
        source_url: str = "",
        observed_at: datetime | None = None,
        script_urls: Sequence[str] | None = None,
    ) -> SMSDetectionResult:
        """Detect SMS platforms from HTML and script URLs."""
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
        )

        return self._evaluate_sms_scores(
            matched_indicators=matched,
            source_url=source_url,
            observed_at=observed_at,
        )

    def detect_from_crawl_record(self, record: Any) -> SMSDetectionResult:
        """Detect SMS platforms from a D2 CrawlRecord object, dict, or duck-type."""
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

    def detect_from_crawl_records(self, records: Iterable[Any]) -> SMSDetectionResult:
        """Aggregate SMS indicators across multiple CrawlRecords (e.g. CrawlBundle)."""
        all_matched_indicators: list[SMSFingerprintIndicator] = []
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
            if res.matched_indicators:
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

        # Deduplicate indicators
        seen_keys: set[tuple[str, str, str]] = set()
        deduped: list[SMSFingerprintIndicator] = []
        for ind in all_matched_indicators:
            key = (ind.platform, ind.indicator_name, ind.matched_value)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped.append(ind)

        return self._evaluate_sms_scores(
            matched_indicators=deduped,
            source_url=best_source_url,
            observed_at=effective_time,
        )

    def detect_from_crawl_bundle(self, crawl_bundle: Any) -> SMSDetectionResult:
        """Detect SMS platforms from a D2 CrawlBundle object or dict."""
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
    ) -> list[SMSFingerprintIndicator]:
        """Inspect HTML, scripts, attributes against SMS fingerprint rules."""
        matched: list[SMSFingerprintIndicator] = []

        # Script sources from DOM and extra passed scripts
        script_srcs = [s["src"].strip() for s in soup.find_all("script", src=True) if s.get("src")]
        if extra_script_urls:
            script_srcs.extend(s.strip() for s in extra_script_urls if s and s.strip())

        # Inline scripts
        inline_scripts = [s.get_text() for s in soup.find_all("script") if not s.get("src") and s.get_text()]
        inline_blob = "\n".join(inline_scripts)

        # DOM classes and IDs
        dom_elements = [
            f"id={el.get('id', '')} class={' '.join(el.get('class', [])) if isinstance(el.get('class'), list) else str(el.get('class', ''))}"
            for el in soup.find_all(lambda tag: tag.get("class") or tag.get("id"))
        ]

        # DOM data attributes
        dom_attrs: list[str] = []
        for tag in soup.find_all(True):
            for attr in tag.attrs:
                if attr.startswith("data-smsbump"):
                    dom_attrs.append(f"{attr}={tag.attrs[attr]}")

        def add_indicator(rule: SMSFingerprintRule, val: str):
            matched.append(
                SMSFingerprintIndicator(
                    platform=rule.platform,
                    signal_type=rule.signal_type,
                    indicator_name=rule.indicator_name,
                    matched_value=val,
                    strength=rule.strength,
                    method=rule.method,
                    source_url=source_url,
                    active_usage_proved=False,
                )
            )

        for rule in self.rules:
            if rule.signal_type == "script_url":
                for src in script_srcs:
                    if self._matches_pattern(src, rule.pattern, rule.is_regex):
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

    def _evaluate_sms_scores(
        self,
        matched_indicators: list[SMSFingerprintIndicator],
        source_url: str,
        observed_at: datetime,
    ) -> SMSDetectionResult:
        """Evaluate matched indicators for SMS platforms and construct evidence-qualified records."""
        by_platform: dict[str, list[SMSFingerprintIndicator]] = {
            SMS_SMSBUMP: [],
        }
        for ind in matched_indicators:
            if ind.platform in by_platform:
                by_platform[ind.platform].append(ind)

        detected_platforms: list[str] = []
        unverified_platforms: list[str] = []
        confidence_breakdown: dict[str, Any] = {}
        records_map: dict[str, EvidenceRecord] = {}
        best_conf = 0.0
        best_method = EvidenceMethod.DOM

        for platform_name in (SMS_SMSBUMP,):
            inds = by_platform[platform_name]
            field_key = f"technology.{platform_name.lower()}"

            if not inds:
                records_map[field_key] = EvidenceRecord(
                    field=field_key, value=None, status=EvidenceStatus.NOT_OBSERVED,
                    source_url=source_url, observed_at=observed_at,
                    method=EvidenceMethod.DOM, confidence=1.0,
                )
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
                qualification = "Public script and widget embed detected (presence verified; active store campaign not proved)"
                method = EvidenceMethod.URL
                status = EvidenceStatus.FOUND
            elif has_strong_script:
                conf = 0.75
                qualification = "Public vendor script marker detected (presence verified; active store campaign not proved)"
                method = EvidenceMethod.URL
                status = EvidenceStatus.FOUND
            elif has_strong_dom:
                conf = 0.75
                qualification = "Public widget element/attribute detected (presence verified; active store campaign not proved)"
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

            if status == EvidenceStatus.FOUND:
                detected_platforms.append(platform_name)
            else:
                unverified_platforms.append(platform_name)

            if conf > best_conf:
                best_conf = conf
                best_method = method

            records_map[field_key] = EvidenceRecord(
                field=field_key,
                value=platform_name if status == EvidenceStatus.FOUND else None,
                status=status,
                source_url=inds[0].source_url or source_url,
                observed_at=observed_at,
                method=method,
                confidence=conf,
            )
            confidence_breakdown[platform_name] = {
                "detected": status == EvidenceStatus.FOUND,
                "confidence": conf,
                "status": status.value,
                "indicators": [i.indicator_name for i in inds],
                "active_usage_proved": False,
                "qualification": qualification,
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
            qualification_str = "No public SMS platform markers observed on analyzed pages"

        summary = EvidenceRecord(
            field="technology.sms_platform",
            value=primary_val,
            status=primary_status,
            source_url=source_url,
            observed_at=observed_at,
            method=primary_method,
            confidence=primary_conf,
        )
        records_map["technology.sms_platform"] = summary

        return SMSDetectionResult(
            evidence=summary,
            detected_platforms=detected_platforms,
            unverified_platforms=unverified_platforms,
            matched_indicators=matched_indicators,
            confidence_breakdown=confidence_breakdown,
            records=records_map,
            active_usage_proved=False,
            evidence_qualification=qualification_str,
        )

    def _build_status_result(
        self,
        status: EvidenceStatus,
        source_url: str,
        observed_at: datetime,
        qualification: str,
    ) -> SMSDetectionResult:
        """Construct a clean, schema-adhering result for empty or non-accessible states."""
        records = {
            "technology.sms_platform": EvidenceRecord(
                field="technology.sms_platform", value=None, status=status,
                source_url=source_url, observed_at=observed_at, method=EvidenceMethod.DOM, confidence=1.0,
            ),
            "technology.smsbump": EvidenceRecord(
                field="technology.smsbump", value=None, status=status,
                source_url=source_url, observed_at=observed_at, method=EvidenceMethod.DOM, confidence=1.0,
            ),
        }
        return SMSDetectionResult(
            evidence=records["technology.sms_platform"],
            detected_platforms=[],
            unverified_platforms=[],
            matched_indicators=[],
            confidence_breakdown={"status": status.value},
            records=records,
            active_usage_proved=False,
            evidence_qualification=qualification,
        )

    @staticmethod
    def _matches_pattern(text: str, pattern: str, is_regex: bool) -> bool:
        """Helper to match text using exact substring or regex case-insensitively."""
        if not text:
            return False
        if is_regex:
            return bool(re.search(pattern, text, flags=re.IGNORECASE))
        return pattern.lower() in text.lower()


def detect_sms_platforms(crawl_bundle: Any) -> SMSDetectionResult:
    """Convenience functional helper to detect SMS platforms across a crawl bundle."""
    return SMSDetector().detect_from_crawl_bundle(crawl_bundle)
