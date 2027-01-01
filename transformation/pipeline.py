"""The three steps that rebuild Silver and Gold from Bronze.

    plan     compare Bronze with the control table, pick the dates to rebuild
    build    Silver: dbt run per range, dbt test once; restore dates that failed.
             Gold: rebuild the dates Silver published, then test Gold.
    record   write one control row per built date; if none failed, save Gold's version
             as the tested one, which is the version the AI analyst reads

A date whose Silver fails keeps its last good Silver rows: they are copied back from
the DuckLake snapshot taken before the build (time travel). If Gold fails, Silver
keeps its new rows (Gold is rebuilt from Silver) and the dates are recorded as
failed, so the next run builds them again. Gold is not rolled back: rows written by
a failed Gold step stay in the newest version until the next good run.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import subprocess
from pathlib import Path

import duckdb

from transformation import planning
from transformation.planning import ControlRow

log = logging.getLogger(__name__)

CONTROL_TABLE = "silver.ops.silver_build_control"
SILVER_TABLES = ("silver.main.slv_sessions", "silver.main.slv_hits", "silver.main.slv_hit_products")
BRONZE_AUDIT_TABLE = "bronze.ga.ingest_audit"
TESTED_TABLE = "gold.ops.tested_version"  # one row; also read by ai_agent/agent/db.py


# --- Connections ---


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def attach_lake(con: duckdb.DuckDBPyConnection, layer: str) -> None:
    """Attach the DuckLake catalog `silver` or `gold`, as dbt/profiles.yml does."""
    for extension in ("httpfs", "postgres", "ducklake"):
        con.load_extension(extension)  # preinstalled in the image
    env = os.environ
    # Secrets come from the environment; CREATE SECRET takes no parameters.
    con.execute(
        f"CREATE SECRET pg_{layer} (TYPE postgres, HOST 'postgres', PORT 5432, "
        f"DATABASE 'ducklake_{layer}', USER 'ducklake_{layer}', "
        f"PASSWORD {_quote(env[f'DUCKLAKE_{layer.upper()}_DB_PASSWORD'])})"
    )
    con.execute(
        f"CREATE SECRET lake_{layer} (TYPE ducklake, METADATA_PATH '', "
        f"DATA_PATH 's3://lakehouse/{layer}/', "
        f"METADATA_PARAMETERS MAP {{'TYPE': 'postgres', 'SECRET': 'pg_{layer}'}})"
    )
    con.execute(
        f"CREATE SECRET s3_{layer} (TYPE s3, "
        f"KEY_ID {_quote(env['MINIO_TRANSFORM_USER'])}, "
        f"SECRET {_quote(env['MINIO_TRANSFORM_PASSWORD'])}, "
        "ENDPOINT 'minio:9000', URL_STYLE 'path', USE_SSL false, REGION 'local-01', "
        f"SCOPE 's3://lakehouse/{layer}/')"
    )
    con.execute(f"ATTACH 'ducklake:lake_{layer}' AS {layer}")


def connect() -> duckdb.DuckDBPyConnection:
    """Open Bronze (read only) and Silver."""
    con = duckdb.connect()
    for extension in ("iceberg", "avro"):
        con.load_extension(extension)  # preinstalled in the image
    con.execute(
        "ATTACH 'bronze' AS bronze (TYPE iceberg, "
        "ENDPOINT 'http://lakekeeper:8181/catalog', AUTHORIZATION_TYPE 'none', READ_ONLY)"
    )
    attach_lake(con, "silver")
    return con


# --- State ---


def bronze_fingerprints(con: duckdb.DuckDBPyConnection) -> dict[dt.date, str | None]:
    """Per Bronze date: the time of its latest audit, or None if that audit failed.

    Every load is followed by an audit, so a reload gives a new time. The batch ID
    is not enough: a rerun of the same Airflow run reuses it.
    """
    rows = con.execute(
        f"""
        SELECT load_date, status, audited_at
        FROM {BRONZE_AUDIT_TABLE}
        QUALIFY row_number() OVER (PARTITION BY load_date ORDER BY audited_at DESC) = 1
        """  # noqa: S608 - table name is a constant
    ).fetchall()
    return {
        date: audited_at.isoformat() if status == "ok" else None
        for date, status, audited_at in rows
    }


def ensure_control_table(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("CREATE SCHEMA IF NOT EXISTS silver.ops")
    con.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {CONTROL_TABLE} (
            session_date       DATE        NOT NULL,
            bronze_fingerprint VARCHAR     NOT NULL,  -- latest Bronze audit time
            model_version      VARCHAR     NOT NULL,  -- hash of the Silver dbt files
            status             VARCHAR     NOT NULL,  -- published or failed
            run_id             VARCHAR     NOT NULL,  -- Airflow run that built it
            built_at           TIMESTAMPTZ NOT NULL,
            message            VARCHAR
        )
        """
    )


