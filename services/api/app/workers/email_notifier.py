"""Email people about alerts and approvals they asked to hear about.

What to send is "matching, recent, and not in ``prahari_email_sent``", worked
out afresh on every pass. A row is written there only once the mail server has
taken the message, so a server that is down delays emails and loses none, as
long as it is back within ``_LOOKBACK``.

Alerts are grouped. The first goes out on the next pass and the following ones
wait for the subscription's interval, so an attack that raises five hundred
alerts sends a handful of emails.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import case, delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.cross_tenant import assert_cross_tenant_session
from app.db.database import AsyncSessionLocal
from app.db.rls import set_rls_context
from app.models.alert import Alert
from app.models.email import EmailSent, EmailSubscription
from app.models.responder import AgentApproval
from app.models.tenant import Tenant, User
from app.services import email_messages
from app.services.branding.resolver import resolve_branding
from app.services.email_settings import console_url_for, mail_settings_for, saved_settings, send_for_tenant

logger = structlog.get_logger(__name__)

__all__ = ["run_forever", "run_once"]

POLL_INTERVAL_SECONDS = float(os.getenv("EMAIL_NOTIFIER_POLL_INTERVAL_SECONDS", "60"))

SEVERITIES = ("critical", "high", "medium", "low")
_INTERVAL = {"immediate": timedelta(minutes=10), "hourly": timedelta(hours=1), "daily": timedelta(days=1)}
_LOOKBACK = timedelta(days=2)
#: After a failure, leave the mail server alone for this long.
_BACKOFF = timedelta(minutes=5)
_CLOSED = ("resolved", "closed", "fp", "false_positive")
#: Marked as told in one go. More than this is summed up in the next email.
_BATCH = 5000


async def run_once(*, now: datetime | None = None) -> dict[str, int]:
    """One pass over every tenant that has a mail server and a subscriber."""
    moment = now or datetime.now(UTC)
    tally = {"tenants": 0, "sent": 0, "failed": 0}
    async with AsyncSessionLocal() as db:
        await assert_cross_tenant_session(db, "email notifier sweep")
        wanted = (EmailSubscription.min_severity != "off") | EmailSubscription.approvals.is_(True)
        tenants = (
            (
                await db.execute(
                    select(EmailSubscription.tenant_id)
                    .join(Tenant, Tenant.id == EmailSubscription.tenant_id)
                    .where(wanted, Tenant.is_active.is_(True))
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
    for tenant_id in tenants:
        try:
            sent, failed = await _tenant(tenant_id, moment)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one tenant's trouble is not another's
            logger.warning("email_notifier.tenant_failed", tenant_id=str(tenant_id), error=str(exc)[:300])
            sent, failed = 0, 1
        tally["tenants"] += 1
        tally["sent"] += sent
        tally["failed"] += failed
    if tally["sent"] or tally["failed"]:
        logger.info("email_notifier.swept", **tally)
    return tally


async def _tenant(tenant_id: uuid.UUID, now: datetime) -> tuple[int, int]:
    sent = 0
    async with AsyncSessionLocal() as db:
        await set_rls_context(db, tenant_id)
        settings = await mail_settings_for(db, tenant_id)
        saved = await saved_settings(db, tenant_id)
        if not settings.configured or (saved and saved.last_error_at and saved.last_error_at > now - _BACKOFF):
            return 0, 0
        details = bool(saved and saved.include_details)
        product = (await resolve_branding(db, tenant_id)).product_name
        console = await console_url_for(db, tenant_id)
        rows = (
            await db.execute(
                select(EmailSubscription, User.email, User.is_active)
                .outerjoin(User, User.id == EmailSubscription.user_id)
                .where(EmailSubscription.tenant_id == tenant_id)
                .order_by(EmailSubscription.id)
            )
        ).all()
        # Nothing older than the look-back can match any more.
        await db.execute(delete(EmailSent).where(EmailSent.tenant_id == tenant_id, EmailSent.sent_at < now - 2 * _LOOKBACK))
        # Each email commits, which would otherwise expire the rows of the next.
        db.expunge_all()
        await db.commit()

        for sub, email, active in rows:
            if sub.user_id is not None and not active:
                continue
            recipients = list(sub.addresses or []) or ([email] if email else [])
            if not recipients:
                continue
            for due in (_due_approvals, _due_alerts):
                # A commit ends the transaction the tenant was bound to.
                await set_rls_context(db, tenant_id)
                found = await due(db, sub, now, product, console, details)
                if found is None:
                    await db.rollback()
                    continue
                message, items = found
                result = await send_for_tenant(db, tenant_id, recipients=recipients, **message.as_kwargs())
                if result.status == "sent":
                    await _mark(db, sub, items, now, alerts=due is _due_alerts)
                await db.commit()
                if result.status != "sent":
                    # The server is the same for everybody here. Try again later.
                    return sent, 1
                sent += 1
    return sent, 0


def _not_told(sub: EmailSubscription, item: Any) -> Any:
    return ~exists().where(EmailSent.subscription_id == sub.id, EmailSent.tenant_id == sub.tenant_id, EmailSent.item_id == item)


async def _due_alerts(
    db: AsyncSession, sub: EmailSubscription, now: datetime, product: str, console: str, details: bool
) -> tuple[email_messages.Message, list[uuid.UUID]] | None:
    if sub.min_severity not in SEVERITIES or (sub.last_alerts_at and sub.last_alerts_at > now - _INTERVAL[sub.frequency]):
        return None
    levels = SEVERITIES[: SEVERITIES.index(sub.min_severity) + 1]
    where = (
        Alert.tenant_id == sub.tenant_id,
        Alert.created_at > max(sub.active_since, now - _LOOKBACK),
        Alert.severity.in_(levels),
        Alert.status.notin_(_CLOSED),
        Alert.is_merged.is_(False),
        (Alert.snoozed_until.is_(None)) | (Alert.snoozed_until < now),
        _not_told(sub, Alert.id),
    )
    rank = case({level: n for n, level in enumerate(SEVERITIES)}, value=Alert.severity)
    ids = list((await db.execute(select(Alert.id).where(*where).order_by(rank, Alert.created_at.desc()).limit(_BATCH))).scalars().all())
    if not ids:
        return None
    total = len(ids) if len(ids) < _BATCH else int(await db.scalar(select(func.count()).select_from(Alert).where(*where)) or 0)
    shown = (
        (
            await db.execute(
                select(Alert)
                .where(Alert.tenant_id == sub.tenant_id, Alert.id.in_(ids[: email_messages.LISTED]))
                .order_by(rank, Alert.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return email_messages.alerts(product, console, shown, total, details=details, shared=sub.user_id is None), ids


async def _due_approvals(
    db: AsyncSession, sub: EmailSubscription, now: datetime, product: str, console: str, details: bool
) -> tuple[email_messages.Message, list[uuid.UUID]] | None:
    if not sub.approvals:
        return None
    waiting = (
        (
            await db.execute(
                select(AgentApproval)
                .where(
                    AgentApproval.tenant_id == sub.tenant_id,
                    AgentApproval.status == "pending",
                    AgentApproval.created_at > max(sub.active_since, now - _LOOKBACK),
                    _not_told(sub, AgentApproval.id),
                )
                .order_by(AgentApproval.created_at)
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    if not waiting:
        return None
    return email_messages.approvals(product, console, waiting, details=details), [a.id for a in waiting]


async def _mark(db: AsyncSession, sub: EmailSubscription, items: list[uuid.UUID], now: datetime, *, alerts: bool) -> None:
    rows = [{"subscription_id": sub.id, "tenant_id": sub.tenant_id, "item_id": item, "sent_at": now} for item in items]
    await db.execute(insert(EmailSent).on_conflict_do_nothing(), rows)
    if alerts:
        await db.execute(
            update(EmailSubscription)
            .where(EmailSubscription.id == sub.id, EmailSubscription.tenant_id == sub.tenant_id)
            .values(last_alerts_at=now)
        )


async def run_forever() -> None:
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("email_notifier.sweep_failed", error=str(exc)[:300])
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
