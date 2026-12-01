import logging

from fastapi import FastAPI

from app.api.errors import register_error_handlers
from app.api.v1.router import router as v1_router
from app.core.config import Settings
from app.models.api import HealthResponse

settings = Settings.from_environment()
logging.basicConfig(level=settings.log_level.upper())

app = FastAPI(
    title="Store Research Tool API",
    version="0.1.0",
    description="Versioned API for store research jobs and profiles.",
)
app.include_router(v1_router, prefix="/api/v1")
register_error_handlers(app)


@app.get("/health", response_model=HealthResponse, tags=["health"])
async def health() -> HealthResponse:
    return HealthResponse()
