import datetime as dt
import shutil
from pathlib import Path

import pytest

from transformation.planning import (
    FAILED,
    PUBLISHED,
    ControlRow,
    dates_to_build,
    gold_steps,
    held_back,
    model_version,
    silver_test_args,
    to_ranges,
)

NOV_25 = dt.date(2016, 11, 25)
NOV_26 = dt.date(2016, 11, 26)
NOV_27 = dt.date(2016, 11, 27)
DEC_01 = dt.date(2016, 12, 1)

V1 = "v1"


def published(fingerprint: str, version: str = V1) -> ControlRow:
    return ControlRow(fingerprint, version, PUBLISHED)


def test_nothing_to_build_when_all_dates_are_current():
    bronze = {NOV_25: "a", NOV_26: "b"}
    control = {NOV_25: published("a"), NOV_26: published("b")}
    assert dates_to_build(bronze, control, V1) == {}


def test_empty_control_table_builds_every_date():
    assert dates_to_build({NOV_25: "a", NOV_26: "b"}, {}, V1) == {
        NOV_25: "new date",
        NOV_26: "new date",
    }


def test_reloaded_date_is_rebuilt_alone():
    bronze = {NOV_25: "a", NOV_26: "b-reloaded"}
    control = {NOV_25: published("a"), NOV_26: published("b")}
    assert dates_to_build(bronze, control, V1) == {NOV_26: "Bronze reloaded"}


def test_model_change_rebuilds_every_date():
    bronze = {NOV_25: "a", NOV_26: "b"}
    control = {NOV_25: published("a"), NOV_26: published("b")}
    assert dates_to_build(bronze, control, "v2") == {
        NOV_25: "model changed",
        NOV_26: "model changed",
    }


def test_failed_date_is_retried_even_if_nothing_changed():
    control = {NOV_25: ControlRow("a", V1, FAILED)}
    assert dates_to_build({NOV_25: "a"}, control, V1) == {NOV_25: "last build failed"}


def test_date_whose_latest_audit_failed_waits():
    # None: the latest Bronze load did not pass its audit.
    assert dates_to_build({NOV_25: None}, {}, V1) == {}
    assert dates_to_build({NOV_25: None}, {NOV_25: published("a")}, V1) == {}


def test_control_rows_without_bronze_date_are_ignored():
    assert dates_to_build({}, {NOV_25: published("a")}, V1) == {}


def test_held_back_dates_are_waiting_or_failed_but_not_rebuilt_now():
    bronze = {NOV_25: None, NOV_26: "b", NOV_27: "c"}
    control = {
        NOV_25: published("a"),
        NOV_26: ControlRow("b", V1, FAILED),
        NOV_27: ControlRow("c", V1, FAILED),
    }
    # 27 Nov is rebuilt now, so the tests must check it.
    assert held_back(bronze, control, planned=[NOV_27]) == [NOV_25, NOV_26]


def test_ranges_group_adjacent_dates():
    assert to_ranges([DEC_01, NOV_26, NOV_25, NOV_27]) == [(NOV_25, NOV_27), (DEC_01, DEC_01)]
    assert to_ranges([]) == []


def test_ranges_cross_month_ends():
    nov_30 = dt.date(2016, 11, 30)
    assert to_ranges([nov_30, DEC_01]) == [(nov_30, DEC_01)]


# --- model_version, on a copy of the real dbt project ---

DBT_PROJECT = Path(__file__).parents[2] / "dbt"


@pytest.fixture
def project(tmp_path) -> Path:
    copy = tmp_path / "dbt"
    shutil.copytree(DBT_PROJECT, copy, ignore=shutil.ignore_patterns("target", "logs"))
    return copy


def test_model_version_is_stable(project):
    assert model_version(project) == model_version(project)


def test_model_version_changes_with_silver_sql(project):
    before = model_version(project)
    model = project / "models/silver/slv_sessions.sql"
    model.write_text(model.read_text() + "\n-- changed\n")
    assert model_version(project) != before


def test_model_version_changes_with_silver_config(project):
    before = model_version(project)
    config = project / "dbt_project.yml"
    config.write_text(config.read_text().replace("+batch_size: day", "+batch_size: month"))
    assert model_version(project) != before


def test_model_version_ignores_tests(project):
    before = model_version(project)
    (project / "tests/assert_new.sql").write_text("select 1 where false")
    assert model_version(project) == before


def test_model_version_changes_with_gold_sql(project):
    before = model_version(project)
    model = project / "models/gold/facts/fct_sessions.sql"
    model.write_text(model.read_text() + "\n-- changed\n")
    assert model_version(project) != before


def test_model_version_changes_with_seed(project):
    before = model_version(project)
    seed = project / "seeds/product_category_map.csv"
    seed.write_text(seed.read_text() + "Notebooks & Journals,Office\n")
    assert model_version(project) != before


# --- gold_steps ---


def test_gold_steps_build_dimensions_whole_then_facts_per_range_then_test():
    steps = gold_steps([["2016-11-25", "2016-11-25"], ["2016-11-28", "2016-11-30"]])
    assert steps == [
        ["seed", "--select", "path:seeds"],
        ["run", "--select", "path:models/gold/dimensions"],
        [
            "run",
            "--select",
            "path:models/gold/facts",
            "path:models/gold/marts",
            "--event-time-start",
            "2016-11-25",
            "--event-time-end",
            "2016-11-26",
        ],
        [
            "run",
            "--select",
            "path:models/gold/facts",
            "path:models/gold/marts",
            "--event-time-start",
            "2016-11-28",
            "--event-time-end",
            "2016-12-01",
        ],
        ["test", "--select", "path:models/gold"],
    ]


def test_gold_steps_without_dates_do_nothing():
    assert gold_steps([]) == []


# --- silver_test_args ---


def test_silver_tests_leave_out_gold_tests_that_read_silver():
    # Gold tests that also read Silver must not run before Gold is rebuilt:
    # "buildable" keeps only tests whose every parent is Silver or upstream of it.
    args = silver_test_args(["2016-11-25"])
    assert args[:5] == ["test", "--select", "silver", "--indirect-selection", "buildable"]
    assert args[5:] == ["--vars", '{"held_back_dates": ["2016-11-25"]}']
