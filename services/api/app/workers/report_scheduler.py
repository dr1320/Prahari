"""Generate the reports a tenant scheduled, and deliver them.

``report_templates.cron_schedule`` has been a storable, editable field with
**no reader anywhere in the tree** — so a tenant could set a schedule in the
console, see it saved, and never receive a report. Separately,
``POST /reports/generate`` wrote a ``ReportArtefact`` with
``status="pending"`` and nothing ever moved it off pending, so an
on-demand report was a row that looked like a job and was not one.

This worker closes both, because they are the same missing half: something
that turns a request for a report into a report.

Two things it refuses to do
---------------------------
**Guess a schedule.** A template whose cron this parser does not understand
is reported and skipped, not run hourly. Running "whatever we could parse"
against a weekly digest is how a tenant gets 168 emails.

**Report a delivery it did not make.** With no SMTP relay configured the
artefact is still generated and stored — that part worked — and the row
records ``delivery_status="skipped"`` with the reason. A generated report
nobody received is a different fact from a delivered one, and the console
reads this column.
"""

from __future__ import annotations

import asyncio
import base64
import os
import uuid
from datetime import UTC, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.cross_tenant import assert_cross_tenant_session
from app.db.database import AsyncSessionLocal
from app.models.report import ReportArtefact, ReportTemplate
from app.services.branding.resolver import Branding, resolve_branding
from app.services.digest_html import render_digest_html
from app.services.digest_pdf import WeasyPrintUnavailableError, render_digest_pdf
from app.services.email_settings import mail_settings_for, note_result
from app.services.executive_digest import build_weekly_digest
from app.services.smtp_delivery import send_mail

logger = structlog.get_logger(__name__)

__all__ = ["check_schedule", "cron_is_due", "due_since", "generate", "run_forever", "run_once"]

POLL_INTERVAL_SECONDS = float(os.getenv("REPORT_SCHEDULER_POLL_INTERVAL_SECONDS", "300"))


def cron_is_due(expression: str, moment: datetime) -> bool:
    """Whether a five-field cron expression matches ``moment`` (UTC).

    A small matcher rather than a dependency, and deliberately narrow: it
    understands ``*``, ``*/n``, ``a,b,c`` and ``a-b`` in the five standard
    fields, which covers every schedule the console can author. Anything
    else raises, and the caller skips that template with the expression in
    the log — a parser that silently treats what it does not understand as
    "every minute" would turn one unreadable field into a mail flood.
    """
    fields = expression.split()
    if len(fields) != 5:
        raise ValueError(f"expected five cron fields, got {len(fields)}: {expression!r}")

    ranges = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 6))
    values = (moment.minute, moment.hour, moment.day, moment.month, moment.weekday() % 7)
    # Python's Monday=0 against cron's Sunday=0.
    values = (*values[:4], (moment.weekday() + 1) % 7)

    for raw, (low, high), actual in zip(fields, ranges, values, strict=True):
        if not _field_matches(raw, low, high, actual):
            return False
    return True


def _field_matches(raw: str, low: int, high: int, actual: int) -> bool:
    for part in raw.split(","):
        part = part.strip()
        step = 1
        if "/" in part:
            part, _, step_raw = part.partition("/")
            try:
                step = int(step_raw)
            except ValueError as exc:
                raise ValueError(f"unparseable cron step {step_raw!r}") from exc
            if step < 1:
                raise ValueError(f"cron step must be positive, got {step}")
        if part in {"*", "?"}:
            start, end = low, high
        elif "-" in part:
            start_raw, _, end_raw = part.partition("-")
            try:
                start, end = int(start_raw), int(end_raw)
            except ValueError as exc:
                raise ValueError(f"unparseable cron range {part!r}") from exc
        else:
            try:
                start = end = int(part)
            except ValueError as exc:
                raise ValueError(f"unparseable cron value {part!r}") from exc
        if start < low or end > high or start > end:
            raise ValueError(f"cron value {part!r} outside {low}..{high}")
        if actual in range(start, end + 1, step):
            return True
    return False


def check_schedule(expression: str, zone: str | None) -> None:
    """Raise ``ValueError`` for a schedule this worker would skip."""
    clock = _zone(zone)
    # Every field is read, whichever minute is asked about, only if each one
    # before it matches. So each is tried alone.
    fields = expression.split()
    if len(fields) != 5:
        raise ValueError(f"expected five cron fields, got {len(fields)}")
    for index, field in enumerate(fields):
        alone = ["*"] * 5
        alone[index] = field
        cron_is_due(" ".join(alone), datetime.now(clock))


#: How far back a catch-up pass will look. A worker that was down for a
#: week must not send seven daily reports the moment it returns; one, with
#: the window ending now, is what an operator wants to find.
_MAX_CATCHUP = timedelta(hours=24)


