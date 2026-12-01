from fastapi import APIRouter

from app.api.errors import API_ERROR_RESPONSES
from app.models.api import VersionResponse

router = APIRouter()


@router.get(
    "/version",
    response_model=VersionResponse,
    responses=API_ERROR_RESPONSES,
)
async def version() -> VersionResponse:
    return VersionResponse()
