"""Gold's tested version: `transform` writes it, the AI analyst reads it, maintenance keeps it."""

import duckdb
import pytest

from ai_agent.agent.db import QueryError, attach_tested_gold
from transformation import maintenance, pipeline


@pytest.fixture
def meta(tmp_path):
    return tmp_path / "meta.db"


@pytest.fixture
def gold(tmp_path, meta):
    con = duckdb.connect()
    con.install_extension("ducklake")  # does nothing when already installed
    con.load_extension("ducklake")
    con.execute(
        f"ATTACH 'ducklake:{meta}' AS gold (DATA_PATH '{tmp_path}/data', DATA_INLINING_ROW_LIMIT 0)"
    )
    con.execute("CREATE TABLE gold.t AS SELECT 1 AS v FROM range(100)")
    yield con
    con.close()


def agent_reads(gold, meta):
    """(version, rows of t) as the analyst sees them. One process may open the file once."""
    gold.execute("USE memory")
    gold.execute("DETACH gold")
    con = duckdb.connect()
    con.load_extension("ducklake")
    try:
        version = attach_tested_gold(con, str(meta))
        return version, con.execute("SELECT count(*) FROM gold.main.t").fetchone()[0]
    finally:
        con.close()
        gold.execute(f"ATTACH 'ducklake:{meta}' AS gold (DATA_INLINING_ROW_LIMIT 0)")


def test_agent_ignores_gold_written_after_the_tested_version(gold, meta):
    tested = pipeline.mark_gold_tested(gold, "run-1")
    gold.execute("DELETE FROM gold.t")  # a rebuild that stopped halfway
    assert agent_reads(gold, meta) == (tested, 100)


def test_agent_moves_on_with_the_next_tested_version(gold, meta):
    first = pipeline.mark_gold_tested(gold, "run-1")
    gold.execute("INSERT INTO gold.t SELECT 2 FROM range(50)")
    second = pipeline.mark_gold_tested(gold, "run-2")
    assert second > first
    assert agent_reads(gold, meta) == (second, 150)
    assert gold.execute("SELECT count(*) FROM gold.ops.tested_version").fetchone() == (1,)


def test_agent_says_what_to_do_without_a_tested_version(gold, meta):
    with pytest.raises(QueryError, match="transform") as failure:
        agent_reads(gold, meta)
    assert failure.value.kind == "connection"


def test_maintenance_keeps_an_old_tested_version(gold, meta, monkeypatch):
    tested = pipeline.mark_gold_tested(gold, "run-1")
    gold.execute("DELETE FROM gold.t")
    gold.execute("INSERT INTO gold.t SELECT 3 FROM range(7)")
    monkeypatch.setattr(maintenance, "KEEP_DAYS", 0)
    monkeypatch.setattr(maintenance, "GRACE_DAYS", 0)

    result = maintenance.maintain(gold, "gold")

    assert result["after"]["versions"] == 2  # the tested one and the newest
    assert agent_reads(gold, meta) == (tested, 100)


@pytest.mark.parametrize(("failed", "marks"), [({}, 1), ({"2016-11-25": "dbt test failed"}, 0)])
def test_record_marks_gold_only_when_no_date_failed(monkeypatch, failed, marks):
    silver, marked = duckdb.connect(), []
    silver.execute("ATTACH ':memory:' AS silver")
    pipeline.ensure_control_table(silver)
    monkeypatch.setattr(pipeline, "connect", lambda: silver)
    monkeypatch.setattr(pipeline, "attach_lake", lambda con, layer: None)
    monkeypatch.setattr(pipeline, "mark_gold_tested", lambda con, run_id: marked.append(run_id))
    planned = {
        "model_version": "m",
        "dates": {"2016-11-25": {"fingerprint": "f", "reason": "new date"}},
    }
    pipeline.record(planned, failed, "run-1")
    assert len(marked) == marks
