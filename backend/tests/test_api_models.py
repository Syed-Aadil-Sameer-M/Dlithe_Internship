import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models.api import EvidenceRecord, JobStatus, ResearchRequest

EXAMPLES = Path(__file__).parents[1] / "examples"


@pytest.mark.parametrize(
    "filename,model",
    [
        ("research-request.json", ResearchRequest),
        ("job-status-succeeded.json", JobStatus),
        ("job-status-blocked.json", JobStatus),
    ],
)
def test_published_json_examples_validate(filename: str, model: type) -> None:
    payload = json.loads((EXAMPLES / filename).read_text(encoding="utf-8"))

    model.model_validate(payload)


def test_job_status_rejects_success_without_result() -> None:
    with pytest.raises(ValidationError):
        JobStatus.model_validate(
            {
                "job_id": "job-example",
                "status": "succeeded",
                "created_at": "2026-01-01T12:00:00Z",
                "updated_at": "2026-01-01T12:00:10Z",
            }
        )


def test_evidence_status_requires_provenance_for_found_values() -> None:
    record = EvidenceRecord(
        field_key="contact_email",
        value="hello@example.com",
        status="found",
        source_url="https://example.com/contact",
        observed_at="2026-01-01T12:00:00Z",
        method="visible_text",
        confidence="high",
    )

    assert record.status == "found"
    with pytest.raises(ValidationError):
        EvidenceRecord(
            field_key="contact_email",
            value="hello@example.com",
            status="found",
        )


def test_not_observed_evidence_does_not_claim_a_negative_value() -> None:
    with pytest.raises(ValidationError):
        EvidenceRecord(
            field_key="sms_optin",
            value=False,
            status="not_observed",
        )
