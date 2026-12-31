import json
import logging
import re

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.observability import CORRELATION_ID_HEADER, correlation_id_middleware


def build_test_app() -> FastAPI:
    app = FastAPI()
    app.middleware("http")(correlation_id_middleware)

    @app.get("/items/{item_id}")
    async def get_item(item_id: str, request: Request) -> dict[str, str]:
        return {
            "item_id": item_id,
            "correlation_id": request.state.correlation_id,
        }

    return app


def test_request_correlation_id_is_returned_and_logs_omit_query_values(caplog) -> None:
    client = TestClient(build_test_app())
    caplog.set_level(logging.INFO, logger="app.observability")

    response = client.get(
        "/items/42?token=query-secret",
        headers={CORRELATION_ID_HEADER: "trace-42"},
    )

    assert response.status_code == 200
    assert response.headers[CORRELATION_ID_HEADER] == "trace-42"
    assert response.json()["correlation_id"] == "trace-42"
    event = next(
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "app.observability"
    )
    assert event["route"] == "/items/{item_id}"
    assert event["outcome"] == "success"
    assert event["status_code"] == 200
    assert "query-secret" not in caplog.text


def test_invalid_correlation_id_is_replaced_with_generated_value() -> None:
    client = TestClient(build_test_app())

    response = client.get(
        "/items/42",
        headers={CORRELATION_ID_HEADER: "bad correlation id"},
    )

    correlation_id = response.headers[CORRELATION_ID_HEADER]
    assert re.fullmatch(r"[a-f0-9]{32}", correlation_id)
    assert response.json()["correlation_id"] == correlation_id
