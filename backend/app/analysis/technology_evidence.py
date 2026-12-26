"""Turn D3's detected-technology list into evidence records (D4).

Why this exists: D3 reports detected marketing, SMS and review tools in a
separate list that goes straight into the store profile. It never reaches the
validator, the fit score or the AI note. This adapter converts that list into
ordinary evidence records so the rest of D4's pipeline can use it.

Rules
-----
* One record per (category, confidence tier), with the tool names joined, which
  is the same shape as D3's own sample records ("Klaviyo, Mailchimp").
* The field key is ``detected_technologies``, the key the scoring rules and the
  AI input list already use.
* A detection only means a script or form was *found on a public page*. It is
  never proof of active use, and the wording rules in the prompt keep it so.
* Nothing is invented: a technology without a usable name is skipped, and
  anything incomplete is left for the validator to downgrade with a reason.
  The adapter therefore returns plain dictionaries, not strict records: D1's
  record refuses incomplete data, and that data is exactly what the validator
  is there to catch and explain.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

FIELD_KEY = "detected_technologies"
METHOD = "technology_detector"
_NOTE_MAX = 500


def _get(item: Any, name: str) -> Any:
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def technologies_to_evidence(
    technologies: Iterable[Any] | None,
    observed_at: datetime | None = None,
) -> list[dict[str, Any]]:
    """Convert D3's ``detected_technologies`` entries into evidence records.

    ``technologies`` are objects or dicts with ``category``, ``name``,
    ``confidence`` ("high"/"medium"/"low"), ``evidence`` and ``source_url``.
    ``observed_at`` is the crawl time; it defaults to now (UTC).
    """
    when = observed_at or datetime.now(UTC)
    groups: dict[tuple[str, str | None], list[Any]] = {}
    for item in technologies or []:
        name = _text(_get(item, "name"))
        if name is None:
            continue
        category = _text(_get(item, "category")) or "unknown"
        tier = _text(_get(item, "confidence"))
        groups.setdefault((category, tier.lower() if tier else None), []).append((name, item))

    records: list[dict[str, Any]] = []
    for (category, tier), members in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        names = sorted({name for name, _ in members}, key=str.lower)
        urls = sorted({u for _, item in members if (u := _text(_get(item, "source_url")))})
        detail = _text(_get(members[0][1], "evidence"))
        note = f"Category: {category}." + (f" {detail}" if detail else "")
        records.append(
            {
                "field_key": FIELD_KEY,
                "value": ", ".join(names),
                "status": "found",
                "source_url": urls[0] if urls else None,
                "observed_at": when,
                "method": METHOD,
                "confidence": tier,
                "evidence_note": note if len(note) <= _NOTE_MAX else note[: _NOTE_MAX - 1] + "…",
            }
        )
    return records