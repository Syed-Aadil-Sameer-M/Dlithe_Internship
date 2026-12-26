"""Tests for the adapter that turns D3's detected-technology list into evidence."""

from dataclasses import dataclass
from datetime import UTC, datetime

from app.analysis import (
    build_narrative_input,
    score_evidence,
    technologies_to_evidence,
    validate_evidence_sync,
)
from app.analysis.scoring import ScoringConfig

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
URL = "https://shop.example/"


@dataclass
class Tech:  # same shape as D3's DetectedTechnologyRecord
    category: str
    name: str
    confidence: str
    evidence: str
    source_url: str


def tech(category, name, confidence="high", evidence="script URL match", url=URL):
    return Tech(category, name, confidence, evidence, url)


def test_tools_in_one_category_become_one_record_with_joined_names():
    (rec,) = technologies_to_evidence([tech("email_marketing", "Mailchimp"), tech("email_marketing", "Klaviyo")], NOW)
    assert rec["field_key"] == "detected_technologies" and rec["value"] == "Klaviyo, Mailchimp"
    assert rec["status"] == "found" and rec["confidence"] == "high" and rec["observed_at"] == NOW
    assert rec["source_url"] == URL and rec["method"] == "technology_detector"
    assert "email_marketing" in rec["evidence_note"] and "script URL match" in rec["evidence_note"]


def test_categories_and_confidence_tiers_stay_separate():
    recs = technologies_to_evidence([
        tech("email_marketing", "Klaviyo"), tech("reviews", "Yotpo", "medium"), tech("reviews", "Okendo", "high"),
    ], NOW)
    assert [(r["value"], r["confidence"]) for r in recs] == [
        ("Klaviyo", "high"), ("Okendo", "high"), ("Yotpo", "medium")]


def test_duplicates_are_merged_and_names_are_sorted_case_insensitively():
    (rec,) = technologies_to_evidence([tech("reviews", "yotpo"), tech("reviews", "Judge.me"), tech("reviews", "yotpo")], NOW)
    assert rec["value"] == "Judge.me, yotpo"


def test_accepts_dicts_and_empty_input():
    (rec,) = technologies_to_evidence([{"category": "sms", "name": "SMSBump", "confidence": "medium",
                                        "evidence": "form", "source_url": URL}], NOW)
    assert rec["value"] == "SMSBump"
    assert technologies_to_evidence([], NOW) == [] and technologies_to_evidence(None, NOW) == []


def test_items_without_a_usable_name_are_skipped_not_invented():
    assert technologies_to_evidence([tech("sms", ""), {"category": "sms"}, tech("sms", "   ")], NOW) == []


def test_observed_at_defaults_to_now_in_utc():
    (rec,) = technologies_to_evidence([tech("sms", "SMSBump")])
    assert rec["observed_at"].tzinfo is not None and abs((datetime.now(UTC) - rec["observed_at"]).total_seconds()) < 60


def test_very_long_evidence_text_fits_the_contract():
    (rec,) = technologies_to_evidence([tech("sms", "SMSBump", evidence="x" * 2000)], NOW)
    assert len(rec["evidence_note"]) <= 500


def test_missing_source_is_caught_by_the_validator_not_hidden():
    records = technologies_to_evidence([tech("sms", "SMSBump", url="")], NOW)
    result = validate_evidence_sync(records)
    assert result.records[0].status == "error" and result.issues[0].code == "incomplete_found"


def test_a_low_tier_detection_is_treated_as_unverified_by_the_validator():
    result = validate_evidence_sync(technologies_to_evidence([tech("reviews", "Yotpo", "low")], NOW))
    assert result.records[0].status == "unverified" and result.issues[0].code == "low_confidence_found"


def test_detected_tools_now_reach_the_score():
    cfg = ScoringConfig.from_dict({
        "approved": True, "direction": "opportunity", "min_coverage_pct": 0, "min_pages_for_absence": 3,
        "criteria": [
            {"key": "email_tool", "label": "Email tool", "kind": "technology", "fields": ["detected_technologies"],
             "names": ["Klaviyo", "Mailchimp"], "weight": 1},
            {"key": "review_app", "label": "Review app", "kind": "technology", "fields": ["detected_technologies"],
             "names": ["Yotpo", "Okendo"], "weight": 1},
        ],
    })
    records = validate_evidence_sync(technologies_to_evidence(
        [tech("email_marketing", "Klaviyo"), tech("reviews", "Yotpo", "medium")], NOW)).records
    result = score_evidence(records, cfg)
    states = {c.key: c.state for c in result.criteria}
    assert states == {"email_tool": "present", "review_app": "present"}


def test_detected_tools_now_reach_the_ai_input_with_all_names():
    records = validate_evidence_sync(technologies_to_evidence(
        [tech("email_marketing", "Klaviyo"), tech("reviews", "Yotpo", "medium")], NOW)).records
    (fact,) = build_narrative_input(records).facts
    assert fact.field == "detected_technologies" and fact.found_count == 2
    assert fact.value == "Klaviyo, Yotpo"  # both tools, sorted, not just one