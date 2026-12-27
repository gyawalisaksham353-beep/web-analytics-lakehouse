"""The three steps that ingest one date of GA sessions.

    extract   BigQuery table -> staging file, unchanged
    load      staging file   -> Bronze, replacing that date
    audit     record source and Bronze row counts, fail if they differ

Every step is safe to rerun. Steps pass each other a path and a count, never
data, so Airflow can retry each one on its own.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import TypedDict

import pyarrow as pa
import pyarrow.compute as pc

from ingestion import config, lakehouse, source
from ingestion.config import Settings

log = logging.getLogger(__name__)

AUDIT_SCHEMA = pa.schema(
    [
        pa.field("batch_id", pa.string(), nullable=False),
        pa.field("source_table", pa.string(), nullable=False),
        pa.field("load_date", pa.date32(), nullable=False),
        pa.field("source_row_count", pa.int64(), nullable=False),
        pa.field("loaded_row_count", pa.int64(), nullable=False),
        pa.field("status", pa.string(), nullable=False),  # "ok" or "mismatch"
        pa.field("audited_at", pa.timestamp("us", tz="UTC"), nullable=False),
    ]
)


class RowCountMismatchError(RuntimeError):
    """Two row counts that must be equal are not."""


class Extracted(TypedDict):
    """What extract hands to load and audit."""

    staging_path: str
    source_row_count: int


def extract(partition_date: dt.date, settings: Settings) -> Extracted:
    """Copy one date from BigQuery to a staging file."""
    if not config.WINDOW_START <= partition_date <= config.WINDOW_END:
        raise ValueError(
            f"{partition_date} is outside {config.WINDOW_START} .. {config.WINDOW_END}"
        )

    client = source.connect(settings.gcp_project)
    table_id = source.table_id(partition_date)
    expected = source.count_rows(client, table_id)
    rows = source.read_date(client, partition_date)
    if rows.num_rows != expected:
        raise RowCountMismatchError(f"{table_id}: has {expected} rows, read {rows.num_rows}")

    # The path depends only on the date, so a rerun replaces the file.
    path = f"{settings.bucket}/{config.STAGING_PREFIX}/date={partition_date}/sessions.parquet"
    lakehouse.write_file(lakehouse.connect_staging(settings), path, rows)

    log.info("extract: %s rows from %s to %s", rows.num_rows, table_id, path)
    return {"staging_path": path, "source_row_count": expected}


def load(partition_date: dt.date, staging_path: str, batch_id: str, settings: Settings) -> None:
    """Replace one date in Bronze with the rows of its staging file."""
    staged = lakehouse.read_file(lakehouse.connect_staging(settings), staging_path)
    rows = to_bronze(staged, partition_date, batch_id)

    catalog = lakehouse.connect_catalog(settings)
    sessions = lakehouse.get_or_create_table(
        catalog, config.SESSIONS_TABLE, rows.schema, partition_by_month="date"
    )
    lakehouse.replace_date(sessions, rows, "date", partition_date)

    log.info("load: %s rows into %s for %s", rows.num_rows, config.SESSIONS_TABLE, partition_date)


def to_bronze(rows: pa.Table, partition_date: dt.date, batch_id: str) -> pa.Table:
    """Turn `date` into a real DATE and add lineage columns; change nothing else."""
    date_text = rows["date"]
    dates = pc.strptime(date_text, format="%Y%m%d", unit="s").cast(pa.date32())

    # Loading replaces only partition_date. A row with another date would not
    # be replaced, so every rerun would add it again.
    if pc.unique(dates).to_pylist() != [partition_date]:
        raise ValueError(f"expected only rows dated {partition_date}")

    rows = rows.set_column(rows.schema.get_field_index("date"), "date", dates)
    rows = rows.append_column("date_raw", date_text)

    lineage = {
        "_ingested_at": dt.datetime.now(dt.UTC),
        "_source_table": source.table_id(partition_date),
        "_batch_id": batch_id,
    }
    for name, value in lineage.items():
        rows = rows.append_column(name, pa.repeat(value, rows.num_rows))
    return rows


def audit(
    partition_date: dt.date, source_row_count: int, batch_id: str, settings: Settings
) -> None:
    """Record source and Bronze row counts, and fail if they differ."""
    catalog = lakehouse.connect_catalog(settings)
    sessions = catalog.load_table(config.SESSIONS_TABLE)
    loaded_row_count = lakehouse.count_date(sessions, "date", partition_date)
    matches = loaded_row_count == source_row_count

    record = {
        "batch_id": batch_id,
        "source_table": source.table_id(partition_date),
        "load_date": partition_date,
        "source_row_count": source_row_count,
        "loaded_row_count": loaded_row_count,
        "status": "ok" if matches else "mismatch",
        "audited_at": dt.datetime.now(dt.UTC),
    }
    # Recorded before failing, so the history includes failed loads.
    history = lakehouse.get_or_create_table(catalog, config.AUDIT_TABLE, AUDIT_SCHEMA)
    history.append(pa.Table.from_pylist([record], schema=AUDIT_SCHEMA))

    counts = f"{partition_date}: source {source_row_count} rows, Bronze {loaded_row_count} rows"
    if not matches:
        raise RowCountMismatchError(counts)
    log.info("audit: ok, %s", counts)
