import datetime as dt
from decimal import Decimal

import pytest

from semantic.compile import compile_query
from semantic.drift import load_model

MODEL = load_model()
DAY = dt.date(2016, 11, 25)  # the CI fixture's only day
MONTH_START = "dim_date.month_start"


def run(con, *args, **kwargs):
    sql, params = compile_query(MODEL, *args, **kwargs)
    return con.execute(sql, params).fetchall()


def all_metrics():
    return [m["name"] for d in MODEL["datasets"] for m in d.get("metrics", [])]


@pytest.mark.parametrize("metric", all_metrics())
def test_every_metric_runs(gold_con, metric):
    group_by = ["dim_date.month_start"] if metric.endswith("_mom_change") else []
    rows = run(gold_con, [metric], group_by)
    assert len(rows) == 1


def test_fixture_totals(gold_con):
    assert run(gold_con, ["sessions", "revenue"]) == [(179, Decimal("3529.61"))]


def test_group_by_dimension_sums_to_total(gold_con):
    rows = run(gold_con, ["sessions"], ["dim_device.device_category"])
    assert len(rows) > 1
    assert sum(r[1] for r in rows) == 179


def test_unreachable_field_raises(gold_con):
    assert run(gold_con, ["units_sold"], ["dim_page.page_title"])  # product events reach pages
    with pytest.raises(ValueError, match="dim_product"):
        compile_query(MODEL, ["sessions"], ["dim_product.product_category"])
    with pytest.raises(ValueError, match="dim_product"):
        compile_query(MODEL, ["sessions"], filters={"dim_product.product_category": ["Bags"]})


def test_metrics_from_two_datasets_raise():
    with pytest.raises(ValueError, match="one dataset"):
        compile_query(MODEL, ["sessions", "units_sold"])


def test_unknown_names_raise():
    with pytest.raises(ValueError, match="nope"):
        compile_query(MODEL, ["nope"])
    with pytest.raises(ValueError, match="nope"):
        compile_query(MODEL, ["sessions"], ["dim_device.nope"])


def test_filter_values_are_parameters(gold_con):
    rows = run(gold_con, ["sessions"], filters={"dim_device.device_category": ["x' or '1'='1"]})
    assert rows == [(0,)]


def test_filter_and_dates(gold_con):
    desktop = run(gold_con, ["sessions"], filters={"dim_device.device_category": ["desktop"]})
    by_device = dict(run(gold_con, ["sessions"], ["dim_device.device_category"]))
    assert desktop == [(by_device["desktop"],)]
    assert run(gold_con, ["sessions"], start=DAY, end=DAY) == [(179,)]
    assert run(gold_con, ["sessions"], start=DAY + dt.timedelta(days=1)) == [(0,)]


def test_month_over_month_needs_month_grouping():
    with pytest.raises(ValueError, match="month"):
        compile_query(MODEL, ["revenue_mom_change"])


def test_month_over_month_values(gold_con):
    # One month of data: no previous month, so the change is NULL, never 0.
    rows = run(
        gold_con,
        ["revenue", "revenue_mom_change"],
        [MONTH_START],
        start=DAY.replace(day=1),
        end=dt.date(2016, 11, 30),
    )
    assert rows == [(dt.date(2016, 11, 1), Decimal("3529.61"), None)]


@pytest.fixture
def two_months_apart(gold_con):
    """The fixture's sessions on 25 Nov and again on 25 Jan (new keys): December is empty.

    The Jan copy moves every session to another device, so each visitor has two devices.
    """
    gold_con.execute("ATTACH ':memory:' AS syn")
    gold_con.execute(
        "CREATE TABLE syn.main.fct_sessions AS SELECT * FROM gold.main.fct_sessions UNION ALL "
        "SELECT * REPLACE (session_date + 61 AS session_date, session_key || 'j' AS session_key, "
        "'other-device' AS device_key) FROM gold.main.fct_sessions"
    )
    gold_con.execute("CREATE TABLE syn.main.dim_device AS SELECT * FROM gold.main.dim_device")
    gold_con.execute(
        "INSERT INTO syn.main.dim_device SELECT * REPLACE ('other-device' AS device_key, "
        "'other' AS device_category) FROM gold.main.dim_device LIMIT 1"
    )
    yield gold_con
    gold_con.execute("DETACH syn")


def test_month_over_month_skips_an_empty_month(two_months_apart):
    rows = run(
        two_months_apart, ["revenue_mom_change"], ["dim_date.month_start"], catalog="syn.main"
    )
    # January has no previous month of data: NULL, never "compared with November" (0.0).
    assert rows[-1] == (dt.date(2017, 1, 1), None)


def test_month_over_month_needs_whole_months():
    with pytest.raises(ValueError, match="whole months"):
        compile_query(MODEL, ["revenue_mom_change"], [MONTH_START], start=DAY)
    with pytest.raises(ValueError, match="whole months"):
        compile_query(MODEL, ["revenue_mom_change"], [MONTH_START], end=DAY)


def test_users_by_dimension_are_not_summed(two_months_apart):
    (total,) = run(two_months_apart, ["users"], catalog="syn.main")[0]
    by_device = run(two_months_apart, ["users"], ["dim_device.device_category"], catalog="syn.main")
    assert total < sum(r[1] for r in by_device)  # each visitor is on two devices


def test_null_filter_value_raises():
    with pytest.raises(ValueError, match="None"):
        compile_query(MODEL, ["sessions"], filters={"dim_device.device_category": [None]})
