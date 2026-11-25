"""Observation Metadata Extractor (Developer 3 - Scraping & Detection, Day 10).

Maps dynamic DOM and browser inspection signals from D2 CrawlRecord.observation_metadata
into canonical EvidenceRecords for:
- signup.email
- signup.sms
- signup.popup
- promotion.discount_offer
- promotion.discount_code (when supported by actual evidence)

Strictly adheres to the EvidenceRecord contract:
- Phone input alone is NOT claimed as proof of active SMS marketing or consent.
- Cookie banners and unrelated dialogs are NOT claimed as signup popups.
- Discount offers and codes are NOT fabricated; specific terms require visible evidence.
- Preserves D2 TriState semantics (OBSERVED, NOT_OBSERVED, UNKNOWN).
- Preserves access-state hierarchy and earliest fetch timestamps across crawl bundles.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Sequence

from scraper_detection.schemas.evidence import (
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    map_access_state,
    parse_iso_timestamp,
)

SUPPORTED_OBSERVATION_FIELDS: tuple[str, ...] = (
    "signup.email",
    "signup.sms",
    "signup.popup",
    "promotion.discount_offer",
    "promotion.discount_code",
)

# Regex patterns for newsletter / email signup context
NEWSLETTER_KEYWORDS = re.compile(
    r"\b(?:newsletter|subscribe|subscription|mailing\s*list|sign\s*up\s*for\s*(?:updates|email|deals|vip|news)|get\s*updates|join\s*(?:our\s*)?(?:club|list|family|community)|stay\s*in\s*touch|kmail|klaviyo|mailchimp)\b",
    re.I,
)

# Regex patterns for explicit SMS marketing / opt-in / consent
SMS_OPTIN_KEYWORDS = re.compile(
    r"\b(?:sms(?:\s*(?:opt-?in|updates?|alerts?|marketing|club|consent|deals?|vip))?|text\s*(?:messages?|alerts?|updates?|opt-?in|marketing|deals?)|mobile\s*(?:opt-?in|alerts?|updates?)|consent\s*to\s*receive\s*(?:sms|text)|phone\s*marketing|smsbump|attentive|postscript)\b",
    re.I,
)

# Regex patterns for promotional dialog / popup context
PROMOTION_KEYWORDS = re.compile(
    r"\b(?:sale|discount|offer|deal|promo|newsletter|subscribe|save|coupon|special)\b|\boff\b",
    re.I,
)

# Regex patterns for extracting visible discount offer text
DISCOUNT_OFFER_REGEX = re.compile(
    r"(?:"
    r"\b\d{1,3}%\s*(?:off|discount)\b"
    r"|\b(?:save|get)\s*(?:\$\s*\d+|\d+%\s*off|\d+\s*(?:dollars|inr|eur|gbp|usd))\b"
    r"|\b\$\s*\d+\s*(?:off|discount)\b"
    r"|\b(?:free\s+shipping(?:\s+on\s+orders\s+over\s+[\$₹€£]?\d+)?)\b"
    r"|\b(?:\d{1,3}%\s+off\s+your\s+first\s+order)\b"
    r"|\b(?:\$\s*\d+\s+off\s+your\s+first\s+order)\b"
    r"|\b(?:buy\s+\d+\s+get\s+\d+\s+free)\b"
    r")",
    re.I,
)

# Regex patterns for extracting visible discount codes
DISCOUNT_CODE_REGEX = re.compile(
    r"\b(?:use\s+code|coupon\s*code|promo\s*code|discount\s*code|code:?)\s*[:\-]?\s*['\"]?([A-Z0-9_-]{3,20})['\"]?\b",
    re.I,
)

NON_CODE_WORDS = {"CODE", "NONE", "HERE", "TEXT", "THIS", "WITH", "FREE", "SAVE", "OFF", "YOUR"}


def _parse_tristate(val: Any) -> str:
    """Normalize TriState, boolean, or string to 'observed', 'not_observed', or 'unknown'."""
    if val is None:
        return "not_observed"
    if isinstance(val, Enum):
        val = val.value
    if isinstance(val, str):
        v = val.strip().lower()
        if v in ("observed", "true", "yes", "1"):
            return "observed"
        if v in ("not_observed", "false", "no", "0"):
            return "not_observed"
        if v in ("unknown", "null", "none"):
            return "unknown"
    if val is True:
        return "observed"
    if val is False:
        return "not_observed"
    return "unknown"


@dataclass
class ExtractedObservations:
    """Represents mapped dynamic DOM observation signals adhering to EvidenceRecord contract."""

    records: dict[str, EvidenceRecord] = field(default_factory=dict)

    @property
    def email_signup_observed(self) -> bool:
        rec = self.records.get("signup.email")
        return bool(rec and rec.status == EvidenceStatus.FOUND)

    @property
    def sms_signup_observed(self) -> bool:
        rec = self.records.get("signup.sms")
        return bool(rec and rec.status == EvidenceStatus.FOUND)

    @property
    def popup_signup_observed(self) -> bool:
        rec = self.records.get("signup.popup")
        return bool(rec and rec.status == EvidenceStatus.FOUND)

    @property
    def discount_offer(self) -> str | None:
        rec = self.records.get("promotion.discount_offer")
        return rec.value if rec and rec.status == EvidenceStatus.FOUND else None

    @property
    def discount_code(self) -> str | None:
        rec = self.records.get("promotion.discount_code")
        return rec.value if rec and rec.status == EvidenceStatus.FOUND else None

    def get_record(self, field_name: str) -> EvidenceRecord | None:
        return self.records.get(field_name)

    def to_evidence_list(self) -> list[EvidenceRecord]:
        return list(self.records.values())

    def __getitem__(self, field_name: str) -> EvidenceRecord:
        return self.records[field_name]

    def __contains__(self, field_name: str) -> bool:
        return field_name in self.records


class ObservationExtractor:
    """Maps D2 ObservationMetadata from CrawlRecord and CrawlBundle into canonical EvidenceRecords."""

    def extract_from_observation_metadata(
        self,
        observation_metadata: Any,
        source_url: str = "",
        observed_at: datetime | None = None,
    ) -> ExtractedObservations:
        """Map a single observation_metadata container into ExtractedObservations."""
        if observed_at is None:
            observed_at = datetime.now(timezone.utc)

        if observation_metadata is None:
            return self._build_status_result(
                EvidenceStatus.NOT_OBSERVED, source_url, observed_at
            )

        # 1. Unpack metadata safely
        obs = observation_metadata
        nl_state = _parse_tristate(
            getattr(obs, "newsletter_form", None)
            or (obs.get("newsletter_form") if isinstance(obs, dict) else None)
        )
        email_state = _parse_tristate(
            getattr(obs, "email_input", None)
            or (obs.get("email_input") if isinstance(obs, dict) else None)
        )
        phone_state = _parse_tristate(
            getattr(obs, "phone_input", None)
            or (obs.get("phone_input") if isinstance(obs, dict) else None)
        )
        popup_state = _parse_tristate(
            getattr(obs, "promotional_popup", None)
            or (obs.get("promotional_popup") if isinstance(obs, dict) else None)
        )
        modal_state = _parse_tristate(
            getattr(obs, "dialog_modal", None)
            or (obs.get("dialog_modal") if isinstance(obs, dict) else None)
        )
        cookie_state = _parse_tristate(
            getattr(obs, "cookie_banner", None)
            or (obs.get("cookie_banner") if isinstance(obs, dict) else None)
        )

        actions: list[str] = list(
            getattr(obs, "observed_form_actions", None)
            or (obs.get("observed_form_actions") if isinstance(obs, dict) else None)
            or []
        )
        labels: list[str] = list(
            getattr(obs, "observed_input_labels", None)
            or (obs.get("observed_input_labels") if isinstance(obs, dict) else None)
            or []
        )
        extra: dict[str, Any] = dict(
            getattr(obs, "extra_signals", None)
            or (obs.get("extra_signals") if isinstance(obs, dict) else None)
            or {}
        )

        records_map: dict[str, EvidenceRecord] = {}

        # ---------------------------------------------------------------------
        # 1. Map signup.email
        # ---------------------------------------------------------------------
        records_map["signup.email"] = self._map_email_signup(
            nl_state, email_state, actions, labels, extra, source_url, observed_at
        )

        # ---------------------------------------------------------------------
        # 2. Map signup.sms
        # ---------------------------------------------------------------------
        records_map["signup.sms"] = self._map_sms_signup(
            phone_state, actions, labels, extra, source_url, observed_at
        )

        # ---------------------------------------------------------------------
        # 3. Map signup.popup
        # ---------------------------------------------------------------------
        records_map["signup.popup"] = self._map_signup_popup(
            popup_state, modal_state, cookie_state, actions, labels, extra, source_url, observed_at
        )

        # ---------------------------------------------------------------------
        # 4. Map promotion.discount_offer
        # ---------------------------------------------------------------------
        records_map["promotion.discount_offer"] = self._map_discount_offer(
            popup_state, labels, extra, source_url, observed_at
        )

        # ---------------------------------------------------------------------
        # 5. Map promotion.discount_code
        # ---------------------------------------------------------------------
        records_map["promotion.discount_code"] = self._map_discount_code(
            labels, extra, source_url, observed_at
        )

        return ExtractedObservations(records=records_map)

    def extract_from_crawl_record(self, record: Any) -> ExtractedObservations:
        """Extract observations from a D2 CrawlRecord object, dict, or duck-type."""
        now = datetime.now(timezone.utc)
        if record is None:
            return self._build_status_result(EvidenceStatus.NOT_OBSERVED, "", now)

        # Source URL
        source_url = getattr(record, "canonical_url", "") or getattr(record, "source_url", "")
        if not source_url and isinstance(record, dict):
            source_url = record.get("canonical_url") or record.get("source_url", "")

        # Fetch timestamp
        fetch_ts = getattr(record, "fetch_timestamp", None)
        if fetch_ts is None and isinstance(record, dict):
            fetch_ts = record.get("fetch_timestamp")
        observed_at = parse_iso_timestamp(fetch_ts) or now

        # Access state preservation
        access_state = getattr(record, "access_state", None)
        if access_state is None and isinstance(record, dict):
            access_state = record.get("access_state")

        inaccessible_status = map_access_state(access_state)
        if inaccessible_status is not None:
            return self._build_status_result(inaccessible_status, source_url, observed_at)

        # Observation metadata
        obs_meta = getattr(record, "observation_metadata", None)
        if obs_meta is None and isinstance(record, dict):
            obs_meta = record.get("observation_metadata")

        return self.extract_from_observation_metadata(
            observation_metadata=obs_meta,
            source_url=source_url,
            observed_at=observed_at,
        )

    def extract_from_crawl_records(self, records: Iterable[Any]) -> ExtractedObservations:
        """Aggregate observations across multiple CrawlRecords preserving positive evidence."""
        now = datetime.now(timezone.utc)
        record_list = list(records or [])
        if not record_list:
            return self._build_status_result(EvidenceStatus.NOT_OBSERVED, "", now)

        best_source_url = ""
        earliest_time: datetime | None = None
        has_accessible = False
        has_blocked = False
        has_unavailable = False
        has_error = False

        accessible_results: list[ExtractedObservations] = []

        for rec in record_list:
            # Check access state
            access_state = getattr(rec, "access_state", None) or (
                rec.get("access_state") if isinstance(rec, dict) else None
            )
            fetch_ts = getattr(rec, "fetch_timestamp", None) or (
                rec.get("fetch_timestamp") if isinstance(rec, dict) else None
            )

            rec_dt = parse_iso_timestamp(fetch_ts)
            if rec_dt is not None:
                if earliest_time is None or rec_dt < earliest_time:
                    earliest_time = rec_dt

            inaccessible_status = map_access_state(access_state)
            if inaccessible_status is None:
                has_accessible = True
                ext_res = self.extract_from_crawl_record(rec)
                accessible_results.append(ext_res)
                if not best_source_url and ext_res.records:
                    first_rec = next(iter(ext_res.records.values()))
                    best_source_url = first_rec.source_url
            elif inaccessible_status == EvidenceStatus.BLOCKED:
                has_blocked = True
            elif inaccessible_status == EvidenceStatus.UNAVAILABLE:
                has_unavailable = True
            elif inaccessible_status == EvidenceStatus.ERROR:
                has_error = True

        effective_time = earliest_time if earliest_time is not None else now

        # If no records were accessible: Blocked > Unavailable > Error
        if not has_accessible:
            aggregate_status = (
                EvidenceStatus.BLOCKED
                if has_blocked
                else EvidenceStatus.UNAVAILABLE
                if has_unavailable
                else EvidenceStatus.ERROR
            )
            return self._build_status_result(
                aggregate_status, best_source_url, effective_time
            )

        # Aggregate across accessible results without losing positive evidence
        combined_records: dict[str, EvidenceRecord] = {}

        for field_name in SUPPORTED_OBSERVATION_FIELDS:
            candidates: list[EvidenceRecord] = [
                res.records[field_name]
                for res in accessible_results
                if field_name in res.records
            ]

            if not candidates:
                combined_records[field_name] = EvidenceRecord(
                    field=field_name,
                    value=None,
                    status=EvidenceStatus.NOT_OBSERVED,
                    source_url=best_source_url,
                    observed_at=effective_time,
                    method=EvidenceMethod.DOM,
                    confidence=1.0,
                )
                continue

            # Prioritization for merging:
            # 1. FOUND candidate (prefer highest confidence / most specific value / earliest observation)
            found_candidates = [c for c in candidates if c.status == EvidenceStatus.FOUND]
            if found_candidates:
                # Prefer one with a specific non-generic value if available, then highest confidence, then earlier timestamp
                best = found_candidates[0]
                for c in found_candidates[1:]:
                    if c.confidence > best.confidence:
                        best = c
                    elif c.confidence == best.confidence:
                        # If one has specific discount value over generic placeholder
                        if c.value and "not parsed" in str(best.value or ""):
                            best = c
                        elif c.observed_at < best.observed_at:
                            best = c
                combined_records[field_name] = EvidenceRecord(
                    field=field_name,
                    value=best.value,
                    status=EvidenceStatus.FOUND,
                    source_url=best.source_url or best_source_url,
                    observed_at=effective_time,
                    method=best.method,
                    confidence=best.confidence,
                )
                continue

            # 2. UNVERIFIED candidate (takes precedence over NOT_OBSERVED when signals were ambiguous)
            unverified_candidates = [
                c for c in candidates if c.status == EvidenceStatus.UNVERIFIED
            ]
            if unverified_candidates:
                best = unverified_candidates[0]
                combined_records[field_name] = EvidenceRecord(
                    field=field_name,
                    value=best.value,
                    status=EvidenceStatus.UNVERIFIED,
                    source_url=best.source_url or best_source_url,
                    observed_at=effective_time,
                    method=best.method,
                    confidence=best.confidence,
                )
                continue

            # 3. NOT_OBSERVED candidate
            first = candidates[0]
            combined_records[field_name] = EvidenceRecord(
                field=field_name,
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url=first.source_url or best_source_url,
                observed_at=effective_time,
                method=first.method,
                confidence=1.0,
            )

        return ExtractedObservations(records=combined_records)

    def extract_from_crawl_bundle(self, crawl_bundle: Any) -> ExtractedObservations:
        """Extract observations from a D2 CrawlBundle object or dict."""
        records = getattr(crawl_bundle, "records", None) or (
            crawl_bundle.get("records") if isinstance(crawl_bundle, dict) else None
        )
        if records is None and isinstance(crawl_bundle, (list, tuple)):
            records = crawl_bundle
        return self.extract_from_crawl_records(records or [])

    # -------------------------------------------------------------------------
    # Internal Field Mappers
    # -------------------------------------------------------------------------

    def _map_email_signup(
        self,
        nl_state: str,
        email_state: str,
        actions: list[str],
        labels: list[str],
        extra: dict[str, Any],
        source_url: str,
        observed_at: datetime,
    ) -> EvidenceRecord:
        """Map newsletter_form, email_input, and action/label context to signup.email."""
        # Check action and label context
        combined_text = " ".join(actions + labels + [str(v) for v in extra.values()])
        has_newsletter_context = bool(NEWSLETTER_KEYWORDS.search(combined_text))

        if nl_state == "observed":
            return EvidenceRecord(
                field="signup.email",
                value="Newsletter subscription form observed",
                status=EvidenceStatus.FOUND,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.85 if email_state == "observed" else 0.80,
            )

        if email_state == "observed":
            if has_newsletter_context:
                return EvidenceRecord(
                    field="signup.email",
                    value="Email signup input with subscription context observed",
                    status=EvidenceStatus.FOUND,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.DOM,
                    confidence=0.80,
                )
            else:
                # Generic email input without newsletter / subscription context
                return EvidenceRecord(
                    field="signup.email",
                    value="Email input observed (newsletter subscription unverified)",
                    status=EvidenceStatus.UNVERIFIED,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.DOM,
                    confidence=0.50,
                )

        if nl_state == "unknown" or email_state == "unknown":
            return EvidenceRecord(
                field="signup.email",
                value=None,
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.50,
            )

        return EvidenceRecord(
            field="signup.email",
            value=None,
            status=EvidenceStatus.NOT_OBSERVED,
            source_url=source_url,
            observed_at=observed_at,
            method=EvidenceMethod.DOM,
            confidence=1.0,
        )

    def _map_sms_signup(
        self,
        phone_state: str,
        actions: list[str],
        labels: list[str],
        extra: dict[str, Any],
        source_url: str,
        observed_at: datetime,
    ) -> EvidenceRecord:
        """Map phone_input and explicit SMS opt-in/consent signals to signup.sms."""
        combined_text = " ".join(actions + labels + [str(v) for v in extra.values()])
        sms_match = SMS_OPTIN_KEYWORDS.search(combined_text)

        if sms_match:
            matched_phrase = sms_match.group(0).strip()
            return EvidenceRecord(
                field="signup.sms",
                value=f"SMS opt-in observed ({matched_phrase})",
                status=EvidenceStatus.FOUND,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.85 if phone_state == "observed" else 0.75,
            )

        if phone_state == "observed":
            # Generic phone input without explicit SMS marketing / consent evidence
            return EvidenceRecord(
                field="signup.sms",
                value="Phone input observed (SMS marketing opt-in not verified)",
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.50,
            )

        if phone_state == "unknown":
            return EvidenceRecord(
                field="signup.sms",
                value=None,
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.50,
            )

        return EvidenceRecord(
            field="signup.sms",
            value=None,
            status=EvidenceStatus.NOT_OBSERVED,
            source_url=source_url,
            observed_at=observed_at,
            method=EvidenceMethod.DOM,
            confidence=1.0,
        )

    def _map_signup_popup(
        self,
        popup_state: str,
        modal_state: str,
        cookie_state: str,
        actions: list[str],
        labels: list[str],
        extra: dict[str, Any],
        source_url: str,
        observed_at: datetime,
    ) -> EvidenceRecord:
        """Map promotional_popup and dialog_modal to signup.popup."""
        # If promotional popup was observed by D2 inspector (has promo/signup context)
        if popup_state == "observed":
            return EvidenceRecord(
                field="signup.popup",
                value="Promotional signup popup observed",
                status=EvidenceStatus.FOUND,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.85,
            )

        combined_text = " ".join(actions + labels + [str(v) for v in extra.values()])
        has_signup_context = bool(
            NEWSLETTER_KEYWORDS.search(combined_text) or PROMOTION_KEYWORDS.search(combined_text)
        )

        # Dialog modal observed: only signup.popup if relevant signup/promo context is present
        if modal_state == "observed":
            if has_signup_context:
                return EvidenceRecord(
                    field="signup.popup",
                    value="Signup dialog modal observed",
                    status=EvidenceStatus.FOUND,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.DOM,
                    confidence=0.80,
                )
            # Cookie banner alone or unrelated dialog without signup context is NOT a signup popup
            return EvidenceRecord(
                field="signup.popup",
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=1.0,
            )

        if popup_state == "unknown" or modal_state == "unknown":
            return EvidenceRecord(
                field="signup.popup",
                value=None,
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.50,
            )

        return EvidenceRecord(
            field="signup.popup",
            value=None,
            status=EvidenceStatus.NOT_OBSERVED,
            source_url=source_url,
            observed_at=observed_at,
            method=EvidenceMethod.DOM,
            confidence=1.0,
        )

    def _map_discount_offer(
        self,
        popup_state: str,
        labels: list[str],
        extra: dict[str, Any],
        source_url: str,
        observed_at: datetime,
    ) -> EvidenceRecord:
        """Map visible discount and promotional offer expressions to promotion.discount_offer."""
        # 1. Search labels and extra signals for explicit offer terms (e.g. "10% off", "Get $10 off")
        candidates = list(labels)
        for k in ("discount_offer", "offer", "discount_text", "promo_text"):
            if k in extra and extra[k]:
                candidates.append(str(extra[k]))

        for text in candidates:
            m = DISCOUNT_OFFER_REGEX.search(text)
            if m:
                # Clean up offer snippet
                matched_offer = m.group(0).strip()
                # If full label is concise and descriptive, use full label; otherwise use match
                offer_val = text.strip() if len(text.strip()) <= 45 else matched_offer
                return EvidenceRecord(
                    field="promotion.discount_offer",
                    value=offer_val,
                    status=EvidenceStatus.FOUND,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.DOM,
                    confidence=0.85,
                )

        # 2. Promotional popup observed, but no specific discount percentage/amount parsed
        if popup_state == "observed":
            return EvidenceRecord(
                field="promotion.discount_offer",
                value="Promotional offer observed (specific terms not parsed)",
                status=EvidenceStatus.FOUND,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.70,
            )

        if popup_state == "unknown":
            return EvidenceRecord(
                field="promotion.discount_offer",
                value=None,
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.50,
            )

        return EvidenceRecord(
            field="promotion.discount_offer",
            value=None,
            status=EvidenceStatus.NOT_OBSERVED,
            source_url=source_url,
            observed_at=observed_at,
            method=EvidenceMethod.DOM,
            confidence=1.0,
        )

    def _map_discount_code(
        self,
        labels: list[str],
        extra: dict[str, Any],
        source_url: str,
        observed_at: datetime,
    ) -> EvidenceRecord:
        """Map visible discount/promo codes to promotion.discount_code."""
        # Check explicit extra_signals first
        for k in ("discount_code", "coupon_code", "promo_code", "code"):
            if k in extra and extra[k]:
                val = str(extra[k]).strip().upper()
                if val not in NON_CODE_WORDS and len(val) >= 3:
                    return EvidenceRecord(
                        field="promotion.discount_code",
                        value=val,
                        status=EvidenceStatus.FOUND,
                        source_url=source_url,
                        observed_at=observed_at,
                        method=EvidenceMethod.DOM,
                        confidence=0.85,
                    )

        # Search labels for "use code CODE", "coupon code: CODE", etc.
        for text in labels:
            m = DISCOUNT_CODE_REGEX.search(text)
            if m:
                code_cand = m.group(1).strip().upper()
                if code_cand not in NON_CODE_WORDS and len(code_cand) >= 3:
                    return EvidenceRecord(
                        field="promotion.discount_code",
                        value=code_cand,
                        status=EvidenceStatus.FOUND,
                        source_url=source_url,
                        observed_at=observed_at,
                        method=EvidenceMethod.DOM,
                        confidence=0.85,
                    )

        # Never invent a discount code
        return EvidenceRecord(
            field="promotion.discount_code",
            value=None,
            status=EvidenceStatus.NOT_OBSERVED,
            source_url=source_url,
            observed_at=observed_at,
            method=EvidenceMethod.DOM,
            confidence=1.0,
        )

    def _build_status_result(
        self,
        status: EvidenceStatus,
        source_url: str,
        observed_at: datetime,
    ) -> ExtractedObservations:
        """Build a clean result set for non-accessible, empty, or unobserved states."""
        records: dict[str, EvidenceRecord] = {}
        for fld in SUPPORTED_OBSERVATION_FIELDS:
            records[fld] = EvidenceRecord(
                field=fld,
                value=None,
                status=status,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=1.0 if status in (EvidenceStatus.NOT_OBSERVED, EvidenceStatus.BLOCKED, EvidenceStatus.UNAVAILABLE, EvidenceStatus.ERROR) else 0.50,
            )
        return ExtractedObservations(records=records)


def extract_observation_signals(crawl_bundle: Any) -> ExtractedObservations:
    """Convenience functional helper to extract observation signals across a crawl bundle."""
    return ObservationExtractor().extract_from_crawl_bundle(crawl_bundle)