def control_rows(con: duckdb.DuckDBPyConnection) -> dict[dt.date, ControlRow]:
    rows = con.execute(
        f"SELECT session_date, bronze_fingerprint, model_version, status FROM {CONTROL_TABLE}"  # noqa: S608
    ).fetchall()
    return {
        date: ControlRow(fingerprint, version, status)
        for date, fingerprint, version, status in rows
    }


def current_snapshot(con: duckdb.DuckDBPyConnection) -> int:
    return con.execute("SELECT * FROM ducklake_current_snapshot('silver')").fetchone()[0]


# --- Steps ---


def plan(project_dir: Path) -> dict:
    """Pick the dates to rebuild. Returns plain data, for Airflow to pass on."""
    con = connect()
    ensure_control_table(con)
    bronze = bronze_fingerprints(con)
    control = control_rows(con)
    version = planning.model_version(project_dir)

    reasons = planning.dates_to_build(bronze, control, version)
    result = {
        "model_version": version,
        # Restore point if a date fails. Taken here, so a retried build still
        # restores to the state before the first attempt.
        "snapshot": current_snapshot(con),
        "dates": {str(d): {"fingerprint": bronze[d], "reason": r} for d, r in reasons.items()},
        "ranges": [[str(a), str(b)] for a, b in planning.to_ranges(reasons)],
        "held_back": [str(d) for d in planning.held_back(bronze, control, reasons)],
    }
    counts: dict[str, int] = {}
    for reason in reasons.values():
        counts[reason] = counts.get(reason, 0) + 1
    log.info(
        "plan: %d of %d Bronze dates to build %s, ranges %s, held back %s",
        len(reasons),
        len(bronze),
        counts,
        result["ranges"],
        result["held_back"],
    )
    return result


def build(planned: dict) -> dict[str, str]:
    """Build the planned dates in Silver, then Gold. Returns {date: error} for failed dates.

    dbt tests read whole tables and cannot say which date broke them, so a test
    failure fails every date built in this run. A normal run builds one date.
    """
    failed: dict[str, str] = {}
    built: list[str] = []
    for start, end in planned["ranges"]:
        dates = _days(start, end)
        if run_dbt(["run", "--select", "silver", *_window(start, end)]):
            built += dates
        else:
            failed.update(dict.fromkeys(dates, f"dbt run failed for {start}..{end}"))
    if built:
        held = planned["held_back"] + sorted(failed)
        if not run_dbt(planning.silver_test_args(held)):
            failed.update(dict.fromkeys(built, "dbt test failed"))

    if failed:
        snapshot = planned["snapshot"]
        restore(connect(), sorted(failed), snapshot)
        failed = {d: f"{msg}; kept rows of snapshot {snapshot}" for d, msg in failed.items()}

    # Gold for the dates Silver published. Not restored on failure: Silver is right,
    # and the dates are retried next run because they are recorded as failed.
    published = [d for d in built if d not in failed]
    for step in planning.gold_steps(
        [
            [str(a), str(b)]
            for a, b in planning.to_ranges(dt.date.fromisoformat(d) for d in published)
        ]
    ):
        if not run_dbt(step):
            failed.update(
                dict.fromkeys(published, f"Gold failed at dbt {step[0]}; Silver rows are new")
            )
            break
    log.info("build: %d published, %d failed", len(planned["dates"]) - len(failed), len(failed))
    return failed


