#!/bin/sh
# Writes .env from .env.example with random secrets. Refuses to overwrite an existing file.
# Usage: docker/init-env.sh admin@example.com auditor@example.com
set -eu
cd "$(dirname "$0")/.."

[ "$#" -eq 2 ] || { echo "usage: $0 ADMIN_EMAIL AUDITOR_EMAIL" >&2; exit 2; }
[ ! -e .env ] || { echo ".env already exists; remove it first if you mean to start over" >&2; exit 1; }

umask 077
random() { openssl rand -hex 32; }
while IFS= read -r line; do
  case "$line" in
    SECRET_KEY=|AUDIT_ANCHOR_KEY=|POSTGRES_PASSWORD=|APP_DB_PASSWORD=|*_SETUP_TOKEN=)
      printf '%s%s\n' "$line" "$(random)" ;;
    ADMIN_EMAIL=) printf '%s%s\n' "$line" "$1" ;;
    AUDITOR_EMAIL=) printf '%s%s\n' "$line" "$2" ;;
    *) printf '%s\n' "$line" ;;
  esac
done < .env.example > .env
echo "Wrote .env. The two one-time setup tokens are in it:"
grep _SETUP_TOKEN .env
