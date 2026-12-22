import hashlib
import json
from datetime import datetime, timezone

from app.security.permissions import require

GENESIS_HASH = "0" * 64

def _hash_record(record: dict) -> str:
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

def append_event(store: list, actor: str, action: str, target: str, outcome: str) -> dict:
    prev_hash = store[-1]["hash"] if store else GENESIS_HASH
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "actor": actor,
        "action": action,
        "target": target,
        "outcome": outcome,
        "prev": prev_hash,
    }
    record["hash"] = _hash_record({k: v for k, v in record.items() if k != "hash"})
    store.append(record)
    return dict(record)  # a copy, so callers can't change the stored entry

@require("audit:read")
def fetch_audit_log(user, store):
    return [dict(record) for record in store]  # copies, so callers can't change stored entries

def verify_chain(store: list) -> bool:
    """Check that every entry matches its hash and links to the entry before it.

    Detects entries that were edited, reordered, or removed from the start or middle.
    It cannot detect entries removed from the end, or a log rewritten with
    recomputed hashes: that needs a signing key or a copy of the latest hash
    kept outside the log.
    """
    prev = GENESIS_HASH
    for record in store:
        body = {k: v for k, v in record.items() if k != "hash"}
        if record.get("prev") != prev or _hash_record(body) != record.get("hash"):
            return False
        prev = record["hash"]
    return True
