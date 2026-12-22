"""Filters for browsing and exporting the audit log."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.common import Blankable, ListQuery, SearchText
from app.security.audit import Action, Outcome

FilterDate = Annotated[date | None, Field(ge=date(2000, 1, 1), le=date(9000, 1, 1)), Blankable]


class AuditFilter(BaseModel):
    """Which entries to include. Both dates are whole UTC days, inclusive."""

    actor: SearchText = None
    action: Annotated[Action | None, Blankable] = None
    outcome: Annotated[Outcome | None, Blankable] = None
    date_from: FilterDate = None
    date_to: FilterDate = None


class AuditQuery(AuditFilter, ListQuery):
    """Filters plus paging. Entries are always in ID order."""


class ExportQuery(AuditFilter):
    """Filters plus the format and last entry, which together fix the exact file bytes."""

    format: Literal["csv", "json"]
    through: Annotated[int, Field(ge=1, le=2**63 - 1)]
