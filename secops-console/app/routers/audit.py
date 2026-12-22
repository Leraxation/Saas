"""The auditor console: browse, verify, and export the audit log."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import PlainTextResponse

from app.audit_log import actor_emails, build_export, filtered_records, newest_id
from app.db import DbSession
from app.listing import paginate
from app.models import AuditRecord
from app.schemas.audit import AuditQuery, ExportQuery
from app.security.audit import Action, Outcome
from app.security.context import Principal
from app.security.guards import require
from app.security.permissions import Permission
from app.web import render

router = APIRouter(prefix="/audit")

Reader = Annotated[Principal, Depends(require(Permission.AUDIT_READ))]
Verifier = Annotated[Principal, Depends(require(Permission.AUDIT_VERIFY))]
Exporter = Annotated[Principal, Depends(require(Permission.AUDIT_EXPORT))]


@router.get("")
def browse(
    request: Request, db: DbSession, principal: Reader, query: Annotated[AuditQuery, Query()]
) -> Response:
    """Show the log. The view is recorded first, so it appears in its own result."""
    principal.audit.record(db, Action.AUDIT_VIEW, "audit_log")
    db.commit()
    page = paginate(db, filtered_records(query), AuditRecord, AuditRecord.id, query)
    context = {
        "page": page,
        "query": query,
        "emails": actor_emails(db, page.items),
        "through": newest_id(db),
        "actions": list(Action),
        "outcomes": list(Outcome),
    }
    return render(request, "audit/list.html", principal, **context)


@router.post("/verify")
def verify(request: Request, db: DbSession, principal: Verifier) -> Response:
    """Check the whole chain and report the first broken entry."""
    result = request.app.state.audit_trail.verify_chain(db)
    outcome = Outcome.SUCCESS if result.ok else Outcome.FAILURE
    principal.audit.record(db, Action.AUDIT_VERIFY, "audit_log", result.broken_id, outcome)
    db.commit()
    return render(request, "audit/verify.html", principal, result=result)


@router.get("/export")
def export(db: DbSession, principal: Exporter, query: Annotated[ExportQuery, Query()]) -> Response:
    """Download matching entries. The file's checksum is written to the log as well."""
    file = build_export(db, query)
    principal.audit.record(db, Action.AUDIT_EXPORT, "audit_log", f"{query.format}:{file.checksum}")
    db.commit()
    headers = {
        "Content-Disposition": f'attachment; filename="{file.name}"',
        "X-Checksum-SHA256": file.checksum,
    }
    return Response(file.content, media_type=file.media_type, headers=headers)


@router.get("/export/checksum")
def export_checksum(
    db: DbSession, _principal: Exporter, query: Annotated[ExportQuery, Query()]
) -> Response:
    """Download the checksum of an export in the format `sha256sum --check` reads."""
    file = build_export(db, query)
    headers = {"Content-Disposition": f'attachment; filename="{file.name}.sha256"'}
    return PlainTextResponse(f"{file.checksum}  {file.name}\n", headers=headers)
