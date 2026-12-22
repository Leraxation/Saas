"""Create an account from the command line, for example the first admin.

Usage: python -m app.create_user USERNAME ROLE
"""

import argparse
import getpass
import os
import sys

from app.db import init_db, transaction
from app.security.audit_store import AuditLog
from app.security.users import UserExists, hash_password, insert_user, validate_new_user


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create an account for the security API.")
    parser.add_argument("username")
    parser.add_argument("role")
    args = parser.parse_args(argv)
    password = getpass.getpass("Password: ")  # prompted, so it stays out of shell history
    if getpass.getpass("Repeat password: ") != password:
        sys.exit("The passwords do not match.")
    try:
        validate_new_user(args.username, password, args.role)
    except ValueError as exc:
        sys.exit(f"Error: {exc}")
    db_path = os.environ.get("SECURITY_DB_PATH", "security.db")
    init_db(db_path)
    try:
        with transaction(db_path) as conn:
            insert_user(conn, args.username, hash_password(password), args.role)
            AuditLog(conn).record(
                "command line", "users:manage", f"{args.username} as {args.role}", "success"
            )
    except UserExists:
        sys.exit("Error: that username is already taken.")
    print(f"Created {args.username} as {args.role}.")


if __name__ == "__main__":
    main()
