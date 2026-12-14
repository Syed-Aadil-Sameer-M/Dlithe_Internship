import unittest
from typing import Any

from app.models.api import EvidenceRecord, FitScoreSummary, ResearchRequest, StoreProfile
from app.repositories.supabase_repository import SupabaseRepository
from app.services.orchestrator import PipelineDependencies, ResearchOrchestrator
from app.services.url_guard import ValidatedURL


class FixtureCrawlBundle:
    def __init__(self, urls: list[str]) -> None:
        self.urls = urls


class FixtureSupabaseResponse:
    def __init__(self, data: object = None) -> None:
        self.data = data


class FixtureSupabaseClient:
    def __init__(self) -> None:
        self.writes: list[dict[str, Any]] = []

    def table(self, name: str) -> "FixtureSupabaseQuery":
        return FixtureSupabaseQuery(self, name)


class FixtureSupabaseQuery:
    def __init__(self, client: FixtureSupabaseClient, table_name: str) -> None:
        self.client = client
        self.table_name = table_name
        self.operation = ""
        self.payload: object = None
        self.on_conflict: str | None = None
        self.single_row = False

    def upsert(self, payload: object, on_conflict: str | None = None) -> "FixtureSupabaseQuery":
        self.operation = "upsert"
        self.payload = payload
        self.on_conflict = on_conflict
        return self

    def update(self, payload: object) -> "FixtureSupabaseQuery":
        self.operation = "update"
        self.payload = payload
        return self

    def select(self, columns: str) -> "FixtureSupabaseQuery":
        return self

    def single(self) -> "FixtureSupabaseQuery":
        self.single_row = True
        return self

    def maybe_single(self) -> "FixtureSupabaseQuery":
        self.single_row = True
        return self

    def eq(self, column: str, value: object) -> "FixtureSupabaseQuery":
        return self

    def execute(self) -> FixtureSupabaseResponse:
        self.client.writes.append(
            {
                "table": self.table_name,
                "operation": self.operation,
                "payload": self.payload,
                "on_conflict": self.on_conflict,
            }
        )
        if self.single_row and self.table_name == "stores":
            return FixtureSupabaseResponse({"id": 101})
        if self.single_row and self.table_name == "crawl_runs":
            return FixtureSupabaseResponse({"id": 202})
        return FixtureSupabaseResponse([])


class WeekOnePipelineIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixture_pipeline_persists_profile_and_returns_contract_v1(self) -> None:
        supabase = FixtureSupabaseClient()
        repository = SupabaseRepository(supabase)
        evidence = EvidenceRecord(
            field_key="platform",
            value="shopify",
            status="found",
            source_url="https://example.com/",
            observed_at="2026-11-30T12:00:00Z",
            method="script_url",
            confidence="high",
        )
        profile = StoreProfile(
            domain="example.com",
            input_url="https://example.com/",
            name="Example Store",
            evidence=[evidence],
            fit_score=FitScoreSummary(
                total_score=70,
                breakdown={"platform_evidence": 1},
                formula_version="v1.0",
            ),
        )
        stage_order: list[str] = []

        async def validate(request: ResearchRequest) -> ValidatedURL:
            stage_order.append("validate")
            return ValidatedURL(
                normalized_url=request.store_url,
                hostname="example.com",
                port=443,
                resolved_addresses=("93.184.216.34",),
            )

        async def crawl(target: ValidatedURL) -> FixtureCrawlBundle:
            stage_order.append("crawl")
            return FixtureCrawlBundle(["https://example.com/"])

        async def extract(bundle: FixtureCrawlBundle) -> list[EvidenceRecord]:
            stage_order.append("extract")
            return [evidence]

        async def validate_evidence(
            records: list[EvidenceRecord],
        ) -> list[EvidenceRecord]:
            stage_order.append("validate_evidence")
            return records

        async def score_and_narrative(
            records: list[EvidenceRecord],
        ) -> StoreProfile:
            stage_order.append("score_and_narrative")
            return profile.model_copy(update={"evidence": records})

        async def persist(job_id: str, result: StoreProfile) -> StoreProfile:
            stage_order.append("persist")
            return await repository.persist_profile(job_id, result)

        dependencies = PipelineDependencies(
            validate_url=validate,
            crawl=crawl,
            extract=extract,
            validate_evidence=validate_evidence,
            score_and_narrative=score_and_narrative,
            persist=persist,
        )
        orchestrator = ResearchOrchestrator(dependencies)

        result = await orchestrator.run(
            ResearchRequest(store_url="https://example.com/")
        )

        self.assertEqual(
            stage_order,
            [
                "validate",
                "crawl",
                "extract",
                "validate_evidence",
                "score_and_narrative",
                "persist",
            ],
        )
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.schema_version, "v1.0")
        self.assertEqual(result.result.store_id, 101)
        self.assertEqual(result.result.evidence[0].field_key, "platform")
        self.assertIn(
            "cache_entries",
            [write["table"] for write in supabase.writes],
        )
