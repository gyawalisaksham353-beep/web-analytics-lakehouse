"""The only file that opens the database: read-only logins, row cap and time limit (guide 9).

The agent reads Gold (DuckLake) at the last version whose tests all passed, saved by the
`transform` DAG, so it never sees a rebuild that is half done. Its two logins can only read, and
only Gold: PostgreSQL role `agent_ro` for the catalog (docker/postgres/agent-role.sql, 10 s
statement timeout) and a storage user for the files (docker/silo/policies/agent-gold-read.json).
Adapted from the Denzing retail agent (agent/db.py): Snowflake replaced, typed errors kept.
"""

import datetime as dt
import os
import threading
from decimal import Decimal
from typing import Any

import duckdb

MAX_ROWS = 50  # the model reads every row, and every row stays in the chat's history
TIMEOUT_SECONDS = 10
GOLD_FILES = "s3://lakehouse/gold/"


class QueryError(Exception):
    """A failed query, with its kind so the model knows what to try next."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind  # validation | timeout | permission | connection


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def connect() -> duckdb.DuckDBPyConnection:
    """Gold as catalog `gold`, read only, at its tested version (settings from env)."""
    env = os.environ
    try:
        con = duckdb.connect()
        for extension in ("httpfs", "postgres", "ducklake"):
            con.load_extension(extension)  # installed in the image
        # CREATE SECRET takes no parameters, so values are quoted literals.
        con.execute(
            "CREATE SECRET agent_catalog (TYPE postgres, HOST 'postgres', PORT 5432, "
            "DATABASE 'ducklake_gold', USER 'agent_ro', "
            f"PASSWORD {_quote(env['AGENT_DB_PASSWORD'])})"
        )
        con.execute(
            f"CREATE SECRET agent_gold (TYPE ducklake, METADATA_PATH '', DATA_PATH '{GOLD_FILES}', "
            "METADATA_PARAMETERS MAP {'TYPE': 'postgres', 'SECRET': 'agent_catalog'})"
        )
        con.execute(
            f"CREATE SECRET agent_files (TYPE s3, KEY_ID {_quote(env['MINIO_AGENT_USER'])}, "
            f"SECRET {_quote(env['MINIO_AGENT_PASSWORD'])}, ENDPOINT 'minio:9000', "
            f"URL_STYLE 'path', USE_SSL false, REGION 'local-01', SCOPE '{GOLD_FILES}')"
        )
        attach_tested_gold(con, "agent_gold")
        con.execute("USE gold.main")  # bare table names in run_readonly_sql read Gold
        # Nothing else may be reached from SQL: no other files, no network, no new extensions.
        con.execute(f"SET allowed_directories = ['{GOLD_FILES}']")
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
    except KeyError as missing:
        raise QueryError("connection", f"{missing.args[0]} is not set") from None
    except duckdb.Error as error:
        raise QueryError("connection", first_line(error)) from None
    return con


def attach_tested_gold(con: duckdb.DuckDBPyConnection, source: str) -> int:
    """Attach the DuckLake `source` as `gold`, fixed at its tested version; returns the version."""
    con.execute(f"ATTACH 'ducklake:{source}' AS newest (READ_ONLY)")
    try:
        row = con.execute("SELECT snapshot_id FROM newest.ops.tested_version").fetchone()
    except duckdb.CatalogException:
        row = None
    con.execute("DETACH newest")
    if row is None:
        raise QueryError("connection", "Gold has no tested version yet; run the transform DAG")
    con.execute(f"ATTACH 'ducklake:{source}' AS gold (READ_ONLY, SNAPSHOT_VERSION {row[0]})")
    return row[0]


def plain(value: Any) -> Any:
    """Decimals and dates as numbers and text that JSON can carry."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dt.date | dt.datetime | dt.time):
        return value.isoformat()
    return value


def fetch(
    con: duckdb.DuckDBPyConnection,
    sql: str,
    params: list | tuple = (),
    limit: int = MAX_ROWS,
    timeout_s: float = TIMEOUT_SECONDS,
) -> tuple[list[dict], bool]:
    """Run one query; at most `limit` rows, and whether more were cut off."""
    timer = threading.Timer(timeout_s, con.interrupt)
    timer.start()
    try:
        cursor = con.execute(sql, list(params))
        columns = [c[0] for c in cursor.description]
        rows = cursor.fetchmany(limit + 1)
    except duckdb.InterruptException:
        raise QueryError("timeout", f"the query ran longer than {timeout_s:g} s") from None
    except duckdb.PermissionException as error:
        raise QueryError("permission", first_line(error)) from None
    except (duckdb.IOException, duckdb.ConnectionException) as error:
        raise QueryError("connection", first_line(error)) from None
    except duckdb.Error as error:
        text = first_line(error)
        kind = "permission" if "permission denied" in text.lower() else "validation"
        raise QueryError(kind, text) from None
    finally:
        timer.cancel()
    clean = [{c: plain(v) for c, v in zip(columns, row, strict=True)} for row in rows[:limit]]
    return clean, len(rows) > limit


def loaded_range(
    con: duckdb.DuckDBPyConnection, catalog: str = "gold.main"
) -> tuple[dt.date, dt.date]:
    """First and last loaded session day: the agent's 'today' is the last one."""
    first, last = con.execute(
        f"SELECT min(session_date), max(session_date) FROM {catalog}.fct_sessions"  # noqa: S608
    ).fetchone()
    return first, last


def first_line(error: Exception) -> str:
    """The first line of an error: enough to act on. Never empty."""
    lines = [line.strip() for line in str(error).splitlines() if line.strip()]
    return lines[0] if lines else type(error).__name__
