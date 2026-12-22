"""Incident pages, forms, and timeline comments."""

from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from sqlalchemy import Select, func, select

from app.db import DbSession
from app.listing import by_level, get_or_404, paginate
from app.models import Finding, Incident, IncidentComment
from app.models.work import FindingStatus, IncidentStatus, Level
from app.schemas.common import PathId
from app.schemas.work import CommentForm, IncidentForm, IncidentQuery
from app.security.audit import Action
from app.security.context import Principal
from app.security.guards import require
from app.security.permissions import Permission
from app.web import redirect, render

router = APIRouter(prefix="/incidents")

Reader = Annotated[Principal, Depends(require(Permission.INCIDENTS_READ))]
Writer = Annotated[Principal, Depends(require(Permission.INCIDENTS_WRITE))]

MAX_CHOICES = 200
CHOICES = {"levels": list(Level), "statuses": list(IncidentStatus)}
SORT_COLUMNS = {
    "title": func.lower(Incident.title),
    "severity": by_level(Incident.severity),
    "status": Incident.status,
    "created": Incident.created_at,
    "updated": Incident.updated_at,
}


def _filtered(query: IncidentQuery) -> Select[tuple[Incident]]:
    statement = select(Incident)
    if query.q:
        statement = statement.where(Incident.title.icontains(query.q, autoescape=True))
    if query.severity:
        statement = statement.where(Incident.severity == query.severity)
    if query.status:
        statement = statement.where(Incident.status == query.status)
    return statement


def _apply(db: DbSession, incident: Incident, form: IncidentForm) -> None:
    wanted = set(form.finding_ids)
    findings = db.scalars(select(Finding).where(Finding.id.in_(wanted))).all()
    if len(findings) != len(wanted):
        raise HTTPException(409, "One of the chosen findings no longer exists.")
    incident.title, incident.severity = form.title, form.severity
    incident.status = form.status
    incident.findings = list(findings)


def _finding_choices(db: DbSession, linked: Sequence[Finding]) -> list[Finding]:
    """Offer linked findings first, then the most severe ones that are not closed."""
    linked_ids = [finding.id for finding in linked]
    query = select(Finding).where(
        Finding.status != FindingStatus.CLOSED, Finding.id.not_in(linked_ids)
    )
    return [*linked, *db.scalars(query.order_by(Finding.severity.desc()).limit(MAX_CHOICES))]


def _form_page(
    request: Request, db: DbSession, principal: Principal, incident: Incident | None
) -> Response:
    linked = incident.findings if incident else []
    context = {"incident": incident, "linked": linked, "findings": _finding_choices(db, linked)}
    return render(request, "incidents/form.html", principal, **context, **CHOICES)


@router.get("")
def list_incidents(
    request: Request, db: DbSession, principal: Reader, query: Annotated[IncidentQuery, Query()]
) -> Response:
    """List incidents."""
    page = paginate(db, _filtered(query), Incident, SORT_COLUMNS[query.sort], query)
    return render(request, "incidents/list.html", principal, page=page, query=query, **CHOICES)


@router.get("/new")
def new_incident(request: Request, db: DbSession, principal: Writer) -> Response:
    """Show an empty incident form."""
    return _form_page(request, db, principal, None)


@router.post("")
def create_incident(
    db: DbSession, principal: Writer, form: Annotated[IncidentForm, Form()]
) -> Response:
    """Create an incident."""
    incident = Incident()
    _apply(db, incident, form)
    db.add(incident)
    db.flush()
    principal.audit.record(db, Action.INCIDENT_CREATE, "incident", incident.id)
    db.commit()
    return redirect(f"/incidents/{incident.id}")


@router.get("/{incident_id}")
def show_incident(
    request: Request, db: DbSession, principal: Reader, incident_id: PathId
) -> Response:
    """Show one incident with its timeline."""
    incident = get_or_404(db, Incident, incident_id)
    return render(request, "incidents/detail.html", principal, incident=incident)


@router.get("/{incident_id}/edit")
def edit_incident(
    request: Request, db: DbSession, principal: Writer, incident_id: PathId
) -> Response:
    """Show an incident's form."""
    return _form_page(request, db, principal, get_or_404(db, Incident, incident_id))


@router.put("/{incident_id}")
@router.post("/{incident_id}")
def update_incident(
    db: DbSession, principal: Writer, incident_id: PathId, form: Annotated[IncidentForm, Form()]
) -> Response:
    """Change an incident and its linked findings."""
    incident = get_or_404(db, Incident, incident_id)
    _apply(db, incident, form)
    principal.audit.record(db, Action.INCIDENT_UPDATE, "incident", incident.id)
    db.commit()
    return redirect(f"/incidents/{incident.id}")


@router.post("/{incident_id}/comments")
def add_comment(
    db: DbSession, principal: Writer, incident_id: PathId, form: Annotated[CommentForm, Form()]
) -> Response:
    """Add a comment to the timeline. Comments cannot be edited."""
    incident = get_or_404(db, Incident, incident_id)
    db.add(IncidentComment(incident_id=incident.id, author_id=principal.user.id, body=form.body))
    principal.audit.record(db, Action.INCIDENT_COMMENT, "incident", incident.id)
    db.commit()
    return redirect(f"/incidents/{incident.id}")


@router.delete("/{incident_id}")
@router.post("/{incident_id}/delete")
def delete_incident(db: DbSession, principal: Writer, incident_id: PathId) -> Response:
    """Delete an incident with its timeline. Linked findings stay."""
    db.delete(get_or_404(db, Incident, incident_id))
    principal.audit.record(db, Action.INCIDENT_DELETE, "incident", incident_id)
    db.commit()
    return redirect("/incidents")
