import unittest
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock

from app.models.api import ResearchRequest, StoreProfile
from app.services.orchestrator import (
    PipelineDependencies,
    ResearchOrchestrator,
    StageError,
)
from app.services.url_guard import URLGuardError, ValidatedURL


def make_profile() -> StoreProfile:
    return StoreProfile(
        store_id=7,
        domain="example.com",
        input_url="https://example.com",
    )


class ResearchOrchestratorTests(unittest.IsolatedAsyncioTestCase):
    def make_dependencies(self) -> PipelineDependencies[Any, Any, Any, StoreProfile]:
        self.validate_url = AsyncMock(
            return_value=ValidatedURL(
                normalized_url="https://example.com/",
                hostname="example.com",
                port=443,
                resolved_addresses=("93.184.216.34",),
            )
        )
        self.crawl = AsyncMock(return_value={"crawl": "fixture"})
        self.extract = AsyncMock(return_value={"evidence": "fixture"})
        self.validate_evidence = AsyncMock(return_value={"validated": "fixture"})
        self.score_and_narrative = AsyncMock(return_value=make_profile())
        self.persist = AsyncMock(return_value=make_profile())
        return PipelineDependencies(
            validate_url=self.validate_url,
            crawl=self.crawl,
            extract=self.extract,
            validate_evidence=self.validate_evidence,
            score_and_narrative=self.score_and_narrative,
            persist=self.persist,
        )

    async def test_mocked_pipeline_runs_every_stage_in_order(self) -> None:
        dependencies = self.make_dependencies()
        orchestrator = ResearchOrchestrator(dependencies)

        result = await orchestrator.run(
            ResearchRequest(store_url="https://example.com")
        )

        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.stage, "complete")
        self.assertEqual(result.progress, 100)
        self.assertEqual(result.result, make_profile())
        self.assertEqual(
            [mock.await_count for mock in (
                self.validate_url,
                self.crawl,
                self.extract,
                self.validate_evidence,
                self.score_and_narrative,
                self.persist,
            )],
            [1, 1, 1, 1, 1, 1],
        )
        self.assertEqual(result.created_at.tzinfo, timezone.utc)
        self.assertLessEqual(result.created_at, datetime.now(timezone.utc))

    async def test_url_guard_rejection_returns_schema_valid_blocked_job(self) -> None:
        dependencies = self.make_dependencies()
        dependencies.validate_url.side_effect = URLGuardError(
            "disallowed_address",
            "The destination resolves to a non-public network address.",
        )
        orchestrator = ResearchOrchestrator(dependencies)

        result = await orchestrator.run(
            ResearchRequest(store_url="http://localhost/")
        )

        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.stage, "validate")
        self.assertEqual(result.error.code, "disallowed_address")
        self.assertIsNone(result.result)
        self.crawl.assert_not_awaited()

    async def test_stage_failure_is_structured_and_stops_later_stages(self) -> None:
        dependencies = self.make_dependencies()
        dependencies.extract.side_effect = StageError(
            "extract_failed",
            "Evidence extraction did not complete.",
            status="failed",
        )
        orchestrator = ResearchOrchestrator(dependencies)

        result = await orchestrator.run(
            ResearchRequest(store_url="https://example.com")
        )

        self.assertEqual(result.status, "failed")
        self.assertEqual(result.stage, "extract")
        self.assertEqual(result.error.code, "extract_failed")
        self.assertEqual(result.error.stage, "extract")
        self.score_and_narrative.assert_not_awaited()
        self.persist.assert_not_awaited()
