"""Tests for D4's rule-based fit score. The weights used here (all 1) exist only
to check the arithmetic. They are NOT the team's weights, which are not decided."""

import copy
import random
from datetime import UTC, datetime

import pytest

from app.analysis import (
    ScoringConfig,
    ValidationResult,
    build_narrative_input,
    load_scoring_config,
    score_evidence,
)
from app.models.api import EvidenceRecord, FitScoreSummary

NOW = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
URL = "https://shop.example/"


def found(key, value="x", confidence="high"):
    return EvidenceRecord(field_key=key, value=value, status="found", source_url=URL,
                          observed_at=NOW, method="dom", confidence=confidence)


def other(key, status):
    return EvidenceRecord(field_key=key, value=None, status=status)


def crit(key, fields, *, kind="flag", role="marketing", weight=1, absence=False, **extra):
    return {"key": key, "label": key.replace("_", " ").title(), "kind": kind, "fields": fields,
            "role": role, "weight": weight, "absence_eligible": absence, **extra}


def config(criteria, **overrides):
    data = {"formula_version": "test-v1", "approved": True, "direction": "opportunity",
            "min_coverage_pct": 50, "min_pages_for_absence": 3, "criteria": criteria}
    data.update(overrides)
    return ScoringConfig.from_dict(data)


def by_key(result):
    return {c.key: c for c in result.criteria}


# --- Safety: nothing is scored until the rules are approved ----------------
def test_shipped_rules_are_unapproved_and_refuse_to_score():
    cfg = load_scoring_config()
    assert cfg.approved is False and all(c.weight is None for c in cfg.criteria)
    result = score_evidence([found("platform", "shopify")], cfg)
    assert result.status == "not_configured" and result.total_score is None
    assert result.to_fit_score_summary() is None and "not approved" in result.reason


def test_allow_unapproved_is_possible_only_with_weights_and_direction():
    cfg = load_scoring_config()
    result = score_evidence([found("platform", "shopify")], cfg, allow_unapproved=True)
    assert result.status == "not_configured" and "no direction or weights" in result.reason


def test_unapproved_rules_can_be_tried_for_a_demo():
    cfg = config([crit("a", ["f"])], approved=False)
    assert score_evidence([found("f")], cfg).status == "not_configured"
    assert score_evidence([found("f")], cfg, allow_unapproved=True).status == "scored"


@pytest.mark.parametrize("override", [
    {"direction": None}, {"min_coverage_pct": None},
])
def test_approved_rules_must_be_complete(override):
    with pytest.raises(ValueError, match="Approved scoring rules must set"):
        config([crit("a", ["f"])], **override)


def test_approved_rules_need_every_weight_and_pages_for_absence():
    with pytest.raises(ValueError, match="weight for every criterion"):
        config([crit("a", ["f"], weight=None)])
    with pytest.raises(ValueError, match="min_pages_for_absence"):
        config([crit("a", ["f"], absence=True)], min_pages_for_absence=None)


@pytest.mark.parametrize("bad", [
    {"criteria": []},
    {"criteria": [crit("a", ["f"]), crit("a", ["g"])]},
    {"criteria": [crit("Bad Key", ["f"])]},
    {"criteria": [crit("a", ["f"], kind="magic")]},
    {"criteria": [crit("a", ["f"], role="boss")]},
    {"criteria": [crit("a", [])]},
    {"criteria": [crit("a", ["f"], weight=0)]},
    {"criteria": [crit("a", ["f"], weight=-2)]},
    {"criteria": [crit("a", ["f"], weight=True)]},
    {"criteria": [crit("a", ["f"], kind="technology")]},
    {"criteria": [crit("a", ["f"], kind="value_in")]},
    {"criteria": [crit("a", ["f"])], "direction": "sideways"},
    {"criteria": [crit("a", ["f"])], "min_coverage_pct": 150},
    {"criteria": [crit("a", ["f"])], "min_coverage_pct": True},
    {"criteria": [crit("a", ["f"])], "min_pages_for_absence": 0},
])
def test_invalid_rules_are_rejected(bad):
    data = {"approved": False, "criteria": [crit("a", ["f"])]}
    data.update(bad)
    with pytest.raises(ValueError):
        ScoringConfig.from_dict(data)


# --- The arithmetic from the specification ---------------------------------
def spec_example_config():
    return config([
        crit("platform", ["platform"], kind="value_in", role="qualifier", allowed=["shopify"]),
        crit("email", ["email"], absence=True),
        crit("sms", ["sms"]),
        crit("reviews", ["reviews"]),
    ])


