"""Email: the organisation's mail server, and what each person receives."""

from __future__ import annotations

import re
import ssl
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app._vendor.ssrf_guard import SSRFError, _approved_addresses, validate_outbound_url
from app.api.v1.deps import AuthUser, require_interactive_session, require_permission
from app.core.config import console_base_url
from app.db.rls import TenantDBSession, set_rls_context
from app.models.email import EmailSettings, EmailSubscription
from app.models.tenant import User
from app.security.credential_vault import get_vault
from app.services import email_messages
from app.services.audit import emit_audit
from app.services.branding.resolver import resolve_branding
from app.services.email_settings import console_url_for, mail_settings_for, saved_settings, send_for_tenant
from app.services.smtp_delivery import SmtpSettings

router = APIRouter(prefix="/email", tags=["email"])

Severity = Literal["off", "critical", "high", "medium", "low"]
Frequency = Literal["immediate", "hourly", "daily"]
_HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-]*[A-Za-z0-9])?$")


class MailServer(BaseModel):
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(ge=1, le=65535)
    #: ``starttls`` encrypts after connecting (587), ``tls`` from the start (465).
    security: Literal["starttls", "tls", "none"] = "starttls"
    auth_method: Literal["none", "password", "oauth2"] = "password"
    #: For ``oauth2``, the mailbox the token may send as.
    username: str = Field(default="", max_length=320)
    oauth_token_url: str = Field(default="", max_length=500)
    oauth_client_id: str = Field(default="", max_length=300)
    oauth_scope: str = Field(default="", max_length=500)
    ca_certificate: str = Field(default="", max_length=20_000)
    sender: EmailStr
    sender_name: str = Field(default="", max_length=100)
    reply_to: EmailStr | Literal[""] = ""
    console_url: str = Field(default="", max_length=500)
    #: Put computer, user and address names in emails.
    include_details: bool = False

    @field_validator("host", "username", "oauth_token_url", "oauth_client_id", "oauth_scope", "sender_name", "console_url", mode="after")
    @classmethod
    def _one_line(cls, value: str) -> str:
        value = value.strip()
        if not value.isprintable():
            raise ValueError("must be one line of text")
        return value


class MailServerIn(MailServer):
    #: The password, or the OAuth client secret. Left out keeps the saved one.
    secret: str | None = Field(default=None, max_length=2000)


class MailServerOut(MailServer):
    sender: str = ""  # type: ignore[assignment]
    host: str = ""
    port: int = 587
    #: ``console`` when saved here, ``environment`` for SMTP_* variables.
    source: Literal["console", "environment", "none"]
    has_secret: bool = False
    default_console_url: str
    last_sent_at: datetime | None = None
    last_error: str = ""
    last_error_at: datetime | None = None


class TestIn(BaseModel):
    recipient: EmailStr


class TestOut(BaseModel):
    status: str
    detail: str


class Subscription(BaseModel):
    #: The least serious alert to send. ``off`` sends none.
    min_severity: Severity = "off"
    frequency: Frequency = "immediate"
    #: Tell them when a response action waits for approval.
    approvals: bool = False
    addresses: list[EmailStr] = Field(default_factory=list, max_length=20)


class SubscriptionOut(Subscription):
    addresses: list[str] = []  # type: ignore[assignment]
    #: Where it goes when ``addresses`` is empty.
    account_address: str = ""
    #: Whether a mail server is set up at all.
    ready: bool


