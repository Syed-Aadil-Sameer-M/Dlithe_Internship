import unittest
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest import mock

from app.models.api import EvidenceRecord, JobStatus, ResearchRequest, StoreProfile
from app.services import pipeline_factory
from app.services.pipeline_factory import (
    _host_resolver_rule,
    build_research_job_manager,
)
from app.services.url_guard import URLGuard, ValidatedURL


@dataclass
class FixtureRecord:
    canonical_url: str
    source_url: str
    access_state: str = "Accessible"


@dataclass
class FixtureBundle:
    base_url: str
    records: list[FixtureRecord]


class FixtureRepository:
    def __init__(self) -> None:
        self.persisted: StoreProfile | None = None
        self.statuses: list[JobStatus] = []

    async def get_fresh_cached_profile(self, domain: str) -> StoreProfile | None:
        return None

    async def persist_profile(self, job_id: str, profile: StoreProfile) -> StoreProfile:
        self.persisted = profile.model_copy(update={"store_id": 41})
        return self.persisted

    async def update_job_status(self, status: JobStatus) -> None:
        self.statuses.append(status)

    async def create_job(self, status, request, domain) -> None:
        pass

    async def get_job_status(self, job_id: str) -> JobStatus | None:
        return None


def fixture_extraction(bundle: FixtureBundle) -> SimpleNamespace:
    return SimpleNamespace(
        evidence_records=[
            EvidenceRecord(
                field_key="store.name",
                value="Example Store",
                status="found",
                source_url=bundle.base_url,
                observed_at=datetime.now(timezone.utc),
                method="dom",
                confidence="high",
            )
        ],
        detected_technologies=[],
        social_links=[],
        to_dict=lambda: {
            "platform": "shopify",
            "platform_confidence": 0.9,
            "store_name": "Example Store",
            "country_code": None,
            "has_email_popup": "not_observed",
            "has_sms_optin": "not_observed",
            "has_discount_offer": "not_observed",
        },
    )


class PipelineFactoryTests(unittest.IsolatedAsyncioTestCase):
    def test_browser_dns_rule_pins_the_validated_ip(self) -> None:
        target = ValidatedURL(
            normalized_url="https://example.com/",
            hostname="example.com",
            port=443,
            resolved_addresses=("93.184.216.34",),
        )

        self.assertEqual(
            _host_resolver_rule(target),
            "--host-resolver-rules=MAP example.com 93.184.216.34,MAP * ~NOTFOUND",
        )

    def test_browser_dns_rule_brackets_ipv6_addresses(self) -> None:
        target = ValidatedURL(
            normalized_url="https://example.com/",
            hostname="example.com",
            port=443,
            resolved_addresses=("2606:2800:220:1:248:1893:25c8:1946",),
        )

        self.assertIn(
            "MAP example.com [2606:2800:220:1:248:1893:25c8:1946]",
            _host_resolver_rule(target),
        )

    async def test_crawler_extraction_validation_and_persistence_are_connected(self) -> None:
        target_url = "https://example.com/"
        bundle = FixtureBundle(
            base_url=target_url,
            records=[FixtureRecord(target_url, target_url)],
        )
        repository = FixtureRepository()
        guard = URLGuard(
            resolver=lambda hostname, port: _resolved_addresses(),
        )

        async def crawl(target: ValidatedURL) -> FixtureBundle:
            self.assertEqual(target.normalized_url, target_url)
            return bundle

        manager = build_research_job_manager(
            repository,
            url_guard=guard,
            crawler=crawl,
            extractor=fixture_extraction,
        )
        created_at = datetime.now(timezone.utc)
        await manager.run_job(
            "job-integration",
            ResearchRequest(store_url=target_url),
            created_at,
        )

        self.assertIsNotNone(repository.persisted)
        self.assertEqual(repository.persisted.domain, "example.com")
        self.assertEqual(repository.persisted.platform, "shopify")
        self.assertEqual(repository.persisted.evidence[0].field_key, "store.name")
        self.assertEqual(repository.persisted.source_pages, [target_url])
        self.assertTrue(repository.persisted.marketing_gap_note)
        self.assertEqual(repository.statuses[-1].status, "succeeded")
        # The shipped scoring_rules.json is unapproved (no weights/direction yet),
        # so score_evidence() must return "not_configured" rather than raise, and
        # to_fit_score_summary() must then be None -- the agreed "insufficient
        # evidence" signal on StoreProfile.fit_score. This also proves pages_scanned
        # reached the scorer without the pipeline crashing.
        self.assertIsNone(repository.persisted.fit_score)

    async def test_crawl_with_no_accessible_pages_returns_unavailable(self) -> None:
        target_url = "https://example.com/"
        bundle = FixtureBundle(
            base_url=target_url,
            records=[FixtureRecord(target_url, target_url, access_state="Unavailable")],
        )
        repository = FixtureRepository()
        guard = URLGuard(resolver=lambda hostname, port: _resolved_addresses())

        async def crawl(target: ValidatedURL) -> FixtureBundle:
            return bundle

        manager = build_research_job_manager(
            repository,
            url_guard=guard,
            crawler=crawl,
            extractor=fixture_extraction,
        )
        await manager.run_job(
            "job-unavailable",
            ResearchRequest(store_url=target_url),
        )

        self.assertEqual(repository.statuses[-1].status, "unavailable")
        self.assertEqual(repository.statuses[-1].error.code, "crawl_unavailable")
        self.assertIsNone(repository.persisted)

    async def test_pages_scanned_counts_only_accessible_records_and_reaches_the_scorer(
        self,
    ) -> None:
        target_url = "https://example.com/"
        bundle = FixtureBundle(
            base_url=target_url,
            records=[
                FixtureRecord(target_url, target_url, access_state="Accessible"),
                FixtureRecord(target_url + "about", target_url + "about", access_state="Accessible"),
                FixtureRecord(target_url + "x", target_url + "x", access_state="Blocked"),
            ],
        )
        repository = FixtureRepository()
        guard = URLGuard(resolver=lambda hostname, port: _resolved_addresses())

        async def crawl(target: ValidatedURL) -> FixtureBundle:
            return bundle

        manager = build_research_job_manager(
            repository,
            url_guard=guard,
            crawler=crawl,
            extractor=fixture_extraction,
        )

        with mock.patch.object(
            pipeline_factory, "score_evidence", wraps=pipeline_factory.score_evidence
        ) as scorer:
            await manager.run_job(
                "job-pages-scanned",
                ResearchRequest(store_url=target_url),
            )

        scorer.assert_called_once()
        self.assertEqual(scorer.call_args.kwargs["pages_scanned"], 2)


async def _resolved_addresses() -> tuple[str, ...]:
    return ("93.184.216.34",)
