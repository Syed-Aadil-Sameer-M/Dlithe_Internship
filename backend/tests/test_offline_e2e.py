from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.errors import register_error_handlers
from app.api.v1.router import router
from app.models.api import EvidenceRecord, JobStatus, ResearchRequest, StoreProfile
from app.services.pipeline_factory import build_research_job_manager
from app.services.url_guard import URLGuard


@dataclass
class FixtureRecord:
    canonical_url: str
    source_url: str
    access_state: str = "Accessible"


@dataclass
class FixtureBundle:
    base_url: str
    records: list[FixtureRecord]


class OfflineRepository:
    def __init__(self) -> None:
        self.jobs: dict[str, JobStatus] = {}

    async def create_job(
        self,
        status: JobStatus,
        request: ResearchRequest,
        domain: str,
    ) -> None:
        self.jobs[status.job_id] = status

    async def update_job_status(self, status: JobStatus) -> None:
        self.jobs[status.job_id] = status

    async def get_job_status(self, job_id: str) -> JobStatus | None:
        return self.jobs.get(job_id)

    async def get_fresh_cached_profile(self, domain: str) -> StoreProfile | None:
        return None

    async def persist_profile(self, job_id: str, profile: StoreProfile) -> StoreProfile:
        return profile.model_copy(update={"store_id": 41})


def test_offline_research_to_persisted_json_export() -> None:
    target_url = "https://example.com/"
    bundle = FixtureBundle(
        base_url=target_url,
        records=[FixtureRecord(target_url, target_url)],
    )
    repository = OfflineRepository()
    crawl_calls: list[str] = []

    async def resolve_public_host(hostname: str, port: int) -> tuple[str, ...]:
        return ("93.184.216.34",)

    async def crawl(target) -> FixtureBundle:
        crawl_calls.append(target.normalized_url)
        return bundle

    def extract(crawl_bundle: FixtureBundle) -> SimpleNamespace:
        evidence = EvidenceRecord(
            field_key="store.name",
            value="Example Store",
            status="found",
            source_url=crawl_bundle.base_url,
            observed_at=datetime.now(timezone.utc),
            method="dom",
            confidence="high",
        )
        return SimpleNamespace(
            evidence_records=[evidence],
            detected_technologies=[],
            social_links=[],
            to_dict=lambda: {
                "platform": "shopify",
                "platform_confidence": 0.9,
                "store_name": "Example Store",
            },
        )

    manager = build_research_job_manager(
        repository,
        url_guard=URLGuard(resolver=resolve_public_host),
        crawler=crawl,
        extractor=extract,
    )
    app = FastAPI()
    app.state.research_job_manager = manager
    app.include_router(router, prefix="/api/v1")
    register_error_handlers(app)
    client = TestClient(app)

    submitted = client.post(
        "/api/v1/research",
        json={"store_url": target_url},
    )
    assert submitted.status_code == 202
    job_id = submitted.json()["job_id"]

    status_response = client.get(f"/api/v1/jobs/{job_id}")
    exported = client.get(f"/api/v1/jobs/{job_id}/export.json")

    assert status_response.status_code == 200
    assert status_response.json()["status"] == "succeeded"
    assert status_response.json()["result"]["store_id"] == 41
    assert status_response.json()["result"]["fit_score"] is None
    assert exported.status_code == 200
    assert exported.json() == status_response.json()["result"]
    assert exported.headers["content-disposition"].endswith(
        'filename="example.com_profile.json"'
    )
    assert crawl_calls == [target_url]