def due_since(expression: str, *, since: datetime | None, now: datetime, zone: str | None = None) -> bool:
    """Whether a cron occurrence fell between ``since`` and ``now``.

    Asking "does the current minute match" is the obvious implementation
    and it is wrong for this worker: the poll interval is five minutes and
    cron granularity is one, so `0 9 * * 1` would be checked at 08:57 and
    09:02 and never at 09:00. A weekly report would simply never go out,
    and nothing would say so — the schedule would look fine, the worker
    would look healthy, and the mailbox would stay empty.

    So the question is over an interval. A template that has never run gets
    the last hour rather than all of history, and a worker returning from
    an outage gets at most ``_MAX_CATCHUP`` of backlog collapsed into one
    report, because seven daily emails on restart is its own incident.

    ``zone`` is the time zone the expression is written in. The clock is
    walked in UTC and read there, so a daylight-saving change neither skips
    nor repeats more than the hour it moves.
    """
    clock = _zone(zone)
    floor = now - _MAX_CATCHUP
    start = max(since or (now - timedelta(hours=1)), floor).replace(second=0, microsecond=0)
    cursor = start + timedelta(minutes=1)
    while cursor <= now:
        if cron_is_due(expression, cursor.astimezone(clock)):
            return True
        cursor += timedelta(minutes=1)
    return False


def _zone(name: str | None) -> tzinfo:
    try:
        return ZoneInfo((name or "UTC").strip() or "UTC")
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValueError(f"unknown time zone {name!r}") from exc


def _window(moment: datetime, expression: str | None = None) -> tuple[datetime, datetime]:
    """The period a report covers, up to now: as long as the schedule's own step.

    A daily report covers a day and a monthly one a month. Anything else, and a
    report without a schedule, covers seven days.
    """
    fields = (expression or "").split()
    if len(fields) == 5:
        _, hour, day, month, weekday = fields
        if day.isdigit() and month == "*" and weekday == "*":
            last_month = (moment.replace(day=1) - timedelta(days=1)).date()
            return moment.replace(year=last_month.year, month=last_month.month, day=min(moment.day, last_month.day)), moment
        if hour.isdigit() and day == "*" and month == "*" and weekday == "*":
            return moment - timedelta(days=1), moment
    return moment - timedelta(days=7), moment


async def _deliver(db: AsyncSession, artefact: ReportArtefact, recipients: list[str], body: bytes, branding: Branding) -> None:
    """Attach and send, recording the outcome on the artefact itself.

    The subject and the ``From`` display name come from the tenant's
    branding. Branding the attached report and leaving ``[Prahari]`` on the
    envelope would not be white-labelling: the subject and the sender are
    what a recipient reads before deciding whether the mail is for them,
    and a managed customer has never heard of the platform their provider
    runs.

    The ``From`` **address** is untouched. A display name is not an SPF or
    DKIM identity, and mail sent from a domain the deployment does not
    control is mail that lands in a spam folder.
    """
    result = await send_mail(
        recipients=recipients,
        subject=f"[{branding.product_name}] {artefact.title}",
        text_body=(
            f"{artefact.title}\nPeriod: {artefact.period_start:%Y-%m-%d} to {artefact.period_end:%Y-%m-%d}\n\nThe report is attached."
        ),
        attachment=(
            f"{branding.product_name.lower().replace(' ', '-')}-report-{artefact.period_end:%Y-%m-%d}.{artefact.output_format}",
            body,
            "application/pdf" if artefact.output_format == "pdf" else "text/html",
        ),
        settings=await mail_settings_for(db, artefact.tenant_id),
    )
    artefact.delivery_status = result.status
    artefact.delivery_detail = result.detail[:500]
    if result.status == "sent":
        artefact.delivered_at = datetime.now(UTC)
    await note_result(db, artefact.tenant_id, result)


async def run_once(*, moment: datetime | None = None) -> dict[str, int]:
    """One pass over every template with a schedule. Returns a tally."""
    now = moment or datetime.now(UTC)
    generated = skipped = unparseable = 0
    due_ids = []

    async with AsyncSessionLocal() as db:
        await assert_cross_tenant_session(db, "report scheduler sweep")
        templates = (await db.execute(select(ReportTemplate).where(ReportTemplate.cron_schedule.isnot(None)))).scalars().all()
        for template in templates:
            expression = (template.cron_schedule or "").strip()
            if not expression:
                continue
            if not template.is_enabled:
                skipped += 1
                continue
            try:
                due = due_since(expression, since=template.last_run_at, now=now, zone=template.timezone)
            except ValueError as exc:
                # Named, not guessed at. See the module docstring.
                unparseable += 1
                logger.warning(
                    "report_scheduler.unparseable_cron",
                    template_id=str(template.id),
                    cron=expression[:64],
                    error=str(exc)[:200],
                )
                continue
            if not due:
                skipped += 1
                continue
            due_ids.append((template.id, template.tenant_id))

    for template_id, tenant_id in due_ids:
        # Each in its own transaction, so one report that cannot be built does
        # not take the others with it.
        try:
            await generate(template_id, tenant_id, moment=now, by="scheduler")
            generated += 1
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("report_scheduler.report_failed", template_id=str(template_id), error=str(exc)[:300])

    await _send_again(now)
    if generated or unparseable:
        logger.info("report_scheduler.swept", generated=generated, skipped=skipped, unparseable=unparseable)
    return {"generated": generated, "skipped": skipped, "unparseable": unparseable}


