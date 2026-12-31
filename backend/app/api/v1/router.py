import re

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.api.errors import API_ERROR_RESPONSES
from app.models.api import JobStatus, ResearchRequest, StoreProfile, VersionResponse
from app.services.job_manager import ResearchJobManager

router = APIRouter()


def _job_manager(request: Request) -> ResearchJobManager:
    manager = getattr(request.app.state, "research_job_manager", None)
    if manager is None:
        raise HTTPException(
            status_code=503,
            detail="The research pipeline is not configured.",
        )
    return manager


@router.post(
    "/research",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    responses=API_ERROR_RESPONSES,
)
async def submit_research(
    body: ResearchRequest,
    background_tasks: BackgroundTasks,
    request: Request,
) -> JobStatus:
    return await _job_manager(request).submit(
        body,
        background_tasks,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.get(
    "/jobs/{job_id}",
    response_model=JobStatus,
    responses=API_ERROR_RESPONSES,
)
async def get_job_status(job_id: str, request: Request) -> JobStatus:
    job = await _job_manager(request).get_job_status(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="The research job was not found.")
    return job


@router.get(
    "/jobs/{job_id}/export.json",
    response_model=StoreProfile,
    responses=API_ERROR_RESPONSES,
)
async def export_job_json(job_id: str, request: Request) -> JSONResponse:
    job = await _job_manager(request).get_job_status(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="The research job was not found.")
    if job.status != "succeeded" or job.result is None:
        raise HTTPException(
            status_code=409,
            detail="The research result is not ready to export.",
        )

    safe_domain = re.sub(r"[^a-zA-Z0-9._-]+", "_", job.result.domain).strip("._-")
    filename = f"{safe_domain or 'store'}_profile.json"
    return JSONResponse(
        content=job.result.model_dump(mode="json"),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/version",
    response_model=VersionResponse,
    responses=API_ERROR_RESPONSES,
)
async def version() -> VersionResponse:
    return VersionResponse()
