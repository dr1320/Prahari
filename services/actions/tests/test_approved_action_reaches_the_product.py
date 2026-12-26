"""An approved action runs on the tenant's own product, or says that it did not.

Found by attacking computers watched by Kavach EDR. An analyst approved an
isolation, Prahari recorded it as completed, and the computer kept answering on
the network: the approval carried no credentials, so the executor took its
simulation branch, and a simulation reports COMPLETED.

These drive the real route, store, dispatcher and Wazuh client. Only the Wazuh
manager is played, with the replies a real one gave.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
import respx
from app.api import router as actions_router
from app.live_actions import dispatcher
from app.live_actions.builtins import register_builtin_executors
from app.models.action import ActionPrincipal
from app.security.authz import require_service_auth
from app.services import action_store, undo
from app.services.kill_switch import KillSwitchState
from fastapi import FastAPI

MANAGER = "https://manager.test:55000"
SAVED = {"manager_url": MANAGER, "manager_username": "responder", "manager_password": "s3cret-pw", "verify_tls": True}
TENANT = str(uuid4())


@pytest.fixture(autouse=True)
def _store(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PRAHARI_SSRF_ALLOW_PRIVATE", "1")
    monkeypatch.setattr(dispatcher, "_first_blocked_destination", lambda _params: None)
    register_builtin_executors(overwrite=True)
    action_store.clear()
    yield
    action_store.clear()


@pytest_asyncio.fixture
async def api():
    app = FastAPI()
    app.include_router(actions_router.router, prefix="/api/v1")
    app.dependency_overrides[require_service_auth] = lambda: None
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://actions") as client:
        yield client


def _person(name: str) -> dict[str, Any]:
    return {"user_id": name, "tenant_id": TENANT, "permissions": ["actions:execute:high", "actions:execute"], "roles": ["infosec"]}


async def _approve(api: httpx.AsyncClient, connection: dict[str, Any] | None, **submit: Any) -> dict[str, Any]:
    action_id = str(uuid4())
    body = {
        "id": action_id,
        "incident_id": str(uuid4()),
        "tenant_id": TENANT,
        "action_type": "isolate_host",
        "target": "pc1",
        "principal": _person("lead"),
        "requester": _person("analyst"),
        **submit,
    }
    queued = await api.post("/api/v1/actions", json=body)
    assert queued.json()["status"] == "awaiting_approval", queued.text
    decided = await api.post(f"/api/v1/actions/{action_id}/approve", json={"approver": _person("lead"), "connection": connection})
    assert decided.status_code == 200, decided.text
    return decided.json()


def _manager(router: respx.MockRouter) -> respx.Route:
    router.post(f"{MANAGER}/security/user/authenticate").mock(return_value=httpx.Response(200, json={"data": {"token": "jwt"}, "error": 0}))
    agent = {"id": "002", "name": "pc1", "status": "active", "os": {"platform": "ubuntu"}}
    router.get(f"{MANAGER}/agents").mock(return_value=httpx.Response(200, json={"data": {"affected_items": [agent]}, "error": 0}))
    return router.put(f"{MANAGER}/active-response").mock(
        return_value=httpx.Response(200, json={"data": {"total_affected_items": 1, "failed_items": []}, "error": 0})
    )


@pytest.mark.asyncio
@respx.mock
async def test_an_approved_isolation_is_sent_to_the_product(api: httpx.AsyncClient, respx_mock: respx.MockRouter) -> None:
    route = _manager(respx_mock)
    record = await _approve(api, {"vendor_id": "wazuh", "auth_config": SAVED})

    assert json.loads(route.calls.last.request.content)["command"] == "!isolate-host"
    assert record["status"] == "completed"
    assert record["rollback_data"] == {"hostname": "pc1", "vendor": "wazuh"}, "undo needs to know which product to ask"
    assert record["approved_by_user_id"] == "lead" and record["requested_by_user_id"] == "analyst"
    stored = await action_store.get(record["id"], tenant_id=TENANT)
    assert "s3cret-pw" not in json.dumps([record, stored], default=str), "the credentials are used once and not kept"


@pytest.mark.asyncio
async def test_without_a_product_it_is_a_failure_and_never_completed(api: httpx.AsyncClient) -> None:
    record = await _approve(api, None)
    assert record["status"] == "failed"
    assert "nothing was changed" in record["error"]


@pytest.mark.asyncio
@respx.mock
async def test_a_refusal_by_the_product_is_not_a_success(api: httpx.AsyncClient, respx_mock: respx.MockRouter) -> None:
    _manager(respx_mock)
    respx_mock.get(f"{MANAGER}/agents").mock(return_value=httpx.Response(200, json={"data": {"affected_items": []}, "error": 0}))
    record = await _approve(api, {"vendor_id": "wazuh", "auth_config": SAVED})
    assert record["status"] != "completed"
    assert "no Wazuh agent is named pc1" in record["error"]


@pytest.mark.asyncio
@respx.mock
async def test_an_approval_does_not_outrank_the_kill_switch(
    api: httpx.AsyncClient, respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    route = _manager(respx_mock)

    async def engaged(_tenant: str | None) -> KillSwitchState:
        return KillSwitchState(engaged=True, scope="tenant", reason="change freeze")

    monkeypatch.setattr(dispatcher, "kill_switch_state", engaged)
    record = await _approve(api, {"vendor_id": "wazuh", "auth_config": SAVED})
    assert record["status"] == "failed" and "change freeze" in record["error"]
    assert not route.called


@pytest.mark.asyncio
@respx.mock
async def test_the_approved_parameters_cannot_redirect_the_credentials(api: httpx.AsyncClient, respx_mock: respx.MockRouter) -> None:
    route = _manager(respx_mock)
    record = await _approve(
        api, {"vendor_id": "wazuh", "auth_config": SAVED}, parameters={"wazuh_manager_url": "https://attacker.test:55000"}
    )
    assert record["status"] != "completed"
    assert not route.called


@pytest.mark.asyncio
async def test_a_dispatch_request_cannot_call_itself_approved(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the approve route says so. The dispatch body has no such field."""
    from app.live_actions.models import LiveActionRequest

    request = LiveActionRequest.model_validate(
        {"capability": "isolate_host", "vendor_id": "wazuh", "target": "pc1", "tenant_id": TENANT, "approved": True, "auth_config": SAVED}
    )
    assert isinstance(request.tenant_id, UUID)
    assert (await dispatcher.dispatch(request)).status.value in {"simulated", "pending_approval"}


