import json

import pytest

from semantic.build_powerbi import (
    MEASURES_TABLE,
    POWERBI_DIR,
    convert,
    load_allowlist,
    model_signature,
    postprocess,
    unexpected_warnings,
)


@pytest.fixture(scope="module")
def converted():
    """The converter's output for the real Ossie model: (model.bim dict, warning lines)."""
    return convert()


@pytest.fixture(scope="module")
def built(converted):
    bim, _ = converted
    return postprocess(json.loads(json.dumps(bim)), "localhost:5432", "serving")["model"]


def test_partitions_read_postgres(built):
    data_tables = [t for t in built["tables"] if t["name"] != MEASURES_TABLE]
    assert len(data_tables) == 11
    for table in data_tables:
        (part,) = table["partitions"]
        m = "\n".join(part["source"]["expression"])
        assert part["mode"] == "import"
        assert "PostgreSQL.Database(PG_Server, PG_Database)" in m
        assert f'[Schema="gold", Item="{table["name"]}"]' in m
    assert [e["name"] for e in built["expressions"]] == ["PG_Server", "PG_Database"]


def test_measures_moved_to_measures_table(built):
    tables = {t["name"]: t for t in built["tables"]}
    assert all(not t.get("measures") for n, t in tables.items() if n != MEASURES_TABLE)
    names = {m["name"] for m in tables[MEASURES_TABLE]["measures"]}
    assert {"sessions", "revenue", "cart_abandonment", "revenue_mom_change", "units_sold"} <= names
    assert len(names) == 24


def test_measures_have_number_formats(built):
    measures = next(t for t in built["tables"] if t["name"] == MEASURES_TABLE)["measures"]
    formats = {m["name"]: m["formatString"] for m in measures}
    assert formats["sessions"] == "#,0"
    assert formats["revenue"] == formats["product_revenue"] == "\\$#,0"
    assert formats["average_order_value"] == "\\$#,0.00"
    assert formats["conversion_rate"] == formats["cart_abandonment"] == "0.00%"
    assert formats["revenue_mom_change"] == "▲ 0.0%;▼ 0.0%;0.0%"


def test_months_read_as_months(built):
    dim_date = next(t for t in built["tables"] if t["name"] == "dim_date")
    month = next(c for c in dim_date["columns"] if c["name"] == "month_start")
    assert month["formatString"] == "mmm yyyy"


def test_date_table_marked(built):
    dim_date = next(t for t in built["tables"] if t["name"] == "dim_date")
    assert dim_date["dataCategory"] == "Time"


def test_no_blank_measures(converted):
    bim, _ = converted
    for table in bim["model"]["tables"]:
        for measure in table.get("measures", []):
            expression = measure["expression"]
            text = "".join(expression) if isinstance(expression, list) else expression
            assert text.strip() != "BLANK()", measure["name"]


def test_converter_warnings_allowed(converted):
    _, warnings = converted
    assert warnings  # the converter does warn (Direct Lake placeholder): the check is live
    assert unexpected_warnings(warnings, load_allowlist()) == []


def test_unexpected_warning_is_reported():
    allow = load_allowlist()
    new = "[metric 'x'] DAX expression could not be converted; exported as BLANK()"
    assert unexpected_warnings([new], allow) == [new]


def test_committed_model_is_current(built):
    committed = POWERBI_DIR / "GaAnalytics.SemanticModel" / "model.bim"
    assert committed.exists(), "run `make powerbi`"
    bim = json.loads(committed.read_text(encoding="utf-8-sig"))
    assert model_signature(bim["model"]) == model_signature(built), "run `make powerbi`"
