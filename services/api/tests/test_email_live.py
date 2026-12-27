"""Email, from the form in the console to the message on a mail server.

A real SMTP conversation over a real encrypted socket, the shipped app with real
sign-ins, and the runtime database role. Only the mail server is a small one of
our own (``mail_server.py``).
"""

from __future__ import annotations

import base64
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from accounts_world import ADMIN_SIGNIN, World
from app.services import smtp_delivery
from app.workers import email_notifier, report_scheduler
from mail_server import PASSWORD, REFUSED, TOKEN, USER, MailServer, certificate

pytest_plugins = ("accounts_world",)
pytestmark = pytest.mark.asyncio


@pytest.fixture(scope="module")
def tls(tmp_path_factory: pytest.TempPathFactory):
    return certificate(tmp_path_factory.mktemp("tls"))


@pytest.fixture
def start(tls, monkeypatch: pytest.MonkeyPatch):
    # The practice server is on this computer, which nobody may point Prahari at.
    monkeypatch.setenv("PRAHARI_SSRF_ALLOW_HOSTS", "localhost,login.example.test")
    for name in ("SMTP_HOST", "SMTP_SENDER"):
        monkeypatch.delenv(name, raising=False)
    smtp_delivery._tokens.clear()
    running: list[MailServer] = []

    def _start(**options: Any) -> MailServer:
        running.append(MailServer(tls[0], **options))
        return running[-1]

    yield _start
    for server in running:
        server.shutdown()
        server.server_close()


class Mail:
    def __init__(self, world: World, headers: dict[str, str], ca: str) -> None:
        self.world, self.headers, self.ca = world, headers, ca

    async def put(self, server: MailServer, **changes: Any) -> httpx.Response:
        body = {
            "host": "localhost",
            "port": server.port,
            "security": "starttls",
            "auth_method": "password",
            "username": USER,
            "secret": PASSWORD,
            "ca_certificate": self.ca,
            "sender": USER,
            "console_url": "https://prahari.example.com/",
        } | changes
        return await self.world.client.put("/api/v1/email/settings", json=body, headers=self.headers)

    async def test(self, to: str = "me@example.com") -> dict[str, str]:
        answer = await self.world.client.post("/api/v1/email/test", json={"recipient": to}, headers=self.headers)
        assert answer.status_code == 200, answer.text
        return answer.json()

    async def settings(self) -> dict[str, Any]:
        return (await self.world.client.get("/api/v1/email/settings", headers=self.headers)).json()

    async def want(self, whose: str = "me", headers: dict[str, str] | None = None, **body: Any) -> httpx.Response:
        return await self.world.client.put(f"/api/v1/email/{whose}", json=body, headers=headers or self.headers)

    async def alert(self, title: str, severity: str = "critical", minutes_ago: float = 0, **extra: Any) -> uuid.UUID:
        alert_id, when = uuid.uuid4(), datetime.now(UTC) - timedelta(minutes=minutes_ago)
        await self.world.sql(
            "INSERT INTO alerts (id, tenant_id, title, severity, status, event_time, first_seen, last_seen, created_at, affected_hosts) "
            "VALUES (:i, :t, :title, :s, :st, :w, :w, :w, :w, '[\"pc-finance-7\"]')",
            i=alert_id,
            t=self.world.tenant,
            title=title,
            s=severity,
            st=extra.get("status", "new"),
            w=when,
        )
        return alert_id


@pytest_asyncio.fixture
async def mail(world: World, tls) -> AsyncIterator[Mail]:
    yield Mail(world, await world.as_(world.admin, ADMIN_SIGNIN), tls[1])
    # The workers sweep every organisation, the next test's included.
    for table in ("prahari_email_subscriptions", "report_templates", "report_artefacts"):
        await world.sql(f"DELETE FROM {table} WHERE tenant_id = :t", t=world.tenant)  # noqa: S608 - fixed names


async def sweep(minutes: float = 0) -> dict[str, int]:
    return await email_notifier.run_once(now=datetime.now(UTC) + timedelta(minutes=minutes))


# ── any mail server ────────────────────────────────────────────────────────


