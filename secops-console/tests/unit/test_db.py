from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import StatementError

from app.models import ThrottleEvent


def test_datetimes_round_trip_as_utc(db):
    local = datetime(2026, 1, 1, 4, 0, tzinfo=timezone(timedelta(hours=4)))
    db.add(ThrottleEvent(id=1, key="k", occurred_at=local))
    db.commit()
    db.expire_all()
    assert db.get(ThrottleEvent, 1).occurred_at == datetime(2026, 1, 1, tzinfo=UTC)


def test_naive_datetimes_are_refused(db):
    db.add(ThrottleEvent(key="k", occurred_at=datetime(2026, 1, 1)))
    with pytest.raises(StatementError):
        db.flush()
