"""Maintenance on a small local DuckLake: nothing readable changes, only old versions go."""

import duckdb
import pytest

from transformation import maintenance


@pytest.fixture
def lake(tmp_path):
    con = duckdb.connect()
    con.install_extension("ducklake")  # does nothing when already installed
    con.load_extension("ducklake")
    con.execute(
        f"ATTACH 'ducklake:{tmp_path}/meta.db' AS silver "
        f"(DATA_PATH '{tmp_path}/data', DATA_INLINING_ROW_LIMIT 0)"
    )
    con.execute("CREATE TABLE silver.t (day DATE, v INT)")
    for day in range(1, 6):
        load_day(con, day, 1)
    yield con
    con.close()


def load_day(con, day, value):
    con.execute("BEGIN")
    con.execute(f"DELETE FROM silver.t WHERE day = DATE '2016-11-{day:02d}'")  # noqa: S608
    con.execute(f"INSERT INTO silver.t SELECT DATE '2016-11-{day:02d}', {value} FROM range(100)")  # noqa: S608
    con.execute("COMMIT")


def total(con, version=None):
    at = f" AT (VERSION => {version})" if version else ""
    return con.execute(f"SELECT count(*), sum(v) FROM silver.t{at}").fetchone()  # noqa: S608


def version(con):
    return con.execute("SELECT id FROM silver.current_snapshot()").fetchone()[0]


def test_merge_keeps_rows_and_recent_versions(lake):
    old = version(lake)
    load_day(lake, 3, 9)

    result = maintenance.maintain(lake, "silver")

    assert result["before"]["current_files"] == 5
    assert result["after"]["current_files"] == 1
    assert result["deleted_files"] == 0
    assert total(lake) == (500, 1300)
    assert total(lake, old) == (500, 500)  # time travel still works inside KEEP_DAYS


def test_a_day_can_be_rebuilt_after_a_merge(lake):
    maintenance.maintain(lake, "silver")
    load_day(lake, 2, 5)
    assert total(lake) == (500, 900)


def test_a_merged_file_with_mostly_rebuilt_days_is_rewritten(lake):
    maintenance.maintain(lake, "silver")
    old = version(lake)
    for day in range(1, 5):
        load_day(lake, day, 2)

    maintenance.maintain(lake, "silver")

    deletes = lake.execute(
        "SELECT delete_file_count FROM ducklake_table_info('silver')"
    ).fetchone()[0]
    assert deletes == 0
    assert total(lake) == (500, 900)
    assert total(lake, old) == (500, 500)


def test_versions_past_the_window_and_their_files_go(lake, tmp_path, monkeypatch):
    old = version(lake)
    load_day(lake, 3, 9)
    monkeypatch.setattr(maintenance, "KEEP_DAYS", 0)
    monkeypatch.setattr(maintenance, "GRACE_DAYS", 0)

    result = maintenance.maintain(lake, "silver")

    assert result["after"]["versions"] == 1
    assert len(list((tmp_path / "data").rglob("*.parquet"))) == 1
    assert total(lake) == (500, 1300)
    with pytest.raises(duckdb.Error):
        total(lake, old)


def test_nothing_is_deleted_when_the_merge_changes_rows(lake, monkeypatch):
    counts = iter([{"main.t": 500}, {"main.t": 499}])
    monkeypatch.setattr(maintenance, "row_counts", lambda *_: next(counts))
    monkeypatch.setattr(maintenance, "KEEP_DAYS", 0)
    before = maintenance.stats(lake, "silver")["versions"]
    with pytest.raises(RuntimeError, match="rows changed"):
        maintenance.maintain(lake, "silver")
    assert maintenance.stats(lake, "silver")["versions"] >= before
