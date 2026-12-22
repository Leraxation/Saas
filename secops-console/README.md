# SecOps Console

A web app where security teams track assets, findings, and incidents. Every
security-relevant action goes into an append-only, hash-chained audit log that auditors can
search, verify, and export.

Built with Python 3.12, FastAPI, SQLAlchemy, PostgreSQL, and server-rendered pages.

## Run it with Docker

```sh
cd secops-console
docker/init-env.sh admin@example.com auditor@example.com   # writes .env with random secrets
docker compose up --build
```

Open <http://localhost:8000>. The script prints a one-time setup token for each of the two
accounts, and they are also in `.env`.

Compose runs the migrations as the database owner, creates the first two accounts, then starts
the app as `secops_app`, a database role that can add audit rows but not change or delete them.

## Run it locally with SQLite

```sh
cd secops-console
python3.12 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements-dev.txt
docker/init-env.sh admin@example.com auditor@example.com
alembic upgrade head
python -m app.seed
uvicorn app.main:create_app --factory --no-access-log
```

SQLite is for development only. It has the same triggers, but no separate database role.

## Test it

```sh
pytest -q                                   # everything, on SQLite
pytest -q --cov --cov-report=term           # with coverage
ruff check . && ruff format --check .
pip-audit --require-hashes --disable-pip -r requirements.txt
```

To run the same tests on PostgreSQL, point them at a **disposable** server as a superuser. They
create and drop their own databases and set a test password on the `secops_app` role.

```sh
TEST_POSTGRES_URL=postgresql+psycopg://postgres:secret@localhost:5432/postgres pytest -q
```

## Roles

Anything not listed is denied, and so is any unknown role. The table lives in
`app/security/permissions.py`.

| Permission | Admin | Analyst | Auditor |
|---|---|---|---|
| Read assets, findings, incidents | yes | yes | yes |
| Write assets, findings, incidents | yes | yes | no |
| Read, verify, and export the audit log | yes | no | yes |
| Manage users | yes | no | no |
| Change system settings | yes | no | no |

MFA is required for admins and auditors and optional for analysts.

## Walkthrough

1. Go to `/setup`, enter the admin's token, and choose a password of 12 characters or more.
2. Sign in, scan the QR code with an authenticator app, and enter the code.
3. Add an asset, then a finding on it, then an incident linked to the finding. Add a comment.
4. Under **Users**, create an analyst. The page shows their setup token once.
5. In another browser, set up and sign in as the auditor. There are no add, edit, or delete
   buttons, and the server also refuses those requests.
6. Open **Audit log**. Your own view is the newest entry. Filter by actor, action, or date.
7. Download **CSV** and **CSV checksum** into one folder, then check the file:
   `sha256sum --check audit-log-*.sha256`
8. Press **Verify chain**. The log is intact.

To see tampering caught, act as someone who owns the database and delete an entry:

```sh
docker compose exec db psql -U secops_owner -d secops \
  -c "DELETE FROM audit_log WHERE id = 5"        # refused by the trigger
docker compose exec db psql -U secops_owner -d secops \
  -c "ALTER TABLE audit_log DISABLE TRIGGER USER" \
  -c "DELETE FROM audit_log WHERE id = 5" \
  -c "ALTER TABLE audit_log ENABLE TRIGGER USER"
```

Press **Verify chain** again and it reports entry 5. The damage is permanent by design, so do
this only on a demo. `docker compose down --volumes` deletes the demo and all its data.

## Behaviour worth knowing

- **First run:** seeding creates one admin and exactly one auditor, and does nothing once any
  user exists. Admins can assign the auditor role later, and each change is audited.
- **Finding workflow:** open → triaged or closed; triaged → mitigated, accepted, or closed;
  mitigated or accepted → triaged or closed; closed → open.
- **Deleting users:** this deactivates them, so audit entries keep a real actor.
- **Deleting assets:** an asset with findings cannot be deleted.
- **Retention:** the setting clears old sessions and sign-in attempts. Audit entries are
  always kept.

## Going to production

- Serve it over HTTPS behind a reverse proxy and set `BEHIND_TLS=true`.
- Set `FORWARDED_ALLOW_IPS` to the proxy's address, so rate limits see real client addresses.
- Limit request body size at the proxy.
- Store `AUDIT_ANCHOR_KEY` away from the database and its backups.
- Send the app's logs to another system. They contain each audit entry's ID and hash, which
  gives you an independent copy to compare with.
- Read the known limitations in [SECURITY.md](SECURITY.md).

`.env.example` explains every setting.