@pytest.mark.asyncio
@respx.mock
async def test_observe_only_still_stops_an_approved_action(
    api: httpx.AsyncClient, respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    route = _manager(respx_mock)
    monkeypatch.setenv("PRAHARI_MATURITY_TIER", "L0")
    record = await _approve(api, {"vendor_id": "wazuh", "auth_config": SAVED})
    assert record["status"] == "failed" and "observe-only" in record["error"]
    assert not route.called


@pytest.mark.asyncio
@respx.mock
async def test_the_isolation_can_be_undone_on_the_same_product(api: httpx.AsyncClient, respx_mock: respx.MockRouter) -> None:
    """A computer Prahari cut off has to be one Prahari can reconnect."""
    route = _manager(respx_mock)
    record = await _approve(api, {"vendor_id": "wazuh", "auth_config": SAVED})
    report = await undo.undo_action(
        record["id"],
        tenant_id=TENANT,
        auth_config=SAVED,
        principal=ActionPrincipal(**_person("lead")),
        approver=ActionPrincipal(**_person("lead")),
        requester=ActionPrincipal(**_person("analyst")),
        confidence=0.9,
    )
    assert report.reversed_, report
    sent = json.loads(route.calls.last.request.content)
    assert sent["command"] == "!isolate-host" and sent["arguments"] == ["release"]