def test_specification_example_score_67_coverage_75():
    evidence = [found("platform", "Shopify"), other("email", "not_observed"),
                found("sms"), other("reviews", "blocked")]
    result = score_evidence(evidence, spec_example_config(), pages_scanned=5)
    assert (result.status, result.total_score, result.coverage_pct) == ("scored", 67, 75.0)
    states = {k: (c.state, c.points) for k, c in by_key(result).items()}
    assert states == {"platform": ("present", 1.0), "email": ("absent", 1.0),
                      "sms": ("present", 0.0), "reviews": ("unknown", None)}


def test_the_blocked_criterion_is_listed_but_does_not_lower_the_score():
    evidence = [found("platform", "shopify"), other("reviews", "blocked")]
    result = score_evidence(evidence, spec_example_config(), pages_scanned=5)
    reviews = by_key(result)["reviews"]
    assert reviews.state == "unknown" and reviews.status == "blocked" and reviews.points is None
    assert result.coverage_pct == 25.0 and result.status == "insufficient"  # below the 50% minimum


def test_maturity_direction_flips_only_marketing_criteria():
    evidence = [found("platform", "shopify"), found("sms"), other("email", "not_observed")]
    opp = score_evidence(evidence, spec_example_config(), pages_scanned=5)
    mat = score_evidence(evidence, config(spec_example_config_dicts(), direction="maturity"), pages_scanned=5)
    assert by_key(opp)["sms"].points == 0.0 and by_key(mat)["sms"].points == 1.0
    assert by_key(opp)["email"].points == 1.0 and by_key(mat)["email"].points == 0.0
    assert by_key(opp)["platform"].points == by_key(mat)["platform"].points == 1.0  # qualifier


def spec_example_config_dicts():
    return [
        crit("platform", ["platform"], kind="value_in", role="qualifier", allowed=["shopify"]),
        crit("email", ["email"], absence=True), crit("sms", ["sms"]), crit("reviews", ["reviews"]),
    ]


def test_rounding_is_half_up_and_deterministic():
    cfg = config([crit("a", ["a"], weight=1), crit("b", ["b"], weight=7)], direction="maturity")
    result = score_evidence([found("b"), other("a", "not_observed")], cfg, pages_scanned=9)
    # a is unknown (absence not eligible) so only b counts: 100 * 7 / 7 = 100
    assert result.total_score == 100
    cfg2 = config([crit("a", ["a"], weight=1, absence=True), crit("b", ["b"], weight=7)], direction="maturity")
    result2 = score_evidence([found("b"), other("a", "not_observed")], cfg2, pages_scanned=9)
    assert result2.total_score == 88  # 100 * 7 / 8 = 87.5 -> rounds half up


# --- Missing is never zero --------------------------------------------------
def test_no_evidence_at_all_is_insufficient_not_zero():
    result = score_evidence([], spec_example_config())
    assert result.status == "insufficient" and result.total_score is None
    assert result.to_fit_score_summary() is None
    assert all(c.status == "none" and c.points is None for c in result.criteria)


@pytest.mark.parametrize("status", ["blocked", "unavailable", "error", "unverified"])
def test_unknown_statuses_are_excluded_not_counted_as_zero(status):
    cfg = config([crit("a", ["a"]), crit("b", ["b"])], min_coverage_pct=50)
    result = score_evidence([found("a"), other("b", status)], cfg)
    assert by_key(result)["b"].state == "unknown" and by_key(result)["b"].status == status
    assert result.coverage_pct == 50.0 and result.status == "scored"


def test_worst_status_labels_a_mixed_criterion():
    cfg = config([crit("a", ["a", "a2"])])
    ev = [other("a", "not_observed"), other("a2", "blocked")]
    result = score_evidence(ev, cfg)
    assert by_key(result)["a"].status == "blocked"


def test_found_beats_other_statuses_on_the_same_criterion():
    cfg = config([crit("contact", ["email", "phone"], role="qualifier")])
    result = score_evidence([found("email"), other("phone", "blocked")], cfg)
    assert by_key(result)["contact"].state == "present"


# --- "Not observed" does not mean absent unless allowed --------------------
def test_not_observed_is_excluded_by_default():
    cfg = config([crit("sms", ["sms"]), crit("x", ["x"])])
    result = score_evidence([other("sms", "not_observed"), found("x")], cfg, pages_scanned=10)
    sms = by_key(result)["sms"]
    assert sms.state == "unknown" and "does not count" in sms.reason


@pytest.mark.parametrize("pages,expected", [(None, "unknown"), (2, "unknown"), (3, "absent"), (9, "absent")])
def test_absence_needs_enough_pages(pages, expected):
    cfg = config([crit("sms", ["sms"], absence=True), crit("x", ["x"])], min_coverage_pct=0)
    result = score_evidence([other("sms", "not_observed"), found("x")], cfg, pages_scanned=pages)
    assert by_key(result)["sms"].state == expected


