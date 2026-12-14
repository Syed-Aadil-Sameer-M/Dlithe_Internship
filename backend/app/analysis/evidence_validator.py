"""Evidence validator (D4, stage ``validate_evidence``).

Takes raw evidence from D3 (or anything shaped like it) and returns records
that satisfy D1's ``app.models.api.EvidenceRecord`` contract, together with a
list of issues explaining every change or rejection.

Design rules
------------
* Never invent data. If metadata is missing we do not fill it in; the record
  is downgraded to ``error`` (value dropped) with a readable note.
* Never silently fix. Every adjustment is reported as a ``ValidationIssue``.
* Unknown / blocked / error records are kept (not dropped) so downstream
  scoring can see that a field could not be determined. They must never be
  read as "the store lacks this feature".
* Input is duck-typed (object attributes or dict keys), so this module does
  not import D3's package and works before the branches are merged.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import ValidationError

from app.models.api import EvidenceRecord

# --- Confidence rubric --------------------------------------------------
# Agreed with D3 (reply of Dec 2026): high >= 0.85, medium 0.60-0.84, low < 0.60.
# Note: confidence is a heuristic, not a calibrated probability, and non-"found"
# records (blocked, not observed, ...) can carry a high number. Always check the
# status before using confidence for scoring.
# D1's pipeline calls to_confidence_bucket() below, so D1 and D4 share this scale.
# D3's confidence_to_tier() (0.80 / 0.65) must be aligned to these cut-offs (D3 agreed).
HIGH_CONFIDENCE_MIN = 0.85
MEDIUM_CONFIDENCE_MIN = 0.60

_VALID_STATUSES = {
    "found",
    "not_observed",
    "unavailable",
    "unverified",
    "blocked",
    "error",
}
_STATUS_ALIASES = {"not_found": "not_observed"}  # D3's deprecated alias
_VALID_BUCKETS = {"high", "medium", "low"}
_NOTE_MAX = 500
_KEY_MAX = 120

IssueSeverity = Literal["adjusted", "downgraded", "rejected"]


@dataclass(frozen=True)
class ValidationIssue:
    """One thing the validator changed or refused, and why."""

    field_key: str | None
    code: str
    severity: IssueSeverity
    message: str


@dataclass
class ValidationResult:
    """Output of the validator: clean records plus an audit trail."""

    records: list[EvidenceRecord] = field(default_factory=list)
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def rejected_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "rejected")

    @property
    def downgraded_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "downgraded")


# --- Helpers -------------------------------------------------------------
def _get(obj: Any, *names: str) -> Any:
    """Read the first available attribute / dict key from ``names``."""
    for name in names:
        if isinstance(obj, dict):
            if name in obj:
                return obj[name]
        elif hasattr(obj, name):
            return getattr(obj, name)
    return None


def _enum_value(raw: Any) -> Any:
    return raw.value if isinstance(raw, Enum) else raw


def normalize_status(raw: Any) -> str | None:
    """'Found' / 'Not observed' / 'not_observed' -> D1 status, or None."""
    raw = _enum_value(raw)
    if not isinstance(raw, str):
        return None
    key = raw.strip().lower().replace("-", "_").replace(" ", "_")
    key = _STATUS_ALIASES.get(key, key)
    return key if key in _VALID_STATUSES else None


def to_confidence_bucket(raw: Any) -> str | None:
    """Map D3's 0.0-1.0 float (or an existing bucket) to high/medium/low.

    Returns None for missing or invalid input; never guesses.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, str):
        bucket = raw.strip().lower()
        return bucket if bucket in _VALID_BUCKETS else None
    if not isinstance(raw, (int, float)) or raw != raw:  # NaN check
        return None
    if not 0.0 <= raw <= 1.0:
        return None
    if raw >= HIGH_CONFIDENCE_MIN:
        return "high"
    if raw >= MEDIUM_CONFIDENCE_MIN:
        return "medium"
    return "low"


def _parse_time(raw: Any) -> tuple[datetime | None, bool]:
    """Return (UTC-aware datetime or None, was_naive)."""
    if isinstance(raw, str):
        try:
            raw = datetime.fromisoformat(raw.strip())
        except ValueError:
            return None, False
    if not isinstance(raw, datetime):
        return None, False
    if raw.tzinfo is None:
        return raw.replace(tzinfo=UTC), True
    return raw.astimezone(UTC), False


