"""Explainable, rule-based fit score (D4).

Design rules (from the project plan and the Fit-Score Specification)
--------------------------------------------------------------------
* Deterministic: the same evidence and the same rules always give the same score.
  Arithmetic uses Decimal and round-half-up, so there is no float drift.
* Explainable: every criterion reports its weight, state, points and the reason.
* Missing is never zero. Unknown, blocked, unavailable, unverified and error
  evidence is *excluded* from the score and lowers coverage.
* "Not observed" never means "absent" by default. It only counts as a gap for
  criteria marked ``absence_eligible``, and only if enough pages were scanned.
* The rules live in a config file. They carry ``approved``: the engine refuses
  to score while the rules are not approved, so nobody can ship guessed weights.
* No score is better than a misleading one: too little evidence gives ``None``.
* AI plays no part here.

Criterion state, per criterion:
  present  -> a "found" record satisfies it
  absent   -> a known absence (a platform that is not supported, or an
              absence-eligible "not observed" with enough pages scanned)
  unknown  -> everything else (excluded from the score)

Points: "qualifier" criteria always score present=1, absent=0. "marketing"
criteria follow the configured direction: "opportunity" (a gap is a better
lead: present=0, absent=1) or "maturity" (present=1, absent=0).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from app.analysis.narrative_input import NarrativeScore, ScoreCriterion
from app.models.api import EvidenceRecord, FitScoreSummary

DEFAULT_CONFIG_PATH = Path(__file__).parent / "config" / "scoring_rules.json"

_DIRECTIONS = {"opportunity", "maturity"}
_KINDS = {"flag", "technology", "value_in"}
_ROLES = {"marketing", "qualifier"}
_TIER_ORDER = {"low": 0, "medium": 1, "high": 2}
_TIER_BY_RANK = {rank: tier for tier, rank in _TIER_ORDER.items()}
# Label order when several non-found statuses compete: the worst problem wins.
_STATUS_PRIORITY = ("blocked", "unavailable", "error", "unverified", "not_observed")


# --- Configuration ---------------------------------------------------------
def _weight(raw: Any, where: str) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise ValueError(f"{where}: weight must be a positive number or null.")
    try:
        value = Decimal(str(raw))
    except Exception:
        raise ValueError(f"{where}: weight must be a positive number or null.") from None
    if not value.is_finite() or value <= 0:
        raise ValueError(f"{where}: weight must be greater than zero.")
    return value


@dataclass(frozen=True)
class CriterionConfig:
    key: str
    label: str
    kind: str
    fields: tuple[str, ...]
    weight: Decimal | None
    role: str = "marketing"
    absence_eligible: bool = False
    names: tuple[str, ...] = ()
    allowed: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CriterionConfig:
        key = data.get("key")
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", key):
            raise ValueError(f"criterion key must be snake_case text, got {key!r}.")
        kind, role = data.get("kind", "flag"), data.get("role", "marketing")
        if kind not in _KINDS:
            raise ValueError(f"{key}: kind must be one of {sorted(_KINDS)}.")
        if role not in _ROLES:
            raise ValueError(f"{key}: role must be one of {sorted(_ROLES)}.")
        fields = tuple(data.get("fields") or ())
        if not fields or not all(isinstance(f, str) and f for f in fields):
            raise ValueError(f"{key}: fields must be a non-empty list of field keys.")
        names = tuple(data.get("names") or ())
        allowed = tuple(str(a).strip().lower() for a in (data.get("allowed") or ()))
        if kind == "technology" and not names:
            raise ValueError(f"{key}: a technology criterion needs names.")
        if kind == "value_in" and not allowed:
            raise ValueError(f"{key}: a value_in criterion needs allowed values.")
        absence = data.get("absence_eligible", False)
        if not isinstance(absence, bool):
            raise ValueError(f"{key}: absence_eligible must be true or false.")
        return cls(
            key=key,
            label=str(data.get("label") or key),
            kind=kind,
            fields=fields,
            weight=_weight(data.get("weight"), key),
            role=role,
            absence_eligible=absence,
            names=names,
            allowed=allowed,
        )


@dataclass(frozen=True)
class ScoringConfig:
    formula_version: str
    approved: bool
    direction: str | None
    min_coverage_pct: Decimal | None
    min_pages_for_absence: int | None
    criteria: tuple[CriterionConfig, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScoringConfig:
        criteria = tuple(CriterionConfig.from_dict(c) for c in data.get("criteria") or ())
        if not criteria:
            raise ValueError("The scoring rules need at least one criterion.")
        keys = [c.key for c in criteria]
        if len(set(keys)) != len(keys):
            raise ValueError("Criterion keys must be unique.")
        direction = data.get("direction")
        if direction is not None and direction not in _DIRECTIONS:
            raise ValueError(f"direction must be one of {sorted(_DIRECTIONS)} or null.")
        approved = data.get("approved", False)
        if not isinstance(approved, bool):
            raise ValueError("approved must be true or false.")

        min_cov = data.get("min_coverage_pct")
        if isinstance(min_cov, bool):
            raise ValueError("min_coverage_pct must be a number from 0 to 100, or null.")
        if min_cov is not None:
            min_cov = _weight(min_cov, "min_coverage_pct") if min_cov else Decimal(0)
            if min_cov > 100:
                raise ValueError("min_coverage_pct must be between 0 and 100.")
        pages = data.get("min_pages_for_absence")
        if pages is not None and (isinstance(pages, bool) or not isinstance(pages, int) or pages < 1):
            raise ValueError("min_pages_for_absence must be a whole number of at least 1, or null.")

        if approved:
            problems = []
            if direction is None:
                problems.append("direction")
            if min_cov is None:
                problems.append("min_coverage_pct")
            if any(c.weight is None for c in criteria):
                problems.append("a weight for every criterion")
            if any(c.absence_eligible for c in criteria) and pages is None:
                problems.append("min_pages_for_absence")
            if problems:
                raise ValueError("Approved scoring rules must set: " + ", ".join(problems) + ".")

        return cls(
            formula_version=str(data.get("formula_version") or "v0.1"),
            approved=approved,
            direction=direction,
            min_coverage_pct=min_cov,
            min_pages_for_absence=pages,
            criteria=criteria,
        )


def load_scoring_config(path: str | Path | None = None) -> ScoringConfig:
    with open(path or DEFAULT_CONFIG_PATH, encoding="utf-8") as handle:
        return ScoringConfig.from_dict(json.load(handle))


# --- Results -----------------------------------------------------------
@dataclass(frozen=True)
class CriterionResult:
    key: str
    label: str
    role: str
    weight: float | None
    state: str  # present | absent | unknown
    status: str  # the evidence status behind it, or "none"
    points: float | None
    reason: str
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScoreResult:
    status: str  # scored | insufficient | not_configured
    total_score: int | None
    coverage_pct: float
    confidence: str | None
    formula_version: str
    direction: str | None
    criteria: tuple[CriterionResult, ...] = field(default_factory=tuple)
    reason: str | None = None

    @property
    def scored(self) -> bool:
        return self.status == "scored"

    def breakdown(self) -> dict[str, int | float | str | bool | None]:
        """Flat breakdown that fits D1's ``FitScoreSummary.breakdown``."""
        data: dict[str, int | float | str | bool | None] = {
            "direction": self.direction,
            "coverage_pct": self.coverage_pct,
            "criteria_assessed": sum(1 for c in self.criteria if c.points is not None),
            "criteria_total": len(self.criteria),
        }
        for c in self.criteria:
            data[f"{c.key}_weight"] = c.weight
            data[f"{c.key}_points"] = c.points
            data[f"{c.key}_state"] = c.state
            data[f"{c.key}_status"] = c.status
        return data

    def to_fit_score_summary(self) -> FitScoreSummary | None:
        """D1's score object, or None when there is not enough evidence (D1's contract)."""
        if not self.scored or self.total_score is None:
            return None
        return FitScoreSummary(
            total_score=self.total_score,
            breakdown=self.breakdown(),
            formula_version=self.formula_version,
            confidence=self.confidence or "low",
        )

    def to_narrative_score(self) -> NarrativeScore | None:
        """The score summary the AI note may mention (see narrative_input)."""
        if not self.scored or self.total_score is None:
            return None
        return NarrativeScore(
            total_score=self.total_score,
            coverage_pct=self.coverage_pct,
            confidence=self.confidence,
            criteria=tuple(
                ScoreCriterion(name=c.label, status=c.status, points=c.points) for c in self.criteria
            ),
        )


