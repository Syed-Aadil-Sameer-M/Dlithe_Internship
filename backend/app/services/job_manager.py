import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Protocol
from uuid import uuid4

from fastapi import BackgroundTasks

from app.models.api import JobStage, JobStatus, ResearchRequest
from app.repositories.supabase_repository import RepositoryError
from app.services.url_guard import ValidatedURL

logger = logging.getLogger(__name__)


class JobStatusPersistenceError(RuntimeError):
    pass


class URLValidator(Protocol):
    async def validate(self, value: str) -> ValidatedURL: ...


class JobStatusRepository(Protocol):
    async def create_job(
        self,
        status: JobStatus,
        request: ResearchRequest,
        domain: str,
    ) -> None: ...

    async def update_job_status(self, status: JobStatus) -> None: ...

    async def get_job_status(self, job_id: str) -> JobStatus | None: ...


class ResearchPipeline(Protocol):
    async def run(
        self,
        request: ResearchRequest,
        *,
        job_id: str | None = None,
        on_stage: Callable[[JobStage], Awaitable[None]] | None = None,
    ) -> JobStatus: ...


class ResearchJobManager:
    def __init__(
        self,
        url_guard: URLValidator,
        repository: JobStatusRepository,
        orchestrator: ResearchPipeline,
    ) -> None:
        self._url_guard = url_guard
        self._repository = repository
        self._orchestrator = orchestrator

    async def submit(
        self,
        request: ResearchRequest,
        background_tasks: BackgroundTasks,
    ) -> JobStatus:
        target = await self._url_guard.validate(request.store_url)
        now = datetime.now(timezone.utc)
        queued = JobStatus(
            job_id=str(uuid4()),
            status="queued",
            stage="validate",
            created_at=now,
            updated_at=now,
        )
        await self._repository.create_job(queued, request, target.hostname)
        background_tasks.add_task(
            self.run_job,
            queued.job_id,
            request,
            queued.created_at,
        )
        return queued

    async def get_job_status(self, job_id: str) -> JobStatus | None:
        return await self._repository.get_job_status(job_id)

    async def run_job(
        self,
        job_id: str,
        request: ResearchRequest,
        created_at: datetime | None = None,
    ) -> None:
        job_created_at = created_at or datetime.now(timezone.utc)

        async def update_stage(stage: JobStage) -> None:
            status = "crawling" if stage == "crawl" else "processing"
            updated_at = datetime.now(timezone.utc)
            progress = JobStatus(
                job_id=job_id,
                status=status,
                stage=stage,
                created_at=job_created_at,
                updated_at=updated_at,
            )
            await self._persist_status(progress)

        result = await self._orchestrator.run(
            request,
            job_id=job_id,
            on_stage=update_stage,
        )
        await self._persist_status(result)

    async def _persist_status(self, status: JobStatus) -> None:
        try:
            await self._repository.update_job_status(status)
        except RepositoryError as error:
            logger.error(
                "Could not persist research job status job_id=%s code=%s",
                status.job_id,
                error.code,
            )
            raise JobStatusPersistenceError(
                "The research job status could not be persisted."
            ) from error
