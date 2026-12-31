import logging

from fastapi import FastAPI

from app.api.errors import register_error_handlers
from app.api.v1.router import router as v1_router
from app.core.config import Settings
from app.core.observability import correlation_id_middleware
from app.models.api import HealthResponse
from app.repositories.supabase_repository import SupabaseRepository
from app.services.pipeline_factory import build_research_job_manager

settings = Settings.from_environment()
logging.basicConfig(level=settings.log_level.upper())

app = FastAPI(
    title="Store Research Tool API",
    version="0.1.0",
    description="Versioned API for store research jobs and profiles.",
)
app.middleware("http")(correlation_id_middleware)
app.state.research_job_manager = None
if settings.supabase_url and settings.supabase_service_role_key:
    from supabase import create_client

    supabase_client = create_client(
        settings.supabase_url,
        settings.supabase_service_role_key,
    )
    app.state.research_job_manager = build_research_job_manager(
        SupabaseRepository(supabase_client)
    )
app.include_router(v1_router, prefix="/api/v1")
register_error_handlers(app)


@app.get("/health", response_model=HealthResponse, tags=["health"])
async def health() -> HealthResponse:
    return HealthResponse()