# --- Evaluation ------------------------------------------------------------
def _mentions(value: Any, names: tuple[str, ...]) -> bool:
    if value is None:
        return False
    text = ", ".join(str(v) for v in value) if isinstance(value, (list, tuple)) else str(value)
    return any(
        re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", text, re.IGNORECASE)
        for name in names
    )


def _tier(record: EvidenceRecord) -> str:
    return record.confidence if record.confidence in _TIER_ORDER else "low"


def _points(role: str, direction: str, state: str) -> Decimal | None:
    if state == "unknown":
        return None
    follows_presence = role == "qualifier" or direction == "maturity"
    if state == "present":
        return Decimal(1) if follows_presence else Decimal(0)
    return Decimal(0) if follows_presence else Decimal(1)


def _evaluate(
    c: CriterionConfig,
    indexed: list[tuple[int, EvidenceRecord]],
    cfg: ScoringConfig,
    pages_scanned: int | None,
) -> tuple[str, str, str, tuple[str, ...], str | None]:
    """Return (state, status, reason, evidence_refs, evidence_tier)."""
    relevant = [(pos, rec) for pos, rec in indexed if rec.field_key in c.fields]
    found = [(pos, rec) for pos, rec in relevant if rec.status == "found"]

    if c.kind == "flag":
        hits = found
    elif c.kind == "technology":
        hits = [(pos, rec) for pos, rec in found if _mentions(rec.value, c.names)]
    else:
        hits = [(pos, rec) for pos, rec in found if str(rec.value).strip().lower() in c.allowed]

    if hits:
        best = max(_TIER_ORDER[_tier(rec)] for _, rec in hits)
        return "present", "found", "Found on a public page.", tuple(f"E{p}" for p, _ in hits[:5]), _TIER_BY_RANK[best]

    if c.kind == "value_in" and found:
        best = max(_TIER_ORDER[_tier(rec)] for _, rec in found)
        return (
            "absent", "found", "A platform was found and it is not in the supported list.",
            tuple(f"E{p}" for p, _ in found[:5]), _TIER_BY_RANK[best],
        )

    # Found evidence that does not match a technology criterion says nothing about it.
    others = {rec.status for _, rec in relevant if rec.status != "found"}
    if not others:
        return "unknown", "none", "No evidence reported for this criterion.", (), None

    refs = tuple(f"E{p}" for p, rec in relevant if rec.status != "found")[:5]
    if others == {"not_observed"}:
        if not c.absence_eligible:
            return "unknown", "not_observed", "Not observed; absence does not count for this criterion.", refs, None
        if pages_scanned is None or cfg.min_pages_for_absence is None or pages_scanned < cfg.min_pages_for_absence:
            return "unknown", "not_observed", "Not observed, but too few pages were scanned to count it.", refs, None
        return "absent", "not_observed", f"Not observed on {pages_scanned} pages scanned.", refs, "low"

    worst = next(s for s in _STATUS_PRIORITY if s in others)
    return "unknown", worst, f"Could not be determined ({worst.replace('_', ' ')}).", refs, None


