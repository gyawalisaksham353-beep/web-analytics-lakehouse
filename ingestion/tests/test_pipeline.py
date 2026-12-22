import datetime as dt
from collections import Counter

import pyarrow as pa
import pytest

from ingestion import pipeline, source
from ingestion.config import AUDIT_TABLE, SESSIONS_TABLE

NOV_25 = dt.date(2016, 11, 25)
NOV_26 = dt.date(2016, 11, 26)
DEC_01 = dt.date(2016, 12, 1)


@pytest.fixture
def ingest(bigquery, catalog, settings):
    """Run extract -> load -> audit for one date, as the DAG does."""

    def run(date: dt.date, batch_id: str = "batch") -> None:
        extracted = pipeline.extract(date, settings)
        pipeline.load(date, extracted["staging_path"], batch_id, settings)
        pipeline.audit(date, extracted["source_row_count"], batch_id, settings)

    return run


def read(catalog, table: str) -> list[dict]:
    return catalog.load_table(table).scan().to_arrow().to_pylist()


def rows_per_date(catalog) -> dict[dt.date, int]:
    return Counter(row["date"] for row in read(catalog, SESSIONS_TABLE))


def audit_statuses(catalog) -> list[str]:
    return sorted(row["status"] for row in read(catalog, AUDIT_TABLE))


def test_several_dates_across_months(ingest, bigquery, catalog):
    for date, row_count in {NOV_25: 3, NOV_26: 2, DEC_01: 4}.items():
        bigquery.add(date, row_count)
        ingest(date)
    assert rows_per_date(catalog) == {NOV_25: 3, NOV_26: 2, DEC_01: 4}
    assert audit_statuses(catalog) == ["ok", "ok", "ok"]


def test_rerun_replaces_only_its_own_date(ingest, bigquery, catalog):
    bigquery.add(NOV_25, 3)
    bigquery.add(NOV_26, 2)
    ingest(NOV_25)
    ingest(NOV_26)
    bigquery.add(NOV_25, 5)  # the source changed since the first run
    ingest(NOV_25, "rerun")

    assert rows_per_date(catalog) == {NOV_25: 5, NOV_26: 2}
    batches = {row["date"]: row["_batch_id"] for row in read(catalog, SESSIONS_TABLE)}
    assert batches == {NOV_25: "rerun", NOV_26: "batch"}


def test_bronze_keeps_source_columns_and_adds_its_own(ingest, bigquery, catalog):
    table = bigquery.add(NOV_25, 1)
    ingest(NOV_25, "batch-1")
    [row] = read(catalog, SESSIONS_TABLE)

    assert row["hits"] == [{"hitNumber": 1}, {"hitNumber": 2}]
    assert (row["date"], row["date_raw"]) == (NOV_25, "20161125")
    assert (row["_source_table"], row["_batch_id"]) == (table, "batch-1")
    assert row["_ingested_at"].tzinfo is not None


def test_new_source_column_is_added_to_bronze(ingest, bigquery, catalog):
    bigquery.add(NOV_25, 1)
    ingest(NOV_25)
    table = bigquery.add(NOV_26, 1)
    bigquery.tables[table] = bigquery.tables[table].append_column("new", pa.array(["x"]))
    ingest(NOV_26)
    new_values = {row["date"]: row["new"] for row in read(catalog, SESSIONS_TABLE)}
    assert new_values == {NOV_25: None, NOV_26: "x"}


def test_sessions_table_is_partitioned_by_month(ingest, bigquery, catalog):
    bigquery.add(NOV_25, 1)
    ingest(NOV_25)
    [partition] = catalog.load_table(SESSIONS_TABLE).spec().fields
    assert (partition.name, str(partition.transform)) == ("date_month", "month")


def test_audit_mismatch_is_recorded_and_fails(ingest, bigquery, catalog, settings):
    bigquery.add(NOV_25, 3)
    ingest(NOV_25)
    with pytest.raises(pipeline.RowCountMismatchError, match="source 4 rows, Bronze 3 rows"):
        pipeline.audit(NOV_25, 4, "batch", settings)
    assert audit_statuses(catalog) == ["mismatch", "ok"]


def test_incomplete_read_fails_before_staging(bigquery, settings, tmp_path):
    bigquery.reported_rows[bigquery.add(NOV_25, 3)] = 4
    with pytest.raises(pipeline.RowCountMismatchError, match="has 4 rows, read 3"):
        pipeline.extract(NOV_25, settings)
    assert not list(tmp_path.rglob("*.parquet"))


@pytest.mark.parametrize("date", [dt.date(2016, 9, 30), dt.date(2017, 2, 1)])
def test_dates_outside_the_window_are_refused(date, settings):
    with pytest.raises(ValueError, match="is outside"):
        pipeline.extract(date, settings)


@pytest.mark.parametrize("other", ["20161126", None])
def test_rows_from_another_date_are_refused(other):
    rows = pa.table({"date": pa.array(["20161125", other], pa.string())})
    with pytest.raises(ValueError, match="expected only rows dated 2016-11-25"):
        pipeline.to_bronze(rows, NOV_25, "batch")


def test_source_table_name():
    assert source.table_id(dt.date(2016, 11, 5)).endswith(".ga_sessions_20161105")


def test_settings_do_not_print_secrets(settings):
    assert "secret" not in repr(settings)
