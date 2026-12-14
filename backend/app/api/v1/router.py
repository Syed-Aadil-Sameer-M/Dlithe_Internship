from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status

from app.api.errors import API_ERROR_RESPONSES
from app.models.api import JobStatus, ResearchRequest, VersionResponse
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
    return await _job_manager(request).submit(body, background_tasks)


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
    "/version",
    response_model=VersionResponse,
    responses=API_ERROR_RESPONSES,
)
async def version() -> VersionResponse:
    return VersionResponse()
