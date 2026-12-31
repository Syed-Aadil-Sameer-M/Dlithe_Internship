import asyncio
from datetime import datetime, timezone

from app.analysis.groq_client import LLMUnavailable, MockLLM
from app.analysis.narrative_service import generate_marketing_note
from app.models.api import EvidenceRecord


def found_store_name() -> EvidenceRecord:
    return EvidenceRecord(
        field_key="store.name",
        value="Example Store",
        status="found",
        source_url="https://example.com/",
        observed_at=datetime.now(timezone.utc),
        method="dom",
        confidence="high",
    )


def test_accepts_short_note_citing_allowed_fact() -> None:
    llm = MockLLM(responses=["The store name is Example Store [F1]."])

    note = asyncio.run(
        generate_marketing_note([found_store_name()], llm_factory=lambda: llm)
    )

    assert note == "The store name is Example Store [F1]."


def test_rejects_unsupported_or_malformed_note() -> None:
    for response in (
        "A fabricated claim [F99].",
        "A note without a citation.",
        "A note with a link https://example.com [F1].",
    ):
        llm = MockLLM(responses=[response])

        note = asyncio.run(
            generate_marketing_note([found_store_name()], llm_factory=lambda: llm)
        )

        assert note == "Validated public-page facts are available for this store. [F1]"


def test_ai_error_uses_deterministic_fallback() -> None:
    llm = MockLLM(fail_with=LLMUnavailable("disabled"))

    note = asyncio.run(
        generate_marketing_note([found_store_name()], llm_factory=lambda: llm)
    )

    assert note == "Validated public-page facts are available for this store. [F1]"