@pytest.mark.parametrize(("security", "implicit"), [("starttls", False), ("tls", True)])
async def test_a_password_over_either_kind_of_encryption(mail: Mail, start, security: str, implicit: bool) -> None:
    server = start(implicit=implicit)
    saved = await mail.put(server, security=security, sender_name="Example SOC", reply_to="soc@example.com")
    assert saved.status_code == 200, saved.text
    assert PASSWORD not in saved.text and saved.json()["has_secret"] is True

    assert await mail.test() == {"status": "sent", "detail": "delivered to 1 recipient(s)"}
    recipients, message = server.inbox[0]
    assert recipients == ["me@example.com"]
    assert message["From"] == f"Example SOC <{USER}>" and message["Reply-To"] == "soc@example.com"
    assert message["Date"] and message["Message-ID"].endswith("@example.com>") and message["Auto-Submitted"] == "auto-generated"
    lines = message.get_body(("plain",)).get_content().splitlines()
    assert [line for line in lines if line.startswith("https:")] == ["https://prahari.example.com"]
    assert set(server.greetings) == {"example.com"}, "a container's own name is refused by strict servers"
    assert (await mail.settings())["last_sent_at"]
    stored = await mail.world.sql("SELECT secret_encrypted FROM prahari_email_settings WHERE tenant_id = :t", t=mail.world.tenant)
    assert stored[0][0] and PASSWORD not in stored[0][0]


async def test_modern_sign_in(mail: Mail, start, monkeypatch: pytest.MonkeyPatch) -> None:
    server = start(auth="oauth2")
    asked: list[dict[str, str]] = []

    def token_service(request: httpx.Request) -> httpx.Response:
        asked.append(dict(httpx.QueryParams(request.content.decode())))
        if asked[-1]["client_secret"] != "s3cret":
            return httpx.Response(401, json={"error": "invalid_client", "error_description": "AADSTS7000215: Invalid client secret."})
        return httpx.Response(200, json={"access_token": TOKEN, "expires_in": 3600})

    monkeypatch.setattr(smtp_delivery, "pinned_transport", lambda **_: httpx.MockTransport(token_service))
    oauth = {
        "auth_method": "oauth2",
        "oauth_token_url": "https://login.example.test/tenant/oauth2/v2.0/token",
        "oauth_client_id": "app-1",
        "oauth_scope": "https://outlook.office365.com/.default",
    }
    assert (await mail.put(server, secret="s3cret", **oauth)).status_code == 200
    assert (await mail.test())["status"] == "sent"
    assert (await mail.test())["status"] == "sent"
    assert asked == [
        {"grant_type": "client_credentials", "client_id": "app-1", "client_secret": "s3cret", "scope": oauth["oauth_scope"]}
    ], "one token serves until it expires"

    await mail.put(server, secret="wrong", **oauth)
    failed = await mail.test()
    assert failed["status"] == "failed" and "Invalid client secret" in failed["detail"]
    assert (await mail.put(server, secret="s", **oauth | {"oauth_token_url": "http://login.example.test/x"})).status_code == 400


async def test_an_internal_relay_without_a_sign_in(mail: Mail, start) -> None:
    server = start(auth="none")
    assert (await mail.put(server, security="none", auth_method="none", username="", secret=None)).status_code == 200
    assert (await mail.test())["status"] == "sent"
    refused = await mail.put(server, security="none")
    assert refused.status_code == 400 and "encrypted" in refused.json()["detail"], "a password never crosses in the clear"


async def test_failures_say_what_to_fix(mail: Mail, start) -> None:
    server = start()
    await mail.put(server, secret="not-it")
    answer = await mail.test()
    assert answer["status"] == "failed" and "refused the sign-in (535)" in answer["detail"]
    assert "535" in (await mail.settings())["last_error"]

    await mail.put(server, ca_certificate="")
    assert "certificate is not trusted" in (await mail.test())["detail"]
    await mail.put(server, security="tls")
    assert "STARTTLS" in (await mail.test())["detail"]
    await mail.put(server)
    assert "no such mailbox" in (await mail.test(REFUSED))["detail"]
    assert server.inbox == []
    assert (await mail.put(server, ca_certificate="not a certificate")).status_code == 400


