#!/bin/sh
(
  set -eu
  case "$POSTGRES_PASSWORD:$KL_APP_PASSWORD" in
    *replace-with-*) echo "Generate both database passwords before starting Compose." >&2; exit 1 ;;
  esac
  if [ "$KL_APP_USER" = postgres ] || [ "$POSTGRES_PASSWORD" = "$KL_APP_PASSWORD" ] ||
     [ "${#POSTGRES_PASSWORD}" -lt 16 ] || [ "${#KL_APP_PASSWORD}" -lt 16 ]; then
    echo "Use a separate unprivileged app role and two strong passwords." >&2
    exit 1
  fi
  psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --no-psqlrc --set ON_ERROR_STOP=1 <<'SQL'
\getenv app_user KL_APP_USER
\getenv app_password KL_APP_PASSWORD
\getenv app_db POSTGRES_DB
SELECT format('CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L',
              :'app_user', :'app_password') \gexec
SELECT format('ALTER DATABASE %I OWNER TO %I', :'app_db', :'app_user') \gexec
SELECT format('REVOKE CONNECT ON DATABASE %I FROM PUBLIC', :'app_db') \gexec
SQL
)
