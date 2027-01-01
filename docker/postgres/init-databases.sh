#!/usr/bin/env bash
# Runs once, when the Postgres data volume is first created
# (official image: files in /docker-entrypoint-initdb.d/).
#
# Creates one database per component, each owned by its own login role:
#
#   database          role              used by
#   lakekeeper        lakekeeper        Iceberg REST catalog (Bronze metadata)
#   ducklake_silver   ducklake_silver   DuckLake catalog for Silver
#   ducklake_gold     ducklake_gold     DuckLake catalog for Gold
#   serving           serving           Gold copy for Power BI
#   airflow           airflow           Airflow metadata
#
# plus agent_ro: a login that may only read ducklake_gold (the AI analyst).
#
# Silver and Gold get separate databases (decision A1): Postgres permissions
# apply to a whole DuckLake catalog, so separate catalogs let the
# read-only agent role see Gold without seeing Silver.
#
# REVOKE CONNECT FROM PUBLIC: by default every role may connect to every
# database. We remove that so each role reaches only its own database.
set -euo pipefail

create_db() {
  local name=$1 password=$2
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
       -v name="$name" -v pw="$password" <<'SQL'
CREATE ROLE :"name" LOGIN PASSWORD :'pw';
CREATE DATABASE :"name" OWNER :"name";
REVOKE CONNECT ON DATABASE :"name" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"name" TO :"name";
SQL
  echo "created database and role: $name"
}

create_db lakekeeper      "$LAKEKEEPER_DB_PASSWORD"
create_db ducklake_silver "$DUCKLAKE_SILVER_DB_PASSWORD"
create_db ducklake_gold   "$DUCKLAKE_GOLD_DB_PASSWORD"
create_db serving         "$SERVING_DB_PASSWORD"
create_db airflow         "$AIRFLOW_DB_PASSWORD"

# Read-only role of the AI analyst (also run on existing volumes by `make agent-role`).
psql --username "$POSTGRES_USER" --dbname postgres -v pw="$AGENT_DB_PASSWORD" -f /opt/agent-role.sql
echo "created read-only role: agent_ro"