async def test_a_partly_refused_message_names_who_did_not_get_it(mail: Mail, start) -> None:
    server = start()
    await mail.put(server)
    settings = await _settings(mail)
    result = await smtp_delivery.send_mail(recipients=["a@example.com", REFUSED], subject="x", text_body="x", settings=settings)
    assert result.status == "sent" and REFUSED in result.detail and "delivered to 1" in result.detail


async def _settings(mail: Mail) -> smtp_delivery.SmtpSettings:
    from app.db.database import AsyncSessionLocal
    from app.services.email_settings import mail_settings_for

    async with AsyncSessionLocal() as db:
        return await mail_settings_for(db, mail.world.tenant)


# ── the saved password ─────────────────────────────────────────────────────


async def test_the_saved_password_goes_to_no_other_server(mail: Mail, start) -> None:
    server, other = start(), start()
    await mail.put(server)
    assert (await mail.put(server, secret=None, sender_name="Renamed")).status_code == 200, "kept for the same server"
    assert (await mail.test())["status"] == "sent"
    for change in ({"port": other.port}, {"username": "someone@example.com"}, {"ca_certificate": ""}):
        moved = await mail.put(server, secret=None, **change)
        assert moved.status_code == 400 and "again" in moved.json()["detail"], change


@pytest.mark.parametrize("host", ["127.0.0.1", "169.254.169.254", "10.1.2.3", "smtp.example.com/x", "a b"])
async def test_an_address_nobody_may_reach_is_refused(mail: Mail, start, host: str) -> None:
    assert (await mail.put(start(), host=host)).status_code == 400


async def test_only_an_administrator_sets_the_server(mail: Mail, start) -> None:
    server = start()
    await mail.put(server)
    member = (await mail.world.add("analyst")).json()
    tokens = await mail.world.replace(
        (await mail.world.signin(member["user"]["email"], member["temporary_password"])).json()["password_token"]
    )
    analyst = {"Authorization": f"Bearer {tokens.json()['access_token']}"}
    client = mail.world.client
    assert (await client.get("/api/v1/email/settings", headers=analyst)).status_code == 403
    assert (await client.post("/api/v1/email/test", json={"recipient": "x@example.com"}, headers=analyst)).status_code == 403
    assert (await mail.want("shared", analyst, min_severity="low", addresses=["x@example.com"])).status_code == 403
    assert (await mail.want("me", analyst, min_severity="critical")).status_code == 200, "their own email is theirs to choose"
    rows = await mail.world.sql("SELECT changes::text FROM audit_log WHERE tenant_id = :t AND action LIKE 'email.%'", t=mail.world.tenant)
    assert len(rows) == 2 and not any(PASSWORD in r[0] for r in rows)


# ── alerts ─────────────────────────────────────────────────────────────────


async def test_people_get_the_alerts_they_asked_for_once(mail: Mail, start) -> None:
    server = start()
    await mail.put(server)
    await mail.alert("Before anybody asked")
    await mail.want(min_severity="high")
    await sweep()
    assert server.inbox == [], "turning email on is quiet"

    first = await mail.alert("Ransomware behaviour at http://evil.example/x")
    await mail.alert("Only medium", "medium")
    await mail.alert("Dealt with already", status="resolved")
    await sweep()
    ((recipients, message),) = server.inbox
    text = message.get_body(("plain",)).get_content()
    page = message.get_body(("html",)).get_content()
    assert recipients == [mail.world.admin]
    assert "Critical: Ransomware behaviour" in message["Subject"]
    assert f"https://prahari.example.com/alerts/{first}" in text
    assert "http://evil.example" not in text + page, "an attacker's address must not become a link"
    assert "Only medium" not in text and "Dealt with" not in text
    assert "pc-finance-7" not in text + page, "names stay out until somebody allows them"

    await sweep(minutes=30)
    assert len(server.inbox) == 1, "told once"


