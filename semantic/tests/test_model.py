import copy
import subprocess
import sys

from semantic.drift import MODEL_PATH, load_model, missing_columns

VALIDATOR = "semantic/vendor/ossie/validation/validate.py"


def test_model_validates():
    result = subprocess.run(  # noqa: S603
        [sys.executable, VALIDATOR, str(MODEL_PATH)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_field_exists_in_gold(gold_con):
    assert missing_columns(load_model(), gold_con) == []


def test_missing_column_is_reported(gold_con):
    model = copy.deepcopy(load_model())
    sessions = next(d for d in model["datasets"] if d["name"] == "fct_sessions")
    sessions["fields"].append({"name": "nope", "expression": {"sql": "nope"}, "datatype": "String"})
    assert missing_columns(model, gold_con) == ["fct_sessions.nope"]


def test_every_metric_has_dax():
    for dataset in load_model()["datasets"]:
        for metric in dataset.get("metrics", []):
            dialects = metric["expression"].get("nonportable_dialects", [])
            assert any(d["dialect"] == "DAX" for d in dialects), metric["name"]