async def generate(template_id: uuid.UUID, tenant_id: uuid.UUID, *, moment: datetime | None = None, by: str) -> uuid.UUID:
    """Build one template's report, store it and email it. Returns the artefact."""
    now = moment or datetime.now(UTC)
    async with AsyncSessionLocal() as db:
        template = (
            await db.execute(
                select(ReportTemplate).where(ReportTemplate.id == template_id, ReportTemplate.tenant_id == tenant_id).with_for_update()
            )
        ).scalar_one()
        if by == "scheduler":
            template.last_run_at = now
        period_start, period_end = _window(now, template.cron_schedule)
        recipients = list(template.recipients or [])
        branding = await resolve_branding(db, template.tenant_id, inline_logo=True)
        body, output_format = await _render(db, template, period_start, period_end, branding)
        artefact = ReportArtefact(
            tenant_id=template.tenant_id,
            template_id=template.id,
            report_type=template.report_type,
            title=f"{template.name} — {period_end.astimezone(_zone(template.timezone)):%Y-%m-%d}",
            period_start=period_start,
            period_end=period_end,
            output_format=output_format,
            storage_key=f"reports/{template.tenant_id}/{template.id}/{now:%Y%m%dT%H%M}.{output_format}",
            delivered_to=recipients,
            # `migrations/019_board_reports.sql` constrains this column to
            # pending | generating | completed | failed. "generated" is
            # not a member, so every sweep raised a CheckViolationError on
            # commit and no scheduled report has ever been stored on a real
            # deployment. The ORM model declares no CHECK, so a suite that
            # builds its tables from the model cannot see this.
            status="completed",
            generated_by=by[:100],
            file_size_bytes=len(body),
            body_b64=base64.b64encode(body).decode("ascii"),
        )
        db.add(artefact)
        if recipients:
            await _deliver(db, artefact, recipients, body, branding)
        else:
            artefact.delivery_status = "skipped"
            artefact.delivery_detail = "the template names no recipients"
        await db.commit()
        return artefact.id


#: A report whose email failed is sent again for this long.
_RESEND_FOR = timedelta(hours=24)


async def _send_again(now: datetime) -> None:
    async with AsyncSessionLocal() as db:
        await assert_cross_tenant_session(db, "report scheduler resend")
        failed = (
            await db.execute(
                select(ReportArtefact.id, ReportArtefact.tenant_id)
                .where(
                    ReportArtefact.generated_by == "scheduler",
                    ReportArtefact.delivery_status == "failed",
                    ReportArtefact.created_at > now - _RESEND_FOR,
                    # Not in the pass that has just failed.
                    ReportArtefact.created_at < now - timedelta(seconds=POLL_INTERVAL_SECONDS / 2),
                )
                .limit(50)
            )
        ).all()
        for artefact_id, tenant_id in failed:
            mine = select(ReportArtefact).where(ReportArtefact.id == artefact_id, ReportArtefact.tenant_id == tenant_id)
            artefact = (await db.execute(mine)).scalar_one_or_none()
            if artefact is None or not artefact.body_b64 or not artefact.delivered_to:
                continue
            branding = await resolve_branding(db, artefact.tenant_id)
            await _deliver(db, artefact, list(artefact.delivered_to), base64.b64decode(artefact.body_b64), branding)
            await db.commit()


async def _render(
    db: AsyncSession, template: ReportTemplate, period_start: datetime, period_end: datetime, branding: Branding
) -> tuple[bytes, str]:
    """The security report for the period, as a PDF, or as HTML where that was
    asked for or this host cannot make a PDF."""
    digest = await build_weekly_digest(db, template.tenant_id, period_start=period_start, period_end=period_end)
    if template.output_format != "html":
        try:
            return await asyncio.to_thread(render_digest_pdf, digest, branding), "pdf"
        except WeasyPrintUnavailableError:
            logger.warning("report_scheduler.pdf_unavailable", template_id=str(template.id))
    return render_digest_html(digest, branding).encode(), "html"


async def run_forever() -> None:
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("report_scheduler.sweep_failed", error=str(exc)[:300])
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
