-- Read-only login for the AI analyst: it may only read Gold's DuckLake catalog (decision 29).
-- The Gold files have their own read-only login (scripts/bootstrap_storage.sh).
-- Idempotent: run on a fresh volume by init-databases.sh, and on an existing one by `make agent-role`.
-- The password comes in as a psql variable (-v pw=...), never written in a file.
\set ON_ERROR_STOP on

SELECT 'CREATE ROLE agent_ro LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'agent_ro') \gexec
ALTER ROLE agent_ro LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD :'pw';
-- Defence in depth: even a statement that slipped through could not write, or run long.
ALTER ROLE agent_ro SET default_transaction_read_only = on;
ALTER ROLE agent_ro SET statement_timeout = '10s';

-- Until 2026-12-31 the analyst read the Power BI copy; take that access away. This comes before
-- the grants: DROP OWNED also removes the role's CONNECT on every database.
\connect serving
DROP OWNED BY agent_ro;

\connect ducklake_gold
GRANT CONNECT ON DATABASE ducklake_gold TO agent_ro;
GRANT USAGE ON SCHEMA public TO agent_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO agent_ro;
-- DuckLake adds catalog tables over time (small inserts are stored in tables of their own).
ALTER DEFAULT PRIVILEGES FOR ROLE ducklake_gold IN SCHEMA public GRANT SELECT ON TABLES TO agent_ro;
