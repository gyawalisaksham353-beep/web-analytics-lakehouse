"""Copy Gold (DuckLake) to PostgreSQL `serving`, schema `gold`, for Power BI.

Power BI must never see half a copy, so:
1. read one DuckLake snapshot, so every table comes from the same Gold version;
2. copy the Ossie datasets into a new schema `gold_next`;
3. check each copied table's row count against Gold;
4. in one PostgreSQL transaction, drop `gold` and rename `gold_next` to `gold`.
A failure in steps 2-3 leaves the old `gold` untouched (the next run drops `gold_next`).
"""

import os

import duckdb

from semantic.drift import table_name


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def tables_from_model(model: dict) -> list[str]:
    """The Gold tables the Ossie model uses: exactly what Power BI reads."""
    return [table_name(d) for d in model["datasets"]]


def copy_statements(
    tables: list[str],
    snapshot: int | None = None,
    source: str = "gold.main",
    target: str = "serving",
) -> list[str]:
    """Statements that rebuild `<target>.gold_next` from the source tables."""
    at = f" AT (VERSION => {int(snapshot)})" if snapshot is not None else ""
    statements = [
        f"DROP SCHEMA IF EXISTS {target}.gold_next CASCADE",
        f"CREATE SCHEMA {target}.gold_next",
    ]
    statements += [
        f"CREATE TABLE {target}.gold_next.{t} AS SELECT * FROM {source}.{t}{at}"  # noqa: S608
        for t in tables
    ]
    return statements


def swap_statement() -> str:
    """Run inside PostgreSQL: all steps commit together or not at all."""
    return (
        "BEGIN; DROP SCHEMA IF EXISTS gold CASCADE; ALTER SCHEMA gold_next RENAME TO gold; COMMIT;"
    )


def _count(con: duckdb.DuckDBPyConnection, table: str) -> int:
    return con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608 - from the model


def publish_copy(
    con: duckdb.DuckDBPyConnection,
    tables: list[str],
    snapshot: int | None = None,
    source: str = "gold.main",
    target: str = "serving",
) -> dict[str, int]:
    """Copy into gold_next and check row counts; returns rows per table. Raises on any mismatch."""
    for statement in copy_statements(tables, snapshot, source, target):
        con.execute(statement)
    at = f" AT (VERSION => {int(snapshot)})" if snapshot is not None else ""
    counts = {}
    for t in tables:
        copied, expected = _count(con, f"{target}.gold_next.{t}"), _count(con, f"{source}.{t}{at}")
        if copied != expected:
            raise RuntimeError(f"{t}: copied {copied} rows, Gold has {expected}")
        counts[t] = copied
    return counts


def connect() -> duckdb.DuckDBPyConnection:
    """Gold DuckLake (read only) as `gold`, PostgreSQL serving as `serving`; secrets from env."""
    env = os.environ
    con = duckdb.connect()
    for extension in ("httpfs", "postgres", "ducklake"):
        con.load_extension(extension)  # preinstalled in the image
    # CREATE SECRET takes no parameters, so values are quoted literals.
    con.execute(
        "CREATE SECRET pg_gold (TYPE postgres, HOST 'postgres', PORT 5432, "
        "DATABASE 'ducklake_gold', USER 'ducklake_gold', "
        f"PASSWORD {_quote(env['DUCKLAKE_GOLD_DB_PASSWORD'])})"
    )
    con.execute(
        "CREATE SECRET lake_gold (TYPE ducklake, METADATA_PATH '', "
        "DATA_PATH 's3://lakehouse/gold/', "
        "METADATA_PARAMETERS MAP {'TYPE': 'postgres', 'SECRET': 'pg_gold'})"
    )
    con.execute(
        f"CREATE SECRET s3_gold (TYPE s3, KEY_ID {_quote(env['MINIO_TRANSFORM_USER'])}, "
        f"SECRET {_quote(env['MINIO_TRANSFORM_PASSWORD'])}, ENDPOINT 'minio:9000', "
        "URL_STYLE 'path', USE_SSL false, REGION 'local-01', SCOPE 's3://lakehouse/gold/')"
    )
    con.execute(
        "CREATE SECRET pg_serving (TYPE postgres, HOST 'postgres', PORT 5432, DATABASE 'serving', "
        f"USER 'serving', PASSWORD {_quote(env['SERVING_DB_PASSWORD'])})"
    )
    con.execute("ATTACH 'ducklake:lake_gold' AS gold (READ_ONLY)")
    con.execute("ATTACH '' AS serving (TYPE postgres, SECRET pg_serving)")
    return con


def publish(con: duckdb.DuckDBPyConnection, tables: list[str]) -> dict[str, int]:
    """Copy, check, swap; returns the row counts now in serving.gold."""
    snapshot = con.execute("FROM gold.current_snapshot()").fetchone()[0]
    counts = publish_copy(con, tables, snapshot)
    con.execute(f"CALL postgres_execute('serving', {_quote(swap_statement())})")
    con.execute("CALL pg_clear_cache()")  # DuckDB caches the old schema list
    published = {t: _count(con, f"serving.gold.{t}") for t in tables}
    if published != counts:
        raise RuntimeError(f"after the swap serving.gold has {published}, expected {counts}")
    return published
