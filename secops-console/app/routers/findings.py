"""Finding pages and forms."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from sqlalchemy import Select, func, select

from app.db import DbSession
from app.listing import get_or_404, paginate
from app.models import Asset, Finding
from app.models.work import FindingStatus
from app.schemas.common import PathId, RecordId
from app.schemas.work import FindingForm, FindingQuery, FindingUpdateForm
from app.security.audit import Action
from app.security.context import Principal
from app.security.guards import require
from app.security.permissions import Permission
from app.web import redirect, render

router = APIRouter(prefix="/findings")

Reader = Annotated[Principal, Depends(require(Permission.FINDINGS_READ))]
Writer = Annotated[Principal, Depends(require(Permission.FINDINGS_WRITE))]

SORT_COLUMNS = {
    "title": func.lower(Finding.title),
    "asset": func.lower(Asset.name),
    "severity": Finding.severity,
    "status": Finding.status,
    "updated": Finding.updated_at,
}


def _filtered(query: FindingQuery) -> Select[tuple[Finding]]:
    statement = select(Finding).join(Finding.asset)
    if query.q:
        statement = statement.where(Finding.title.icontains(query.q, autoescape=True))
    if query.status:
        statement = statement.where(Finding.status == query.status)
    if query.min_severity is not None:
        statement = statement.where(Finding.severity >= float(query.min_severity))
    if query.asset_id:
        statement = statement.where(Finding.asset_id == query.asset_id)
    return statement


def _apply(db: DbSession, finding: Finding, form: FindingForm) -> None:
    if db.get(Asset, form.asset_id) is None:
        raise HTTPException(409, "The chosen asset no longer exists.")
    finding.asset_id, finding.title = form.asset_id, form.title
    finding.severity = float(form.severity)
    finding.description, finding.evidence_notes = form.description, form.evidence_notes


def _form_page(
    request: Request,
    db: DbSession,
    principal: Principal,
    finding: Finding | None,
    asset_id: int | None,
) -> Response:
    assets = db.execute(select(Asset.id, Asset.name).order_by(func.lower(Asset.name))).all()
    statuses = [status for status in FindingStatus if finding and finding.can_move_to(status)]
    context = {"finding": finding, "assets": assets, "statuses": statuses, "asset_id": asset_id}
    return render(request, "findings/form.html", principal, **context)


@router.get("")
def list_findings(
    request: Request, db: DbSession, principal: Reader, query: Annotated[FindingQuery, Query()]
) -> Response:
    """List findings."""
    page = paginate(db, _filtered(query), Finding, SORT_COLUMNS[query.sort], query)
    context = {"page": page, "query": query, "statuses": list(FindingStatus)}
    return render(request, "findings/list.html", principal, **context)


@router.get("/new")
def new_finding(
    request: Request, db: DbSession, principal: Writer, asset_id: RecordId | None = None
) -> Response:
    """Show an empty finding form."""
    return _form_page(request, db, principal, None, asset_id)


@router.post("")
def create_finding(
    db: DbSession, principal: Writer, form: Annotated[FindingForm, Form()]
) -> Response:
    """Create a finding."""
    finding = Finding()
    _apply(db, finding, form)
    db.add(finding)
    db.flush()
    principal.audit.record(db, Action.FINDING_CREATE, "finding", finding.id)
    db.commit()
    return redirect(f"/findings/{finding.id}")


@router.get("/{finding_id}")
def show_finding(
    request: Request, db: DbSession, principal: Reader, finding_id: PathId
) -> Response:
    """Show one finding."""
    finding = get_or_404(db, Finding, finding_id)
    return render(request, "findings/detail.html", principal, finding=finding)


@router.get("/{finding_id}/edit")
def edit_finding(
    request: Request, db: DbSession, principal: Writer, finding_id: PathId
) -> Response:
    """Show a finding's form."""
    finding = get_or_404(db, Finding, finding_id)
    return _form_page(request, db, principal, finding, finding.asset_id)


@router.put("/{finding_id}")
@router.post("/{finding_id}")
def update_finding(
    db: DbSession,
    principal: Writer,
    finding_id: PathId,
    form: Annotated[FindingUpdateForm, Form()],
) -> Response:
    """Change a finding, following the status workflow."""
    finding = get_or_404(db, Finding, finding_id)
    if not finding.can_move_to(form.status):
        message = f"A finding cannot go from {finding.status} to {form.status}."
        raise HTTPException(409, message)
    _apply(db, finding, form)
    finding.status = form.status
    principal.audit.record(db, Action.FINDING_UPDATE, "finding", finding.id)
    db.commit()
    return redirect(f"/findings/{finding.id}")


@router.delete("/{finding_id}")
@router.post("/{finding_id}/delete")
def delete_finding(db: DbSession, principal: Writer, finding_id: PathId) -> Response:
    """Delete a finding and its links to incidents."""
    db.delete(get_or_404(db, Finding, finding_id))
    principal.audit.record(db, Action.FINDING_DELETE, "finding", finding_id)
    db.commit()
    return redirect("/findings")