async def test_a_flood_is_one_email(mail: Mail, start) -> None:
    server = start()
    await mail.put(server, include_details=True)
    await mail.want(min_severity="high")
    for n in range(27):
        await mail.alert(f"Alert {n}", "high")
    await mail.alert("The worst one")
    await sweep()
    text = server.inbox[0][1].get_body(("plain",)).get_content()
    assert "28 new alerts, worst is critical: The worst one" in server.inbox[0][1]["Subject"]
    assert "and 8 more" in text and "Computer: pc-finance-7" in text
    await mail.alert("One more")
    await sweep(minutes=5)
    assert len(server.inbox) == 1, "the next one waits"
    await sweep(minutes=11)
    assert len(server.inbox) == 2 and "One more" in server.inbox[1][1]["Subject"]


async def test_a_mail_server_that_is_down_costs_no_alert(mail: Mail, start) -> None:
    server = start()
    await mail.put(server)
    await mail.want(min_severity="critical")
    server.down = True
    await mail.alert("While it was down")
    assert (await sweep())["failed"] == 1
    assert (await mail.settings())["last_error"]
    server.down = False
    assert (await sweep(minutes=1))["failed"] == 0 and server.inbox == [], "left alone for five minutes"
    # Written before the last email and committed after it, as a slow transaction is.
    await sweep(minutes=6)
    await mail.alert("Committed late", minutes_ago=-0.01)
    await sweep(minutes=17)
    assert [m["Subject"].rpartition(": ")[2] for _, m in server.inbox] == ["While it was down", "Committed late"]
    assert (await mail.settings())["last_error"] == ""


async def test_the_shared_mailbox_and_people_who_left(mail: Mail, start) -> None:
    server = start()
    await mail.put(server)
    assert (await mail.want("shared", min_severity="high")).status_code == 400, "needs an address"
    await mail.want("shared", min_severity="high", frequency="hourly", addresses=["soc@example.com", "duty@example.com"])
    member = (await mail.world.add("leaver")).json()["user"]
    server.inbox.clear()
    await mail.world.sql(
        "INSERT INTO prahari_email_subscriptions (tenant_id, user_id, min_severity) VALUES (:t, :u, 'high')",
        t=mail.world.tenant,
        u=member["id"],
    )
    await mail.world.sql("UPDATE users SET is_active = FALSE WHERE id = :u", u=member["id"])
    await mail.alert("For the team")
    await sweep()
    assert [r for r, _ in server.inbox] == [["soc@example.com", "duty@example.com"]]


async def test_a_waiting_approval_is_announced_but_cannot_be_given_by_email(mail: Mail, start) -> None:
    server = start()
    await mail.put(server)
    await mail.want(min_severity="off", approvals=True)
    await mail.world.sql(
        "INSERT INTO agent_approvals (id, tenant_id, title, summary, risk_level, status, action, created_at) "
        "VALUES (gen_random_uuid(), :t, 'Isolate pc-finance-7', '', 'high', 'pending', '{}', now())",
        t=mail.world.tenant,
    )
    await sweep()
    await sweep(minutes=30)
    ((_, message),) = server.inbox
    text = message.get_body(("plain",)).get_content()
    assert "waiting for approval" in message["Subject"] and "High risk" in text
    assert "https://prahari.example.com/responder/approvals" in text
    assert "pc-finance-7" not in text and "token" not in text.lower()


async def test_one_organisation_never_hears_about_another(mail: Mail, start) -> None:
    server = start()
    await mail.put(server)
    await mail.want(min_severity="low")
    other = uuid.uuid4()
    await mail.world.sql("INSERT INTO tenants (id, name, slug) VALUES (:t, 'other', :s)", t=other, s=f"o-{other.hex}")
    await mail.world.sql(
        "INSERT INTO alerts (id, tenant_id, title, severity, status, event_time, first_seen, last_seen, created_at) "
        "VALUES (gen_random_uuid(), :t, 'Not yours', 'critical', 'new', now(), now(), now(), now())",
        t=other,
    )
    await sweep()
    assert server.inbox == []


# ── reports ────────────────────────────────────────────────────────────────


