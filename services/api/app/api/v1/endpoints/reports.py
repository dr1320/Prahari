"""Auto-generated board / executive report endpoints.

Authorization
-------------
Templates and generation require ``reports:write``, held by ``tenant_admin``
and ``soc_lead``. It is the permission named for exactly this act, it already
existed, and it was already withheld from ``viewer`` — which could otherwise
delete a board template or queue a report addressed to a recipient list of
its choosing, since ``generate_report`` takes ``recipients`` from the body
and persists it as ``delivered_to``.

Author: Beenu <beenu@cyble.com>
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import CurrentUser, require_permission
from app.api.v1.endpoints.auth import get_current_user
from app.db.database import get_db
from app.models.report import ReportArtefact, ReportTemplate
from app.services.audit import emit_audit
from app.services.branding.resolver import resolve_branding
from app.services.digest_html import render_digest_html
from app.services.digest_pdf import WeasyPrintUnavailableError, render_digest_pdf
from app.services.executive_digest import ExecutiveDigest, build_weekly_digest
from app.workers.report_scheduler import check_schedule, generate

router = APIRouter(prefix="/reports", tags=["reports"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class TemplateBase(BaseModel):
    name: str
    report_type: str
    cron_schedule: str | None = None
    timezone: str = "UTC"
    sections: list[dict[str, Any]] = Field(default_factory=list)
    recipients: list[str] | None = None
    output_format: str = "pdf"


class TemplateCreate(TemplateBase):
    name: str = Field(min_length=1, max_length=255)
    #: What the table accepts. Every type is the same report; the type says what it is for.
    report_type: Literal["board_summary", "executive_monthly", "soc_weekly", "compliance_quarterly", "incident_postmortem", "custom"] = (  # type: ignore[assignment]
        "board_summary"
    )
    recipients: list[EmailStr] | None = Field(default=None, max_length=50)  # type: ignore[assignment]
    output_format: Literal["pdf", "html"] = "pdf"

    @model_validator(mode="after")
    def _the_schedule_can_run(self) -> TemplateCreate:
        """Refused here rather than skipped by the scheduler, where nobody looks."""
        if self.cron_schedule:
            check_schedule(self.cron_schedule, self.timezone)
        return self


class TemplateOut(TemplateBase):
    id: uuid.UUID
    tenant_id: uuid.UUID
    is_enabled: bool
    # These were declared as text, so every template that existed failed
    # validation on the way out and the route answered 500.
    last_run_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ArtefactOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    template_id: uuid.UUID | None
    report_type: str
    title: str
    period_start: datetime
    period_end: datetime
    output_format: str
    file_size_bytes: int | None
    delivered_to: list[str] | None
    delivered_at: datetime | None
    delivery_status: str = "not_attempted"
    delivery_detail: str = ""
    generated_by: str
    status: str
    error_message: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class GenerateRequest(BaseModel):
    title: str
    report_type: str = "board_summary"
    period_start: datetime
    period_end: datetime
    output_format: str = "pdf"
    recipients: list[str] | None = None


# ---------------------------------------------------------------------------
# Template endpoints
# ---------------------------------------------------------------------------


@router.get("/templates", response_model=list[TemplateOut])
async def list_templates(
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> list[ReportTemplate]:
    result = await db.execute(
        select(ReportTemplate).where(ReportTemplate.tenant_id == current_user.tenant_id).order_by(ReportTemplate.name)
    )
    return list(result.scalars().all())


@router.post("/templates", response_model=TemplateOut, status_code=status.HTTP_201_CREATED)
async def create_template(
    body: TemplateCreate,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[CurrentUser, Depends(require_permission("reports:write"))],
) -> ReportTemplate:
    template = ReportTemplate(
        **body.model_dump(),
        tenant_id=current_user.tenant_id,
        created_by=current_user.user_id,
        # The next occurrence is the first: not one that passed just before.
        last_run_at=datetime.now(UTC),
    )
    db.add(template)
    await db.flush()
    await emit_audit(
        db=db,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.user_id,
        actor_email=current_user.email,
        api_key_prefix=getattr(current_user, "api_key_prefix", None),
        action="reports.schedule_created",
        resource="report_template",
        resource_id=str(template.id),
        changes={"name": body.name, "schedule": body.cron_schedule, "recipients": [str(r) for r in body.recipients or []]},
        request=request,
    )
    await db.commit()
    await db.refresh(template)
    return template


@router.post("/templates/{template_id}/send", response_model=ArtefactOut)
async def send_template_now(
    template_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[CurrentUser, Depends(require_permission("reports:write"))],
) -> ReportArtefact:
    """Build this report now and email it to the template's recipients."""
    tmpl = await db.get(ReportTemplate, template_id)
    if not tmpl or tmpl.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Template not found")
    artefact_id = await generate(template_id, current_user.tenant_id, by=str(current_user.user_id))
    artefact = await db.get(ReportArtefact, artefact_id)
    if artefact is None or artefact.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Artefact not found")
    return artefact


