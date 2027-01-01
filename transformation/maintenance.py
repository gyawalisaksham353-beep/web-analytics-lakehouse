"""Weekly clean-up of the Silver and Gold DuckLake catalogs.

    rewrite   write files anew when most of their rows were deleted by later rebuilds
    merge     join each table's small files into larger ones; old versions stay readable
    expire    forget versions older than KEEP_DAYS: time travel ends there, for good.
              Gold's tested version, which the AI analyst reads, is kept at any age
    clean up  delete files that no version has used for GRACE_DAYS

The grace period protects a reader (such as `publish`) that still has an old file open.
Writers are kept away by the Airflow pool `lake_writer`.
"""

from __future__ import annotations

import logging

import duckdb

from transformation.pipeline import attach_lake

log = logging.getLogger(__name__)

LAYERS = ("silver", "gold")
KEEP_DAYS = 14
GRACE_DAYS = 1
REWRITE_ABOVE = 0.5  # share of deleted rows; keeps dead rows below the live ones


def connect(layer: str) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    attach_lake(con, layer)
    return con


def row_counts(con: duckdb.DuckDBPyConnection, layer: str) -> dict[str, int]:
    tables = con.execute(
        "SELECT schema_name, table_name FROM duckdb_tables() WHERE database_name = ? ORDER BY ALL",
        [layer],
    ).fetchall()
    return {
        f"{schema}.{table}": con.execute(
            f'SELECT count(*) FROM {layer}."{schema}"."{table}"'  # noqa: S608 - names from the catalog
        ).fetchone()[0]
        for schema, table in tables
    }


def stats(con: duckdb.DuckDBPyConnection, layer: str) -> dict[str, int]:
    """Files and bytes: read by the current version, and kept for all versions."""
    row = con.execute(
        f"""
        SELECT count(*) FILTER (WHERE end_snapshot IS NULL),
               coalesce(sum(file_size_bytes) FILTER (WHERE end_snapshot IS NULL), 0)::BIGINT,
               count(*),
               coalesce(sum(file_size_bytes), 0)::BIGINT,
               (SELECT count(*) FROM ducklake_snapshots('{layer}'))
        FROM __ducklake_metadata_{layer}.ducklake_data_file
        """  # noqa: S608 - layer is one of LAYERS
    ).fetchone()
    names = ("current_files", "current_bytes", "all_files", "all_bytes", "versions")
    return dict(zip(names, row, strict=True))


def versions_to_expire(con: duckdb.DuckDBPyConnection, layer: str) -> list[int]:
    """Versions older than KEEP_DAYS, without the newest and the tested one."""
    keep = [con.execute(f"SELECT id FROM {layer}.current_snapshot()").fetchone()[0]]  # noqa: S608
    has_tested = con.execute(
        "SELECT count(*) FROM duckdb_tables() "
        "WHERE database_name = ? AND schema_name = 'ops' AND table_name = 'tested_version'",
        [layer],
    ).fetchone()[0]
    if has_tested:
        rows = con.execute(f"SELECT snapshot_id FROM {layer}.ops.tested_version").fetchall()  # noqa: S608
        keep += [row[0] for row in rows]
    rows = con.execute(
        f"SELECT snapshot_id FROM ducklake_snapshots('{layer}') "  # noqa: S608
        f"WHERE snapshot_time < now() - INTERVAL {KEEP_DAYS} DAY ORDER BY 1"
    ).fetchall()
    return [row[0] for row in rows if row[0] not in keep]


def maintain(con: duckdb.DuckDBPyConnection, layer: str) -> dict:
    """Rewrite, merge, expire, clean up one catalog; returns its size before and after."""
    before, rows = stats(con, layer), row_counts(con, layer)

    con.execute(f"CALL ducklake_rewrite_data_files('{layer}', delete_threshold => {REWRITE_ABOVE})")
    con.execute(f"CALL ducklake_merge_adjacent_files('{layer}')")
    # Checked before anything is deleted, while the old files still exist.
    merged = row_counts(con, layer)
    if merged != rows:
        raise RuntimeError(
            f"{layer}: rows changed by the rewrite or merge, from {rows} to {merged}"
        )

    old = versions_to_expire(con, layer)
    if old:
        con.execute(f"CALL ducklake_expire_snapshots('{layer}', versions => {old})")
    deleted = con.execute(
        f"CALL ducklake_cleanup_old_files('{layer}', "
        f"older_than => now() - INTERVAL {GRACE_DAYS} DAY)"
    ).fetchall()

    result = {"before": before, "after": stats(con, layer), "deleted_files": len(deleted)}
    log.info("maintenance of %s: %s", layer, result)
    return result
