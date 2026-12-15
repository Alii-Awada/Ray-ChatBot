"""Request context middleware: request ids, and unhandled errors as a JSON 500."""

from __future__ import annotations

import logging

import httpx
import pytest
from fastapi import FastAPI

from presentation.http.middleware import context_and_cors


def _app() -> FastAPI:
    app = FastAPI()
    app.middleware("http")(context_and_cors)

    @app.get("/ok")
    async def ok() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("database password is hunter2")

    return app


async def _get(path: str, **headers: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=_app(), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path, headers=headers)


async def test_request_id_is_echoed_or_generated() -> None:
    assert (await _get("/ok", **{"X-Request-ID": "abc123"})).headers["X-Request-ID"] == "abc123"
    assert len((await _get("/ok")).headers["X-Request-ID"]) == 32


async def test_an_unhandled_error_is_a_json_500_that_reveals_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.ERROR):
        resp = await _get("/boom", **{"X-Request-ID": "req-1"})
    assert resp.status_code == 500
    assert resp.json() == {"detail": "internal error", "code": "internal"}
    assert resp.headers["X-Request-ID"] == "req-1"
    assert "hunter2" not in resp.text
    assert any(r.exc_info for r in caplog.records)  # the traceback is logged, not returned
