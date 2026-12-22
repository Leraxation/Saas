# SecOps Console

A defensive security app: assets, findings, incidents, and a tamper-evident audit log.

## Security rules (must follow)

- Deny by default: every route depends on exactly one guard from `app/security/guards.py`.
  The app refuses to start otherwise.
- Roles: admin, analyst, auditor. Only admins and auditors may read the full audit log.
- The auditor role is READ-ONLY. Never grant it write permissions.
- The audit log is append-only and hash-chained. Never add UPDATE or DELETE paths for it.
- Never log passwords, tokens, or secrets.
- All permission logic lives in `app/security/`. Never compare roles anywhere else; ask
  `has_permission`, `requires_mfa`, or `principal.can`.
- Defensive features only. No scanners, exploit tools, or anything that reaches other systems.

## Commands

Run these from `secops-console/`.

- Tests: `pytest -q`
- Tests on PostgreSQL: `TEST_POSTGRES_URL=postgresql+psycopg://… pytest -q` (disposable server)
- Coverage: `pytest -q --cov --cov-report=term` (keep `app/security/` at 85% or more)
- Lint: `ruff check .` and `ruff format --check .`
- Migrate: `alembic upgrade head`
- Run: `uvicorn app.main:create_app --factory --no-access-log`
- Change a dependency: edit `requirements.in` or `requirements-dev.in`, then
  `pip-compile --generate-hashes --strip-extras --allow-unsafe -o requirements.txt requirements.in`
  and the same for the dev file, with `-c requirements.txt`.

## Conventions

- Record a change with `principal.audit.record(...)` before `db.commit()`, so both commit together.
  Never call `db.commit()` between them.
- Take the audit lock last: write business rows first, then the audit entry.
- Get the time from `app/clock.py`, so tests can move it.
- A new table needs a model, a migration, and a grant to `secops_app` in that migration.
- Text from users uses the types in `app/schemas/common.py`, which reject control characters.
- HTML forms can only POST, so updates and deletes accept POST next to PUT and DELETE.
- No inline scripts or styles; the Content-Security-Policy blocks them.
- Never edit a migration that has been merged.
