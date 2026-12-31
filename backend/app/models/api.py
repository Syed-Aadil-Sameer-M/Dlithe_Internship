from datetime import datetime
from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, model_validator

API_SCHEMA_VERSION = "v1.0"

JSONScalar: TypeAlias = str | int | float | bool | type(None)
JSONValue: TypeAlias = JSONScalar | list[JSONScalar] | dict[str, JSONScalar]

JobState = Literal[
    "queued",
    "crawling",
    "processing",
    "succeeded",
    "blocked",
    "unavailable",
    "failed",
]
JobStage = Literal[
    "validate",
    "crawl",
    "extract",
    "validate_evidence",
    "score_and_narrative",
    "persist",
    "complete",
]
Platform = Literal["shopify", "woocommerce", "magento", "other", "unknown"]
Confidence = Literal["high", "medium", "low"]
EvidenceStatus = Literal[
    "found",
    "not_observed",
    "unavailable",
    "unverified",
    "blocked",
    "error",
]


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ResearchRequest(APIModel):
    schema_version: Literal["v1.0"] = API_SCHEMA_VERSION
    store_url: str = Field(min_length=1, max_length=2048)
    force_refresh: bool = False


class ErrorResponse(APIModel):
    code: str = Field(min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=500)
    stage: JobStage | None = None


class EvidenceRecord(APIModel):
    field_key: str = Field(min_length=1, max_length=120)
    value: JSONValue = None
    status: EvidenceStatus
    source_url: str | None = None
    observed_at: datetime | None = None
    method: str | None = None
    confidence: Confidence | None = None
    evidence_note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_evidence_metadata(self) -> "EvidenceRecord":
        if self.status == "found":
            if self.value is None:
                raise ValueError("Found evidence requires a value.")
            if any(
                item is None
                for item in (
                    self.source_url,
                    self.observed_at,
                    self.method,
                    self.confidence,
                )
            ):
                raise ValueError("Found evidence requires source, time, method, and confidence.")
        if self.status in {"not_observed", "unavailable", "blocked", "error"}:
            if self.value is not None:
                raise ValueError(f"{self.status} evidence cannot include a value.")
        if self.status == "unverified" and self.value is not None:
            if any(
                item is None
                for item in (
                    self.source_url,
                    self.observed_at,
                    self.method,
                    self.confidence,
                )
            ):
                raise ValueError("Unverified values require source, time, method, and confidence.")
        return self


class TechnologySummary(APIModel):
    category: str
    name: str
    confidence: Confidence = "medium"
    evidence: str
    source_url: str


class SocialLinkSummary(APIModel):
    platform: str
    url: str
    follower_count: int | None = Field(default=None, ge=0)
    source_url: str


class FitScoreSummary(APIModel):
    total_score: int = Field(ge=0, le=100)
    breakdown: dict[str, int | float | str | bool | None] = Field(default_factory=dict)
    marketing_gap_note: str | None = None
    formula_version: str = "v1.0"
    confidence: Confidence = "medium"


class StoreProfile(APIModel):
    store_id: int | None = Field(default=None, ge=1)
    domain: str
    input_url: str
    name: str | None = None
    category: str | None = None
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    platform: Platform = "unknown"
    platform_confidence: Confidence = "low"
    product_count_estimate: int | None = Field(default=None, ge=0)
    price_min: float | None = Field(default=None, ge=0)
    price_max: float | None = Field(default=None, ge=0)
    price_currency: str | None = None
    has_email_popup: EvidenceStatus = "not_observed"
    has_sms_optin: EvidenceStatus = "not_observed"
    has_discount_offer: EvidenceStatus = "not_observed"
    discount_text_sample: str | None = None
    contact_email: str | None = None
    contact_name: str | None = None
    contact_phone: str | None = None
    marketing_gap_note: str | None = Field(default=None, max_length=400)
    source_pages: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    detected_technologies: list[TechnologySummary] = Field(default_factory=list)
    social_links: list[SocialLinkSummary] = Field(default_factory=list)
    fit_score: FitScoreSummary | None = None


class JobStatus(APIModel):
    schema_version: Literal["v1.0"] = API_SCHEMA_VERSION
    job_id: str = Field(min_length=1)
    status: JobState
    stage: JobStage | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    created_at: datetime
    updated_at: datetime
    result: StoreProfile | None = None
    error: ErrorResponse | None = None

    @model_validator(mode="after")
    def validate_terminal_payload(self) -> "JobStatus":
        if self.status == "succeeded" and (
            self.result is None or self.result.store_id is None or self.error is not None
        ):
            raise ValueError("Succeeded jobs require a result and cannot include an error.")
        if self.status in {"blocked", "unavailable", "failed"} and (
            self.error is None or self.result is not None
        ):
            raise ValueError("Failed jobs require an error and cannot include a result.")
        if self.status in {"queued", "crawling", "processing"} and (
            self.result is not None or self.error is not None
        ):
            raise ValueError("Non-terminal jobs cannot include a result or error.")
        return self


class HealthResponse(APIModel):
    status: Literal["ok"] = "ok"


class VersionResponse(APIModel):
    api_version: Literal["v1"] = "v1"
    schema_version: Literal["v1.0"] = API_SCHEMA_VERSION
    app_version: str = "0.1.0"
