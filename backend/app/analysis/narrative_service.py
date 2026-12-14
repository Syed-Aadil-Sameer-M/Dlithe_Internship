"""Grounded marketing-note generation with a deterministic fallback."""

from __future__ import annotations

import re
from collections.abc import Callable
import logging

import httpx

from app.analysis.groq_client import LLMError, NarrativeLLM, build_llm
from app.analysis.narrative_input import (
    NarrativeInput,
    NarrativeScore,
    build_narrative_input,
)
from app.analysis.prompts.narrative import (
    NOTE_MAX_CHARS,
    NOTE_MAX_SENTENCES,
    build_prompt,
)
from app.models.api import EvidenceRecord

_CITATION = re.compile(r"\[([FL]\d+)\]")
_MARKUP_OR_LINK = re.compile(
    r"<[^>]*>|https?://|```|^\s*[-*#]", re.IGNORECASE | re.MULTILINE
)
logger = logging.getLogger(__name__)


def _fallback(data: NarrativeInput) -> str:
    if data.facts:
        refs = " ".join(f"[{fact.ref}]" for fact in data.facts[:3])
        return f"Validated public-page facts are available for this store. {refs}"
    if data.limitations:
        limitation = data.limitations[0]
        labels = {
            "not_observed": "was not observed on the pages scanned",
            "blocked": "could not be checked because access was blocked",
            "unavailable": "could not be checked because the source was unavailable",
            "error": "could not be checked because an extraction error occurred",
            "unverified": "could not be confirmed from the available evidence",
        }
        status = limitation.statuses[0]
        label = labels.get(status)
        if label:
            field_name = limitation.field.replace(".", " ")
            return f"Evidence for {field_name} {label}. [{limitation.ref}]"
    return "No marketing note was generated because no eligible evidence was available."


def _valid_ai_note(text: str, data: NarrativeInput) -> bool:
    text = text.strip()
    if not text or len(text) > NOTE_MAX_CHARS or _MARKUP_OR_LINK.search(text):
        return False
    sentences = [sentence for sentence in re.split(r"(?<=[.!?])\s+", text) if sentence]
    if len(sentences) > NOTE_MAX_SENTENCES:
        return False
    citations = _CITATION.findall(text)
    if not citations or any(ref not in data.allowed_refs for ref in citations):
        return False
    return all(_CITATION.search(sentence) for sentence in sentences)


async def generate_marketing_note(
    evidence: list[EvidenceRecord],
    *,
    score: NarrativeScore | None = None,
    llm_factory: Callable[[], NarrativeLLM] = build_llm,
) -> str:
    data = build_narrative_input(evidence, score=score)
    fallback = _fallback(data)
    if not data.has_usable_facts:
        return fallback

    prompt = build_prompt(data)
    try:
        llm = llm_factory()
    except (LLMError, ValueError) as error:
        logger.warning(
            "Narrative client unavailable; using template fallback error_type=%s",
            type(error).__name__,
        )
        return fallback
    try:
        result = await llm.complete(prompt.system, prompt.user)
    except LLMError as error:
        logger.warning(
            "Narrative generation failed; using template fallback error_type=%s",
            type(error).__name__,
        )
        close = getattr(llm, "aclose", None)
        if close is not None:
            try:
                await close()
            except (httpx.HTTPError, LLMError) as close_error:
                logger.warning(
                    "Narrative client cleanup failed error_type=%s",
                    type(close_error).__name__,
                )
        return fallback
    close = getattr(llm, "aclose", None)
    if close is not None:
        try:
            await close()
        except (httpx.HTTPError, LLMError) as error:
            logger.warning(
                "Narrative client cleanup failed error_type=%s",
                type(error).__name__,
            )
            return fallback

    if not _valid_ai_note(result.text, data):
        logger.warning("Narrative output failed validation; using template fallback.")
        return fallback
    return result.text.strip()
