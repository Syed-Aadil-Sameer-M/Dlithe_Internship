"""Narrative input contract (D4, plan Day 6).

Builds the *only* data the AI is allowed to see when it writes the marketing-gap
note: a compact, minimised, sanitised list of validated facts and limitations,
plus the approved score summary.

Design rules
------------
* Allow-list, not block-list: a field is sent only if ``FIELD_POLICY`` says so.
  Anything unlisted (``store.about_text``, ``product.description``, new fields)
  is excluded until someone decides it is safe and useful.
* Data minimisation: personal contact details are sent as "found" only, never
  the address or number. No URLs are sent.
* All scraped text is untrusted. It is cleaned (markup, control and bidi
  characters, brackets removed), clipped, and withheld if it looks like an
  instruction. Free text is only ever sent for a few short fields.
* Only ``found`` evidence becomes a fact. not_observed / unverified /
  unavailable / blocked / error become *limitations* with no value, so the AI
  cannot present "we could not check" as a finding.
* Every fact and limitation has a ref (F1, L1, ...) so later steps can audit
  that each sentence of the note traces back to evidence.
* The output is deterministic for the same input.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.models.api import EvidenceRecord

# --- Limits (PROPOSAL: D5 to confirm display needs) -------------------------
MAX_FACTS = 20
MAX_LIMITATIONS = 20
MAX_VALUE_CHARS = 80
MAX_NAME_CHARS = 60
MAX_REFS_PER_FACT = 5

# --- What the AI may see ----------------------------------------------------
# "value"    -> the (sanitised, short) value is sent, plus how many records found it
# "presence" -> only the fact that it was found (and how many times) is sent
# anything else -> excluded
FIELD_POLICY: dict[str, str] = {
    # --- D3's current evidence keys (Day 12, aligned with the database) ---
    "platform": "value",
    "store.name": "value",
    "category": "value",
    "country_code": "value",
    "product_count_estimate": "value",
    "price_min": "value",
    "price_max": "value",
    "price_currency": "value",
    # Names come from D3's fixed detector catalogue (e.g. "Klaviyo, Mailchimp"),
    # not from free page text.
    "detected_technologies": "value",
    "has_email_popup": "presence",
    "has_sms_optin": "presence",
    "has_discount_offer": "presence",
    "social_links": "presence",
    "contact_email": "presence",  # personal data: never send the address
    "contact_phone": "presence",  # personal data: never send the number
    "contact_name": "presence",  # personal data: never send the name
    # --- Legacy keys used before D3's Day 12 (kept for compatibility) ---
    "technology.ecommerce_platform": "value",
    "product.currency": "value",
    "contact.email": "presence",
    "contact.phone": "presence",
    "social.*": "presence",
    "product.price": "presence",
    "product.original_price": "presence",
    "product.discount_price": "presence",
    "product.availability": "presence",
    # Deliberately excluded (long, untrusted free text, or not needed for the note):
    #   store.about_text, discount_text_sample, promotion.discount_code,
    #   signup.popup, product.title, product.url, product.description
}

_LIMITATION_STATUSES = {"not_observed", "unverified", "unavailable", "blocked", "error"}
_SCORE_CRITERION_STATUSES = {"found", *_LIMITATION_STATUSES}
_CONFIDENCE = {"high", "medium", "low"}

_TAG = re.compile(r"<[^>]*>")
_SPACE = re.compile(r"\s+")
_STRIP_CHARS = set("<>`[]")

# Phrases that look like instructions aimed at an AI. Not bulletproof: it is one
# layer of defence next to the system prompt and the clean JSON structure.
_INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bignore\b.{0,30}\b(instruction|prompt|rule|previous|prior|above)",
        r"\bdisregard\b",
        r"\bforget\b.{0,20}\b(everything|all|instruction|previous)",
        r"\b(system|developer)\s+(prompt|message|instruction)",
        r"\byou\s+are\s+now\b",
        r"\bact\s+as\b",
        r"\bnew\s+instructions?\b",
        r"\b(reveal|print|show|repeat)\b.{0,30}\b(prompt|instruction|secret|key)",
        r"^\s*(system|assistant|user)\s*:",
        r"\bjailbreak\b",
        r"\boverride\b.{0,20}\b(rule|instruction|safety)",
    )
]


# --- Sanitising ----------------------------------------------------------
def sanitize_text(raw: Any, max_chars: int = MAX_VALUE_CHARS) -> str:
    """Make untrusted text safe to embed: no markup, control or bidi characters."""
    text = unicodedata.normalize("NFKC", str(raw))
    text = _TAG.sub(" ", text)
    text = "".join(
        " " if (unicodedata.category(ch).startswith("C") or ch in _STRIP_CHARS) else ch
        for ch in text
    )
    text = _SPACE.sub(" ", text).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return text


def looks_like_instruction(text: str) -> bool:
    return any(p.search(text) for p in _INJECTION_PATTERNS)


def field_policy(field_key: str) -> str:
    """'value', 'presence' or 'exclude' (the default for anything unlisted)."""
    if field_key in FIELD_POLICY:
        return FIELD_POLICY[field_key]
    wildcard = field_key.split(".", 1)[0] + ".*"
    return FIELD_POLICY.get(wildcard, "exclude")


def _safe_value(raw: Any) -> str | int | float | bool | None:
    """Return a clean scalar, or None if the value must be withheld."""
    if isinstance(raw, bool) or isinstance(raw, (int, float)):
        return raw
    if not isinstance(raw, str):
        return None
    cleaned = sanitize_text(raw, 2000)
    if not cleaned or looks_like_instruction(cleaned):
        return None
    return sanitize_text(cleaned, MAX_VALUE_CHARS)


# --- Data classes --------------------------------------------------------
@dataclass(frozen=True)
class NarrativeFact:
    ref: str
    field: str
    found_count: int
    value: str | int | float | bool | None = None
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class NarrativeLimitation:
    ref: str
    field: str
    statuses: tuple[str, ...]


@dataclass(frozen=True)
class ScoreCriterion:
    name: str
    status: str
    points: float | None = None


@dataclass(frozen=True)
class NarrativeScore:
    """The approved score summary. Shape is a proposal until the scoring spec is signed."""

    total_score: int
    coverage_pct: float
    confidence: str | None = None
    criteria: tuple[ScoreCriterion, ...] = ()

    def __post_init__(self) -> None:
        if isinstance(self.total_score, bool) or not 0 <= self.total_score <= 100:
            raise ValueError("total_score must be a whole number from 0 to 100.")
        if not 0 <= self.coverage_pct <= 100:
            raise ValueError("coverage_pct must be between 0 and 100.")
        if self.confidence is not None and self.confidence not in _CONFIDENCE:
            raise ValueError("confidence must be high, medium or low.")

    def to_payload(self) -> dict[str, Any]:
        criteria = []
        for item in self.criteria:
            points = item.points if isinstance(item.points, (int, float)) else None
            if points is not None and not 0 <= points <= 1:
                points = None
            criteria.append(
                {
                    "name": sanitize_text(item.name, MAX_NAME_CHARS),
                    "status": item.status if item.status in _SCORE_CRITERION_STATUSES else "unknown",
                    "points": points,
                }
            )
        return {
            "total": self.total_score,
            "coverage_pct": round(float(self.coverage_pct), 1),
            "confidence": self.confidence,
            "criteria": criteria,
        }


@dataclass(frozen=True)
class NarrativeInput:
    facts: tuple[NarrativeFact, ...] = ()
    limitations: tuple[NarrativeLimitation, ...] = ()
    score: NarrativeScore | None = None
    withheld_fields: tuple[str, ...] = ()  # for logs and tests; never sent to the AI
    truncated: bool = False

    @property
    def has_usable_facts(self) -> bool:
        """If False, skip the AI call and use the template note."""
        return bool(self.facts)

    @property
    def allowed_refs(self) -> frozenset[str]:
        return frozenset(
            [f.ref for f in self.facts]
            + [item.ref for item in self.limitations]
            + [ref for f in self.facts for ref in f.evidence_refs]
        )

    def to_payload(self) -> dict[str, Any]:
        facts = []
        for f in self.facts:
            entry: dict[str, Any] = {
                "ref": f.ref,
                "field": f.field,
                "found_count": f.found_count,
                "evidence_refs": list(f.evidence_refs),
            }
            if f.value is not None:
                entry["value"] = f.value
            facts.append(entry)
        return {
            "facts": facts,
            "limitations": [
                {"ref": item.ref, "field": item.field, "statuses": list(item.statuses)}
                for item in self.limitations
            ],
            "score": self.score.to_payload() if self.score else None,
        }

    def to_json(self) -> str:
        """Deterministic, ASCII-only JSON (escapes any odd Unicode)."""
        return json.dumps(
            self.to_payload(), ensure_ascii=True, separators=(",", ":"), sort_keys=True
        )


# --- Builder -------------------------------------------------------------
def build_narrative_input(
    evidence: Iterable[EvidenceRecord] | Any,
    score: NarrativeScore | None = None,
) -> NarrativeInput:
    """Turn validated evidence into the AI's input.

    ``evidence`` may be a list of validated records or a ``ValidationResult``.
    Evidence refs (E1, E2, ...) are positions in this list for the current run.
    """
    records = list(getattr(evidence, "records", evidence) or [])

    found: dict[str, list[tuple[int, EvidenceRecord]]] = {}
    other: dict[str, set[str]] = {}
    for position, record in enumerate(records, start=1):
        if field_policy(record.field_key) == "exclude":
            continue
        if record.status == "found":
            found.setdefault(record.field_key, []).append((position, record))
        elif record.status in _LIMITATION_STATUSES:
            other.setdefault(record.field_key, set()).add(record.status)

    truncated = False
    withheld: list[str] = []
    fact_keys = sorted(found)
    if len(fact_keys) > MAX_FACTS:
        fact_keys, truncated = fact_keys[:MAX_FACTS], True

    facts: list[NarrativeFact] = []
    for index, key in enumerate(fact_keys, start=1):
        items = found[key]
        value = None
        if field_policy(key) == "value":
            candidates = []
            for _, record in items:
                clean = _safe_value(record.value)
                if clean is None:
                    if key not in withheld:
                        withheld.append(key)
                else:
                    candidates.append(clean)
            unique = sorted({c for c in candidates}, key=lambda v: (type(v).__name__, str(v)))
            if len(unique) == 1:
                value = unique[0]
            elif unique:
                # Several different values (for example tools from separate records):
                # show them all, sorted, rather than silently picking one.
                value = sanitize_text(", ".join(str(v) for v in unique[:5]), MAX_VALUE_CHARS)
        facts.append(
            NarrativeFact(
                ref=f"F{index}",
                field=key,
                found_count=len(items),
                value=value,
                evidence_refs=tuple(f"E{pos}" for pos, _ in items[:MAX_REFS_PER_FACT]),
            )
        )

    # A field that was found anywhere is a fact; do not also list it as a limitation.
    limitation_keys = sorted(k for k in other if k not in found)
    if len(limitation_keys) > MAX_LIMITATIONS:
        limitation_keys, truncated = limitation_keys[:MAX_LIMITATIONS], True
    limitations = tuple(
        NarrativeLimitation(ref=f"L{i}", field=key, statuses=tuple(sorted(other[key])))
        for i, key in enumerate(limitation_keys, start=1)
    )

    return NarrativeInput(
        facts=tuple(facts),
        limitations=limitations,
        score=score,
        withheld_fields=tuple(withheld),
        truncated=truncated,
    )