async def test_a_scheduled_report_arrives_with_the_figures_in_it(mail: Mail, start) -> None:
    """It used to arrive as a page holding its own title and nothing else."""
    server = start()
    await mail.put(server)
    await mail.alert("Counted in the report")
    url = "/api/v1/reports/templates"
    body = {
        "name": "Security report",
        "report_type": "board_summary",
        "cron_schedule": "0 9 * * 1",
        "timezone": "Asia/Kolkata",
        "recipients": ["ciso@example.com"],
        "output_format": "html",
    }
    client = mail.world.client
    created = await client.post(url, json=body, headers=mail.headers)
    assert created.status_code == 201, created.text
    assert [t["id"] for t in (await client.get(url, headers=mail.headers)).json()] == [created.json()["id"]]

    sent = await client.post(f"{url}/{created.json()['id']}/send", headers=mail.headers)
    assert sent.status_code == 200, sent.text
    assert sent.json()["delivery_status"] == "sent" and sent.json()["delivered_at"]
    ((recipients, message),) = server.inbox
    (attachment,) = message.iter_attachments()
    assert recipients == ["ciso@example.com"]
    assert attachment.get_filename().endswith(".html") and "Counted in the report" in attachment.get_content()

    for wrong in ({"cron_schedule": "every monday"}, {"cron_schedule": "0 9 * * 9"}, {"timezone": "Mars/Base"}, {"recipients": ["x"]}):
        assert (await client.post(url, json=body | wrong, headers=mail.headers)).status_code == 422, wrong


async def test_the_schedule_is_read_in_its_own_time_zone_and_a_failure_is_sent_again(mail: Mail, start) -> None:
    server = start()
    await mail.put(server)
    await mail.world.sql(
        "INSERT INTO report_templates (id, tenant_id, name, report_type, cron_schedule, timezone, recipients, output_format, last_run_at) "
        "VALUES (gen_random_uuid(), :t, 'Daily', 'board_summary', '0 9 * * *', 'Asia/Kolkata', ARRAY['ciso@example.com'], 'html', :l)",
        t=mail.world.tenant,
        l=datetime(2027, 1, 4, 3, 0, tzinfo=UTC),
    )
    await report_scheduler.run_once(moment=datetime(2027, 1, 4, 3, 29, tzinfo=UTC))
    assert server.inbox == []
    server.down = True
    # 09:00 in India is 03:30 UTC.
    await report_scheduler.run_once(moment=datetime(2027, 1, 4, 3, 31, tzinfo=UTC))
    rows = await mail.world.sql(
        "SELECT delivery_status, period_end - period_start FROM report_artefacts WHERE tenant_id = :t", t=mail.world.tenant
    )
    assert rows == [("failed", timedelta(days=1))]
    server.down = False
    await mail.world.sql("UPDATE report_artefacts SET created_at = now() - interval '6 minutes' WHERE tenant_id = :t", t=mail.world.tenant)
    await report_scheduler.run_once(moment=datetime.now(UTC))
    assert len(server.inbox) == 1
    stored = await mail.world.sql("SELECT delivery_status, body_b64 FROM report_artefacts WHERE tenant_id = :t", t=mail.world.tenant)
    assert stored[0][0] == "sent" and b"security report" in base64.b64decode(stored[0][1])


# ── accounts ───────────────────────────────────────────────────────────────


async def test_account_emails_never_hold_the_password(mail: Mail, start) -> None:
    server = start()
    await mail.put(server)
    created = (await mail.world.add("newcomer")).json()
    assert created["email_status"] == "sent"
    ((recipients, message),) = server.inbox
    assert recipients == [created["user"]["email"]] and "account is ready" in message["Subject"]
    assert created["temporary_password"] not in message.as_string()
    assert "https://prahari.example.com/login" in message.get_body(("plain",)).get_content()

    changed = await mail.world.client.post(
        "/api/v1/auth/password", json={"current_password": ADMIN_SIGNIN, "new_password": "a new one entirely 4"}, headers=mail.headers
    )
    assert changed.status_code == 204, changed.text
    assert "password was changed" in server.inbox[-1][1]["Subject"]


async def test_an_account_is_made_even_when_the_mail_server_is_down(mail: Mail, start) -> None:
    server = start()
    await mail.put(server)
    server.down = True
    answer = await mail.world.add("anyway")
    assert answer.status_code == 201 and answer.json()["email_status"] == "failed" and answer.json()["temporary_password"]
