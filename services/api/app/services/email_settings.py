"""Which mail server a tenant's email goes through.

What an administrator saved in the console wins. Without that, the ``SMTP_*``
environment of the deployment is used, as it always was.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import console_base_url
from app.models.email import EmailSettings
from app.security.credential_vault import CredentialVaultError, get_vault
from app.services.branding.resolver import resolve_branding
from app.services.smtp_delivery import MailResult, SmtpSettings, send_mail

logger = structlog.get_logger(__name__)


async def saved_settings(db: AsyncSession, tenant_id: uuid.UUID) -> EmailSettings | None:
    return (await db.execute(select(EmailSettings).where(EmailSettings.tenant_id == tenant_id))).scalar_one_or_none()


def to_smtp(row: EmailSettings) -> SmtpSettings:
    secret, problem = "", ""
    if row.secret_encrypted:
        try:
            secret = get_vault().decrypt(row.secret_encrypted)
        except CredentialVaultError:
            problem = "The saved mail password cannot be read on this deployment. Enter it again under Administration → Email."
    oauth = row.auth_method == "oauth2"
    return SmtpSettings(
        host=row.host,
        port=row.port,
        username=row.username if row.auth_method != "none" else "",
        password=secret,
        use_tls=row.security == "starttls",
        implicit_tls=row.security == "tls",
        ca_certificate=row.ca_certificate,
        oauth_token_url=row.oauth_token_url if oauth else "",
        oauth_client_id=row.oauth_client_id if oauth else "",
        oauth_scope=row.oauth_scope if oauth else "",
        sender=row.sender,
        sender_name=row.sender_name,
        reply_to=row.reply_to,
        guarded=True,
        problem=problem,
    )


async def mail_settings_for(db: AsyncSession, tenant_id: uuid.UUID) -> SmtpSettings:
    row = await saved_settings(db, tenant_id)
    settings = to_smtp(row) if row else SmtpSettings.from_env()
    if row and row.sender_name:
        return settings
    # The recipient of a managed customer has never heard of the platform.
    return replace(settings, sender_name=(await resolve_branding(db, tenant_id)).sender_name)


async def console_url_for(db: AsyncSession, tenant_id: uuid.UUID) -> str:
    row = await saved_settings(db, tenant_id)
    return ((row.console_url if row else "") or console_base_url()).rstrip("/")


async def note_result(db: AsyncSession, tenant_id: uuid.UUID, result: MailResult) -> None:
    """Keep the last outcome beside the settings, where the administrator looks."""
    now = datetime.now(UTC)
    values: dict[str, Any]
    if result.status == "sent":
        values = {"last_sent_at": now, "last_error": "", "last_error_at": None}
    elif result.status == "failed":
        values = {"last_error": result.detail[:500], "last_error_at": now}
    else:
        return
    await db.execute(update(EmailSettings).where(EmailSettings.tenant_id == tenant_id).values(**values))


async def send_for_tenant(db: AsyncSession, tenant_id: uuid.UUID, **message: Any) -> MailResult:
    """Send through the tenant's own server and record how it went. Never raises
    for a mail server's sake. The caller commits."""
    result = await send_mail(settings=await mail_settings_for(db, tenant_id), **message)
    await note_result(db, tenant_id, result)
    return result
