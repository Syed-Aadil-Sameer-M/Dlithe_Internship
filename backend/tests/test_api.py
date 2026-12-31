import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.errors import register_error_handlers
from app.api.v1.router import router
from app.main import app
from app.models.api import JobStatus, StoreProfile

client = TestClient(app)


def test_health_endpoint_returns_stable_payload() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_version_endpoint_exposes_contract_versions() -> None:
    response = client.get("/api/v1/version")

    assert response.status_code == 200
    assert response.json() == {
        "api_version": "v1",
        "schema_version": "v1.0",
        "app_version": "0.1.0",
    }


def test_openapi_contains_versioned_endpoint() -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert "/api/v1/version" in response.json()["paths"]
    assert "422" in response.json()["paths"]["/api/v1/version"]["get"]["responses"]
    assert "/api/v1/research" in response.json()["paths"]
    assert "/api/v1/jobs/{job_id}" in response.json()["paths"]
    assert "/api/v1/jobs/{job_id}/export.json" in response.json()["paths"]


def test_research_routes_report_unconfigured_pipeline() -> None:
    submitted = client.post(
        "/api/v1/research",
        json={"store_url": "https://example.com"},
    )
    status = client.get("/api/v1/jobs/job-001")

    assert submitted.status_code == 503
    assert submitted.json()["code"] == "http_503"
    assert status.status_code == 503
    assert status.json()["code"] == "http_503"


def test_batch_research_endpoint_remains_deferred() -> None:
    response = client.post(
        "/api/v1/research/batch",
        json={"store_urls": ["https://example.com"]},
    )

    assert response.status_code == 404


def test_json_export_returns_exact_saved_profile_as_attachment() -> None:
    now = "2026-12-10T00:00:00Z"
    profile = StoreProfile(
        store_id=41,
        domain="example.com",
        input_url="https://example.com/",
        name="Example Store",
    )
    job = JobStatus(
        job_id="job-export",
        status="succeeded",
        stage="complete",
        progress=100,
        created_at=now,
        updated_at=now,
        result=profile,
    )

    class FixtureManager:
        async def get_job_status(self, job_id: str) -> JobStatus | None:
            return job if job_id == "job-export" else None

    test_app = FastAPI()
    test_app.state.research_job_manager = FixtureManager()
    test_app.include_router(router, prefix="/api/v1")
    register_error_handlers(test_app)
    test_client = TestClient(test_app)

    response = test_client.get("/api/v1/jobs/job-export/export.json")

    assert response.status_code == 200
    assert response.json() == profile.model_dump(mode="json")
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["content-disposition"] == (
        'attachment; filename="example.com_profile.json"'
    )


def test_json_export_rejects_nonterminal_or_missing_jobs() -> None:
    now = "2026-12-10T00:00:00Z"
    queued = JobStatus(
        job_id="job-pending",
        status="queued",
        created_at=now,
        updated_at=now,
    )

    class FixtureManager:
        async def get_job_status(self, job_id: str) -> JobStatus | None:
            return queued if job_id == "job-pending" else None

    test_app = FastAPI()
    test_app.state.research_job_manager = FixtureManager()
    test_app.include_router(router, prefix="/api/v1")
    register_error_handlers(test_app)
    test_client = TestClient(test_app)

    pending = test_client.get("/api/v1/jobs/job-pending/export.json")
    missing = test_client.get("/api/v1/jobs/missing/export.json")

    assert pending.status_code == 409
    assert pending.json()["code"] == "http_409"
    assert missing.status_code == 404
    assert missing.json()["code"] == "http_404"


def test_error_handlers_map_validation_http_and_timeout_errors() -> None:
    test_app = FastAPI()
    register_error_handlers(test_app)

    @test_app.get("/validation")
    async def validation(value: int) -> int:
        return value

    @test_app.get("/not-found")
    async def not_found() -> None:
        raise HTTPException(status_code=404, detail="Not found.")

    @test_app.get("/timeout")
    async def timeout() -> None:
        raise httpx.ReadTimeout("private transport detail")

    test_client = TestClient(test_app)

    invalid = test_client.get("/validation", params={"value": "invalid"})
    missing = test_client.get("/not-found")
    timed_out = test_client.get("/timeout")

    assert invalid.status_code == 422
    assert invalid.json() == {
        "code": "request_validation_error",
        "message": "Request validation failed.",
        "stage": None,
    }
    assert missing.status_code == 404
    assert missing.json()["code"] == "http_404"
    assert timed_out.status_code == 504
    assert timed_out.json()["code"] == "request_timeout"
    assert "private transport detail" not in timed_out.text
