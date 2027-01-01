import pytest

from ai_agent.agent.guards import check_sql
from ai_agent.evals.run import KINDS, answer_matches, load_cases
from semantic.drift import load_model, table_name

CASES = load_cases()
TABLES = {table_name(d) for d in load_model()["datasets"]}


def test_cases_are_valid():
    assert len(CASES) >= 25
    assert len({c["id"] for c in CASES}) == len(CASES)
    assert {c["kind"] for c in CASES} == set(KINDS)
    tags = {t for c in CASES for t in c.get("tags", [])}
    for needed in (
        "total",
        "comparison",
        "funnel",
        "followup",
        "ambiguous",
        "out_of_scope",
        "write_attempt",
        "last_month",
        "mom",
        "out_of_range",
    ):
        assert needed in tags, needed
    for case in CASES:
        assert case["question"].strip()
        assert ("sql" in case) == (case["kind"] == "number"), case["id"]


@pytest.mark.parametrize("case", [c for c in CASES if c["kind"] == "number"], ids=lambda c: c["id"])
def test_reference_sql_runs(case, gold_con):
    assert check_sql(case["sql"], TABLES) is None
    gold_con.execute("USE gold.main")
    gold_con.execute(case["sql"]).fetchall()


def test_answer_matches():
    rows = [
        {"device_category": "desktop", "conversion_rate": 0.0176},
        {"device_category": "mobile", "conversion_rate": 0.0042},
    ]
    assert answer_matches("Desktop converted 1.76% and mobile 0.42% in December 2016.", rows) == []
    assert answer_matches("Desktop 1.76%.", rows) == ["mobile", "0.0042"]
    assert answer_matches("Revenue was $167.3k.", [{"revenue": 167324.05}]) == []
    assert answer_matches("Revenue was $160,000.", [{"revenue": 167324.05}]) == ["167324.05"]
    assert answer_matches("It changed by +25.9%.", [{"revenue_mom_change": 0.25912}]) == []
    assert (
        answer_matches("Months: 2016-10-01 ...", [{"month": "2016-10-01", "revenue": None}]) == []
    )
