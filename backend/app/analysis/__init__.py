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
from app.analysis.narrative_input import (
    NarrativeFact,
    NarrativeInput,
    NarrativeLimitation,
    NarrativeScore,
    ScoreCriterion,
    build_narrative_input,
)
from app.analysis.prompts.narrative import NarrativePrompt, build_prompt
from app.analysis.scoring import (
    CriterionResult,
    ScoreResult,
    ScoringConfig,
    load_scoring_config,
    score_evidence,
)
from app.analysis.technology_evidence import technologies_to_evidence
from app.analysis.evidence_validator import (
    ValidationIssue,
    ValidationResult,
    to_confidence_bucket,
    validate_evidence,
    validate_evidence_sync,
)

__all__ = [
    "technologies_to_evidence",
    "CriterionResult",
    "ScoreResult",
    "ScoringConfig",
    "load_scoring_config",
    "score_evidence",
    "NarrativeFact",
    "NarrativeInput",
    "NarrativeLimitation",
    "NarrativePrompt",
    "NarrativeScore",
    "ScoreCriterion",
    "build_narrative_input",
    "build_prompt",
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