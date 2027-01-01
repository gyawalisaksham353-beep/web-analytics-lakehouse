import datetime as dt

import pytest

from ai_agent.agent.db import QueryError, fetch, loaded_range


def test_fetch_caps_rows(gold_con):
    rows, cut = fetch(gold_con, "SELECT range AS n FROM range(60)", limit=50)
    assert len(rows) == 50 and cut
    rows, cut = fetch(gold_con, "SELECT range AS n FROM range(3)")
    assert rows == [{"n": 0}, {"n": 1}, {"n": 2}] and not cut


def test_fetch_makes_values_json_ready(gold_con):
    rows, _ = fetch(gold_con, "SELECT DATE '2016-11-25' AS d, 1.50::DECIMAL(18,2) AS m")
    assert rows == [{"d": "2016-11-25", "m": 1.5}]


def test_fetch_times_out(gold_con):
    slow = "SELECT count(*) FROM range(100000000) a, range(1000) b WHERE a.range % 7 = b.range"
    with pytest.raises(QueryError) as failure:
        fetch(gold_con, slow, timeout_s=0.3)
    assert failure.value.kind == "timeout"


def test_fetch_reports_bad_sql(gold_con):
    with pytest.raises(QueryError) as failure:
        fetch(gold_con, "SELECT nope FROM gold.main.fct_sessions")
    assert failure.value.kind == "validation"


def test_loaded_range(gold_con):
    day = dt.date(2016, 11, 25)
    assert loaded_range(gold_con, catalog="gold.main") == (day, day)
