"""Paging, sorting, and lookups shared by all list and detail pages."""

from collections.abc import Sequence
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import ColumnElement, Select, case, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.db import Base
from app.models.work import Level
from app.schemas.common import ListQuery

PAGE_SIZE = 25


@dataclass(frozen=True)
class Page[T]:
    """One page of results."""

    items: Sequence[T]
    number: int
    total: int

    @property
    def count(self) -> int:
        """Return how many pages there are, counting an empty list as one."""
        return max(1, -(-self.total // PAGE_SIZE))


def by_level(column: InstrumentedAttribute[str]) -> ColumnElement[int]:
    """Sort levels by seriousness instead of alphabetically."""
    return case({str(level): rank for rank, level in enumerate(Level)}, value=column, else_=-1)


def paginate[T: Base](
    db: Session,
    statement: Select[tuple[T]],
    model: type[T],
    order_by: ColumnElement | InstrumentedAttribute,
    query: ListQuery,
) -> Page[T]:
    """Run a filtered query for one page, with the ID as a stable tiebreaker."""
    total = db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    keys = (order_by, model.id)
    ordering = [key.desc() if query.direction == "desc" else key.asc() for key in keys]
    window = statement.order_by(*ordering).limit(PAGE_SIZE).offset((query.page - 1) * PAGE_SIZE)
    return Page(db.scalars(window).unique().all(), query.page, total)


def get_or_404[T: Base](db: Session, model: type[T], record_id: int) -> T:
    """Load one record or answer 404."""
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(404)
    return record