def _refuse(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _check(body: MailServerIn) -> None:
    """Refuse what could never work, or would give a password away."""
    if not _HOST.match(body.host):
        raise _refuse("Enter the mail server's name only, for example smtp.example.com.")
    try:
        _approved_addresses(body.host.lower(), allow_private=None)
    except SSRFError as exc:
        raise _refuse(f"This mail server cannot be used: {exc}") from exc
    if body.auth_method != "none":
        if body.security == "none":
            raise _refuse("Signing in needs an encrypted connection. Choose STARTTLS or TLS.")
        if not body.username:
            raise _refuse("Enter the user name to sign in with.")
    if body.auth_method == "oauth2":
        if not body.oauth_client_id or not body.oauth_token_url:
            raise _refuse("Enter the token address and the client ID.")
        if urlsplit(body.oauth_token_url).scheme != "https":
            raise _refuse("The token address must start with https://.")
        try:
            validate_outbound_url(body.oauth_token_url)
        except (SSRFError, ValueError) as exc:
            raise _refuse(f"This token address cannot be used: {exc}") from exc
    if body.ca_certificate.strip():
        try:
            ssl.create_default_context(cadata=body.ca_certificate)
        except (ssl.SSLError, ValueError) as exc:
            raise _refuse("The CA certificate is not readable. Paste the PEM text, from BEGIN CERTIFICATE to END CERTIFICATE.") from exc
    if body.console_url:
        parts = urlsplit(body.console_url)
        if parts.scheme not in ("http", "https") or not parts.netloc or parts.username or parts.query or parts.fragment:
            raise _refuse("Enter the console address as people open it, for example https://prahari.example.com.")


def _goes_to(row: EmailSettings | MailServerIn) -> tuple[object, ...]:
    """Everything that decides who receives the secret, and in what form."""
    return (
        row.host.lower(),
        row.port,
        row.security,
        row.auth_method,
        row.username,
        row.oauth_token_url,
        row.oauth_client_id,
        row.ca_certificate,
    )


async def _out(db: AsyncSession, tenant_id: uuid.UUID) -> MailServerOut:
    row = await saved_settings(db, tenant_id)
    if row:
        fields = {name: getattr(row, name) for name in MailServer.model_fields}
        return MailServerOut(
            **fields,
            source="console",
            has_secret=bool(row.secret_encrypted),
            default_console_url=console_base_url(),
            last_sent_at=row.last_sent_at,
            last_error=row.last_error,
            last_error_at=row.last_error_at,
        )
    env = SmtpSettings.from_env()
    if env.configured:
        return MailServerOut(
            host=env.host,
            port=env.port,
            security="starttls" if env.use_tls else "none",
            auth_method="password" if env.username else "none",
            username=env.username,
            sender=env.sender,
            sender_name=env.sender_name,
            source="environment",
            has_secret=bool(env.password),
            default_console_url=console_base_url(),
        )
    return MailServerOut(source="none", default_console_url=console_base_url())


@router.get("/settings", response_model=MailServerOut)
async def get_mail_server(
    current_user: Annotated[AuthUser, Depends(require_permission("settings:write"))], db: TenantDBSession
) -> MailServerOut:
    """The mail server in use. The password is never returned."""
    return await _out(db, current_user.tenant_id)


@router.put("/settings", response_model=MailServerOut)
async def save_mail_server(
    body: MailServerIn,
    request: Request,
    current_user: Annotated[AuthUser, Depends(require_permission("settings:write"))],
    db: TenantDBSession,
) -> MailServerOut:
    """Set the mail server. Replaces any SMTP settings in the environment."""
    await require_interactive_session(current_user)
    _check(body)
    row = await saved_settings(db, current_user.tenant_id)
    kept = row.secret_encrypted if row else None
    if body.auth_method == "none":
        secret = None
    elif body.secret:
        secret = get_vault().encrypt(body.secret)
    elif kept and row and _goes_to(row) == _goes_to(body):
        secret = kept
    elif kept:
        # Otherwise anybody who may edit this form could point the saved
        # password at a server of their own and read it there.
        raise _refuse("Enter the password again: it is only kept for the server and account it was saved for.")
    else:
        raise _refuse("Enter the password." if body.auth_method == "password" else "Enter the client secret.")

    before = f"{row.host}:{row.port}" if row else None
    row = row or EmailSettings(tenant_id=current_user.tenant_id)
    for name in MailServer.model_fields:
        setattr(row, name, getattr(body, name))
    row.console_url = body.console_url.rstrip("/")
    row.secret_encrypted = secret
    row.last_error, row.last_error_at = "", None
    row.updated_by, row.updated_at = current_user.user_id, datetime.now(UTC)
    db.add(row)
    await _audit(
        db,
        current_user,
        request,
        "email.settings_saved",
        {
            "server": {"from": before, "to": f"{body.host}:{body.port}"},
            "encryption": body.security,
            "signin": body.auth_method,
            "sender": body.sender,
            "include_details": body.include_details,
        },
    )
    await db.commit()
    await set_rls_context(db, current_user.tenant_id)
    return await _out(db, current_user.tenant_id)


@router.delete("/settings", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def remove_mail_server(
    request: Request, current_user: Annotated[AuthUser, Depends(require_permission("settings:write"))], db: TenantDBSession
) -> None:
    """Forget the saved mail server and its password."""
    await require_interactive_session(current_user)
    row = await saved_settings(db, current_user.tenant_id)
    if row is None:
        return
    await db.delete(row)
    await _audit(db, current_user, request, "email.settings_removed", {"server": f"{row.host}:{row.port}"})
    await db.commit()


@router.post("/test", response_model=TestOut)
async def send_test(
    body: TestIn,
    request: Request,
    current_user: Annotated[AuthUser, Depends(require_permission("settings:write"))],
    db: TenantDBSession,
) -> TestOut:
    """Send one test email through the saved server and report its answer."""
    await require_interactive_session(current_user)
    product = (await resolve_branding(db, current_user.tenant_id)).product_name
    message = email_messages.test(product, await console_url_for(db, current_user.tenant_id))
    result = await send_for_tenant(db, current_user.tenant_id, recipients=[body.recipient], **message.as_kwargs())
    await _audit(db, current_user, request, "email.test_sent", {"recipient": body.recipient, "status": result.status})
    await db.commit()
    return TestOut(status=result.status, detail=result.detail)


@router.get("/me", response_model=SubscriptionOut)
async def my_email(current_user: AuthUser, db: TenantDBSession) -> SubscriptionOut:
    """Which emails you receive."""
    return await _subscription_out(db, current_user, shared=False)


@router.put("/me", response_model=SubscriptionOut)
async def save_my_email(body: Subscription, request: Request, current_user: AuthUser, db: TenantDBSession) -> SubscriptionOut:
    """Choose which emails you receive, and where."""
    await require_interactive_session(current_user)
    current_user.require_permission("alerts:read")
    return await _save_subscription(db, current_user, request, body, shared=False)


@router.get("/shared", response_model=SubscriptionOut)
async def shared_mailbox(
    current_user: Annotated[AuthUser, Depends(require_permission("settings:write"))], db: TenantDBSession
) -> SubscriptionOut:
    """What the organisation's shared mailbox receives."""
    return await _subscription_out(db, current_user, shared=True)


@router.put("/shared", response_model=SubscriptionOut)
async def save_shared_mailbox(
    body: Subscription,
    request: Request,
    current_user: Annotated[AuthUser, Depends(require_permission("settings:write"))],
    db: TenantDBSession,
) -> SubscriptionOut:
    """Send alerts to a shared mailbox, for example the security team's."""
    await require_interactive_session(current_user)
    if not body.addresses and (body.min_severity != "off" or body.approvals):
        raise _refuse("Enter at least one address.")
    return await _save_subscription(db, current_user, request, body, shared=True)


async def _subscription(db: AsyncSession, user: AuthUser, *, shared: bool) -> EmailSubscription | None:
    whose = EmailSubscription.user_id.is_(None) if shared else EmailSubscription.user_id == user.user_id
    return (await db.execute(select(EmailSubscription).where(EmailSubscription.tenant_id == user.tenant_id, whose))).scalar_one_or_none()


async def _subscription_out(db: AsyncSession, user: AuthUser, *, shared: bool) -> SubscriptionOut:
    row = await _subscription(db, user, shared=shared)
    ready = (await mail_settings_for(db, user.tenant_id)).configured
    account = "" if shared else user.email
    if row is None:
        return SubscriptionOut(ready=ready, account_address=account)
    return SubscriptionOut(
        min_severity=row.min_severity,  # type: ignore[arg-type]
        frequency=row.frequency,  # type: ignore[arg-type]
        approvals=row.approvals,
        addresses=list(row.addresses),
        account_address=account,
        ready=ready,
    )


async def _save_subscription(db: AsyncSession, user: AuthUser, request: Request, body: Subscription, *, shared: bool) -> SubscriptionOut:
    row = await _subscription(db, user, shared=shared)
    now = datetime.now(UTC)
    if row is None:
        if not shared and await db.scalar(select(User.id).where(User.id == user.user_id, User.tenant_id == user.tenant_id)) is None:
            raise _refuse("Only a member of this organisation can receive its email.")
        row = EmailSubscription(tenant_id=user.tenant_id, user_id=None if shared else user.user_id, active_since=now)
    elif row.min_severity == "off" and not row.approvals:
        # Turning it back on must not deliver what happened meanwhile.
        row.active_since = now
    row.min_severity, row.frequency, row.approvals = body.min_severity, body.frequency, body.approvals
    row.addresses = list(dict.fromkeys(str(a) for a in body.addresses))
    row.updated_at = now
    db.add(row)
    await _audit(
        db,
        user,
        request,
        "email.shared_mailbox_saved" if shared else "email.subscription_saved",
        {"min_severity": body.min_severity, "frequency": body.frequency, "approvals": body.approvals, "addresses": row.addresses},
    )
    await db.commit()
    await set_rls_context(db, user.tenant_id)
    return await _subscription_out(db, user, shared=shared)


async def _audit(db: AsyncSession, user: AuthUser, request: Request, action: str, changes: dict[str, object]) -> None:
    await emit_audit(
        db=db,
        tenant_id=user.tenant_id,
        actor_id=user.user_id,
        actor_email=user.email,
        action=action,
        resource="email",
        resource_id=str(user.tenant_id),
        changes=changes,
        request=request,
    )
