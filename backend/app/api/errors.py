import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.models.api import ErrorResponse

API_ERROR_RESPONSES = {
    422: {
        "model": ErrorResponse,
        "description": "Request validation failed.",
        "content": {
            "application/json": {
                "example": {
                    "code": "request_validation_error",
                    "message": "Request validation failed.",
                    "stage": None,
                }
            }
        },
    },
    504: {
        "model": ErrorResponse,
        "description": "The request timed out.",
        "content": {
            "application/json": {
                "example": {
                    "code": "request_timeout",
                    "message": "The request timed out. Retry later.",
                    "stage": None,
                }
            }
        },
    },
}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def request_validation_error(
        request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        body = ErrorResponse(
            code="request_validation_error",
            message="Request validation failed.",
        )
        return JSONResponse(status_code=422, content=body.model_dump(mode="json"))

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        message = error.detail if isinstance(error.detail, str) else "The request failed."
        body = ErrorResponse(code=f"http_{error.status_code}", message=message)
        return JSONResponse(
            status_code=error.status_code,
            content=body.model_dump(mode="json"),
            headers=error.headers,
        )

    @app.exception_handler(TimeoutError)
    @app.exception_handler(httpx.TimeoutException)
    async def request_timeout(request: Request, error: Exception) -> JSONResponse:
        body = ErrorResponse(
            code="request_timeout",
            message="The request timed out. Retry later.",
        )
        return JSONResponse(status_code=504, content=body.model_dump(mode="json"))
