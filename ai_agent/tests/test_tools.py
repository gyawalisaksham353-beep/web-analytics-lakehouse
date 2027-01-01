import json

import pytest

from ai_agent.agent.tools import SPECS, Toolbox
from semantic.drift import load_model

MODEL = load_model()


@pytest.fixture
def box(gold_con):
    gold_con.execute("USE gold.main")  # bare table names, as on serving (USE serving.gold)
    return Toolbox(gold_con, MODEL, catalog="gold.main")


def test_list_metrics_from_ossie(box):
    metrics = box.list_metrics()["metrics"]
    expected = [m["name"] for d in MODEL["datasets"] for m in d.get("metrics", [])]
    assert [m["name"] for m in metrics] == expected
    assert len(metrics) == 24
    revenue = next(m for m in metrics if m["name"] == "revenue")
    assert revenue["dataset"] == "fct_sessions" and "sales" in revenue["synonyms"]
    assert "SUM(" not in json.dumps(metrics)  # names and meanings only, never formulas


def test_describe_dataset_lists_reachable_fields(box):
    out = box.describe_dataset("fct_sessions")
    assert "dim_channel.channel_grouping" in out["fields"]
    assert "dim_product.product_category" not in out["fields"]  # not reachable from sessions
    assert not any(f.endswith("_key") for f in out["fields"])
    assert "error" in box.describe_dataset("nope")


def test_query_metric_matches_compiler(box):
    out = box.query_metric(["sessions", "revenue"])
    assert out["rows"] == [{"sessions": 179, "revenue": 3529.61}]
    assert "SELECT" in out["sql"] and "?" not in out["sql"]  # parameters shown inline
    assert {d["metric"] for d in out["definitions"]} == {"sessions", "revenue"}


def test_query_metric_defaults_to_loaded_range(box):
    assert box.query_metric(["sessions"])["dates"] == {"start": "2016-11-25", "end": "2016-11-25"}


def test_out_of_range_dates_are_flagged(box):
    out = box.query_metric(["sessions"], start="2015-01-01", end="2015-12-31")
    assert out["rows"] == [] and "2016-11-25" in out["note"]
    clipped = box.query_metric(["sessions"], start="2016-11-01", end="2016-11-30")
    assert clipped["rows"] == [{"sessions": 179}] and "loaded" in clipped["note"]


def test_query_metric_errors_are_actionable(box):
    out = box.query_metric(["sessions"], group_by=["dim_product.product_category"])
    assert "error" in out and "describe_dataset" in out["hint"]
    assert "error" in box.query_metric(["nope"])


def test_month_over_month_uses_whole_months(box):
    out = box.query_metric(["revenue_mom_change"], group_by=["dim_date.month_start"])
    assert out["rows"] == [{"dim_date.month_start": "2016-11-01", "revenue_mom_change": None}]


def test_sample_values_spells_labels(box):
    values = box.sample_values("dim_channel.channel_grouping")["values"]
    assert "Organic Search" in values and len(values) <= 20
    assert "error" in box.sample_values("dim_channel.nope")


def test_run_readonly_sql_labelled_and_guarded(box):
    out = box.run_readonly_sql("SELECT count(*) AS n FROM fct_sessions")
    assert out["rows"] == [{"n": 179}] and out["label"] == "not a governed metric"
    assert "error" in box.run_readonly_sql("DELETE FROM fct_sessions")
    assert "error" in box.run_readonly_sql("SELECT * FROM read_csv('/etc/passwd')")


def test_explain_result_after_a_query(box):
    box.query_metric(["sessions"])
    out = box.explain_result()
    assert out["datasets"] == ["fct_sessions"] and len(out["ossie_version"]) == 12
    assert out["loaded_range"] == {"start": "2016-11-25", "end": "2016-11-25"}


def test_call_parses_string_arguments(box):
    out = box.call("query_metric", '{"metrics": ["sessions"]}')
    assert out["rows"] == [{"sessions": 179}]
    # Seen in the Groq spike: the arguments JSON encoded twice.
    twice = box.call("query_metric", json.dumps('{"metrics": ["sessions"]}'))
    assert twice["rows"] == [{"sessions": 179}]
    assert [c["ok"] for c in box.calls] == [True, True]


def test_call_unknown_tool_and_bad_arguments(box):
    assert "error" in box.call("drop_everything", "{}")
    assert "error" in box.call("query_metric", '{"metric": "sessions"}')  # wrong parameter name
    assert "error" in box.call("query_metric", "not json")
    assert [c["ok"] for c in box.calls] == [False, False, False]


def test_ask_user_records_choices(box):
    box.call("ask_user", {"question": "Which revenue?", "choices": ["a", "b", "c", "d"]})
    assert box.choices == ["a", "b", "c"]


def test_specs_cover_every_tool():
    names = [s["function"]["name"] for s in SPECS]
    assert names == [
        "list_metrics",
        "describe_dataset",
        "query_metric",
        "sample_values",
        "run_readonly_sql",
        "explain_result",
        "ask_user",
    ]
