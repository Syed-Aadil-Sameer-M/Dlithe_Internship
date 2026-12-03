"""D4: evidence quality, explainable scoring and AI narrative."""

from app.analysis.groq_client import (
    DisabledLLM,
    GroqClient,
    GroqSettings,
    LLMAuthError,
    LLMBadResponse,
    LLMError,
    LLMRateLimited,
    LLMResult,
    LLMTimeout,
    LLMUnavailable,
    MockLLM,
    NarrativeLLM,
    build_llm,
)
from app.analysis.evidence_validator import (
    ValidationIssue,
    ValidationResult,
    to_confidence_bucket,
    validate_evidence,
    validate_evidence_sync,
)

__all__ = [
    "DisabledLLM",
    "GroqClient",
    "GroqSettings",
    "LLMAuthError",
    "LLMBadResponse",
    "LLMError",
    "LLMRateLimited",
    "LLMResult",
    "LLMTimeout",
    "LLMUnavailable",
    "MockLLM",
    "NarrativeLLM",
    "build_llm",
    "ValidationIssue",
    "ValidationResult",
    "to_confidence_bucket",
    "validate_evidence",
    "validate_evidence_sync",
]