def record(planned: dict, failed: dict[str, str], run_id: str) -> None:
    """Write one control row per planned date, in one commit."""
    built_at = dt.datetime.now(dt.UTC)
    rows = [
        (
            date,
            info["fingerprint"],
            planned["model_version"],
            planning.FAILED if date in failed else planning.PUBLISHED,
            run_id,
            built_at,
            failed.get(date, info["reason"]),
        )
        for date, info in planned["dates"].items()
    ]
    if not rows:
        return
    con = connect()
    con.execute("BEGIN")
    con.execute(
        f"DELETE FROM {CONTROL_TABLE} WHERE session_date IN (SELECT unnest(?::DATE[]))",  # noqa: S608
        [[row[0] for row in rows]],
    )
    con.executemany(f"INSERT INTO {CONTROL_TABLE} VALUES (?, ?, ?, ?, ?, ?, ?)", rows)  # noqa: S608
    con.execute("COMMIT")
    log.info("record: %d control rows written", len(rows))
    if not failed:
        gold = duckdb.connect()
        attach_lake(gold, "gold")
        mark_gold_tested(gold, run_id)


def mark_gold_tested(con: duckdb.DuckDBPyConnection, run_id: str) -> int:
    """Save Gold's current version as the tested one. Call only after all Gold tests passed."""
    con.execute("CREATE SCHEMA IF NOT EXISTS gold.ops")
    con.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {TESTED_TABLE} (
            snapshot_id BIGINT      NOT NULL,
            run_id      VARCHAR     NOT NULL,  -- Airflow run whose tests passed
            tested_at   TIMESTAMPTZ NOT NULL
        )
        """
    )
    version = con.execute("SELECT id FROM gold.current_snapshot()").fetchone()[0]
    con.execute("BEGIN")
    con.execute(f"DELETE FROM {TESTED_TABLE}")  # noqa: S608 - table name is a constant
    con.execute(f"INSERT INTO {TESTED_TABLE} VALUES (?, ?, now())", [version, run_id])  # noqa: S608
    con.execute("COMMIT")
    log.info("record: Gold version %d is the tested one", version)
    return version


# --- Helpers ---


def run_dbt(args: list[str]) -> bool:
    """Run dbt with these arguments; True if it succeeded. Output goes to the task log."""
    command = ["dbt", *args]
    log.info("running: %s", " ".join(command))
    result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    log.info("%s", result.stdout[-20_000:])  # the end has the summary and errors
    if result.returncode != 0:
        log.error("dbt exited with %d: %s", result.returncode, result.stderr[-5_000:])
    return result.returncode == 0


def restore(con: duckdb.DuckDBPyConnection, dates: list[str], snapshot: int) -> None:
    """Put back the rows these dates had at `snapshot`, in all Silver tables, in one commit."""
    con.execute("BEGIN")
    for table in SILVER_TABLES:
        where = "session_date IN (SELECT unnest(?::DATE[]))"
        con.execute(f"DELETE FROM {table} WHERE {where}", [dates])  # noqa: S608
        con.execute(
            f"INSERT INTO {table} SELECT * FROM {table} AT (VERSION => {int(snapshot)}) "  # noqa: S608
            f"WHERE {where}",
            [dates],
        )
    con.execute("COMMIT")
    log.warning("restored %d dates from snapshot %d: %s", len(dates), snapshot, dates)


def _days(start: str, end: str) -> list[str]:
    first, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    return [str(first + dt.timedelta(days=i)) for i in range((last - first).days + 1)]


def _window(start: str, end: str) -> list[str]:
    """dbt's window: start included, end excluded, so end + 1 day."""
    end_excl = dt.date.fromisoformat(end) + dt.timedelta(days=1)
    return ["--event-time-start", start, "--event-time-end", str(end_excl)]
