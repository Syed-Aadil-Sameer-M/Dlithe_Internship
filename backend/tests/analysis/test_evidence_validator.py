"""Tests for D4's evidence validator.

D3's record is imitated with local stand-ins (same field names and value
formats), so these tests run before D3's branch is merged. Once it is merged,
add a test that feeds real D3 fixture output through ``validate_evidence``.
"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from enum import Enum
from typing import Any

import pytest

from app.analysis import validate_evidence, validate_evidence_sync
from app.analysis.evidence_validator import to_confidence_bucket
from app.models.api import EvidenceRecord


class D3Status(str, Enum):
    FOUND = "Found"
    NOT_OBSERVED = "Not observed"
    UNAVAILABLE = "Unavailable"
    UNVERIFIED = "Unverified"
    BLOCKED = "Blocked"
    ERROR = "Error"


class D3Method(str, Enum):
    JSON_LD = "json_ld"
    DOM = "dom"


@dataclass
class D3Record:
    field: str
    value: Any
    status: D3Status
    source_url: str
    observed_at: datetime
    method: D3Method
    confidence: float


NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
URL = "https://example.com/product/x"


def d3(**overrides) -> D3Record:
    base = dict(
        field="product.title",
        value="Example Product",
        status=D3Status.FOUND,
        source_url=URL,
        observed_at=NOW,
        method=D3Method.JSON_LD,
        confidence=1.0,
    )
    base.update(overrides)
    return D3Record(**base)


def one(raw) -> tuple[EvidenceRecord, list]:
    result = validate_evidence_sync([raw])
    assert len(result.records) == 1
    return result.records[0], result.issues


# --- Happy path / translation ---------------------------------------------
def test_valid_d3_record_is_translated_cleanly():
    record, issues = one(d3())
    assert record.field_key == "product.title"
    assert record.status == "found"
    assert record.method == "json_ld"
    assert record.confidence == "high"
    assert record.value == "Example Product"
    assert issues == []


def test_not_observed_translates_with_no_value():
    record, issues = one(d3(value=None, status=D3Status.NOT_OBSERVED, method=D3Method.DOM))
    assert record.status == "not_observed"
    assert record.value is None
    assert issues == []


def test_accepts_dicts_and_d1_style_names():
    raw = {
        "field_key": "platform",
        "value": "shopify",
        "status": "found",
        "source_url": URL,
        "observed_at": NOW,
        "method": "dom",
        "confidence": "medium",
    }
    record, issues = one(raw)
    assert (record.field_key, record.status, record.confidence) == ("platform", "found", "medium")
    assert issues == []


@pytest.mark.parametrize(
    "raw,expected",
    [("Found", "found"), ("Not observed", "not_observed"), ("not_found", "not_observed"),
     ("BLOCKED", "blocked"), ("Unavailable", "unavailable")],
)
def test_status_spellings_are_normalised(raw, expected):
    value = "x" if expected == "found" else None
    record, _ = one(d3(status=raw, value=value))
    assert record.status == expected


# --- Confidence rubric -----------------------------------------------------
@pytest.mark.parametrize(
    "raw,expected",
    [(1.0, "high"), (0.95, "high"), (0.85, "high"), (0.84, "medium"), (0.80, "medium"),
     (0.60, "medium"), (0.59, "low"), (0.0, "low"), ("High", "high"), (None, None),
     (1.2, None), (-0.1, None), (float("nan"), None), (True, None), ("sure", None)],
)
def test_confidence_bucket(raw, expected):
    assert to_confidence_bucket(raw) == expected


# --- Downgrades ------------------------------------------------------------
def test_found_without_value_is_downgraded_to_error():
    record, issues = one(d3(value=None))
    assert record.status == "error" and record.value is None
    assert record.evidence_note and "value" in record.evidence_note
    assert [i.code for i in issues] == ["incomplete_found"]
    assert issues[0].severity == "downgraded"


@pytest.mark.parametrize(
    "override,missing",
    [({"source_url": ""}, "source_url"), ({"source_url": "ftp://x"}, "source_url"),
     ({"method": None}, "method"), ({"confidence": 7.0}, "confidence"),
     ({"observed_at": None}, "observed_at")],
)
def test_found_with_missing_metadata_is_downgraded(override, missing):
    record, issues = one(_loose(d3(), **override))
    assert record.status == "error" and record.value is None
    assert missing in issues[0].message


def _loose(rec: D3Record, **overrides) -> dict:
    """D3Record validates confidence at build time; use a dict to bypass."""
    data = dict(rec.__dict__)
    data.update(overrides)
    return data


def test_unknown_status_becomes_error():
    record, issues = one(_loose(d3(), status="maybe"))
    assert record.status == "error"
    assert issues[0].code == "unknown_status"


@pytest.mark.parametrize("status", [D3Status.BLOCKED, D3Status.UNAVAILABLE, D3Status.ERROR,
                                    D3Status.NOT_OBSERVED])
def test_value_is_removed_where_status_forbids_one(status):
    record, issues = one(d3(status=status, value="leftover"))
    assert record.value is None
    assert issues[0].code == "value_dropped" and issues[0].severity == "adjusted"


def test_unverified_value_without_metadata_loses_value_but_stays_unverified():
    record, issues = one(_loose(d3(), status="Unverified", method=None))
    assert record.status == "unverified" and record.value is None
    assert issues[0].code == "incomplete_unverified"


def test_unverified_value_with_metadata_is_kept():
    record, issues = one(d3(status=D3Status.UNVERIFIED))
    assert record.status == "unverified" and record.value == "Example Product"
    assert issues == []


def test_value_that_breaks_json_contract_is_downgraded_not_crashing():
    record, issues = one(d3(value={"nested": {"too": "deep"}}))
    assert record.status == "error" and record.value is None
    assert issues[0].code == "contract_violation"


# --- Timestamps ------------------------------------------------------------
def test_naive_timestamp_is_assumed_utc_and_reported():
    record, issues = one(d3(observed_at=datetime(2026, 12, 1, 10, 0)))
    assert record.observed_at == NOW
    assert issues[0].code == "naive_timestamp" and issues[0].severity == "adjusted"


def test_aware_timestamp_is_converted_to_utc():
    ist = timezone(timedelta(hours=5, minutes=30))
    record, issues = one(d3(observed_at=datetime(2026, 12, 1, 15, 30, tzinfo=ist)))
    assert record.observed_at == NOW
    assert record.observed_at.utcoffset() == timedelta(0)
    assert issues == []


def test_iso_string_timestamp_is_accepted():
    record, _ = one(d3(observed_at="2026-12-01T10:00:00Z"))
    assert record.observed_at == NOW


# --- Rejections and batch behaviour ---------------------------------------
@pytest.mark.parametrize("key", ["", "   ", None, "x" * 121])
def test_bad_field_key_is_rejected(key):
    result = validate_evidence_sync([_loose(d3(), field=key)])
    assert result.records == []
    assert result.rejected_count == 1
    assert result.issues[0].code == "invalid_field_key"


def test_one_bad_record_does_not_stop_the_batch():
    result = validate_evidence_sync([d3(), d3(value=None), d3(field="product.price", value=9.5)])
    assert [r.status for r in result.records] == ["found", "error", "found"]
    assert result.downgraded_count == 1


def test_empty_and_none_input():
    assert validate_evidence_sync([]).records == []
    assert validate_evidence_sync(None).records == []


def test_long_note_is_truncated_to_contract_limit():
    record, _ = one(_loose(d3(), evidence_note="n" * 900))
    assert len(record.evidence_note) <= 500


def test_every_output_record_satisfies_the_shared_contract():
    inputs = [d3(), d3(value=None), d3(status=D3Status.BLOCKED, value="x"),
              _loose(d3(), status="???"), _loose(d3(), method=None),
              d3(observed_at=datetime(2026, 1, 1))]
    for rec in validate_evidence_sync(inputs).records:
        EvidenceRecord.model_validate(rec.model_dump())  # must not raise


# --- Async orchestrator slot ----------------------------------------------
def test_async_entry_point_matches_orchestrator_slot():
    result = asyncio.run(validate_evidence([d3()]))
    assert result.records[0].status == "found"


# --- Found + Low confidence is treated as Unverified (Confidence Rubric, section 4) ---
@pytest.mark.parametrize("number", [0.59, 0.55, 0.30, 0.0])
def test_found_with_low_confidence_is_treated_as_unverified(number):
    record, issues = one(d3(confidence=number))
    assert record.status == "unverified" and record.confidence == "low"
    assert record.value == "Example Product"  # evidence is kept, only the status changes
    assert "Low confidence" in record.evidence_note
    assert [i.code for i in issues] == ["low_confidence_found"] and issues[0].severity == "downgraded"


@pytest.mark.parametrize("number,tier", [(0.60, "medium"), (0.84, "medium"), (0.85, "high"), (1.0, "high")])
def test_found_at_or_above_the_medium_cutoff_stays_found(number, tier):
    record, issues = one(d3(confidence=number))
    assert record.status == "found" and record.confidence == tier and issues == []


def test_found_with_the_word_low_is_also_treated_as_unverified():
    record, issues = one(_loose(d3(), confidence="low"))
    assert record.status == "unverified" and issues[0].code == "low_confidence_found"


def test_low_confidence_note_is_appended_to_an_existing_note():
    record, _ = one(_loose(d3(confidence=0.4), evidence_note="From JSON-LD."))
    assert record.evidence_note == "From JSON-LD. Low confidence; treated as unverified."


@pytest.mark.parametrize("status", [D3Status.BLOCKED, D3Status.UNAVAILABLE, D3Status.NOT_OBSERVED])
def test_confidence_never_changes_a_non_found_status(status):
    record, issues = one(d3(status=status, value=None, confidence=0.2))
    assert record.status == status.value.lower().replace(" ", "_")
    assert all(i.code != "low_confidence_found" for i in issues)


def test_the_shared_boundary_table_for_all_modules():
    """The cut-offs D1, D3 and D4 must agree on. D3's confidence_to_tier() should
    pass the same table."""
    table = {1.0: "high", 0.85: "high", 0.8499: "medium", 0.60: "medium", 0.5999: "low", 0.0: "low"}
    for number, tier in table.items():
        assert to_confidence_bucket(number) == tier