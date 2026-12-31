import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Protocol
from uuid import uuid4

from fastapi import BackgroundTasks

from app.core.observability import bind_correlation_id, log_event
from app.models.api import JobStage, JobStatus, ResearchRequest
from app.repositories.supabase_repository import RepositoryError
from app.services.url_guard import ValidatedURL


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
        *,
        correlation_id: str | None = None,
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
            correlation_id,
        )
        log_event(
            logging.INFO,
            "research_job_queued",
            job_id=queued.job_id,
            stage=queued.stage,
            outcome=queued.status,
        )
        return queued

    async def get_job_status(self, job_id: str) -> JobStatus | None:
        return await self._repository.get_job_status(job_id)

    async def run_job(
        self,
        job_id: str,
        request: ResearchRequest,
        created_at: datetime | None = None,
        correlation_id: str | None = None,
    ) -> None:
        job_created_at = created_at or datetime.now(timezone.utc)
        with bind_correlation_id(correlation_id):
            await self._execute_job(job_id, request, job_created_at)

    async def _execute_job(
        self,
        job_id: str,
        request: ResearchRequest,
        job_created_at: datetime,
    ) -> None:
        job_started_at = time.perf_counter()
        current_stage: JobStage | None = None
        stage_started_at = job_started_at

        async def update_stage(stage: JobStage) -> None:
            nonlocal current_stage, stage_started_at
            if current_stage is not None:
                log_event(
                    logging.INFO,
                    "research_stage_finished",
                    job_id=job_id,
                    stage=current_stage,
                    duration_ms=int((time.perf_counter() - stage_started_at) * 1000),
                    outcome="completed",
                )
            current_stage = stage
            stage_started_at = time.perf_counter()
            log_event(
                logging.INFO,
                "research_stage_started",
                job_id=job_id,
                stage=stage,
                outcome="started",
            )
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

        try:
            result = await self._orchestrator.run(
                request,
                job_id=job_id,
                on_stage=update_stage,
            )
            if current_stage is not None:
                log_event(
                    logging.INFO,
                    "research_stage_finished",
                    job_id=job_id,
                    stage=current_stage,
                    duration_ms=int((time.perf_counter() - stage_started_at) * 1000),
                    outcome=result.status,
                )
            await self._persist_status(result)
        except Exception:
            log_event(
                logging.ERROR,
                "research_job_execution_failed",
                job_id=job_id,
                stage=current_stage,
                duration_ms=int((time.perf_counter() - job_started_at) * 1000),
                outcome="error",
            )
            raise
        log_event(
            logging.INFO if result.status == "succeeded" else logging.WARNING,
            "research_job_finished",
            job_id=job_id,
            stage=result.stage,
            duration_ms=int((time.perf_counter() - job_started_at) * 1000),
            outcome=result.status,
        )

    async def _persist_status(self, status: JobStatus) -> None:
        try:
            await self._repository.update_job_status(status)
        except RepositoryError as error:
            log_event(
                logging.ERROR,
                "research_job_status_persistence_failed",
                job_id=status.job_id,
                stage=status.stage,
                outcome="error",
                error_code=error.code,
            )
            raise JobStatusPersistenceError(
                "The research job status could not be persisted."
            ) from error
