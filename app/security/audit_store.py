from app.security.audit import append_event

FIELDS = ("ts", "actor", "action", "target", "outcome", "prev", "hash")
COLUMNS = ", ".join(FIELDS)


class AuditLog:
    """The audit log in SQLite. It can only be appended to and read.

    Use it inside `app.db.transaction`, whose write lock keeps the chain in order.
    Iterating yields the records that `fetch_audit_log` and `verify_chain` expect.
    """

    def __init__(self, conn):
        self._conn = conn

    def record(self, actor: str, action: str, target: str, outcome: str) -> dict:
        last = self._conn.execute(
            f"SELECT {COLUMNS} FROM audit_log ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        tail = [dict(last)] if last else []
        record = append_event(tail, actor, action, target, outcome)
        self._conn.execute(
            f"INSERT INTO audit_log ({COLUMNS}) VALUES (:ts, :actor, :action, :target, :outcome, :prev, :hash)",
            record,
        )
        return record

    def __iter__(self):
        for row in self._conn.execute(f"SELECT {COLUMNS} FROM audit_log ORDER BY seq"):
            yield dict(row)
