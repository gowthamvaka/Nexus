#!/bin/sh
(
  set -eu
  if [ -n "${APP_PASSWORD_FILE:-}" ]; then
    APP_PASSWORD="$(cat "$APP_PASSWORD_FILE")"
    export APP_PASSWORD
  fi
  : "${APP_PASSWORD:?APP_PASSWORD or APP_PASSWORD_FILE required}"
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f /opt/nexus/init.sql
)
