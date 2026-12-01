import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Generic, Literal, TypeVar
from uuid import uuid4

from app.models.api import ErrorResponse, JobStage, JobStatus, ResearchRequest, StoreProfile
from app.repositories.supabase_repository import RepositoryError
from app.services.url_guard import URLGuardError, ValidatedURL

logger = logging.getLogger(__name__)

TCrawlBundle = TypeVar("TCrawlBundle")
TEvidence = TypeVar("TEvidence")
TValidatedEvidence = TypeVar("TValidatedEvidence")
TAnalysis = TypeVar("TAnalysis", bound=StoreProfile)

TerminalStatus = Literal["blocked", "unavailable", "failed"]


class StageError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: TerminalStatus = "failed",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class PipelineDependencies(
    Generic[TCrawlBundle, TEvidence, TValidatedEvidence, TAnalysis]
):
    validate_url: Callable[[ResearchRequest], Awaitable[ValidatedURL]]
    crawl: Callable[[ValidatedURL], Awaitable[TCrawlBundle]]
    extract: Callable[[TCrawlBundle], Awaitable[TEvidence]]
    validate_evidence: Callable[[TEvidence], Awaitable[TValidatedEvidence]]
    score_and_narrative: Callable[[TValidatedEvidence], Awaitable[TAnalysis]]
    persist: Callable[[str, TAnalysis], Awaitable[StoreProfile]]


class ResearchOrchestrator(
    Generic[TCrawlBundle, TEvidence, TValidatedEvidence, TAnalysis]
):
    def __init__(
        self,
        dependencies: PipelineDependencies[
            TCrawlBundle, TEvidence, TValidatedEvidence, TAnalysis
        ],
    ) -> None:
        self._dependencies = dependencies

    async def run(self, request: ResearchRequest) -> JobStatus:
        now = datetime.now(timezone.utc)
        job_id = str(uuid4())
        stage: JobStage = "validate"

        try:
            target = await self._dependencies.validate_url(request)
            stage = "crawl"
            crawl_bundle = await self._dependencies.crawl(target)
            stage = "extract"
            evidence = await self._dependencies.extract(crawl_bundle)
            stage = "validate_evidence"
            validated_evidence = await self._dependencies.validate_evidence(evidence)
            stage = "score_and_narrative"
            profile = await self._dependencies.score_and_narrative(validated_evidence)
            stage = "persist"
            profile = await self._dependencies.persist(job_id, profile)
        except URLGuardError as error:
            return self._failed(
                job_id,
                now,
                stage,
                error.status,
                error.code,
                error.message,
            )
        except StageError as error:
            return self._failed(
                job_id,
                now,
                stage,
                error.status,
                error.code,
                error.message,
            )
        except RepositoryError as error:
            return self._failed(
                job_id,
                now,
                stage,
                error.status,
                error.code,
                error.message,
            )

        return JobStatus(
            job_id=job_id,
            status="succeeded",
            stage="complete",
            progress=100,
            created_at=now,
            updated_at=datetime.now(timezone.utc),
            result=profile,
        )

    @staticmethod
    def _failed(
        job_id: str,
        created_at: datetime,
        stage: JobStage,
        status: TerminalStatus,
        code: str,
        message: str,
    ) -> JobStatus:
        if status not in {"blocked", "unavailable", "failed"}:
            raise ValueError(f"Invalid terminal job status: {status}")
        logger.warning("Research job failed at stage=%s code=%s", stage, code)
        now = datetime.now(timezone.utc)
        return JobStatus(
            job_id=job_id,
            status=status,
            stage=stage,
            created_at=created_at,
            updated_at=now,
            error=ErrorResponse(code=code, message=message, stage=stage),
        )
