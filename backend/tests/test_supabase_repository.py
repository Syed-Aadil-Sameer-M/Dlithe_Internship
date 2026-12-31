import unittest
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest import mock

import httpx

from app.models.api import (
    EvidenceRecord,
    FitScoreSummary,
    JobStatus,
    ResearchRequest,
    SocialLinkSummary,
    StoreProfile,
    TechnologySummary,
)
from app.repositories.supabase_repository import RepositoryError, SupabaseRepository


class FakeResponse:
    def __init__(self, data: object = None) -> None:
        self.data = data


class FakeSupabaseClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.failures: dict[str, list[Exception]] = {}
        self.job_row: object = None
        self.cache_row: object = None
        self.cache_run_row: object = None

    def table(self, name: str) -> "FakeQuery":
        return FakeQuery(self, name)


class FakeQuery:
    def __init__(self, client: FakeSupabaseClient, table: str) -> None:
        self.client = client
        self.table_name = table
        self.operation = ""
        self.payload: object = None
        self.conflict: str | None = None
        self.filters: list[tuple[str, object]] = []
        self.returns_single_row = False
        self.maybe_single_row = False

    def upsert(self, payload: object, on_conflict: str | None = None) -> "FakeQuery":
        self.operation = "upsert"
        self.payload = payload
        self.conflict = on_conflict
        return self

    def update(self, payload: object) -> "FakeQuery":
        self.operation = "update"
        self.payload = payload
        return self

    def select(self, columns: str) -> "FakeQuery":
        return self

    def single(self) -> "FakeQuery":
        self.returns_single_row = True
        return self

    def maybe_single(self) -> "FakeQuery":
        self.maybe_single_row = True
        return self

    def eq(self, column: str, value: object) -> "FakeQuery":
        self.filters.append((column, value))
        return self

    def execute(self) -> FakeResponse:
        call = {
            "table": self.table_name,
            "operation": self.operation,
            "payload": self.payload,
            "on_conflict": self.conflict,
            "filters": self.filters,
        }
        self.client.calls.append(call)
        pending_failures = self.client.failures.get(self.table_name, [])
        if pending_failures:
            raise pending_failures.pop(0)
        if self.maybe_single_row:
            if self.table_name == "cache_entries":
                return FakeResponse(self.client.cache_row)
            if self.table_name == "crawl_runs" and ("id", 72) in self.filters:
                return FakeResponse(self.client.cache_run_row)
            return FakeResponse(self.client.job_row)
        if self.returns_single_row and self.table_name == "stores":
            return FakeResponse({"id": 31})
        if self.returns_single_row and self.table_name == "crawl_runs":
            return FakeResponse({"id": 72})
        return FakeResponse([])


def make_profile() -> StoreProfile:
    return StoreProfile(
        domain="Example.COM.",
        input_url="https://example.com/",
        name="Example Store",
        source_pages=["https://example.com/about"],
        evidence=[
            EvidenceRecord(
                field_key="contact_email",
                value="hello@example.com",
                status="found",
                source_url="https://example.com/contact",
                observed_at="2026-11-30T12:00:00Z",
                method="visible_text",
                confidence="high",
            )
        ],
        detected_technologies=[
            TechnologySummary(
                category="platform",
                name="Shopify",
                confidence="high",
                evidence="Shopify asset URL",
                source_url="https://example.com/",
            )
        ],
        social_links=[
            SocialLinkSummary(
                platform="instagram",
                url="https://instagram.com/example",
                source_url="https://example.com/",
            )
        ],
        fit_score=FitScoreSummary(
            total_score=70,
            breakdown={"technology_coverage": 0.7},
            formula_version="v1.0",
        ),
        marketing_gap_note="Validated public-page facts are available. [F1]",
    )


class SupabaseRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_job_persists_pending_run_before_worker_starts(self) -> None:
        client = FakeSupabaseClient()
        repository = SupabaseRepository(client)
        now = datetime.now(timezone.utc)
        status = JobStatus(
            job_id="job-pending",
            status="queued",
            stage="validate",
            created_at=now,
            updated_at=now,
        )

        await repository.create_job(
            status,
            ResearchRequest(store_url="https://example.com"),
            "example.com",
        )

        run_call = next(
            call
            for call in client.calls
            if call["table"] == "crawl_runs" and call["operation"] == "upsert"
        )
        self.assertEqual(run_call["payload"]["job_id"], "job-pending")
        self.assertEqual(run_call["payload"]["status"], "pending")
        self.assertEqual(run_call["payload"]["stage"], "validate")

    async def test_get_job_status_maps_running_crawl_and_unknown_job(self) -> None:
        client = FakeSupabaseClient()
        repository = SupabaseRepository(client)
        client.job_row = {
            "job_id": "job-running",
            "status": "running",
            "stage": "crawl",
            "progress": None,
            "started_at": "2026-12-08T01:00:00Z",
            "updated_at": "2026-12-08T01:01:00Z",
            "schema_version": "v1.0",
        }

        running = await repository.get_job_status("job-running")
        client.job_row = None
        missing = await repository.get_job_status("missing")

        self.assertEqual(running.status, "crawling")
        self.assertEqual(running.stage, "crawl")
        self.assertIsNone(running.progress)
        self.assertIsNone(missing)

    async def test_get_successful_job_rehydrates_profile_from_related_rows(self) -> None:
        client = FakeSupabaseClient()
        repository = SupabaseRepository(client)
        client.job_row = {
            "job_id": "job-success",
            "status": "success",
            "stage": "complete",
            "progress": 100,
            "started_at": "2026-12-08T01:00:00Z",
            "updated_at": "2026-12-08T01:01:00Z",
            "schema_version": "v1.0",
            "stores": {
                "id": 31,
                "domain": "example.com",
                "input_url": "https://example.com",
                "platform": "unknown",
                "platform_confidence": "low",
            },
            "store_profiles": {
                "has_email_popup": "not_observed",
                "has_sms_optin": "not_observed",
                "has_discount_offer": "not_observed",
                "marketing_gap_note": "Evidence could not be confirmed. [L1]",
                "source_pages": [],
            },
            "field_evidence": [],
            "detected_technologies": [],
            "social_links": [],
            "fit_scores": None,
        }

        result = await repository.get_job_status("job-success")

        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.result.store_id, 31)
        self.assertEqual(result.result.domain, "example.com")
        self.assertEqual(
            result.result.marketing_gap_note,
            "Evidence could not be confirmed. [L1]",
        )

    async def test_persists_profile_evidence_and_related_rows(self) -> None:
        client = FakeSupabaseClient()
        repository = SupabaseRepository(client)

        persisted = await repository.persist_profile("job-001", make_profile())

        self.assertEqual(persisted.store_id, 31)
        self.assertEqual(persisted.domain, "example.com")
        operations = {(item["table"], item["operation"]) for item in client.calls}
        self.assertIn(("stores", "upsert"), operations)
        self.assertIn(("crawl_runs", "upsert"), operations)
        self.assertIn(("store_profiles", "upsert"), operations)
        self.assertIn(("field_evidence", "upsert"), operations)
        self.assertIn(("detected_technologies", "upsert"), operations)
        self.assertIn(("social_links", "upsert"), operations)
        self.assertIn(("fit_scores", "upsert"), operations)
        self.assertIn(("cache_entries", "upsert"), operations)
        self.assertIn(("crawl_runs", "update"), operations)
        store_call = next(item for item in client.calls if item["table"] == "stores")
        self.assertEqual(store_call["on_conflict"], "domain")
        evidence_call = next(
            item for item in client.calls if item["table"] == "field_evidence"
        )
        evidence = evidence_call["payload"][0]
        self.assertEqual(evidence["status"], "found")
        self.assertEqual(evidence["value"], "hello@example.com")
        cache_call = next(
            item for item in client.calls if item["table"] == "cache_entries"
        )
        self.assertEqual(
            cache_call["payload"]["cache_key"],
            repository._cache_key("Example.COM."),
        )
        self.assertEqual(cache_call["payload"]["schema_version"], "v1.0")
        profile_call = next(
            item for item in client.calls if item["table"] == "store_profiles"
        )
        self.assertEqual(
            profile_call["payload"]["marketing_gap_note"],
            "Validated public-page facts are available. [F1]",
        )

    async def test_fresh_cache_rehydrates_only_completed_versioned_runs(self) -> None:
        client = FakeSupabaseClient()
        repository = SupabaseRepository(client)
        now = datetime.now(timezone.utc)
        client.cache_row = {
            "crawl_id": 72,
            "schema_version": "v1.0",
            "expires_at": (now + timedelta(hours=1)).isoformat(),
        }
        client.cache_run_row = {
            "job_id": "job-cached",
            "status": "success",
            "schema_version": "v1.0",
        }
        client.job_row = {
            "job_id": "job-cached",
            "status": "success",
            "stage": "complete",
            "progress": 100,
            "started_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "schema_version": "v1.0",
            "stores": {
                "id": 31,
                "domain": "example.com",
                "input_url": "https://example.com",
                "platform": "unknown",
                "platform_confidence": "low",
            },
            "store_profiles": {
                "has_email_popup": "not_observed",
                "has_sms_optin": "not_observed",
                "has_discount_offer": "not_observed",
                "source_pages": [],
            },
            "field_evidence": [],
            "detected_technologies": [],
            "social_links": [],
            "fit_scores": None,
        }

        profile = await repository.get_fresh_cached_profile("Example.COM.")

        self.assertEqual(profile.domain, "example.com")
        self.assertEqual(profile.store_id, 31)
        cache_lookup = next(
            call for call in client.calls if call["table"] == "cache_entries"
        )
        self.assertEqual(
            cache_lookup["filters"],
            [("cache_key", repository._cache_key("example.com"))],
        )

    async def test_incompatible_cache_entry_is_a_miss(self) -> None:
        client = FakeSupabaseClient()
        repository = SupabaseRepository(client)
        client.cache_row = {
            "crawl_id": 72,
            "schema_version": "old-schema",
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        }

        profile = await repository.get_fresh_cached_profile("example.com")

        self.assertIsNone(profile)
        self.assertEqual(
            [call["table"] for call in client.calls],
            ["cache_entries"],
        )

    async def test_expired_cache_entry_is_a_miss(self) -> None:
        client = FakeSupabaseClient()
        repository = SupabaseRepository(client)
        client.cache_row = {
            "crawl_id": 72,
            "schema_version": "v1.0",
            "expires_at": (
                datetime.now(timezone.utc) - timedelta(hours=1)
            ).isoformat(),
        }

        profile = await repository.get_fresh_cached_profile("example.com")

        self.assertIsNone(profile)
        self.assertEqual(
            [call["table"] for call in client.calls],
            ["cache_entries"],
        )

    async def test_cache_key_changes_when_rule_version_changes(self) -> None:
        repository = SupabaseRepository(FakeSupabaseClient())
        initial = repository._cache_key("example.com")

        with mock.patch(
            "app.repositories.supabase_repository.CACHE_RULE_VERSION",
            "store-profile-rules-v2",
        ):
            updated = repository._cache_key("example.com")

        self.assertNotEqual(initial, updated)

    async def test_retries_transient_error_with_a_bounded_attempt_count(self) -> None:
        client = FakeSupabaseClient()
        client.failures["stores"] = [
            httpx.ConnectError("temporary", request=httpx.Request("POST", "https://db")),
        ]
        repository = SupabaseRepository(client)

        await repository.persist_profile("job-002", make_profile())

        store_calls = [item for item in client.calls if item["table"] == "stores"]
        self.assertEqual(len(store_calls), 2)

    async def test_persistence_failure_marks_run_failed_and_surfaces_safe_error(self) -> None:
        client = FakeSupabaseClient()
        client.failures["field_evidence"] = [
            httpx.ConnectError("private connection detail", request=httpx.Request("POST", "https://db"))
            for _ in range(3)
        ]
        repository = SupabaseRepository(client)

        with self.assertRaises(RepositoryError) as context:
            await repository.persist_profile("job-003", make_profile())

        self.assertEqual(context.exception.code, "database_unavailable")
        self.assertEqual(context.exception.status, "unavailable")
        self.assertNotIn("private connection detail", str(context.exception))
        failed_update = [
            item
            for item in client.calls
            if item["table"] == "crawl_runs" and item["operation"] == "update"
        ]
        self.assertEqual(failed_update[0]["payload"]["status"], "failed")

    async def test_invalid_domain_is_rejected_before_database_access(self) -> None:
        client = FakeSupabaseClient()
        repository = SupabaseRepository(client)
        profile = make_profile().model_copy(update={"domain": "https://example.com"})

        with self.assertRaises(RepositoryError) as context:
            await repository.persist_profile("job-004", profile)

        self.assertEqual(context.exception.code, "invalid_store_domain")
        self.assertEqual(client.calls, [])
