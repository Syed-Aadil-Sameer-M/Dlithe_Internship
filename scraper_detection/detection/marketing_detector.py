"""Marketing Platform Detector (Developer 3 - Scraping & Detection, Day 8).

Deterministic marketing platform detection for Klaviyo and Mailchimp using
observable public script URLs, form actions, inline script markers, and DOM classes.
Strictly adheres to the EvidenceRecord contract:
- Public script and embed markers represent detectable integration presence, NOT proof
  of active store configuration or campaign usage.
- Output is evidence-qualified with conservative confidence scores.
- Generic occurrences of words like "klaviyo" or "mailchimp" in body text are ignored.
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

MARKETING_KLAVIYO = "Klaviyo"
MARKETING_MAILCHIMP = "Mailchimp"

DETECTOR_VERSION = "1.0"
RULE_VERSION = "1.0"


@dataclass(frozen=True)
class MarketingFingerprintRule:
    """Explicit, maintainable definition of a marketing tool fingerprint rule."""

    platform: str
    signal_type: str  # "script_url", "form_action", "inline_script", "dom_element"
    indicator_name: str
    pattern: str
    strength: str = "strong"
    is_regex: bool = True
    method: EvidenceMethod = EvidenceMethod.URL


@dataclass(frozen=True)
class MarketingFingerprintIndicator:
    """Represents a single matched marketing fingerprint indicator with full provenance."""

    platform: str
    signal_type: str
    indicator_name: str
    matched_value: str
    strength: str
    method: EvidenceMethod
    source_url: str = ""
    observed_at: datetime | None = None
    active_usage_proved: bool = False  # Client-side markers do not prove active campaign usage


# Structured rule dictionary for Klaviyo & Mailchimp
MARKETING_RULES: tuple[MarketingFingerprintRule, ...] = (
    # Klaviyo Rules
    MarketingFingerprintRule(MARKETING_KLAVIYO, "script_url", "klaviyo_onsite_script", r"(?:^|\.)static\.klaviyo\.com/onsite/js/klaviyo\.js"),
    MarketingFingerprintRule(MARKETING_KLAVIYO, "script_url", "klaviyo_cdn_script", r"(?:^|\.)(?:static-tracking\.klaviyo\.com|(?:fast\.)?a\.klaviyo\.com)(?:/|$)"),
    MarketingFingerprintRule(MARKETING_KLAVIYO, "form_action", "klaviyo_subscribe_action", r"(?:^|\.)manage\.kmail-lists\.com/subscriptions/subscribe", method=EvidenceMethod.DOM),
    MarketingFingerprintRule(MARKETING_KLAVIYO, "form_action", "klaviyo_ajax_action", r"(?:^|\.)manage\.kmail-lists\.com/ajax/subscriptions/subscribe", method=EvidenceMethod.DOM),
    MarketingFingerprintRule(MARKETING_KLAVIYO, "dom_element", "klaviyo_form_class", r"(?<![a-zA-Z0-9_-])klaviyo-form(?:-[a-zA-Z0-9_-]+)?(?![a-zA-Z0-9_-])", strength="medium", method=EvidenceMethod.DOM),
    MarketingFingerprintRule(MARKETING_KLAVIYO, "dom_element", "klaviyo_bis_trigger", r"(?<![a-zA-Z0-9_-])klaviyo-bis-trigger(?![a-zA-Z0-9_-])", strength="medium", method=EvidenceMethod.DOM),
    MarketingFingerprintRule(MARKETING_KLAVIYO, "inline_script", "klaviyo_learnq_push", r"(?:_learnq\s*\.\s*push\b|_learnq\s*=\s*window\._learnq)", strength="medium", method=EvidenceMethod.REGEX),
    MarketingFingerprintRule(MARKETING_KLAVIYO, "inline_script", "klaviyo_identify_call", r"\bklaviyo\s*\.\s*(?:identify|track)\b", strength="medium", method=EvidenceMethod.REGEX),

    # Mailchimp Rules
    MarketingFingerprintRule(MARKETING_MAILCHIMP, "script_url", "mailchimp_chimpstatic", r"(?:^|\.)chimpstatic\.com(?:/|$)"),
    MarketingFingerprintRule(MARKETING_MAILCHIMP, "script_url", "mailchimp_embed_js", r"(?:^|\.)downloads\.mailchimp\.com/js/signup-forms/popup/embed\.js"),
    MarketingFingerprintRule(MARKETING_MAILCHIMP, "script_url", "mailchimp_validator_js", r"(?:^|\.)s3\.amazonaws\.com/downloads\.mailchimp\.com/js/mc-validate\.js"),
    MarketingFingerprintRule(MARKETING_MAILCHIMP, "form_action", "mailchimp_subscribe_action", r"(?:^|\.)[a-zA-Z0-9\-]+\.list-manage\.com/subscribe/post", method=EvidenceMethod.DOM),
    MarketingFingerprintRule(MARKETING_MAILCHIMP, "dom_element", "mailchimp_embed_signup", r"(?<![a-zA-Z0-9_-])mc_embed_signup(?![a-zA-Z0-9_-])", strength="medium", method=EvidenceMethod.DOM),
    MarketingFingerprintRule(MARKETING_MAILCHIMP, "dom_element", "mailchimp_field_group", r"(?<![a-zA-Z0-9_-])mc-field-group(?![a-zA-Z0-9_-])", strength="medium", method=EvidenceMethod.DOM),
    MarketingFingerprintRule(MARKETING_MAILCHIMP, "dom_element", "mailchimp_embedded_subscribe", r"(?<![a-zA-Z0-9_-])mc-embedded-subscribe(?![a-zA-Z0-9_-])", strength="medium", method=EvidenceMethod.DOM),
    MarketingFingerprintRule(MARKETING_MAILCHIMP, "inline_script", "mailchimp_fnames_array", r"window\s*\.\s*fnames\s*=\s*new\s+Array", strength="medium", method=EvidenceMethod.REGEX),
    MarketingFingerprintRule(MARKETING_MAILCHIMP, "inline_script", "mailchimp_eval_scripts", r"\bmc\s*\.\s*evalScripts\b", strength="medium", method=EvidenceMethod.REGEX),
)


@dataclass
class MarketingDetectionResult:
    """Outcome of marketing platform detection containing evidence and matched indicators."""

    evidence: EvidenceRecord
    detected_platforms: list[str] = field(default_factory=list)
    matched_indicators: list[MarketingFingerprintIndicator] = field(default_factory=list)
    confidence_breakdown: dict[str, Any] = field(default_factory=dict)
    records: dict[str, EvidenceRecord] = field(default_factory=dict)
    detected_technologies: list[DetectedTechnologyRecord] = field(default_factory=list)
    active_usage_proved: bool = False
    evidence_qualification: str = ""
    raw_indicators: list[MarketingFingerprintIndicator] = field(default_factory=list)
    detector_version: str = DETECTOR_VERSION
    rule_version: str = RULE_VERSION
    unverified_platforms: list[str] = field(default_factory=list)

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


class MarketingDetector:
    """Deterministic, conservative marketing platform detector for Klaviyo and Mailchimp."""

    def __init__(self, rules: Sequence[MarketingFingerprintRule] = MARKETING_RULES) -> None:
        self.rules = tuple(rules)

    def detect_from_html(
        self,
        html: str,
        source_url: str = "",
        observed_at: datetime | None = None,
        script_urls: Sequence[str] | None = None,
        observed_form_actions: Sequence[str] | None = None,
    ) -> MarketingDetectionResult:
        """Detect marketing platforms from HTML, script URLs, and form actions."""
        if observed_at is None:
            observed_at = datetime.now(timezone.utc)

        if not html or not html.strip():
            if not script_urls and not observed_form_actions:
                return self._build_status_result(
                    EvidenceStatus.NOT_OBSERVED, source_url, observed_at,
                    "No content or signals available for inspection",
                )

        soup = BeautifulSoup(html or "", "html.parser")
        matched = self._collect_matched_indicators(
            soup=soup,
            raw_html=html or "",
            extra_script_urls=script_urls,
            extra_form_actions=observed_form_actions,
            source_url=source_url,
            observed_at=observed_at,
        )

        return self._evaluate_marketing_scores(
            matched_indicators=matched,
            source_url=source_url,
            observed_at=observed_at,
            raw_indicators=matched,
        )

    def detect_from_crawl_record(self, record: Any) -> MarketingDetectionResult:
        """Detect marketing platforms from a D2 CrawlRecord object, dict, or duck-type."""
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

        obs_meta = getattr(record, "observation_metadata", None) or (record.get("observation_metadata") if isinstance(record, dict) else None)
        observed_actions: list[str] = []
        if obs_meta:
            actions = getattr(obs_meta, "observed_form_actions", None) or (obs_meta.get("observed_form_actions") if isinstance(obs_meta, dict) else None)
            if actions:
                observed_actions = list(actions)

        return self.detect_from_html(
            html=html,
            source_url=source_url,
            observed_at=observed_at,
            script_urls=script_urls,
            observed_form_actions=observed_actions,
        )

    def detect_from_crawl_records(self, records: Iterable[Any]) -> MarketingDetectionResult:
        """Aggregate marketing indicators across multiple CrawlRecords (e.g. CrawlBundle)."""
        all_matched_indicators: list[MarketingFingerprintIndicator] = []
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
        raw_indicators: list[MarketingFingerprintIndicator] = []
        # Deduplicate indicators for scoring stability
        seen_keys: set[tuple[str, str, str]] = set()
        deduped: list[MarketingFingerprintIndicator] = []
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

        return self._evaluate_marketing_scores(
            matched_indicators=deduped,
            source_url=matched_source_url,
            observed_at=effective_time,
            raw_indicators=raw_indicators,
        )

    def detect_from_crawl_bundle(self, crawl_bundle: Any) -> MarketingDetectionResult:
        """Detect marketing platforms from a D2 CrawlBundle object or dict."""
        records = getattr(crawl_bundle, "records", None) or (crawl_bundle.get("records") if isinstance(crawl_bundle, dict) else None)
        if records is None and isinstance(crawl_bundle, (list, tuple)):
            records = crawl_bundle
        return self.detect_from_crawl_records(records or [])

    def _collect_matched_indicators(
        self,
        soup: BeautifulSoup,
        raw_html: str,
        extra_script_urls: Sequence[str] | None = None,
        extra_form_actions: Sequence[str] | None = None,
        source_url: str = "",
        observed_at: datetime | None = None,
    ) -> list[MarketingFingerprintIndicator]:
        """Inspect HTML, scripts, forms, and attributes against marketing rules."""
        matched: list[MarketingFingerprintIndicator] = []

        script_srcs = [s["src"].strip() for s in soup.find_all("script", src=True) if s.get("src")]
        if extra_script_urls:
            script_srcs.extend(s.strip() for s in extra_script_urls if s and s.strip())

        form_actions = [f["action"].strip() for f in soup.find_all("form", action=True) if f.get("action")]
        if extra_form_actions:
            form_actions.extend(a.strip() for a in extra_form_actions if a and a.strip())

        inline_blob = extract_inline_js_text(soup)

        dom_elements = [
            f"id={el.get('id', '')} class={' '.join(el.get('class', [])) if isinstance(el.get('class'), list) else str(el.get('class', ''))}"
            for el in soup.find_all(lambda tag: tag.get("class") or tag.get("id"))
        ]

        def add_indicator(rule: MarketingFingerprintRule, val: str):
            matched.append(
                MarketingFingerprintIndicator(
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
            elif rule.signal_type == "form_action":
                for action in form_actions:
                    if self._matches_pattern(extract_url_match_target(action), rule.pattern, rule.is_regex):
                        add_indicator(rule, action)
                        break
            elif rule.signal_type == "inline_script":
                if inline_blob and self._matches_pattern(inline_blob, rule.pattern, rule.is_regex):
                    add_indicator(rule, rule.pattern)
            elif rule.signal_type == "dom_element":
                for el_str in dom_elements:
                    if self._matches_pattern(el_str, rule.pattern, rule.is_regex):
                        add_indicator(rule, el_str.strip())
                        break

        return matched

    def _evaluate_marketing_scores(
        self,
        matched_indicators: list[MarketingFingerprintIndicator],
        source_url: str,
        observed_at: datetime,
        raw_indicators: list[MarketingFingerprintIndicator] | None = None,
    ) -> MarketingDetectionResult:
        """Evaluate matched indicators per platform and construct evidence-qualified records."""
        effective_raw = raw_indicators if raw_indicators is not None else matched_indicators
        by_platform: dict[str, list[MarketingFingerprintIndicator]] = {
            MARKETING_KLAVIYO: [],
            MARKETING_MAILCHIMP: [],
        }
        raw_by_platform: dict[str, list[MarketingFingerprintIndicator]] = {
            MARKETING_KLAVIYO: [],
            MARKETING_MAILCHIMP: [],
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

        for platform_name in (MARKETING_KLAVIYO, MARKETING_MAILCHIMP):
            inds = by_platform[platform_name]
            raw_inds = raw_by_platform[platform_name] or inds

            if not inds:
                confidence_breakdown[platform_name] = {
                    "detected": False, "confidence": 0.0, "indicators_count": 0,
                    "active_usage_proved": False, "qualification": "Not observed on analyzed pages",
                }
                continue

            has_script = any(i.signal_type == "script_url" and i.strength == "strong" for i in inds)
            has_form = any(i.signal_type == "form_action" and i.strength == "strong" for i in inds)
            has_medium = any(i.strength == "medium" for i in inds)

            if has_script and has_form:
                conf = 0.85
                qualification = "Public script and form action detected (presence verified; active store configuration not proved)"
                method = EvidenceMethod.URL
                status = EvidenceStatus.FOUND
            elif has_form:
                conf = 0.80
                qualification = "Public form action detected (presence verified; active store configuration not proved)"
                method = EvidenceMethod.DOM
                status = EvidenceStatus.FOUND
            elif has_script:
                conf = 0.75
                qualification = "Public script marker detected (presence verified; active store configuration not proved)"
                method = EvidenceMethod.URL
                status = EvidenceStatus.FOUND
            elif has_medium:
                conf = 0.60
                qualification = "Public DOM/script variable indicator detected (unverified/possible presence; active store configuration not proved)"
                method = inds[0].method
                status = EvidenceStatus.UNVERIFIED
            else:
                conf = 0.50
                qualification = "Weak/ambiguous indicator detected (unverified/inconclusive)"
                method = inds[0].method
                status = EvidenceStatus.UNVERIFIED

            platform_source_urls = list(
                dict.fromkeys(i.source_url for i in raw_inds if i.source_url)
            )
            tech_source_url = platform_source_urls[0] if platform_source_urls else source_url

            if status == EvidenceStatus.FOUND and conf >= 0.70:
                detected_platforms.append(platform_name)
                tech_evidence = "; ".join(
                    f"{i.signal_type}:{i.indicator_name}={i.matched_value}" for i in inds
                )[:500]
                detected_technologies.append(
                    DetectedTechnologyRecord(
                        category="marketing",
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
            qualification_str = "No public marketing platform markers observed on analyzed pages"

        summary = EvidenceRecord(
            field="detected_technologies",
            value=primary_val,
            status=primary_status,
            source_url=source_url,
            observed_at=observed_at,
            method=primary_method,
            confidence=primary_conf,
        )

        return MarketingDetectionResult(
            evidence=summary,
            detected_platforms=detected_platforms,
            matched_indicators=matched_indicators,
            confidence_breakdown=confidence_breakdown,
            records={},
            detected_technologies=detected_technologies,
            active_usage_proved=False,
            evidence_qualification=qualification_str,
            raw_indicators=list(effective_raw),
            detector_version=DETECTOR_VERSION,
            rule_version=RULE_VERSION,
            unverified_platforms=unverified_platforms,
        )

    def _build_status_result(
        self,
        status: EvidenceStatus,
        source_url: str,
        observed_at: datetime,
        qualification: str,
    ) -> MarketingDetectionResult:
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
        return MarketingDetectionResult(
            evidence=summary,
            detected_platforms=[],
            matched_indicators=[],
            confidence_breakdown={"status": status.value},
            records={},
            detected_technologies=[],
            active_usage_proved=False,
            evidence_qualification=qualification,
            raw_indicators=[],
            detector_version=DETECTOR_VERSION,
            rule_version=RULE_VERSION,
            unverified_platforms=[],
        )

    @staticmethod
    def _matches_pattern(text: str, pattern: str, is_regex: bool) -> bool:
        """Helper to match text using exact substring or regex case-insensitively."""
        if not text:
            return False
        if is_regex:
            return bool(re.search(pattern, text, flags=re.IGNORECASE))
        return pattern.lower() in text.lower()


def detect_marketing_platforms(crawl_bundle: Any) -> MarketingDetectionResult:
    """Convenience functional helper to detect marketing platforms across a crawl bundle."""
    return MarketingDetector().detect_from_crawl_bundle(crawl_bundle)
