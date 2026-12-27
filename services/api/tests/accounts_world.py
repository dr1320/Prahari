"""An organisation with one administrator, for tests that sign in for real.

The shipped app, real tokens and the runtime database role. Loaded with
``pytest_plugins`` by the tests that use the ``world`` fixture.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

REQUIRED = os.environ.get("MSSP_ISOLATION_REQUIRED", "").lower() not in ("", "0", "false")
ADMIN_SIGNIN = "the-administrators-own-1"
CHOSEN = "correct horse battery 9"


class World:
    def __init__(self, client: httpx.AsyncClient, owner: Any, tenant: uuid.UUID) -> None:
        self.client, self.owner, self.tenant = client, owner, tenant
        self.tag = tenant.hex[:8]
        self.admin = f"admin-{self.tag}@example.com"

    async def signin(self, email: str, password: str) -> httpx.Response:
        return await self.client.post("/api/v1/auth/login", json={"email": email, "password": password})

    async def as_(self, email: str, password: str) -> dict[str, str]:
        answer = await self.signin(email, password)
        assert answer.status_code == 200, answer.text
        return {"Authorization": f"Bearer {answer.json()['access_token']}"}

    async def add(self, name: str, role: str = "infosec", headers: dict[str, str] | None = None) -> httpx.Response:
        return await self.client.post(
            "/api/v1/admin/users",
            json={"email": f"{name}-{self.tag}@example.com", "username": name, "role_names": [role], "reason": "second approver"},
            headers=headers or await self.as_(self.admin, ADMIN_SIGNIN),
        )

    async def replace(self, token: str, new: str = CHOSEN) -> httpx.Response:
        return await self.client.post("/api/v1/auth/password/replace", json={"password_token": token, "new_password": new})

    async def sql(self, statement: str, **params: Any) -> Any:
        async with self.owner.begin() as conn:
            result = await conn.execute(text(statement), params)
            return result.all() if result.returns_rows else None


@pytest_asyncio.fixture(name="world")
async def world_fixture(monkeypatch: pytest.MonkeyPatch):
    dsn = os.environ.get("DATABASE_MIGRATION_URL") or os.environ.get("DATABASE_URL", "")
    if "postgres" not in dsn:
        if REQUIRED:
            pytest.fail("needs live PostgreSQL with the API migration chain")
        pytest.skip("needs live PostgreSQL with the API migration chain (integration.yml)")
    owner = create_async_engine(dsn.replace("postgresql://", "postgresql+asyncpg://", 1))
    try:
        async with owner.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await owner.dispose()
        if REQUIRED:
            pytest.fail(f"no database answered: {type(exc).__name__}: {exc}")
        pytest.skip(f"no database ({type(exc).__name__})")

    from app.core.rbac_catalog import seed_tenant_catalog, sync_user_catalog_role
    from app.core.security import get_password_hash
    from app.db.database import engine as app_engine
    from app.main import app

    monkeypatch.delenv("SSO_ENABLED", raising=False)
    tenant, admin = uuid.uuid4(), uuid.uuid4()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        w = World(client, owner, tenant)
        await w.sql("INSERT INTO tenants (id, name, slug) VALUES (:t, 'accounts', :s)", t=tenant, s=f"accounts-{tenant.hex}")
        await w.sql(
            "INSERT INTO users (id, tenant_id, email, username, hashed_password, role, is_active) "
            "VALUES (:u, :t, :e, 'admin', :h, 'admin', TRUE)",
            u=admin,
            t=tenant,
            e=w.admin,
            h=get_password_hash(ADMIN_SIGNIN),
        )
        async with AsyncSession(owner) as session:
            await session.execute(text("SELECT set_config('app.current_tenant_id', :t, TRUE)"), {"t": str(tenant)})
            await seed_tenant_catalog(session, tenant)
            await sync_user_catalog_role(session, tenant_id=tenant, user_id=admin, role_name="admin")
            await session.commit()
        try:
            yield w
        finally:
            await app_engine.dispose()
            await owner.dispose()
