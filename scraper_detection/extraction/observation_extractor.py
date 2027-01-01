"""Observation Metadata Extractor (Developer 3 - Scraping & Detection, Day 10).

Maps dynamic DOM and browser inspection signals from D2 CrawlRecord.observation_metadata
into canonical EvidenceRecords for:
- has_email_popup
- has_sms_optin
- has_discount_offer
- discount_text_sample

Internal-only signals (not emitted as DB fields):
- signup.popup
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

from bs4 import BeautifulSoup

from scraper_detection.schemas.evidence import (
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    map_access_state,
    parse_iso_timestamp,
    status_to_db_value,
)

SUPPORTED_OBSERVATION_FIELDS: tuple[str, ...] = (
    "has_email_popup",
    "has_sms_optin",
    "has_discount_offer",
    "discount_text_sample",
)

INTERNAL_OBSERVATION_FIELDS: tuple[str, ...] = (
    "signup.popup",
    "promotion.discount_code",
)

# Diagnostic keys inside D2 ObservationMetadata.extra_signals that must NEVER
# be treated as positive keyword evidence for signup/SMS/popup inference.
DIAGNOSTIC_EXTRA_KEYS: frozenset[str] = frozenset({
    "scroll_observation",
    "inspection_error",
    "page_readiness",
    "deadline_timeout",
    "crawl_error",
})

# Regex patterns for newsletter / email signup context
NEWSLETTER_KEYWORDS = re.compile(
    r"\b(?:newsletter|subscribe|subscription|mailing\s*list|sign\s*up\s*for\s*(?:updates|email|deals|vip|news)|get\s*updates|join\s*(?:our\s*)?(?:club|list|family|community)|stay\s*in\s*touch|kmail|klaviyo|mailchimp)\b",
    re.I,
)

NEWSLETTER_NEGATION_REGEX = re.compile(
    r"\b(?:no|not|without|never|don't|do\s+not)\s+(?:send\w*\s+|subscribe\w*\s+|have\s+|offer\w*\s+|join\w*\s+|use\s+for\s+)?(?:any\s+)?(?:newsletter|marketing\s+emails?|promotional\s+emails?|mailing\s+list)\b",
    re.I,
)

# Regex patterns for explicit SMS marketing / opt-in / consent
SMS_OPTIN_KEYWORDS = re.compile(
    r"\b(?:sms(?:\s*(?:opt-?in|updates?|alerts?|marketing|club|consent|deals?|vip))?|text\s*(?:messages?|alerts?|updates?|opt-?in|marketing|deals?)|mobile\s*(?:opt-?in|alerts?|updates?)|consent\s*to\s*receive\s*(?:sms|text)|phone\s*marketing|smsbump|attentive|postscript)\b",
    re.I,
)

SMS_NEGATION_REGEX = re.compile(
    r"\b(?:no|not|without|never|don't|do\s+not)\s+(?:support\w*\s+|offer\w*\s+|send\w*\s+|have\s+|provide\w*\s+)?(?:any\s+)?(?:sms|text\s*(?:messages?|alerts?|updates?))\b",
    re.I,
)

# Regex patterns for promotional dialog / popup context
PROMOTION_KEYWORDS = re.compile(
    r"\b(?:sale|discount|offer|deal|promo|newsletter|subscribe|save|coupon|special)\b|\boff\b",
    re.I,
)

# Regex patterns for extracting visible discount offer text (most specific first)
DISCOUNT_OFFER_REGEX = re.compile(
    r"(?:"
    r"\b\d{1,3}%\s+off\s+your\s+first\s+order\b"
    r"|(?:^|(?<!\w))[\$₹€£]\s*\d+(?:\.\d+)?\s+off\s+your\s+first\s+order\b"
    r"|\b(?:save|get)\s+(?:\d{1,3}%\s*(?:off|discount)|(?:[\$₹€£]\s*)?\d+(?:\.\d+)?(?:\s*(?:off|dollars|inr|eur|gbp|usd))?)\s+(?:on\s+)?your\s+first\s+order\b"
    r"|\bfree\s+shipping\s+on\s+orders\s+over\s+[\$₹€£]?\d+(?:\.\d+)?\b"
    r"|\bbuy\s+\d+\s+get\s+\d+\s+free\b"
    r"|\b\d{1,3}%\s*(?:off|discount)\b"
    r"|(?:^|(?<!\w))[\$₹€£]\s*\d+(?:\.\d+)?\s*(?:off|discount)\b"
    r"|\b(?:save|get)\s+(?:[\$₹€£]\s*\d+(?:\.\d+)?|\d{1,3}%\s*off|\d+(?:\.\d+)?\s*(?:dollars|inr|eur|gbp|usd))\b"
    r"|\bfree\s+shipping\b"
    r")",
    re.I,
)

# Negation phrases that invalidate nearby discount / promo claims
DISCOUNT_NEGATION_REGEX = re.compile(
    r"\b(?:no|not|without|never|don't|do\s+not)\s+(?:offer\w*\s+|have\s+|run\s+|provide\s+|include\s+)?(?:any\s+)?(?:discounts?(?!\s*codes?\b)|promo(?:tion)?s?(?!\s*codes?\b)|offers?|free\s+shipping)\b",
    re.I,
)

# Negation phrases that invalidate nearby promo/coupon code claims
CODE_NEGATION_REGEX = re.compile(
    r"\b(?:no|not|without|never|don't|do\s+not)\s+(?:need\w*\s+|require\w*\s+|offer\w*\s+|have\s+|accept\w*\s+|provide\s+)?(?:any\s+)?(?:promo(?:tion)?\s*codes?|discount\s*codes?|coupon\s*codes?|coupons?)\b",
    re.I,
)

# Expired / ended offer phrasing must NOT be promoted to currently active FOUND offers
EXPIRED_OFFER_REGEX = re.compile(
    r"\b(?:expired|ended|no\s+longer\s+(?:valid|active|available)|offer\s+(?:has\s+)?(?:expired|ended|closed)|promo(?:tion)?\s+(?:has\s+)?(?:expired|ended|closed))\b",
    re.I,
)

# Ambiguous promotional wording inside dedicated offer fields/popups stays UNVERIFIED
AMBIGUOUS_OFFER_REGEX = re.compile(
    r"\b(?:special\s+(?:deal|deals|offer|offers|savings)|seasonal\s+(?:deal|deals|offer|offers|savings)|vip\s+(?:deal|offer|perks)|limited[\s-]+time\s+(?:deal|deals|promo|offer|savings))\b",
    re.I,
)

# Cookie/consent-only text detector to prevent words like "save preferences" or "turn off"
# inside a cookie dialog from being misclassified as promotional signup popups.
COOKIE_CONTEXT_REGEX = re.compile(
    r"\b(?:cookie|cookies|gdpr|ccpa|consent|privacy\s+(?:preferences|settings|choices))\b",
    re.I,
)
SIGNUP_MODAL_PROMO_KEYWORDS = re.compile(
    r"\b(?:sale|discount|offer|deal|promo(?:tion)?|coupon|newsletter|subscribe|subscription|sign\s*up)\b|\b\d{1,3}%\s*off\b|[\$₹€£]\s*\d+\s*off\b",
    re.I,
)

# Regex patterns for extracting visible discount/coupon codes without false positives
DISCOUNT_CODE_EXPLICIT_REGEX = re.compile(
    r"\b(?:use|enter|apply|with)\s+(?:(?:promo|coupon|discount|voucher)\s+)?code\s*[:\-]?\s*['\"]?([A-Za-z0-9_-]{3,20})['\"]?\b"
    r"|\b(?:coupon|promo(?:tional)?|discount|voucher)\s*code\s*[:\-]?\s*['\"]?([A-Za-z0-9_-]{3,20})['\"]?\b"
    r"|\b(?<!zip\s)(?<!postal\s)(?<!area\s)(?<!country\s)(?<!status\s)(?<!error\s)(?<!http\s)(?<!qr\s)(?<!bar\s)(?<!source\s)(?<!hs\s)(?<!sku\s)(?<!product\s)(?<!item\s)(?<!dress\s)code\s*[:\-]\s*['\"]?([A-Za-z0-9_-]{3,20})['\"]?\b",
    re.I,
)

NON_CODE_WORDS = {
    "CODE", "NONE", "HERE", "TEXT", "THIS", "WITH", "FREE", "SAVE", "OFF", "YOUR",
    "THE", "AND", "FOR", "NOW", "TODAY", "CART", "ORDER", "APPLY", "ENTER",
}

POPUP_BANNER_SELECTORS: tuple[str, ...] = (
    "dialog",
    "[role='dialog']",
    "[role='alertdialog']",
    "[aria-modal='true']",
    ".popup",
    "[class*='popup' i]",
    "[class*='promo' i]",
    "[class*='announcement' i]",
    "[id*='popup' i]",
    "[id*='promo' i]",
    "[id*='announcement' i]",
)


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
class ObservationScope:
    """Explicit scope and observation-window provenance for dynamic DOM observations.

    Distinguishes current-page and scanned-page observations from store-wide absence claims,
    preserving per-page observation windows, inspected URLs, and incomplete coverage flags.
    """

    scope_type: str = "observed_pages"
    inspected_page_urls: list[str] = field(default_factory=list)
    inaccessible_page_urls: list[str] = field(default_factory=list)
    observation_windows: list[dict[str, Any]] = field(default_factory=list)
    page_observations: list[dict[str, Any]] = field(default_factory=list)
    coverage_complete: bool = False
    exhaustive_absence_claimed: bool = False
    scope_note: str = (
        "Observations reflect only inspected accessible pages and recorded observation windows; "
        "non-observation does not claim exhaustive store-wide absence."
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "scope_type": self.scope_type,
            "inspected_page_urls": list(self.inspected_page_urls),
            "inaccessible_page_urls": list(self.inaccessible_page_urls),
            "observation_windows": list(self.observation_windows),
            "page_observations": list(self.page_observations),
            "coverage_complete": self.coverage_complete,
            "exhaustive_absence_claimed": self.exhaustive_absence_claimed,
            "scope_note": self.scope_note,
        }


@dataclass
class ExtractedObservations:
    """Represents mapped dynamic DOM observation signals adhering to EvidenceRecord contract."""

    records: dict[str, EvidenceRecord] = field(default_factory=dict)
    internal_records: dict[str, EvidenceRecord] = field(default_factory=dict)
    scope: ObservationScope | None = None

    @property
    def email_signup_observed(self) -> bool:
        rec = self.records.get("has_email_popup")
        return bool(rec and rec.status == EvidenceStatus.FOUND)

    @property
    def has_email_popup(self) -> bool:
        return self.email_signup_observed

    @property
    def sms_signup_observed(self) -> bool:
        rec = self.records.get("has_sms_optin")
        return bool(rec and rec.status == EvidenceStatus.FOUND)

    @property
    def has_sms_optin(self) -> bool:
        return self.sms_signup_observed

    @property
    def popup_signup_observed(self) -> bool:
        rec = self.internal_records.get("signup.popup")
        return bool(rec and rec.status == EvidenceStatus.FOUND)

    @property
    def has_discount_offer(self) -> bool:
        rec = self.records.get("has_discount_offer")
        return bool(rec and rec.status == EvidenceStatus.FOUND)

    @property
    def discount_text_sample(self) -> str | None:
        rec = self.records.get("discount_text_sample")
        return rec.value if rec and rec.status == EvidenceStatus.FOUND else None

    @property
    def discount_offer(self) -> str | None:
        return self.discount_text_sample

    @property
    def discount_code(self) -> str | None:
        rec = self.internal_records.get("promotion.discount_code")
        return rec.value if rec and rec.status == EvidenceStatus.FOUND else None

    def get_record(self, field_name: str) -> EvidenceRecord | None:
        return self.records.get(field_name)

    def get_internal_record(self, field_name: str) -> EvidenceRecord | None:
        return self.internal_records.get(field_name)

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
        visible_page_evidence: Sequence[str] | None = None,
    ) -> ExtractedObservations:
        """Map a single observation_metadata container into ExtractedObservations."""
        if observed_at is None:
            observed_at = datetime.now(timezone.utc)

        visible_evidence = [v.strip() for v in (visible_page_evidence or ()) if isinstance(v, str) and v.strip()]

        if observation_metadata is None and not visible_evidence:
            empty_res = self._build_status_result(
                EvidenceStatus.NOT_OBSERVED, source_url, observed_at
            )
            empty_res.scope = ObservationScope(
                scope_type="current_page",
                inspected_page_urls=[source_url] if source_url else [],
                inaccessible_page_urls=[],
                observation_windows=[
                    {
                        "source_url": source_url,
                        "observed_at": observed_at.isoformat(),
                        "window_complete": True,
                    }
                ]
                if source_url
                else [],
                coverage_complete=bool(source_url),
                exhaustive_absence_claimed=False,
            )
            return empty_res

        # 1. Unpack metadata safely
        obs = observation_metadata
        nl_state = self._get_tristate(obs, "newsletter_form")
        email_state = self._get_tristate(obs, "email_input")
        phone_state = self._get_tristate(obs, "phone_input")
        popup_state = self._get_tristate(obs, "promotional_popup")
        modal_state = self._get_tristate(obs, "dialog_modal")
        cookie_state = self._get_tristate(obs, "cookie_banner")

        actions: list[str] = self._get_str_list(obs, "observed_form_actions")
        labels: list[str] = self._get_str_list(obs, "observed_input_labels")
        extra: dict[str, Any] = self._get_extra_dict(obs)

        # Propagate UNKNOWN from D2 scroll_observation signals or incomplete window / inspection error
        scroll_obs = extra.get("scroll_observation")
        window_complete = True
        if isinstance(scroll_obs, dict):
            if scroll_obs.get("window_complete") is False:
                window_complete = False
            scroll_signals = scroll_obs.get("signals")
            if isinstance(scroll_signals, dict):
                if nl_state == "not_observed" and str(scroll_signals.get("newsletter_form", "")).lower() == "unknown":
                    nl_state = "unknown"
                if email_state == "not_observed" and str(scroll_signals.get("email_input", "")).lower() == "unknown":
                    email_state = "unknown"
                if phone_state == "not_observed" and str(scroll_signals.get("phone_input", "")).lower() == "unknown":
                    phone_state = "unknown"
                if popup_state == "not_observed" and str(scroll_signals.get("promotional_popup", "")).lower() == "unknown":
                    popup_state = "unknown"
                if modal_state == "not_observed" and str(scroll_signals.get("dialog_modal", "")).lower() == "unknown":
                    modal_state = "unknown"

        has_readiness_failure = False
        pr = extra.get("page_readiness")
        if isinstance(pr, str) and pr.strip().lower() in ("incomplete", "timeout", "timed_out", "error", "failed"):
            has_readiness_failure = True
        elif isinstance(pr, dict):
            pr_status = str(pr.get("status", "")).strip().lower()
            if (
                pr.get("timed_out") is True
                or pr.get("settle_timed_out") is True
                or pr.get("incomplete") is True
                or pr.get("ready") is False
                or pr_status in ("incomplete", "timeout", "timed_out", "error", "failed")
            ):
                has_readiness_failure = True

        has_diag_failure = bool(
            extra.get("inspection_error")
            or extra.get("deadline_timeout")
            or extra.get("crawl_error")
            or has_readiness_failure
        )
        if not window_complete or has_diag_failure:
            if nl_state == "not_observed":
                nl_state = "unknown"
            if email_state == "not_observed":
                email_state = "unknown"
            if phone_state == "not_observed":
                phone_state = "unknown"
            if popup_state == "not_observed":
                popup_state = "unknown"
            if modal_state == "not_observed":
                modal_state = "unknown"

        window_entry: dict[str, Any] = {
            "source_url": source_url,
            "observed_at": observed_at.isoformat(),
            "window_complete": window_complete and not has_diag_failure,
        }
        if isinstance(scroll_obs, dict):
            window_entry["scroll_observation"] = dict(scroll_obs)
        for diag_key in ("page_readiness", "deadline_timeout", "inspection_error", "crawl_error"):
            if diag_key in extra and extra[diag_key] is not None:
                window_entry[diag_key] = extra[diag_key]

        records_map: dict[str, EvidenceRecord] = {}
        internal_map: dict[str, EvidenceRecord] = {}

        # ---------------------------------------------------------------------
        # 1. Map has_email_popup (uses newsletter_form, email_input, actions, labels)
        # ---------------------------------------------------------------------
        records_map["has_email_popup"] = self._map_email_signup(
            nl_state, email_state, actions, labels, source_url, observed_at
        )

        # ---------------------------------------------------------------------
        # 2. Map has_sms_optin (uses phone_input, actions, labels)
        # ---------------------------------------------------------------------
        records_map["has_sms_optin"] = self._map_sms_signup(
            phone_state, actions, labels, source_url, observed_at
        )

        # ---------------------------------------------------------------------
        # 3. Internal popup signal (kept internal; not merged into has_email_popup)
        # ---------------------------------------------------------------------
        internal_map["signup.popup"] = self._map_signup_popup(
            popup_state, modal_state, cookie_state, actions, labels, extra, source_url, observed_at
        )

        # ---------------------------------------------------------------------
        # 4. Map has_discount_offer and discount_text_sample
        # ---------------------------------------------------------------------
        offer_rec, sample_rec = self._map_discount_offer_and_sample(
            popup_state, modal_state, labels, extra, visible_evidence, source_url, observed_at
        )
        records_map["has_discount_offer"] = offer_rec
        records_map["discount_text_sample"] = sample_rec

        # ---------------------------------------------------------------------
        # 5. Internal promotion.discount_code (not emitted as DB field)
        # ---------------------------------------------------------------------
        internal_map["promotion.discount_code"] = self._map_discount_code(
            popup_state, labels, extra, visible_evidence, source_url, observed_at
        )

        page_obs_entry = self._build_page_observation_summary(
            source_url=source_url,
            observed_at=observed_at,
            records_map=records_map,
            internal_map=internal_map,
            window_complete=window_complete and not has_diag_failure,
        )

        scope = ObservationScope(
            scope_type="current_page",
            inspected_page_urls=[source_url] if source_url else [],
            inaccessible_page_urls=[],
            observation_windows=[window_entry] if (source_url or scroll_obs or has_diag_failure) else [],
            page_observations=[page_obs_entry] if source_url else [],
            coverage_complete=window_complete and not has_diag_failure,
            exhaustive_absence_claimed=False,
            scope_note=(
                "Current-page observation within recorded browser window; "
                "non-observation does not assert store-wide absence."
                if (window_complete and not has_diag_failure)
                else "Incomplete observation window or page inspection error; non-positive signals preserved as Unverified."
            ),
        )

        return ExtractedObservations(records=records_map, internal_records=internal_map, scope=scope)

    def extract_from_crawl_record(
        self,
        record: Any,
        *,
        _soup: BeautifulSoup | None = None,
        _dom_index: Any = None,
    ) -> ExtractedObservations:
        """Extract observations from a D2 CrawlRecord object, dict, or duck-type."""
        now = datetime.now(timezone.utc)
        if record is None:
            return self._build_status_result(EvidenceStatus.NOT_OBSERVED, "", now)

        # Source URL (preserve canonical_url priority per Day 10 contract)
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
            res_inacc = self._build_status_result(inaccessible_status, source_url, observed_at)
            res_inacc.scope = ObservationScope(
                scope_type="current_page",
                inspected_page_urls=[],
                inaccessible_page_urls=[source_url] if source_url else [],
                observation_windows=[],
                coverage_complete=False,
                exhaustive_absence_claimed=False,
                scope_note="Page was not accessible for dynamic observation; non-observation cannot be inferred.",
            )
            return res_inacc

        # Observation metadata
        obs_meta = getattr(record, "observation_metadata", None)
        if obs_meta is None and isinstance(record, dict):
            obs_meta = record.get("observation_metadata")

        rendered_html = getattr(record, "rendered_html", "") or (
            record.get("rendered_html", "") if isinstance(record, dict) else ""
        )
        visible_text = getattr(record, "visible_text", "") or (
            record.get("visible_text", "") if isinstance(record, dict) else ""
        )

        # Day 18: Accessible record with no metadata AND no captured HTML/text must not become
        # a false-negative NOT_OBSERVED; preserve UNAVAILABLE.
        if (
            obs_meta is None
            and (not isinstance(rendered_html, str) or not rendered_html.strip())
            and (not isinstance(visible_text, str) or not visible_text.strip())
        ):
            res_unavail = self._build_status_result(EvidenceStatus.UNAVAILABLE, source_url, observed_at)
            res_unavail.scope = ObservationScope(
                scope_type="current_page",
                inspected_page_urls=[],
                inaccessible_page_urls=[source_url] if source_url else [],
                observation_windows=[],
                coverage_complete=False,
                exhaustive_absence_claimed=False,
                scope_note="Accessible record lacked rendered HTML, visible text, and observation_metadata.",
            )
            return res_unavail

        # Available visible page evidence where appropriate
        visible_evidence = self._extract_visible_page_evidence(
            record, obs_meta, _soup=_soup, _dom_index=_dom_index
        )

        res = self.extract_from_observation_metadata(
            observation_metadata=obs_meta,
            source_url=source_url,
            observed_at=observed_at,
            visible_page_evidence=visible_evidence,
        )
        if res.scope:
            page_type = getattr(record, "page_type", None) or (
                record.get("page_type") if isinstance(record, dict) else None
            )
            pt_str = page_type.value if isinstance(page_type, Enum) else str(page_type or "")
            if pt_str:
                if res.scope.observation_windows:
                    res.scope.observation_windows[0]["page_type"] = pt_str
                if res.scope.page_observations:
                    res.scope.page_observations[0]["page_type"] = pt_str
        return res

    def extract_from_crawl_records(
        self,
        records: Iterable[Any],
        manifest: Any = None,
        *,
        _soups: dict[int, BeautifulSoup] | None = None,
        _dom_indices: dict[int, Any] | None = None,
    ) -> ExtractedObservations:
        """Aggregate observations across multiple CrawlRecords preserving positive evidence & scope."""
        now = datetime.now(timezone.utc)
        record_list = list(records or [])
        if not record_list:
            return self._build_status_result(EvidenceStatus.NOT_OBSERVED, "", now)

        best_source_url = ""
        first_source_url = ""
        blocked_source_url = ""
        unavailable_source_url = ""
        error_source_url = ""
        earliest_time: datetime | None = None
        has_accessible = False
        has_blocked = False
        has_unavailable = False
        has_error = False

        accessible_results: list[ExtractedObservations] = []
        inspected_urls: list[str] = []
        inaccessible_urls: list[str] = []
        observation_windows: list[dict[str, Any]] = []
        page_observations: list[dict[str, Any]] = []
        has_incomplete_window = False
        has_usable_observation_capture = False

        for rec in record_list:
            rec_url = getattr(rec, "canonical_url", "") or getattr(rec, "source_url", "")
            if not rec_url and isinstance(rec, dict):
                rec_url = rec.get("canonical_url") or rec.get("source_url", "")
            if not first_source_url and rec_url:
                first_source_url = rec_url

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
                rec_soup = _soups.get(id(rec)) if _soups is not None else None
                rec_index = _dom_indices.get(id(rec)) if _dom_indices is not None else None
                ext_res = self.extract_from_crawl_record(
                    rec, _soup=rec_soup, _dom_index=rec_index
                )
                # Distinguish missing capture (all records UNAVAILABLE) from real observations
                if all(r.status == EvidenceStatus.UNAVAILABLE for r in ext_res.records.values()):
                    has_unavailable = True
                    if rec_url and rec_url not in inaccessible_urls:
                        inaccessible_urls.append(rec_url)
                    if not unavailable_source_url and rec_url:
                        unavailable_source_url = rec_url
                else:
                    has_usable_observation_capture = True
                    accessible_results.append(ext_res)
                    if rec_url and rec_url not in inspected_urls:
                        inspected_urls.append(rec_url)
                    if ext_res.scope:
                        observation_windows.extend(ext_res.scope.observation_windows)
                        page_observations.extend(ext_res.scope.page_observations)
                        if not ext_res.scope.coverage_complete:
                            has_incomplete_window = True
                    if not best_source_url and ext_res.records:
                        first_rec = next(iter(ext_res.records.values()))
                        best_source_url = first_rec.source_url
            else:
                if rec_url and rec_url not in inaccessible_urls:
                    inaccessible_urls.append(rec_url)
                if inaccessible_status == EvidenceStatus.BLOCKED:
                    has_blocked = True
                    if not blocked_source_url and rec_url:
                        blocked_source_url = rec_url
                elif inaccessible_status == EvidenceStatus.UNAVAILABLE:
                    has_unavailable = True
                    if not unavailable_source_url and rec_url:
                        unavailable_source_url = rec_url
                elif inaccessible_status == EvidenceStatus.ERROR:
                    has_error = True
                    if not error_source_url and rec_url:
                        error_source_url = rec_url

        effective_time = earliest_time if earliest_time is not None else now

        # Check manifest completeness so incomplete crawls are clearly flagged
        manifest_incomplete = False
        if manifest is not None:
            skipped = getattr(manifest, "skipped_urls", None) or (
                manifest.get("skipped_urls") if isinstance(manifest, dict) else None
            )
            failed = getattr(manifest, "failed_urls", None) or (
                manifest.get("failed_urls") if isinstance(manifest, dict) else None
            )
            total_disc = getattr(manifest, "total_discovered", None)
            if total_disc is None and isinstance(manifest, dict):
                total_disc = manifest.get("total_discovered")
            if skipped or failed or (isinstance(total_disc, int) and total_disc > len(inspected_urls)):
                manifest_incomplete = True

        coverage_complete = bool(
            has_usable_observation_capture
            and not inaccessible_urls
            and not has_incomplete_window
            and not manifest_incomplete
        )

        # If no records had usable accessible observation capture: Blocked > Unavailable > Error
        if not has_accessible or not has_usable_observation_capture:
            if has_blocked:
                aggregate_status = EvidenceStatus.BLOCKED
                inaccessible_url = blocked_source_url or first_source_url
            elif has_unavailable:
                aggregate_status = EvidenceStatus.UNAVAILABLE
                inaccessible_url = unavailable_source_url or first_source_url
            else:
                aggregate_status = EvidenceStatus.ERROR
                inaccessible_url = error_source_url or first_source_url

            inacc_bundle = self._build_status_result(
                aggregate_status, inaccessible_url, effective_time
            )
            inacc_bundle.scope = ObservationScope(
                scope_type="observed_pages",
                inspected_page_urls=[],
                inaccessible_page_urls=inaccessible_urls,
                observation_windows=[],
                coverage_complete=False,
                exhaustive_absence_claimed=False,
                scope_note="No accessible pages with usable HTML or observation metadata were available.",
            )
            return inacc_bundle

        # Aggregate across accessible results without losing positive evidence
        combined_records = self._aggregate_field_group(
            SUPPORTED_OBSERVATION_FIELDS,
            [res.records for res in accessible_results],
            best_source_url,
            effective_time,
        )
        combined_internal = self._aggregate_field_group(
            INTERNAL_OBSERVATION_FIELDS,
            [res.internal_records for res in accessible_results],
            best_source_url,
            effective_time,
        )

        scope = ObservationScope(
            scope_type="current_page" if len(inspected_urls) == 1 and not inaccessible_urls else "observed_pages",
            inspected_page_urls=inspected_urls,
            inaccessible_page_urls=inaccessible_urls,
            observation_windows=observation_windows,
            page_observations=page_observations,
            coverage_complete=coverage_complete,
            exhaustive_absence_claimed=False,
            scope_note=(
                "Observations reflect inspected accessible pages within recorded browser windows; "
                "conditional overlays not triggered during those windows are not claimed absent store-wide."
                if coverage_complete
                else "Partial crawl or incomplete observation window coverage; negative findings are scoped only to successfully scanned pages."
            ),
        )

        return ExtractedObservations(
            records=combined_records,
            internal_records=combined_internal,
            scope=scope,
        )

    def _aggregate_field_group(
        self,
        field_names: Sequence[str],
        result_maps: Sequence[dict[str, EvidenceRecord]],
        best_source_url: str,
        effective_time: datetime,
    ) -> dict[str, EvidenceRecord]:
        """Aggregate a group of EvidenceRecord fields across accessible pages."""
        combined: dict[str, EvidenceRecord] = {}
        for field_name in field_names:
            candidates: list[EvidenceRecord] = [
                rmap[field_name]
                for rmap in result_maps
                if field_name in rmap
            ]

            if not candidates:
                combined[field_name] = EvidenceRecord(
                    field=field_name,
                    value=None,
                    status=EvidenceStatus.NOT_OBSERVED,
                    source_url=best_source_url,
                    observed_at=effective_time,
                    method=EvidenceMethod.DOM,
                    confidence=1.0,
                )
                continue

            found_candidates = [c for c in candidates if c.status == EvidenceStatus.FOUND]
            if found_candidates:
                best = found_candidates[0]
                for c in found_candidates[1:]:
                    if c.confidence > best.confidence:
                        best = c
                    elif c.confidence == best.confidence and c.observed_at < best.observed_at:
                        best = c
                combined[field_name] = EvidenceRecord(
                    field=field_name,
                    value=best.value,
                    status=EvidenceStatus.FOUND,
                    source_url=best.source_url or best_source_url,
                    observed_at=effective_time,
                    method=best.method,
                    confidence=best.confidence,
                )
                continue

            unverified_candidates = [
                c for c in candidates if c.status == EvidenceStatus.UNVERIFIED
            ]
            if unverified_candidates:
                best = unverified_candidates[0]
                for c in unverified_candidates[1:]:
                    if c.value is not None and best.value is None:
                        best = c
                combined[field_name] = EvidenceRecord(
                    field=field_name,
                    value=best.value,
                    status=EvidenceStatus.UNVERIFIED,
                    source_url=best.source_url or best_source_url,
                    observed_at=effective_time,
                    method=best.method,
                    confidence=best.confidence,
                )
                continue

            first = candidates[0]
            combined[field_name] = EvidenceRecord(
                field=field_name,
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url=first.source_url or best_source_url,
                observed_at=effective_time,
                method=first.method,
                confidence=1.0,
            )
        return combined

    def extract_from_crawl_bundle(self, crawl_bundle: Any) -> ExtractedObservations:
        """Extract observations from a D2 CrawlBundle object or dict."""
        records = getattr(crawl_bundle, "records", None) or (
            crawl_bundle.get("records") if isinstance(crawl_bundle, dict) else None
        )
        manifest = getattr(crawl_bundle, "manifest", None) or (
            crawl_bundle.get("manifest") if isinstance(crawl_bundle, dict) else None
        )
        if records is None and isinstance(crawl_bundle, (list, tuple)):
            records = crawl_bundle
        return self.extract_from_crawl_records(records or [], manifest=manifest)

    # -------------------------------------------------------------------------
    # Helpers for Unpacking & Visible Page Evidence
    # -------------------------------------------------------------------------

    def _get_tristate(self, obs: Any, field_name: str) -> str:
        if obs is None:
            return "not_observed"
        if isinstance(obs, dict):
            return _parse_tristate(obs.get(field_name))
        return _parse_tristate(getattr(obs, field_name, None))

    def _get_str_list(self, obs: Any, field_name: str) -> list[str]:
        if obs is None:
            return []
        raw = obs.get(field_name) if isinstance(obs, dict) else getattr(obs, field_name, None)
        if not raw:
            return []
        return [str(x) for x in raw if x is not None and str(x).strip()]

    def _get_extra_dict(self, obs: Any) -> dict[str, Any]:
        if obs is None:
            return {}
        raw = obs.get("extra_signals") if isinstance(obs, dict) else getattr(obs, "extra_signals", None)
        return dict(raw) if isinstance(raw, dict) else {}

    def _relevant_extra_texts(
        self,
        extra: dict[str, Any],
        allowed_keys: tuple[str, ...] | None = None,
    ) -> list[str]:
        """Extract text values from relevant extra_signals entries, ignoring diagnostic keys."""
        texts: list[str] = []
        if allowed_keys is not None:
            for k in allowed_keys:
                val = extra.get(k)
                if isinstance(val, str) and val.strip():
                    texts.append(val.strip())
                elif isinstance(val, (list, tuple)):
                    texts.extend(str(item).strip() for item in val if str(item).strip())
            return texts

        for k, val in extra.items():
            if k in DIAGNOSTIC_EXTRA_KEYS:
                continue
            if isinstance(val, str) and val.strip():
                texts.append(val.strip())
            elif isinstance(val, (list, tuple)):
                texts.extend(str(item).strip() for item in val if str(item).strip())
        return texts

    def _extract_visible_page_evidence(
        self,
        record: Any,
        obs_meta: Any,
        *,
        _soup: BeautifulSoup | None = None,
        _dom_index: Any = None,
    ) -> list[str]:
        """Extract visible promotional/discount evidence from CrawlRecord when appropriate."""
        snippets: list[str] = []

        rendered_html = getattr(record, "rendered_html", "") or (
            record.get("rendered_html", "") if isinstance(record, dict) else ""
        )
        visible_text = getattr(record, "visible_text", "") or (
            record.get("visible_text", "") if isinstance(record, dict) else ""
        )

        page_type = getattr(record, "page_type", None) or (
            record.get("page_type") if isinstance(record, dict) else None
        )
        page_type_str = (
            page_type.value if isinstance(page_type, Enum) else str(page_type or "")
        ).strip().lower()

        popup_state = self._get_tristate(obs_meta, "promotional_popup")
        modal_state = self._get_tristate(obs_meta, "dialog_modal")

        # 1. Inspect explicit popup / modal / announcement-banner elements in rendered_html
        if isinstance(rendered_html, str) and rendered_html.strip():
            try:
                if _dom_index is not None:
                    banner_elements = _dom_index.popup_banner_tags
                else:
                    soup = _soup if _soup is not None else BeautifulSoup(rendered_html, "html.parser")
                    banner_elements = soup.select(", ".join(POPUP_BANNER_SELECTORS))
                for el in banner_elements:
                    attrs_text = " ".join([
                        str(el.get("id") or ""),
                        " ".join(el.get("class") or []) if isinstance(el.get("class"), list) else str(el.get("class") or ""),
                        str(el.get("aria-label") or ""),
                    ]).lower()
                    if any(ck in attrs_text for ck in ("cookie", "consent", "gdpr")):
                        continue
                    txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
                    if txt and txt not in snippets:
                        snippets.append(txt)
            except Exception:
                pass

        # 2. Include visible_text when popup/modal observed or on non-catalog pages
        if isinstance(visible_text, str) and visible_text.strip():
            if popup_state == "observed" or modal_state == "observed" or page_type_str not in ("product", "collection"):
                for line in re.split(r"[\r\n]+", visible_text):
                    cleaned = re.sub(r"\s+", " ", line).strip()
                    if cleaned and cleaned not in snippets:
                        snippets.append(cleaned)

        return snippets

    # -------------------------------------------------------------------------
    # Internal Field Mappers
    # -------------------------------------------------------------------------

    def _build_page_observation_summary(
        self,
        *,
        source_url: str,
        observed_at: datetime,
        records_map: dict[str, EvidenceRecord],
        internal_map: dict[str, EvidenceRecord],
        window_complete: bool,
    ) -> dict[str, Any]:
        """Create a compact per-page observation summary retaining source URL and status provenance."""
        return {
            "source_url": source_url,
            "observed_at": observed_at.isoformat(),
            "window_complete": window_complete,
            "has_email_popup": status_to_db_value(records_map["has_email_popup"].status)
            if "has_email_popup" in records_map
            else "not_observed",
            "has_sms_optin": status_to_db_value(records_map["has_sms_optin"].status)
            if "has_sms_optin" in records_map
            else "not_observed",
            "signup_popup": status_to_db_value(internal_map["signup.popup"].status)
            if "signup.popup" in internal_map
            else "not_observed",
            "has_discount_offer": status_to_db_value(records_map["has_discount_offer"].status)
            if "has_discount_offer" in records_map
            else "not_observed",
            "discount_text_sample": (
                records_map["discount_text_sample"].value
                if "discount_text_sample" in records_map
                and records_map["discount_text_sample"].status == EvidenceStatus.FOUND
                else None
            ),
            "promotion_discount_code": (
                internal_map["promotion.discount_code"].value
                if "promotion.discount_code" in internal_map
                and internal_map["promotion.discount_code"].status == EvidenceStatus.FOUND
                else None
            ),
        }

    def _map_email_signup(
        self,
        nl_state: str,
        email_state: str,
        actions: list[str],
        labels: list[str],
        source_url: str,
        observed_at: datetime,
    ) -> EvidenceRecord:
        """Map newsletter_form, email_input, and action/label context to has_email_popup."""
        has_newsletter_context = any(
            not NEWSLETTER_NEGATION_REGEX.search(item) and NEWSLETTER_KEYWORDS.search(item)
            for item in actions + labels
        )

        if nl_state == "observed":
            return EvidenceRecord(
                field="has_email_popup",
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
                    field="has_email_popup",
                    value="Email signup input with subscription context observed",
                    status=EvidenceStatus.FOUND,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.DOM,
                    confidence=0.80,
                )
            # Generic email input without newsletter / subscription context
            return EvidenceRecord(
                field="has_email_popup",
                value="Email input observed (newsletter subscription unverified)",
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.50,
            )

        if nl_state == "unknown" or email_state == "unknown":
            return EvidenceRecord(
                field="has_email_popup",
                value=None,
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.50,
            )

        return EvidenceRecord(
            field="has_email_popup",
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
        source_url: str,
        observed_at: datetime,
    ) -> EvidenceRecord:
        """Map phone_input and explicit SMS opt-in/consent signals to has_sms_optin."""
        sms_match = None
        for item in actions + labels:
            if SMS_NEGATION_REGEX.search(item):
                continue
            m = SMS_OPTIN_KEYWORDS.search(item)
            if m:
                sms_match = m
                break

        if sms_match:
            matched_phrase = sms_match.group(0).strip()
            return EvidenceRecord(
                field="has_sms_optin",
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
                field="has_sms_optin",
                value="Phone input observed (SMS marketing opt-in not verified)",
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.50,
            )

        if phone_state == "unknown":
            return EvidenceRecord(
                field="has_sms_optin",
                value=None,
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.50,
            )

        return EvidenceRecord(
            field="has_sms_optin",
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
        """Map promotional_popup, dialog_modal, and relevant extra_signals to signup.popup."""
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

        relevant_extra = self._relevant_extra_texts(extra)
        has_signup_context = False
        for item in actions + labels + relevant_extra:
            if COOKIE_CONTEXT_REGEX.search(item) and not NEWSLETTER_KEYWORDS.search(item):
                continue
            if NEWSLETTER_KEYWORDS.search(item) or SIGNUP_MODAL_PROMO_KEYWORDS.search(item):
                has_signup_context = True
                break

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
            if popup_state == "unknown":
                return EvidenceRecord(
                    field="signup.popup",
                    value=None,
                    status=EvidenceStatus.UNVERIFIED,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.DOM,
                    confidence=0.50,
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

    def _map_discount_offer_and_sample(
        self,
        popup_state: str,
        modal_state: str,
        labels: list[str],
        extra: dict[str, Any],
        visible_evidence: list[str],
        source_url: str,
        observed_at: datetime,
    ) -> tuple[EvidenceRecord, EvidenceRecord]:
        """Map visible discount/offer evidence to has_discount_offer and discount_text_sample.

        A promotional popup alone does NOT prove a specific discount amount, offer
        validity, or eligibility. Only emit FOUND when actual observable discount/offer
        text supports it.
        """
        extra_candidates = self._relevant_extra_texts(
            extra,
            allowed_keys=("discount_offer", "offer", "discount_text", "promo_text", "promotion_text"),
        )
        dom_candidates = extra_candidates + list(labels)

        for text in dom_candidates:
            offer_val = self._extract_offer_snippet(text)
            if offer_val:
                return (
                    EvidenceRecord(
                        field="has_discount_offer",
                        value="Discount offer observed",
                        status=EvidenceStatus.FOUND,
                        source_url=source_url,
                        observed_at=observed_at,
                        method=EvidenceMethod.DOM,
                        confidence=0.85,
                    ),
                    EvidenceRecord(
                        field="discount_text_sample",
                        value=offer_val,
                        status=EvidenceStatus.FOUND,
                        source_url=source_url,
                        observed_at=observed_at,
                        method=EvidenceMethod.DOM,
                        confidence=0.85,
                    ),
                )

        for text in visible_evidence:
            offer_val = self._extract_offer_snippet(text)
            if offer_val:
                return (
                    EvidenceRecord(
                        field="has_discount_offer",
                        value="Discount offer observed",
                        status=EvidenceStatus.FOUND,
                        source_url=source_url,
                        observed_at=observed_at,
                        method=EvidenceMethod.REGEX,
                        confidence=0.80,
                    ),
                    EvidenceRecord(
                        field="discount_text_sample",
                        value=offer_val,
                        status=EvidenceStatus.FOUND,
                        source_url=source_url,
                        observed_at=observed_at,
                        method=EvidenceMethod.REGEX,
                        confidence=0.80,
                    ),
                )

        # Ambiguous or expired promotional text in popup / explicit promo fields -> UNVERIFIED (value=None)
        has_ambiguous_or_expired = any(
            not DISCOUNT_NEGATION_REGEX.search(txt)
            and (EXPIRED_OFFER_REGEX.search(txt) or AMBIGUOUS_OFFER_REGEX.search(txt))
            for txt in dom_candidates
        )
        if not has_ambiguous_or_expired and popup_state == "observed":
            has_ambiguous_or_expired = any(
                not DISCOUNT_NEGATION_REGEX.search(txt)
                and (EXPIRED_OFFER_REGEX.search(txt) or AMBIGUOUS_OFFER_REGEX.search(txt))
                for txt in visible_evidence
            )

        # Promotional popup observed, UNKNOWN, or expired/ambiguous promo text -> UNVERIFIED (value=None)
        if popup_state in ("observed", "unknown") or modal_state == "unknown" or has_ambiguous_or_expired:
            return (
                EvidenceRecord(
                    field="has_discount_offer",
                    value=None,
                    status=EvidenceStatus.UNVERIFIED,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.DOM,
                    confidence=0.50,
                ),
                EvidenceRecord(
                    field="discount_text_sample",
                    value=None,
                    status=EvidenceStatus.UNVERIFIED,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.DOM,
                    confidence=0.50,
                ),
            )

        return (
            EvidenceRecord(
                field="has_discount_offer",
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=1.0,
            ),
            EvidenceRecord(
                field="discount_text_sample",
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=1.0,
            ),
        )

    def _map_discount_code(
        self,
        popup_state: str,
        labels: list[str],
        extra: dict[str, Any],
        visible_evidence: list[str],
        source_url: str,
        observed_at: datetime,
    ) -> EvidenceRecord:
        """Map visible discount/promo codes to promotion.discount_code."""
        # 1. Explicit extra_signals keys
        for k in ("discount_code", "coupon_code", "promo_code", "code"):
            if k in extra and extra[k]:
                raw_val = str(extra[k]).strip()
                if self._is_valid_promo_code(raw_val, explicit_promo_key=(k != "code")):
                    return EvidenceRecord(
                        field="promotion.discount_code",
                        value=raw_val.upper(),
                        status=EvidenceStatus.FOUND,
                        source_url=source_url,
                        observed_at=observed_at,
                        method=EvidenceMethod.DOM,
                        confidence=0.85,
                    )

        # 2. Labels
        for text in labels:
            code_cand = self._extract_code_from_text(text)
            if code_cand:
                return EvidenceRecord(
                    field="promotion.discount_code",
                    value=code_cand,
                    status=EvidenceStatus.FOUND,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.DOM,
                    confidence=0.85,
                )

        # 3. Appropriate visible page evidence
        for text in visible_evidence:
            code_cand = self._extract_code_from_text(text)
            if code_cand:
                return EvidenceRecord(
                    field="promotion.discount_code",
                    value=code_cand,
                    status=EvidenceStatus.FOUND,
                    source_url=source_url,
                    observed_at=observed_at,
                    method=EvidenceMethod.REGEX,
                    confidence=0.80,
                )

        if popup_state == "unknown" and not visible_evidence:
            return EvidenceRecord(
                field="promotion.discount_code",
                value=None,
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=0.50,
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

    def _extract_offer_snippet(self, text: str) -> str | None:
        if not text or DISCOUNT_NEGATION_REGEX.search(text) or EXPIRED_OFFER_REGEX.search(text):
            return None
        m = DISCOUNT_OFFER_REGEX.search(text)
        if not m:
            return None
        matched_offer = m.group(0).strip()
        cleaned_full = text.strip()
        if len(cleaned_full) <= 45 and not re.search(r"\b(?:use|enter|apply)\s+code\b", cleaned_full, re.I):
            return cleaned_full
        return matched_offer

    def _extract_code_from_text(self, text: str) -> str | None:
        if (
            not text
            or DISCOUNT_NEGATION_REGEX.search(text)
            or CODE_NEGATION_REGEX.search(text)
            or EXPIRED_OFFER_REGEX.search(text)
        ):
            return None
        for m in DISCOUNT_CODE_EXPLICIT_REGEX.finditer(text):
            raw_cand = next((g for g in m.groups() if g is not None), None)
            if not raw_cand:
                continue
            explicit_promo_prefix = bool(
                re.search(r"(?:use|enter|apply|with|coupon|promo|discount|voucher)", m.group(0), re.I)
            )
            if self._is_valid_promo_code(raw_cand, explicit_promo_key=explicit_promo_prefix):
                return raw_cand.strip().upper()
        return None

    def _is_valid_promo_code(self, raw_cand: str, explicit_promo_key: bool = True) -> bool:
        cleaned = raw_cand.strip()
        upper = cleaned.upper()
        if len(upper) < 3 or upper in NON_CODE_WORDS:
            return False
        # Require uppercase letter or digit in raw token unless explicit promo key
        if not explicit_promo_key and not re.search(r"[A-Z0-9]", cleaned):
            return False
        # Avoid plain lowercase prose words like "available" or "scanner"
        if cleaned.islower() and not re.search(r"\d", cleaned):
            return False
        # Avoid pure numeric tokens (e.g. postal/HTTP status codes) unless explicit promo prefix
        if cleaned.isdigit() and not explicit_promo_key:
            return False
        return True

    def _build_status_result(
        self,
        status: EvidenceStatus,
        source_url: str,
        observed_at: datetime,
    ) -> ExtractedObservations:
        """Build a clean result set for non-accessible, empty, or unobserved states."""
        conf = 1.0 if status in (EvidenceStatus.NOT_OBSERVED, EvidenceStatus.BLOCKED, EvidenceStatus.UNAVAILABLE, EvidenceStatus.ERROR) else 0.50
        records: dict[str, EvidenceRecord] = {}
        for fld in SUPPORTED_OBSERVATION_FIELDS:
            records[fld] = EvidenceRecord(
                field=fld,
                value=None,
                status=status,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=conf,
            )
        internal_records: dict[str, EvidenceRecord] = {}
        for fld in INTERNAL_OBSERVATION_FIELDS:
            internal_records[fld] = EvidenceRecord(
                field=fld,
                value=None,
                status=status,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=conf,
            )
        return ExtractedObservations(records=records, internal_records=internal_records)


def extract_observation_signals(crawl_bundle: Any) -> ExtractedObservations:
    """Convenience functional helper to extract observation signals across a crawl bundle."""
    return ObservationExtractor().extract_from_crawl_bundle(crawl_bundle)
