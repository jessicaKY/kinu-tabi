#!/usr/bin/env bash
set -euo pipefail
# Secret files are generated at installation, owned by the image's verified
# postgres UID and mode 0400; no secret value is embedded in this artifact.
export PGPASSWORD="$(cat /run/secrets/admin-password)"
export KINU_APP_PASSWORD="$(cat /run/secrets/app-password)"
psql -X -v ON_ERROR_STOP=1 --host /run/kinu-postgres --username kinu_local_admin --dbname kinu_test <<'SQL'
\getenv app_password KINU_APP_PASSWORD
CREATE ROLE kinuapp LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'app_password';
ALTER DATABASE kinu_test OWNER TO kinuapp;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE,CREATE ON SCHEMA public TO kinuapp;
SQL
unset PGPASSWORD KINU_APP_PASSWORD