def _clean_url(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    url = raw.strip()
    return url if url.lower().startswith(("http://", "https://")) else None


def _clean_method(raw: Any) -> str | None:
    raw = _enum_value(raw)
    if not isinstance(raw, str):
        return None
    method = raw.strip()
    return method or None


def _truncate(text: str) -> str:
    return text if len(text) <= _NOTE_MAX else text[: _NOTE_MAX - 1] + "…"


# --- Core ---------------------------------------------------------------
def _error_record(key: str, note: str) -> EvidenceRecord:
    return EvidenceRecord(
        field_key=key,
        value=None,
        status="error",
        evidence_note=_truncate(note),
    )


def _validate_one(raw: Any, issues: list[ValidationIssue]) -> EvidenceRecord | None:
    key_raw = _get(raw, "field_key", "field")
    key = key_raw.strip() if isinstance(key_raw, str) else ""
    if not key or len(key) > _KEY_MAX:
        issues.append(
            ValidationIssue(
                key or None,
                "invalid_field_key",
                "rejected",
                f"Field key is empty or longer than {_KEY_MAX} characters; record dropped.",
            )
        )
        return None

    status = normalize_status(_get(raw, "status"))
    value = _get(raw, "value")
    source_url = _clean_url(_get(raw, "source_url"))
    method = _clean_method(_get(raw, "method"))
    confidence = to_confidence_bucket(_get(raw, "confidence"))
    observed_at, was_naive = _parse_time(_get(raw, "observed_at"))
    note = _get(raw, "evidence_note", "note")
    note = _truncate(note) if isinstance(note, str) and note.strip() else None

    if status is None:
        issues.append(
            ValidationIssue(
                key,
                "unknown_status",
                "downgraded",
                "Status was missing or not recognised; recorded as error.",
            )
        )
        return _error_record(key, "Upstream status was missing or not recognised.")

    if was_naive:
        issues.append(
            ValidationIssue(
                key,
                "naive_timestamp",
                "adjusted",
                "Timestamp had no timezone; assumed UTC.",
            )
        )

    # Statuses that must not carry a value.
    if status in {"not_observed", "unavailable", "blocked", "error"} and value is not None:
        issues.append(
            ValidationIssue(
                key,
                "value_dropped",
                "adjusted",
                f"'{status}' evidence cannot carry a value; value removed.",
            )
        )
        value = None

    missing = [
        name
        for name, item in (
            ("source_url", source_url),
            ("observed_at", observed_at),
            ("method", method),
            ("confidence", confidence),
        )
        if item is None
    ]

    if status == "found":
        problems = (["value"] if value is None else []) + missing
        if problems:
            issues.append(
                ValidationIssue(
                    key,
                    "incomplete_found",
                    "downgraded",
                    "Found evidence is missing " + ", ".join(problems) + "; recorded as error.",
                )
            )
            return _error_record(
                key, "Upstream reported 'found' but lacked: " + ", ".join(problems) + "."
            )

    if status == "found" and confidence == "low":
        # A weak "found" must not be scored as confirmed (Confidence Rubric, section 4).
        issues.append(
            ValidationIssue(
                key,
                "low_confidence_found",
                "downgraded",
                f"Found evidence has low confidence (below {MEDIUM_CONFIDENCE_MIN}); "
                "treated as unverified.",
            )
        )
        status = "unverified"
        extra = "Low confidence; treated as unverified."
        note = _truncate(f"{note} {extra}" if note else extra)

    if status == "unverified" and value is not None and missing:
        issues.append(
            ValidationIssue(
                key,
                "incomplete_unverified",
                "adjusted",
                "Unverified value is missing " + ", ".join(missing) + "; value removed.",
            )
        )
        value = None

    try:
        return EvidenceRecord(
            field_key=key,
            value=value,
            status=status,
            source_url=source_url,
            observed_at=observed_at,
            method=method,
            confidence=confidence,
            evidence_note=note,
        )
    except ValidationError as exc:
        issues.append(
            ValidationIssue(
                key,
                "contract_violation",
                "downgraded",
                f"Record failed the shared contract ({exc.error_count()} problem(s)); "
                "recorded as error.",
            )
        )
        return _error_record(key, "Upstream record failed the shared evidence contract.")


def validate_evidence_sync(records: Iterable[Any] | None) -> ValidationResult:
    """Validate and normalise a batch of evidence records."""
    result = ValidationResult()
    for raw in records or []:
        record = _validate_one(raw, result.issues)
        if record is not None:
            result.records.append(record)
    return result


async def validate_evidence(records: Iterable[Any] | None) -> ValidationResult:
    """Async entry point matching the orchestrator's ``validate_evidence`` slot."""
    return await asyncio.to_thread(validate_evidence_sync, records)