"""Load the Ossie model and check it against the Gold tables (guide 8: drift check)."""

import re
from pathlib import Path

import duckdb
import yaml

MODEL_PATH = Path(__file__).parent / "ga_analytics.ossie.yaml"
_COLUMN = re.compile(r"^[a-z_][a-z0-9_]*$")


def load_model(path: Path = MODEL_PATH) -> dict:
    """The Ossie YAML as a dict."""
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def table_name(dataset: dict) -> str:
    """Gold table of a dataset: the last part of its source (gold.<table>)."""
    return dataset["source"].split(".")[-1]


def missing_columns(
    model: dict, con: duckdb.DuckDBPyConnection, catalog: str = "gold", schema: str = "main"
) -> list[str]:
    """Fields ("dataset.field") whose column, or whole table, is not in Gold.

    Only fields that read one column are checked; this model has no computed fields.
    """
    rows = con.execute(
        "select table_name, column_name from information_schema.columns "
        "where table_catalog = ? and table_schema = ?",
        [catalog, schema],
    ).fetchall()
    existing = set(rows)
    missing = []
    for dataset in model["datasets"]:
        table = table_name(dataset)
        for field in dataset["fields"]:
            column = field["expression"]["sql"]
            if _COLUMN.match(column) and (table, column) not in existing:
                missing.append(f"{dataset['name']}.{field['name']}")
    return missing
