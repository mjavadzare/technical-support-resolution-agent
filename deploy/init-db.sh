#!/bin/sh
set -eu
# Quoted psql interpolation keeps credentials out of SQL syntax and command arguments.
psql --username "$POSTGRES_USER" --dbname postgres --set ON_ERROR_STOP=1 <<'SQL'
\getenv app_password APP_DB_PASSWORD
\getenv app_database APP_DB_NAME
CREATE ROLE support_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
CREATE DATABASE :"app_database" OWNER support_app;
SQL
