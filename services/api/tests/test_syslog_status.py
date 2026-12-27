"""The console's syslog counters, read from the ingest service over real HTTP.

The numbers are taken out of the sentence `services/ingest/main.go` builds for
`/readyz`. If either side rewords it, the console would show nothing, so the
sentence is checked against that file too. A number nobody could read is `null`,
never 0.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.api.v1.deps import CurrentUser, get_current_user
from app.api.v1.endpoints import connectors
from fastapi import FastAPI

pytestmark = pytest.mark.asyncio
ROOT = Path(__file__).resolve().parents[3]
LISTENING = "listening on udp 0.0.0.0:5514, tcp 0.0.0.0:5514; received 1204, rejected 3"


@pytest.fixture
def ingest(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """A stand-in for the ingest service that answers what it is told to."""
    answer: dict[str, Any] = {"status": 200, "body": "{}"}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the library's name
            self.send_response(answer["status"] if self.path == "/readyz" else 404)
            self.end_headers()
            self.wfile.write(answer["body"].encode())

        def log_message(self, *_args: Any) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    monkeypatch.setenv("PRAHARI_INGEST_BASE_URL", f"http://127.0.0.1:{server.server_port}/")

    def says(body: Any, status: int = 200) -> None:
        answer.update(status=status, body=body if isinstance(body, str) else json.dumps(body))

    yield says
    server.shutdown()
    server.server_close()


async def _ask(*permissions: str) -> httpx.Response:
    app = FastAPI()
    app.include_router(connectors.router, prefix="/api/v1")
    person = CurrentUser(
        user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="custom", email="a@example.com", resolved_permissions=frozenset(permissions)
    )
    app.dependency_overrides[get_current_user] = lambda: person
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        return await client.get("/api/v1/connectors/syslog/status")


async def _status() -> dict[str, Any]:
    response = await _ask("connectors:read")
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_counts_come_from_the_listener(ingest: Callable[..., None]) -> None:
    ingest({"subscriptions": {"syslog": {"attached": True, "detail": LISTENING}}})
    status = await _status()
    assert (status["state"], status["received"], status["rejected"], status["last_error"]) == ("listening", 1204, 3, None)

    ingest({"subscriptions": {"syslog": {"attached": True, "detail": LISTENING + "; last error: no timestamp"}}})
    assert (await _status())["last_error"] == "no timestamp"


async def test_a_listener_that_stopped_is_an_error_even_when_ingest_is_not_ready(ingest: Callable[..., None]) -> None:
    ingest({"subscriptions": {"syslog": {"attached": False, "detail": "bind: address already in use"}}}, status=503)
    status = await _status()
    assert status["state"] == "error" and "already in use" in status["detail"]
    assert status["received"] is None and status["rejected"] is None


@pytest.mark.parametrize("body", [{}, {"subscriptions": {}}, {"subscriptions": None}, []])
async def test_no_listener_is_disabled_and_not_zero(ingest: Callable[..., None], body: Any) -> None:
    ingest(body)
    status = await _status()
    assert status["state"] == "disabled" and status["received"] is None and status["rejected"] is None


async def test_an_answer_that_cannot_be_read_is_unreachable_and_not_zero(
    ingest: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    ingest("<html>bad gateway</html>", status=502)
    first = await _status()
    monkeypatch.setenv("PRAHARI_INGEST_BASE_URL", "http://127.0.0.1:1")
    for status in (first, await _status()):
        assert status["state"] == "unreachable" and status["received"] is None and status["rejected"] is None


async def test_it_needs_permission_to_read_connectors(ingest: Callable[..., None]) -> None:
    ingest({"subscriptions": {"syslog": {"attached": True, "detail": LISTENING}}})
    assert (await _ask("alerts:read")).status_code == 403


async def test_the_ingest_service_still_writes_that_sentence() -> None:
    source = (ROOT / "services/ingest/main.go").read_text(encoding="utf-8")
    assert '"listening on %s; received %d, rejected %d"' in source
    assert "last error: " in source
