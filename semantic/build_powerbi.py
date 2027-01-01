"""Generate the Power BI semantic model from the Ossie file (never edit the output by hand).

1. The pinned converter (apache/ossie-converters, microsoft) turns the Ossie YAML into a
   TMSL model.bim. Any warning not in converter_allowlist.txt fails the build.
2. Post-processing (proven in Spike 2) makes it importable from PostgreSQL:
   - partitions: Direct Lake placeholder -> Import, Power Query over
     PostgreSQL.Database(PG_Server, PG_Database), schema `gold` of the serving database;
   - two parameters PG_Server / PG_Database (connection values, no secrets);
   - every measure moved to a `_Measures` table, folder Metrics;
   - dim_date marked as the date table;
   - number formats for the measures and the month (how a value looks, not what it means).
3. Written as a Power BI Project (TMSL layout, no .NET needed). Only the semantic model is
   regenerated; the report folder is created once and then belongs to Power BI Desktop.

Run: .venv/bin/python -m semantic.build_powerbi   (or `make powerbi`)
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from semantic.drift import MODEL_PATH

NAME = "GaAnalytics"
POWERBI_DIR = Path(__file__).parents[1] / "powerbi"
ALLOWLIST_PATH = Path(__file__).parent / "converter_allowlist.txt"
CONVERTER = Path(sys.executable).with_name("ossie-microsoft")
MEASURES_TABLE = "_Measures"
MEASURE_FOLDER = "Metrics"
EMPTY_REPORT = {
    "config": json.dumps({"version": "5.43", "themeCollection": {}}),
    "layoutOptimization": 0,
    "resourcePackages": [],
    "sections": [
        {
            "name": "ReportSection",
            "displayName": "Page 1",
            "displayOption": 1,
            "width": 1280,
            "height": 720,
            "config": "{}",
            "filters": "[]",
            "visualContainers": [],
        }
    ],
    "filters": "[]",
}


def load_allowlist(path: Path = ALLOWLIST_PATH) -> list[re.Pattern]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [re.compile(line) for line in lines if line.strip() and not line.startswith("#")]


def unexpected_warnings(warnings: list[str], allowlist: list[re.Pattern]) -> list[str]:
    """Warning lines that no allow-list pattern matches."""
    return [w for w in warnings if not any(p.match(w) for p in allowlist)]


def convert(model_path: Path = MODEL_PATH) -> tuple[dict, list[str]]:
    """Run the converter: (model.bim as a dict, its warning lines)."""
    with tempfile.TemporaryDirectory() as tmp:
        bim_path = Path(tmp) / "model.bim"
        result = subprocess.run(  # noqa: S603 - fixed executable, our own paths
            [str(CONVERTER), "export", "-i", str(model_path), "-o", str(bim_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"converter failed:\n{result.stdout}{result.stderr}")
        bim = json.loads(bim_path.read_text(encoding="utf-8-sig"))
    warnings = [line for line in (result.stdout + result.stderr).splitlines() if line.strip()]
    return bim, warnings


def _m_parameter(value: str) -> list[str]:
    return [f'"{value}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]']


def _postgres_partition(table: dict, schema: str) -> dict:
    m = [
        "let",
        "    Source = PostgreSQL.Database(PG_Server, PG_Database),",
        f'    Data = Source{{[Schema="{schema}", Item="{table["name"]}"]}}[Data]',
        "in",
        "    Data",
    ]
    return {"name": table["name"], "mode": "import", "source": {"type": "m", "expression": m}}


def _measure_format(name: str) -> str:
    """How Power BI shows a measure, from the naming used in the Ossie file."""
    if name.endswith("_mom_change"):
        return "▲ 0.0%;▼ 0.0%;0.0%"
    if name.endswith("_rate") or name == "cart_abandonment":
        return "0.00%"
    if name == "average_order_value":
        return "\\$#,0.00"
    if name in ("revenue", "product_revenue"):
        return "\\$#,0"
    return "#,0"


def postprocess(
    bim: dict, server: str, database: str, schema: str = "gold", date_table: str = "dim_date"
) -> dict:
    """Make the converter's model importable from PostgreSQL (see the module docstring)."""
    model = bim["model"]
    measures: list[dict] = []
    for table in model["tables"]:
        table["partitions"] = [_postgres_partition(table, schema)]
        measures.extend(table.pop("measures", []))
        if table["name"] == date_table:
            keys = [c for c in table["columns"] if c.get("isKey")]
            if not any(c.get("dataType") == "dateTime" for c in keys):
                raise ValueError(f"{date_table} has no date key column")
            table["dataCategory"] = "Time"
            next(c for c in table["columns"] if c["name"] == "month_start")["formatString"] = (
                "mmm yyyy"
            )
    for measure in measures:
        measure["displayFolder"] = MEASURE_FOLDER
        measure["formatString"] = _measure_format(measure["name"])
    model["tables"].append(
        {
            "name": MEASURES_TABLE,
            "columns": [{"name": "_", "dataType": "string", "isHidden": True, "sourceColumn": "_"}],
            "partitions": [
                {
                    "name": MEASURES_TABLE,
                    "mode": "import",
                    "source": {"type": "m", "expression": ["#table(type table [_ = text], {})"]},
                }
            ],
            "measures": measures,
        }
    )
    model["expressions"] = [
        {"name": "PG_Server", "kind": "m", "expression": _m_parameter(server)},
        {"name": "PG_Database", "kind": "m", "expression": _m_parameter(database)},
    ]
    return bim


