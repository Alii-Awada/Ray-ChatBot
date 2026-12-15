#!/bin/sh
# Runs once, when the Postgres volume is first created.
# chatbot_app is a NON-superuser so row-level security applies to the application.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_pw="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE chatbot_app LOGIN PASSWORD :'app_pw';
CREATE DATABASE chatbot_test;
SQL
