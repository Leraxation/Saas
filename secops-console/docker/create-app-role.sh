#!/bin/sh
# Runs once, when the database volume is first created.
# The app signs in with this role. Migrations decide what it may touch.
set -eu
psql -v ON_ERROR_STOP=1 -v password="$APP_DB_PASSWORD" \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE secops_app LOGIN PASSWORD :'password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
SQL
