import duckdb
import pytest

from publishing.serving import copy_statements, publish_copy, swap_statement, tables_from_model
from semantic.drift import load_model


def test_tables_come_from_ossie():
    tables = tables_from_model(load_model())
    assert len(tables) == 11
    assert {"fct_sessions", "fct_transactions", "fct_product_events", "dim_date"} <= set(tables)
    assert "fct_hits" not in tables


def test_copy_builds_next_schema_only():
    statements = copy_statements(["fct_sessions", "dim_date"], snapshot=7)
    assert all("serving.gold." not in s and "serving.gold " not in s for s in statements)
    copies = [s for s in statements if "serving.gold_next.fct_sessions" in s]
    assert copies and "AT (VERSION => 7)" in copies[0]


def test_swap_is_one_transaction():
    sql = swap_statement().strip()
    assert sql.startswith("BEGIN;") and sql.endswith("COMMIT;")
    assert "DROP SCHEMA IF EXISTS gold CASCADE" in sql
    assert "ALTER SCHEMA gold_next RENAME TO gold" in sql


@pytest.fixture
def stand_in(tmp_path):
    """DuckDB with a `gold` source catalog and a `serving` catalog holding an old copy."""
    con = duckdb.connect()
    con.execute(f"ATTACH '{tmp_path / 'gold.duckdb'}' AS gold")
    con.execute(f"ATTACH '{tmp_path / 'serving.duckdb'}' AS serving")
    con.execute("CREATE TABLE gold.main.a AS SELECT range AS x FROM range(5)")
    con.execute("CREATE SCHEMA serving.gold")
    con.execute("CREATE TABLE serving.gold.a AS SELECT 1 AS x")
    yield con
    con.close()


def test_copy_counts_rows(stand_in):
    assert publish_copy(stand_in, ["a"]) == {"a": 5}
    assert stand_in.execute("SELECT count(*) FROM serving.gold_next.a").fetchone() == (5,)


def test_failed_copy_keeps_old_schema(stand_in):
    with pytest.raises(duckdb.CatalogException):
        publish_copy(stand_in, ["a", "missing_table"])
    assert stand_in.execute("SELECT * FROM serving.gold.a").fetchall() == [(1,)]


def test_swap_gives_the_agent_no_access():
    # The analyst reads Gold itself (decision 29), so the Power BI copy is not open to it.
    assert "agent_ro" not in swap_statement()