def _round_half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def score_evidence(
    evidence: Iterable[EvidenceRecord] | Any,
    config: ScoringConfig | None = None,
    *,
    pages_scanned: int | None = None,
    allow_unapproved: bool = False,
) -> ScoreResult:
    """Score validated evidence. Never raises for missing or poor evidence.

    ``evidence`` may be a list of validated records or a ``ValidationResult``.
    ``allow_unapproved`` exists only for demos and tests.
    """
    try:
        cfg = config or load_scoring_config()
    except (OSError, ValueError) as exc:
        # A missing or broken rules file must never crash a research run.
        return ScoreResult(
            "not_configured", None, 0.0, None, "unknown", None, (),
            f"The scoring rules could not be loaded: {type(exc).__name__}: {exc}",
        )
    records = list(getattr(evidence, "records", evidence) or [])
    indexed = list(enumerate(records, start=1))

    def stop(status: str, reason: str, results: tuple[CriterionResult, ...] = (), coverage: float = 0.0) -> ScoreResult:
        return ScoreResult(status, None, coverage, None, cfg.formula_version, cfg.direction, results, reason)

    if not cfg.approved and not allow_unapproved:
        return stop("not_configured", "The scoring rules are not approved yet.")
    if cfg.direction is None or any(c.weight is None for c in cfg.criteria):
        return stop("not_configured", "The scoring rules have no direction or weights yet.")
    direction = cfg.direction

    results: list[CriterionResult] = []
    used_tiers: list[str] = []
    weighted_sum = Decimal(0)
    eligible_weight = Decimal(0)
    total_weight = sum((c.weight for c in cfg.criteria if c.weight is not None), Decimal(0))

    for c in cfg.criteria:
        state, status, reason, refs, tier = _evaluate(c, indexed, cfg, pages_scanned)
        points = _points(c.role, direction, state)
        if points is not None and c.weight is not None:
            weighted_sum += c.weight * points
            eligible_weight += c.weight
            used_tiers.append(tier or "low")
        results.append(
            CriterionResult(
                key=c.key, label=c.label, role=c.role,
                weight=float(c.weight) if c.weight is not None else None,
                state=state, status=status,
                points=float(points) if points is not None else None,
                reason=reason, evidence_refs=refs,
            )
        )

    coverage_exact = (eligible_weight / total_weight * 100) if total_weight else Decimal(0)
    coverage = float(coverage_exact.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    frozen = tuple(results)

    if eligible_weight == 0:
        return stop("insufficient", "No criterion could be assessed from the evidence.", frozen, coverage)
    if cfg.min_coverage_pct is not None and coverage_exact < cfg.min_coverage_pct:
        return stop(
            "insufficient",
            f"Coverage {coverage}% is below the required {cfg.min_coverage_pct}%.",
            frozen, coverage,
        )

    total = _round_half_up(weighted_sum / eligible_weight * 100)
    confidence = _TIER_BY_RANK[min(_TIER_ORDER[t] for t in used_tiers)]
    return ScoreResult("scored", total, coverage, confidence, cfg.formula_version, direction, frozen, None)