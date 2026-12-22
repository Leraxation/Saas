import hashlib
import json
import threading

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import build_session_factory, check_audit_privileges
from app.models import AuditRecord
from app.security.audit import GENESIS_HASH, Action, compute_hash

TRIGGERS = {
    "audit_log": ["audit_log_no_update", "audit_log_no_delete", "audit_log_no_change"],
    "audit_anchor": ["audit_anchor_no_delete", "audit_anchor_forward"],
}


@pytest.fixture
def filled(db, trail, source):
    trail.initialise(db)
    for number in range(1, 7):
        source.record(db, Action.ASSET_CREATE, "asset", number)
    db.commit()
    return db


def tamper(owner_engine, *statements):
    """Act as an attacker who owns the database: drop the triggers, then edit."""
    postgres = owner_engine.dialect.name == "postgresql"
    with owner_engine.begin() as connection:
        for table, names in TRIGGERS.items():
            for name in names:
                on_table = f" ON {table}" if postgres else ""
                connection.execute(text(f"DROP TRIGGER IF EXISTS {name}{on_table}"))
        for statement in statements:
            connection.execute(text(statement))


def test_untouched_chain_verifies(filled, trail):
    result = trail.verify_chain(filled)
    assert result.ok
    assert result.checked == 6


def test_hash_matches_the_documented_format(filled):
    first, second = filled.get(AuditRecord, 1), filled.get(AuditRecord, 2)
    assert first.prev_hash == GENESIS_HASH == "0" * 64
    assert second.prev_hash == first.hash
    body = {
        "id": 1,
        "timestamp": first.timestamp.isoformat(timespec="microseconds"),
        "actor_id": 1,
        "actor_role": "admin",
        "action": "asset.create",
        "target_type": "asset",
        "target_id": "1",
        "outcome": "success",
        "request_id": "r-1",
        "source_ip": None,
        "prev_hash": GENESIS_HASH,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    assert first.hash == hashlib.sha256(canonical.encode()).hexdigest()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_log SET outcome = 'failure' WHERE id = 3",
        "DELETE FROM audit_log WHERE id = 3",
        "UPDATE audit_anchor SET last_id = 2",
        "DELETE FROM audit_anchor",
    ],
)
@pytest.mark.parametrize("connection_name", ["engine", "owner_engine"])
def test_database_rejects_changes(filled, trail, request, connection_name, statement):
    engine = request.getfixturevalue(connection_name)
    with pytest.raises(DBAPIError), engine.begin() as connection:
        connection.execute(text(statement))
    assert trail.verify_chain(filled).ok


def test_sqlite_replace_cannot_overwrite_a_row(filled, engine):
    if engine.dialect.name != "sqlite":
        pytest.skip("INSERT OR REPLACE exists only in SQLite")
    statement = "INSERT OR REPLACE INTO audit_log SELECT * FROM audit_log WHERE id = 3"
    with pytest.raises(DBAPIError), engine.begin() as connection:
        connection.execute(text(statement))


def test_postgres_truncate_is_rejected(filled, owner_engine):
    if owner_engine.dialect.name != "postgresql":
        pytest.skip("SQLite has no TRUNCATE")
    with pytest.raises(DBAPIError), owner_engine.begin() as connection:
        connection.execute(text("TRUNCATE audit_log"))


def test_startup_check_rejects_a_role_that_can_change_the_log(engine, owner_engine):
    check_audit_privileges(engine)
    if owner_engine.dialect.name == "postgresql":
        with pytest.raises(RuntimeError):
            check_audit_privileges(owner_engine)


@pytest.mark.parametrize("broken_id", range(1, 7))
def test_editing_any_record_reports_its_id(filled, trail, owner_engine, broken_id):
    tamper(owner_engine, f"UPDATE audit_log SET actor_role = 'x' WHERE id = {broken_id}")
    assert trail.verify_chain(filled).broken_id == broken_id


@pytest.mark.parametrize("broken_id", range(1, 7))
def test_removing_any_record_reports_its_id(filled, trail, owner_engine, broken_id):
    tamper(owner_engine, f"DELETE FROM audit_log WHERE id = {broken_id}")
    assert trail.verify_chain(filled).broken_id == broken_id


def test_removing_everything_is_reported(filled, trail, owner_engine):
    tamper(owner_engine, "DELETE FROM audit_log")
    assert trail.verify_chain(filled).broken_id == 1


def test_removed_end_is_still_reported_after_new_entries(filled, trail, source, owner_engine):
    tamper(owner_engine, "DELETE FROM audit_log WHERE id >= 5")
    source.record(filled, Action.LOGOUT)
    filled.commit()
    assert trail.verify_chain(filled).broken_id == 5


def test_moving_the_anchor_back_is_reported_even_after_new_entries(
    filled, trail, source, owner_engine
):
    tamper(
        owner_engine,
        "DELETE FROM audit_log WHERE id >= 5",
        "UPDATE audit_anchor SET last_id = 4,"
        " last_hash = (SELECT hash FROM audit_log WHERE id = 4)",
    )
    assert trail.verify_chain(filled).broken_id == 5
    source.record(filled, Action.LOGOUT)
    filled.commit()
    assert not trail.verify_chain(filled).ok


def test_missing_anchor_is_reported(filled, trail, owner_engine):
    tamper(owner_engine, "DELETE FROM audit_anchor")
    assert not trail.verify_chain(filled).ok


def test_rewriting_the_last_record_with_a_fresh_hash_is_reported(filled, trail, owner_engine):
    record = filled.get(AuditRecord, 6)
    filled.expunge(record)
    filled.commit()  # release locks before the tampering connection needs them
    record.outcome = "failure"
    tamper(
        owner_engine,
        f"UPDATE audit_log SET outcome = 'failure', hash = '{compute_hash(record)}' WHERE id = 6",
    )
    assert trail.verify_chain(filled).broken_id == 6


def test_record_inserted_behind_the_application_is_reported(filled, trail, engine):
    statement = (
        "INSERT INTO audit_log SELECT 7, timestamp, actor_id, actor_role, action, target_type,"
        " target_id, outcome, request_id, source_ip, hash, 'forged' FROM audit_log WHERE id = 6"
    )
    with engine.begin() as connection:
        connection.execute(text(statement))
    assert trail.verify_chain(filled).broken_id == 7


def test_appending_needs_an_initialised_log(db, source):
    with pytest.raises(RuntimeError, match="not initialised"):
        source.record(db, Action.LOGIN)


def test_parallel_writers_do_not_fork_the_chain(filled, trail, source, engine):
    factory = build_session_factory(engine)
    errors = []

    def write():
        try:
            for _ in range(10):
                with factory() as session:
                    source.record(session, Action.ASSET_UPDATE, "asset", 1)
                    session.commit()
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=write) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    result = trail.verify_chain(filled)
    assert result.ok
    assert result.checked == 66


def test_secrets_in_a_target_are_redacted(filled, source):
    record = source.record(filled, Action.ASSET_UPDATE, "asset", "password=S3ntinel")
    assert "S3ntinel" not in record.target_id