@router.get("/templates/{template_id}", response_model=TemplateOut)
async def get_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> ReportTemplate:
    tmpl = await db.get(ReportTemplate, template_id)
    if not tmpl or tmpl.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Template not found")
    return tmpl


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_template(
    template_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[CurrentUser, Depends(require_permission("reports:write"))],
) -> None:
    tmpl = await db.get(ReportTemplate, template_id)
    if not tmpl or tmpl.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Template not found")
    await db.delete(tmpl)
    await db.commit()


# ---------------------------------------------------------------------------
# Artefact endpoints
# ---------------------------------------------------------------------------


@router.get("/artefacts", response_model=list[ArtefactOut])
async def list_artefacts(
    report_type: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(20, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> list[ReportArtefact]:
    q = select(ReportArtefact).where(ReportArtefact.tenant_id == current_user.tenant_id)
    if report_type:
        q = q.where(ReportArtefact.report_type == report_type)
    if status_filter:
        q = q.where(ReportArtefact.status == status_filter)
    q = q.order_by(ReportArtefact.created_at.desc()).offset(offset).limit(limit)
    result = await db.execute(q)
    return list(result.scalars().all())


@router.post("/generate", response_model=ArtefactOut, status_code=status.HTTP_202_ACCEPTED)
async def generate_report(
    body: GenerateRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[CurrentUser, Depends(require_permission("reports:write"))],
) -> ReportArtefact:
    """Enqueue a report generation job. Returns the artefact record immediately with status='pending'."""
    artefact = ReportArtefact(
        tenant_id=current_user.tenant_id,
        report_type=body.report_type,
        title=body.title,
        period_start=body.period_start,
        period_end=body.period_end,
        output_format=body.output_format,
        delivered_to=body.recipients,
        status="pending",
        generated_by=str(current_user.user_id),
    )
    db.add(artefact)
    await db.commit()
    await db.refresh(artefact)
    return artefact


@router.get("/artefacts/{artefact_id}", response_model=ArtefactOut)
async def get_artefact(
    artefact_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> ReportArtefact:
    art = await db.get(ReportArtefact, artefact_id)
    if not art or art.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Artefact not found")
    return art


# ---------------------------------------------------------------------------
# Executive weekly digest (WS-G2)
# ---------------------------------------------------------------------------


@router.get(
    "/digest/weekly",
    summary="Executive weekly digest (JSON, print-ready HTML, or PDF)",
    # The endpoint returns ExecutiveDigest (JSON), HTMLResponse, or a raw PDF
    # Response depending on the ?format= query param.  FastAPI cannot synthesise
    # a response_model from that union so we opt out and let each branch
    # serialise itself.
    response_model=None,
)
async def weekly_digest(
    fmt: str = Query("json", alias="format", pattern="^(json|html|pdf)$"),
    period_start: datetime | None = Query(None, description="ISO timestamp; defaults to now-7d"),
    period_end: datetime | None = Query(None, description="ISO timestamp; defaults to now"),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> ExecutiveDigest | HTMLResponse | Response:
    """Build a deterministic weekly digest for the caller's tenant.

    Supported formats (``?format=``):

    * ``json``  — Pydantic model serialised as JSON *(default)*
    * ``html``  — Self-contained print-ready HTML page
    * ``pdf``   — Server-side PDF generated via WeasyPrint (requires the
                  WeasyPrint native library stack; returns 503 when unavailable)
    """
    if period_start and period_end and period_start >= period_end:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="period_start must be earlier than period_end",
        )

    digest = await build_weekly_digest(
        db,
        current_user.tenant_id,
        period_start=period_start,
        period_end=period_end,
    )

    if fmt == "html":
        # Resolved from the caller's tenant, so a white-labelled
        # organisation's report carries its own product name, palette and
        # logo. The logo is inlined because this HTML becomes a PDF rendered
        # server-side, and a remote reference there is an outbound request
        # made by the server to a customer-supplied address.
        branding = await resolve_branding(db, current_user.tenant_id, inline_logo=True)
        return HTMLResponse(content=render_digest_html(digest, branding))

    if fmt == "pdf":
        try:
            branding = await resolve_branding(db, current_user.tenant_id, inline_logo=True)
            pdf_bytes = render_digest_pdf(digest, branding)
        except WeasyPrintUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        filename = f"prahari-digest-{digest.period.start.date()}.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return digest