def model_signature(model: dict) -> dict:
    """What the Ossie file decides: tables, columns, measures, joins. Ignores what Power BI
    Desktop adds on save (lineage tags, annotations), so the up-to-date check survives it."""

    def text(expression) -> str:
        return "\n".join(expression) if isinstance(expression, list) else expression

    return {
        "tables": {
            t["name"]: {
                "columns": sorted(c["name"] for c in t.get("columns", [])),
                "measures": {m["name"]: text(m["expression"]) for m in t.get("measures", [])},
                "partition": text(t["partitions"][0]["source"].get("expression", "")),
            }
            for t in model["tables"]
        },
        "relationships": sorted(
            (r["fromTable"], r["fromColumn"], r["toTable"], r["toColumn"])
            for r in model.get("relationships", [])
        ),
    }


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_project(bim: dict, out: Path = POWERBI_DIR) -> Path:
    """Write the semantic model; create the report and .pbip only if they do not exist yet."""
    model_dir = out / f"{NAME}.SemanticModel"
    _write_json(model_dir / "model.bim", bim)
    _write_json(model_dir / "definition.pbism", {"version": "1.0", "settings": {}})
    report_dir = out / f"{NAME}.Report"
    if not report_dir.exists():
        _write_json(
            report_dir / "definition.pbir",
            {
                "version": "1.0",
                "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}},
            },
        )
        _write_json(report_dir / "report.json", EMPTY_REPORT)
    pbip = out / f"{NAME}.pbip"
    if not pbip.exists():
        _write_json(
            pbip,
            {
                "version": "1.0",
                "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
                "settings": {"enableAutoRecovery": True},
            },
        )
    return pbip


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the Power BI model from the Ossie file.")
    parser.add_argument("--out", type=Path, default=POWERBI_DIR)
    parser.add_argument("--server", default="localhost:5432", help="PostgreSQL as Power BI sees it")
    parser.add_argument("--database", default="serving")
    args = parser.parse_args()

    bim, warnings = convert()
    unexpected = unexpected_warnings(warnings, load_allowlist())
    if unexpected:
        sys.exit(
            "Unexpected converter warnings (fix the model or extend the allow-list):\n"
            + "\n".join(unexpected)
        )
    print(f"Wrote {write_project(postprocess(bim, args.server, args.database), args.out)}")


if __name__ == "__main__":
    main()
