"""An administrator adds a person, who signs in with a password of their own.

Response actions need two people, and without single sign-on there was no way to
add the second one. These go through the shipped app with real sign-ins, real
tokens and the runtime database role; only the database is prepared by hand.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from accounts_world import ADMIN_SIGNIN, CHOSEN, World

pytest_plugins = ("accounts_world",)
pytestmark = pytest.mark.asyncio


async def test_the_second_person_signs_in_with_a_password_only_they_know(world: World) -> None:
    created = await world.add("Lead")
    assert created.status_code == 201, created.text
    assert created.headers["cache-control"] == "no-store"
    body = created.json()
    email, temporary = body["user"]["email"], body["temporary_password"]
    assert email == f"lead-{world.tag}@example.com"
    assert body["user"]["roles"] == ["infosec"] and body["user"]["provider"] == "local"
    assert body["user"]["temporary_password_expires_at"]

    first = await world.signin(email.replace("lead", "Lead"), temporary)
    assert first.status_code == 202, first.text
    assert first.json()["password_change_required"] is True
    assert "access_token" not in first.json(), "a temporary password opens no session"
    token = first.json()["password_token"]
    assert (await world.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})).status_code == 401

    signed_in = await world.replace(token)
    assert signed_in.status_code == 200, signed_in.text
    me = await world.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {signed_in.json()['access_token']}"})
    assert me.json()["email"] == email

    assert (await world.replace(token, "another password 77")).status_code == 401, "the token is spent"
    assert (await world.signin(email, temporary)).status_code == 401
    assert (await world.signin(email, CHOSEN)).status_code == 200


async def test_the_audit_log_names_who_and_why_and_no_password(world: World) -> None:
    body = (await world.add("audited")).json()
    await world.replace((await world.signin(body["user"]["email"], body["temporary_password"])).json()["password_token"])
    rows = await world.sql("SELECT action, actor_email, changes::text FROM audit_log WHERE tenant_id = :t", t=world.tenant)
    by_action = {r[0]: r for r in rows}
    assert by_action["admin.users.created"][1] == world.admin
    assert "second approver" in by_action["admin.users.created"][2]
    assert by_action["auth.temporary_signin_replaced"][1] == body["user"]["email"]
    assert not any(body["temporary_password"] in str(r) or CHOSEN in str(r) for r in rows)
    stored = await world.sql("SELECT hashed_password FROM users WHERE id = :u", u=body["user"]["id"])
    assert stored[0][0].startswith("$2")


@pytest.mark.parametrize("weak", ["short", "aaaaaaaaaaaaaa", "x" * 11 + "y" * 70])
async def test_a_weak_password_is_refused_and_the_attempt_stays_usable(world: World, weak: str) -> None:
    body = (await world.add("weak")).json()
    token = (await world.signin(body["user"]["email"], body["temporary_password"])).json()["password_token"]
    assert (await world.replace(token, weak)).status_code == 400
    assert (await world.replace(token, body["temporary_password"])).status_code == 400, "the temporary one is not theirs"
    assert (await world.replace(token)).status_code == 200


async def test_a_temporary_password_expires(world: World) -> None:
    body = (await world.add("late")).json()
    token = (await world.signin(body["user"]["email"], body["temporary_password"])).json()["password_token"]
    await world.sql(
        "UPDATE users SET temporary_password_expires_at = :x WHERE id = :u",
        x=datetime.now(UTC) - timedelta(minutes=1),
        u=body["user"]["id"],
    )
    late = await world.signin(body["user"]["email"], body["temporary_password"])
    assert late.status_code == 403 and "expired" in late.json()["detail"]
    assert (await world.replace(token)).status_code == 401


async def test_a_reset_ends_the_old_password_the_sessions_and_an_open_attempt(world: World) -> None:
    body = (await world.add("reset")).json()
    email, uid = body["user"]["email"], body["user"]["id"]
    await world.replace((await world.signin(email, body["temporary_password"])).json()["password_token"])
    session = await world.as_(email, CHOSEN)
    admin = await world.as_(world.admin, ADMIN_SIGNIN)
    url = f"/api/v1/admin/users/{uid}/reset-password"
    first = await world.client.post(url, json={"reason": "forgot it"}, headers=admin)
    assert first.status_code == 200, first.text
    assert (await world.client.get("/api/v1/auth/me", headers=session)).status_code == 401
    assert (await world.signin(email, CHOSEN)).status_code == 401
    open_attempt = (await world.signin(email, first.json()["temporary_password"])).json()["password_token"]
    second = await world.client.post(url, json={"reason": "sent to the wrong person"}, headers=admin)
    assert (await world.replace(open_attempt)).status_code == 401, "a second reset ends the first one"
    assert (await world.signin(email, second.json()["temporary_password"])).status_code == 202


async def test_a_second_factor_is_still_owed_after_the_change(world: World) -> None:
    body = (await world.add("factor")).json()
    await world.sql("INSERT INTO prahari_tenant_mfa_policy (tenant_id, require_totp) VALUES (:t, TRUE)", t=world.tenant)
    answer = await world.replace((await world.signin(body["user"]["email"], body["temporary_password"])).json()["password_token"])
    assert answer.status_code == 202 and answer.json()["mfa_enrollment_required"] is True
    assert "access_token" not in answer.json()


async def test_who_may_add_and_reset(world: World) -> None:
    member = (await world.add("analyst")).json()
    tokens = await world.replace((await world.signin(member["user"]["email"], member["temporary_password"])).json()["password_token"])
    analyst = {"Authorization": f"Bearer {tokens.json()['access_token']}"}
    admin = await world.as_(world.admin, ADMIN_SIGNIN)
    admin_id = (await world.client.get("/api/v1/auth/me", headers=admin)).json()["id"]
    assert (await world.add("intruder", headers=analyst)).status_code == 403
    reset = {"reason": "take over"}
    assert (await world.client.post(f"/api/v1/admin/users/{admin_id}/reset-password", json=reset, headers=analyst)).status_code == 403
    assert (await world.client.post(f"/api/v1/admin/users/{admin_id}/reset-password", json=reset, headers=admin)).status_code == 409
    assert (await world.add("Analyst")).status_code == 409, "the same address in capitals is the same person"
    assert (await world.add("nobody", role="no-such-role")).status_code == 400
    assert (await world.client.post(f"/api/v1/admin/users/{uuid.uuid4()}/reset-password", json=reset, headers=admin)).status_code == 404


async def test_a_role_that_manages_users_cannot_become_an_administrator_by_resetting_one(world: World) -> None:
    """Whoever holds the new password is that person."""
    helper = (await world.add("helpdesk", role="viewer")).json()
    victim = (await world.add("boss", role="admin")).json()
    await world.sql(
        "WITH r AS (INSERT INTO roles (tenant_id, name) VALUES (:t, 'helpdesk') RETURNING id), "
        "p AS (INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, permissions.id FROM r, permissions "
        "WHERE permissions.name = 'roles:write') INSERT INTO user_roles (user_id, role_id) SELECT CAST(:u AS uuid), id FROM r",
        t=world.tenant,
        u=helper["user"]["id"],
    )
    tokens = await world.replace((await world.signin(helper["user"]["email"], helper["temporary_password"])).json()["password_token"])
    headers = {"Authorization": f"Bearer {tokens.json()['access_token']}"}
    listed = await world.client.get("/api/v1/admin/users", headers=headers)
    assert listed.status_code == 200, "the role does open this screen"
    answer = await world.client.post(f"/api/v1/admin/users/{victim['user']['id']}/reset-password", json={"reason": "x"}, headers=headers)
    assert answer.status_code == 403, answer.text
    assert (await world.add("mate", role="admin", headers=headers)).status_code == 403


async def test_a_key_cannot_make_an_account(world: World) -> None:
    from app.api.v1.deps import CurrentUser, get_current_user
    from app.main import app

    key = CurrentUser(
        user_id=uuid.uuid4(), tenant_id=world.tenant, role="admin", email="key@example.com", scopes=["*"], api_key_prefix="prahari_"
    )
    app.dependency_overrides[get_current_user] = lambda: key
    try:
        assert (await world.add("bykey", headers={"X": "y"})).status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


async def test_people_change_their_own_password(world: World) -> None:
    headers = await world.as_(world.admin, ADMIN_SIGNIN)
    url = "/api/v1/auth/password"
    wrong = await world.client.post(url, json={"current_password": "not it", "new_password": CHOSEN}, headers=headers)
    assert wrong.status_code == 400 and "current password" in wrong.json()["detail"]
    done = await world.client.post(url, json={"current_password": ADMIN_SIGNIN, "new_password": CHOSEN}, headers=headers)
    assert done.status_code == 204, done.text
    assert (await world.client.get("/api/v1/auth/me", headers=headers)).status_code == 401, "every session ends"
    assert (await world.signin(world.admin, ADMIN_SIGNIN)).status_code == 401
    assert (await world.signin(world.admin, CHOSEN)).status_code == 200


async def test_a_single_sign_on_account_has_no_password_to_reset(world: World) -> None:
    member = (await world.add("sso")).json()["user"]["id"]
    await world.sql("UPDATE users SET hashed_password = '!sso-no-pass' WHERE id = :u", u=member)
    answer = await world.client.post(
        f"/api/v1/admin/users/{member}/reset-password", json={"reason": "x"}, headers=await world.as_(world.admin, ADMIN_SIGNIN)
    )
    assert answer.status_code == 409 and "single sign-on" in answer.json()["detail"]


async def test_a_database_nobody_upgraded_says_so(world: World) -> None:
    """New code was started on the previous release's database. Sign-in failed with
    "Internal Server Error", and the console said "Session refresh failed"."""
    newest = "195_temporary_passwords.sql"
    await world.sql("ALTER TABLE users RENAME COLUMN temporary_password_expires_at TO hidden")
    try:
        await world.sql("DELETE FROM prahari_schema_migrations WHERE name = :n", n=newest)
        answer = await world.signin(world.admin, ADMIN_SIGNIN)
        assert answer.status_code == 503, answer.text
        assert "update.cmd" in answer.json()["detail"] and "make upgrade" in answer.json()["detail"]
    finally:
        await world.sql("ALTER TABLE users RENAME COLUMN hidden TO temporary_password_expires_at")
        await world.sql("INSERT INTO prahari_schema_migrations (name) VALUES (:n) ON CONFLICT DO NOTHING", n=newest)
    assert (await world.signin(world.admin, ADMIN_SIGNIN)).status_code == 200