# --- Technology and value criteria -----------------------------------------
def tech_config():
    return config([
        crit("email_tool", ["detected_technologies"], kind="technology", names=["Klaviyo", "Mailchimp"]),
        crit("review_app", ["detected_technologies"], kind="technology", names=["Yotpo", "Judge.me"]),
    ], min_coverage_pct=0)


def test_technology_names_are_matched_per_criterion():
    ev = [found("detected_technologies", "Klaviyo, Mailchimp")]
    result = score_evidence(ev, tech_config())
    assert by_key(result)["email_tool"].state == "present"
    assert by_key(result)["review_app"].state == "unknown"  # no evidence about reviews


def test_technology_matching_is_case_insensitive_whole_word_and_handles_lists():
    cfg = tech_config()
    assert by_key(score_evidence([found("detected_technologies", "klaviyo")], cfg))["email_tool"].state == "present"
    assert by_key(score_evidence([found("detected_technologies", "Klaviyox")], cfg))["email_tool"].state == "unknown"
    assert by_key(score_evidence([found("detected_technologies", ["Yotpo", "Okendo"])], cfg))["review_app"].state == "present"
    assert by_key(score_evidence([found("detected_technologies", "Judge.me")], cfg))["review_app"].state == "present"


def test_two_separate_technology_records_are_both_used():
    ev = [found("detected_technologies", "Klaviyo, Mailchimp"), found("detected_technologies", "Yotpo, Okendo")]
    result = score_evidence(ev, tech_config())
    assert by_key(result)["email_tool"].state == by_key(result)["review_app"].state == "present"


@pytest.mark.parametrize("value,state", [("Shopify", "present"), (" shopify ", "present"), ("other", "absent")])
def test_platform_support_is_a_known_fact(value, state):
    cfg = config([crit("p", ["platform"], kind="value_in", role="qualifier", allowed=["shopify", "woocommerce"])], min_coverage_pct=0)
    c = by_key(score_evidence([found("platform", value)], cfg))["p"]
    assert c.state == state and c.points == (1.0 if state == "present" else 0.0)


def test_unverified_platform_is_not_used():
    cfg = config([crit("p", ["platform"], kind="value_in", role="qualifier", allowed=["shopify"])], min_coverage_pct=0)
    c = by_key(score_evidence([other("platform", "unverified")], cfg))["p"]
    assert c.state == "unknown" and c.status == "unverified"


# --- Coverage and the publication rule -------------------------------------
def test_coverage_below_minimum_gives_no_score_and_at_minimum_gives_one():
    crits = [crit("a", ["a"]), crit("b", ["b"]), crit("c", ["c"]), crit("d", ["d"])]
    ev = [found("a"), found("b")]  # coverage 50%
    assert score_evidence(ev, config(crits, min_coverage_pct=50)).status == "scored"
    low = score_evidence(ev, config(crits, min_coverage_pct=50.1))
    assert low.status == "insufficient" and low.total_score is None and "below" in low.reason
    assert low.coverage_pct == 50.0  # coverage is still reported


def test_weights_decide_coverage():
    cfg = config([crit("big", ["a"], weight=3), crit("small", ["b"], weight=1)], min_coverage_pct=0)
    assert score_evidence([found("b")], cfg).coverage_pct == 25.0
    assert score_evidence([found("a")], cfg).coverage_pct == 75.0


# --- Score confidence --------------------------------------------------------
def test_score_confidence_is_the_weakest_evidence_used():
    cfg = config([crit("a", ["a"]), crit("b", ["b"])], min_coverage_pct=0)
    assert score_evidence([found("a", confidence="high"), found("b", confidence="high")], cfg).confidence == "high"
    assert score_evidence([found("a", confidence="high"), found("b", confidence="medium")], cfg).confidence == "medium"
    assert score_evidence([found("a", confidence="high"), found("b", confidence="low")], cfg).confidence == "low"


def test_a_score_that_relies_on_absence_has_low_confidence():
    cfg = config([crit("a", ["a"], absence=True), crit("b", ["b"])], min_coverage_pct=0)
    result = score_evidence([other("a", "not_observed"), found("b", confidence="high")], cfg, pages_scanned=5)
    assert result.confidence == "low"


def test_unused_weak_evidence_does_not_lower_confidence():
    cfg = config([crit("a", ["a"]), crit("b", ["b"])], min_coverage_pct=0)
    result = score_evidence([found("a", confidence="high"), other("b", "unverified")], cfg)
    assert result.confidence == "high"


