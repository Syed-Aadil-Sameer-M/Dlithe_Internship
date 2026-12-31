"""DEMO ONLY: shows what the fit score looks like for two sample stores.

The weights below are all 1 and the direction is a placeholder. They are NOT
approved and are NOT a proposal: they only make the arithmetic visible so the
team and the product owner can decide the real rules.

Run from the backend folder:
    python scripts/demo_score.py
    python scripts/demo_score.py maturity     # try the other direction
"""

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.analysis import ScoringConfig, load_scoring_config, score_evidence  # noqa: E402
from app.models.api import EvidenceRecord  # noqa: E402

NOW = datetime(2026, 12, 13, tzinfo=UTC)


def found(key, value="x", confidence="high"):
    return EvidenceRecord(field_key=key, value=value, status="found", source_url="https://shop.example/",
                          observed_at=NOW, method="dom", confidence=confidence)


def other(key, status):
    return EvidenceRecord(field_key=key, value=None, status=status)


STORES = {
    "Store A (no marketing tools seen)": [
        found("platform", "Shopify", "high"), found("contact_email", "owner@a.example"),
        other("has_email_popup", "not_observed"), other("has_sms_optin", "not_observed"),
        other("has_discount_offer", "not_observed"), other("detected_technologies", "not_observed"),
    ],
    "Store B (several marketing tools)": [
        found("platform", "Shopify", "high"), found("contact_email", "owner@b.example"),
        found("social_links", "instagram, facebook"), found("has_email_popup", "Newsletter form observed"),
        found("has_sms_optin", "SMS opt-in observed", "medium"),
        found("detected_technologies", "Klaviyo, Mailchimp"),
        found("detected_technologies", "Yotpo, Okendo", "medium"),
        other("has_discount_offer", "blocked"),
    ],
}


def main() -> None:
    direction = sys.argv[1] if len(sys.argv) > 1 else "opportunity"
    base = load_scoring_config()
    demo = ScoringConfig.from_dict({
        "formula_version": "DEMO-not-approved", "approved": True, "direction": direction,
        "min_coverage_pct": 30, "min_pages_for_absence": 3,
        "criteria": [
            {"key": c.key, "label": c.label, "kind": c.kind, "fields": list(c.fields), "role": c.role,
             "weight": 1, "absence_eligible": c.role == "marketing", "names": list(c.names),
             "allowed": list(c.allowed)}
            for c in base.criteria
        ],
    })
    print(f"DEMO ONLY (equal weights, direction={direction}). Not approved. Pages scanned: 5\n")
    for name, evidence in STORES.items():
        result = score_evidence(evidence, demo, pages_scanned=5)
        score = result.total_score if result.scored else f"none ({result.reason})"
        print(f"{name}\n  score: {score}   coverage: {result.coverage_pct}%   confidence: {result.confidence}")
        for c in result.criteria:
            points = "-" if c.points is None else f"{c.points:g}"
            print(f"    {c.label:<34} {c.state:<8} points={points:<3} ({c.reason})")
        print()


if __name__ == "__main__":
    main()