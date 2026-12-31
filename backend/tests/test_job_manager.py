import json
import logging
import unittest
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from fastapi import BackgroundTasks

from app.models.api import JobStage, JobStatus, ResearchRequest, StoreProfile
from app.services.job_manager import ResearchJobManager
from app.services.url_guard import URLGuardError, ValidatedURL


class FixtureURLGuard:
    def __init__(self, error: URLGuardError | None = None) -> None:
        self.error = error
        self.validated: list[str] = []

    async def validate(self, value: str) -> ValidatedURL:
        self.validated.append(value)
        if self.error is not None:
            raise self.error
        return ValidatedURL(
            normalized_url=value,
            hostname="example.com",
            port=443,
            resolved_addresses=("93.184.216.34",),
        )


class FixtureRepository:
    def __init__(self) -> None:
        self.created: list[tuple[JobStatus, ResearchRequest, str]] = []
        self.updated: list[JobStatus] = []

    async def create_job(
        self,
        status: JobStatus,
        request: ResearchRequest,
        domain: str,
    ) -> None:
        self.created.append((status, request, domain))

    async def update_job_status(self, status: JobStatus) -> None:
        self.updated.append(status)

    async def get_job_status(self, job_id: str) -> JobStatus | None:
        return None


class FixtureOrchestrator:
    async def run(
        self,
        request: ResearchRequest,
        *,
        job_id: str | None = None,
        on_stage: Callable[[JobStage], Awaitable[None]] | None = None,
    ) -> JobStatus:
        if on_stage is not None:
            await on_stage("crawl")
            await on_stage("extract")
        now = datetime.now(timezone.utc)
        return JobStatus(
            job_id=job_id or "generated-job",
            status="succeeded",
            stage="complete",
            progress=100,
            created_at=now,
            updated_at=now,
            result=StoreProfile(
                store_id=31,
                domain="example.com",
                input_url=request.store_url,
            ),
        )


class ResearchJobManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_submit_validates_and_persists_before_scheduling(self) -> None:
        guard = FixtureURLGuard()
        repository = FixtureRepository()
        manager = ResearchJobManager(
            guard,
            repository,
            FixtureOrchestrator(),
        )
        request = ResearchRequest(store_url="https://example.com")
        background_tasks = BackgroundTasks()

        queued = await manager.submit(request, background_tasks)

        self.assertEqual(queued.status, "queued")
        self.assertEqual(queued.stage, "validate")
        self.assertEqual(guard.validated, [request.store_url])
        self.assertEqual(len(repository.created), 1)
        self.assertEqual(repository.created[0][2], "example.com")
        self.assertEqual(len(background_tasks.tasks), 1)

    async def test_blocked_url_is_not_persisted_or_scheduled(self) -> None:
        guard = FixtureURLGuard(
            URLGuardError(
                "disallowed_address",
                "The destination resolves to a non-public network address.",
            )
        )
        repository = FixtureRepository()
        manager = ResearchJobManager(
            guard,
            repository,
            FixtureOrchestrator(),
        )
        background_tasks = BackgroundTasks()

        with self.assertRaises(URLGuardError):
            await manager.submit(
                ResearchRequest(store_url="http://127.0.0.1"),
                background_tasks,
            )

        self.assertEqual(repository.created, [])
        self.assertEqual(background_tasks.tasks, [])

    async def test_worker_persists_stage_and_terminal_statuses(self) -> None:
        repository = FixtureRepository()
        manager = ResearchJobManager(
            FixtureURLGuard(),
            repository,
            FixtureOrchestrator(),
        )

        await manager.run_job("job-123", ResearchRequest(store_url="https://example.com"))

        self.assertEqual(
            [(job.status, job.stage) for job in repository.updated],
            [
                ("crawling", "crawl"),
                ("processing", "extract"),
                ("succeeded", "complete"),
            ],
        )
        self.assertEqual(repository.updated[-1].progress, 100)

    async def test_worker_logs_correlated_lifecycle_without_request_url(self) -> None:
        repository = FixtureRepository()
        manager = ResearchJobManager(
            FixtureURLGuard(),
            repository,
            FixtureOrchestrator(),
        )
        request = ResearchRequest(
            store_url="https://example.com/?token=do-not-log&email=person%40example.com"
        )

        with self.assertLogs("app.observability", level="INFO") as captured:
            await manager.run_job(
                "job-123",
                request,
                correlation_id="trace-123",
            )

        events = [json.loads(record.getMessage()) for record in captured.records]
        self.assertTrue(
            any(
                event["event"] == "research_stage_started"
                and event["stage"] == "crawl"
                for event in events
            )
        )
        finished = next(
            event for event in events if event["event"] == "research_job_finished"
        )
        self.assertEqual(finished["correlation_id"], "trace-123")
        self.assertEqual(finished["job_id"], "job-123")
        self.assertEqual(finished["outcome"], "succeeded")
        self.assertGreaterEqual(finished["duration_ms"], 0)
        messages = "\n".join(record.getMessage() for record in captured.records)
        self.assertNotIn("do-not-log", messages)
        self.assertNotIn("person%40example.com", messages)