# --- Determinism and explainability ---------------------------------------
def test_same_input_gives_the_same_result_in_any_order():
    ev = [found("platform", "shopify"), other("email", "not_observed"), found("sms"), other("reviews", "blocked"),
          found("detected_technologies", "Yotpo")]
    cfg = spec_example_config()
    first = score_evidence(ev, cfg, pages_scanned=5)
    for _ in range(5):
        shuffled = copy.copy(ev)
        random.shuffle(shuffled)
        again = score_evidence(shuffled, cfg, pages_scanned=5)
        assert (again.total_score, again.coverage_pct, again.confidence) == (first.total_score, first.coverage_pct, first.confidence)
        assert again.breakdown() == first.breakdown()


def test_every_criterion_explains_itself():
    ev = [found("platform", "shopify"), found("sms")]
    result = score_evidence(ev, spec_example_config(), pages_scanned=5)
    for c in result.criteria:
        assert c.reason and c.label and c.status
    assert by_key(result)["platform"].evidence_refs == ("E1",)
    assert by_key(result)["sms"].evidence_refs == ("E2",)


def test_accepts_a_validation_result():
    ev = ValidationResult(records=[found("platform", "shopify"), found("sms")])
    assert score_evidence(ev, spec_example_config()).status == "scored"


# --- Fits D1's model and the narrative input -------------------------------
def test_output_is_a_valid_d1_fit_score_summary():
    ev = [found("platform", "shopify"), other("email", "not_observed"), found("sms"), other("reviews", "blocked")]
    result = score_evidence(ev, spec_example_config(), pages_scanned=5)
    summary = result.to_fit_score_summary()
    assert isinstance(summary, FitScoreSummary)
    assert summary.total_score == 67 and summary.formula_version == "test-v1"
    assert summary.confidence in {"high", "medium", "low"}
    assert summary.breakdown["coverage_pct"] == 75.0 and summary.breakdown["criteria_assessed"] == 3
    assert summary.breakdown["reviews_state"] == "unknown" and summary.breakdown["reviews_points"] is None
    assert summary.breakdown["direction"] == "opportunity"
    FitScoreSummary.model_validate(summary.model_dump())  # round-trips under extra="forbid"


def test_score_feeds_the_narrative_input():
    ev = [found("platform", "shopify"), found("sms"), found("store.name", "Acme")]
    result = score_evidence(ev, spec_example_config(), pages_scanned=5)
    narrative = build_narrative_input(ev, result.to_narrative_score()).to_payload()
    assert narrative["score"]["total"] == result.total_score
    assert {c["name"] for c in narrative["score"]["criteria"]} >= {"Platform", "Sms"}


def test_insufficient_result_gives_no_score_to_the_narrative():
    result = score_evidence([], spec_example_config())
    assert result.to_narrative_score() is None
    assert build_narrative_input([found("store.name", "Acme")], result.to_narrative_score()).to_payload()["score"] is None


# --- Works with D3's current field names (shipped criteria, demo weights) --
def test_shipped_criteria_work_with_d3_keys_once_weighted():
    data = load_scoring_config()
    demo = ScoringConfig.from_dict({
        "formula_version": "demo", "approved": True, "direction": "opportunity",
        "min_coverage_pct": 30, "min_pages_for_absence": 3,
        "criteria": [
            {"key": c.key, "label": c.label, "kind": c.kind, "fields": list(c.fields), "role": c.role,
             "weight": 1, "absence_eligible": False, "names": list(c.names), "allowed": list(c.allowed)}
            for c in data.criteria
        ],
    })
    ev = [found("platform", "Shopify"), found("contact_email", "a@b.c"), found("social_links", "x"),
          found("has_email_popup", "Newsletter subscription form observed"),
          found("detected_technologies", "Klaviyo, Mailchimp"), found("detected_technologies", "Yotpo, Okendo, Stamped, Judge.me"),
          other("has_sms_optin", "not_observed")]
    result = score_evidence(ev, demo, pages_scanned=5)
    states = {k: c.state for k, c in by_key(result).items()}
    assert states["platform_supported"] == "present" and states["contact_reachable"] == "present"
    assert states["email_signup"] == "present" and states["email_marketing_tool"] == "present"
    assert states["review_app"] == "present" and states["sms_optin"] == "unknown"
    assert states["sms_tool"] == "unknown" and result.status == "scored"


def test_a_missing_or_broken_rules_file_never_crashes_a_run(monkeypatch, tmp_path):
    import app.analysis.scoring as scoring
    monkeypatch.setattr(scoring, "DEFAULT_CONFIG_PATH", tmp_path / "missing.json")
    result = scoring.score_evidence([found("platform", "shopify")])
    assert result.status == "not_configured" and "could not be loaded" in result.reason
    assert result.to_fit_score_summary() is None

    broken = tmp_path / "broken.json"
    broken.write_text("{ not json", encoding="utf-8")
    monkeypatch.setattr(scoring, "DEFAULT_CONFIG_PATH", broken)
    assert scoring.score_evidence([]).status == "not_configured"