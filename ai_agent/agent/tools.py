"""The analyst's tools (guide 9): plain functions over the Ossie model and Gold.

  list_metrics      governed metrics: name, dataset, meaning, synonyms (from Ossie, no formulas)
  describe_dataset  a metric dataset's metrics and the fields reachable from it
  query_metric      metrics by fields, filtered, for dates: SQL compiled from Ossie (default path)
  sample_values     how a label is spelled, before filtering on it
  run_readonly_sql  fallback: one guarded SELECT; answers labelled "not a governed metric"
  explain_result    the last query's SQL, datasets, loaded dates and Ossie version
  ask_user          2-3 clickable choices when a question could mean different things

The model calls them through `Toolbox.call(name, arguments)`; the MCP server exposes the same
methods. Every call is recorded on `Toolbox.calls`: the record that numbers are checked against.
Adapted from the Denzing retail agent (agent/tools.py): error-with-hint results and ask_user kept.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import duckdb

from ai_agent.agent import db
from ai_agent.agent.guards import check_sql
from semantic.compile import compile_query
from semantic.drift import MODEL_PATH, table_name

LABEL_UNGOVERNED = "not a governed metric"
HINT_NAMES = "Call list_metrics for metric names and describe_dataset for 'dataset.field' names."
HINTS = {
    "validation": "Check the names with describe_dataset, then try again.",
    "timeout": "Aggregate more or narrow the dates. Don't retry the same query.",
    "permission": "Only the Gold tables in the semantic model can be read.",
    "connection": "The database can't be reached; tell the user instead of retrying.",
}


def _error(message: str, hint: str) -> dict:
    return {"error": message, "hint": hint}


def _date(value: str | None) -> dt.date | None:
    return dt.date.fromisoformat(value) if value else None


def _month_end(day: dt.date) -> dt.date:
    return (day.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)


def _inline(sql: str, params: list) -> str:
    """The SQL with its parameters written in, for people to read (never executed)."""
    for value in params:
        literal = "'" + str(value).replace("'", "''") + "'"
        sql = sql.replace("?", literal if not isinstance(value, int | float) else str(value), 1)
    return sql


def ossie_version(path: Path = MODEL_PATH) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


class Toolbox:
    """One conversation turn's tools, bound to a connection and the Ossie model."""

    def __init__(self, con: duckdb.DuckDBPyConnection, model: dict, catalog: str = "gold.main"):
        self.con, self.model, self.catalog = con, model, catalog
        self.datasets = {d["name"]: d for d in model["datasets"]}
        self.metric_dataset = {
            m["name"]: d for d in model["datasets"] for m in d.get("metrics", [])
        }
        self.calls: list[dict] = []
        self.choices: list[str] = []
        self.last_query: dict | None = None
        self._range: tuple[dt.date, dt.date] | None = None

    # ------------------------------------------------------------------ helpers

    def loaded_range(self) -> tuple[dt.date, dt.date]:
        if self._range is None:
            self._range = db.loaded_range(self.con, self.catalog)
        return self._range

    def _fields(self, dataset: str) -> dict[str, str]:
        """'dataset.field' -> meaning, for the dataset and the dimensions one join away."""
        reachable = [dataset] + [
            r["to"] for r in self.model["relationships"] if r["from"] == dataset
        ]
        fields = {}
        for name in reachable:
            for f in self.datasets[name]["fields"]:
                if f["name"].endswith("_key"):
                    continue
                note = f.get("description", "")
                context = f.get("ai_context")
                if isinstance(context, dict) and context.get("instructions"):
                    note = f"{note} {context['instructions']}".strip()
                fields[f"{name}.{f['name']}"] = note
        return fields

    # ------------------------------------------------------------------ tools

    def list_metrics(self) -> dict:
        metrics = []
        for d in self.model["datasets"]:
            for m in d.get("metrics", []):
                context = m.get("ai_context") or {}
                metrics.append(
                    {
                        "name": m["name"],
                        "dataset": d["name"],
                        "meaning": m.get("description", "").split(". ")[0].rstrip(".") + ".",
                        "synonyms": context.get("synonyms", [])
                        if isinstance(context, dict)
                        else [],
                    }
                )
        return {"metrics": metrics}

    def describe_dataset(self, dataset: str) -> dict:
        ds = self.datasets.get(dataset)
        if ds is None or not ds.get("metrics"):
            facts = [d for d, v in self.datasets.items() if v.get("metrics")]
            return _error(f"{dataset} is not a metric dataset", f"Use one of {facts}.")
        return {
            "dataset": dataset,
            "description": ds.get("description", ""),
            "metrics": {m["name"]: m.get("description", "") for m in ds["metrics"]},
            "fields": self._fields(dataset),
        }

    def query_metric(
        self,
        metrics: list[str],
        group_by: list[str] | None = None,
        filters: dict[str, list] | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> dict:
        # Models sometimes send one value where a list is expected.
        metrics = [metrics] if isinstance(metrics, str) else metrics
        group_by = [group_by] if isinstance(group_by, str) else group_by
        if isinstance(filters, dict):
            filters = {
                k: [v] if isinstance(v, str | int | float) else v for k, v in filters.items()
            }
        unknown = [m for m in metrics if m not in self.metric_dataset]
        if unknown:
            return _error(f"unknown metric(s): {unknown}", HINT_NAMES)
        first, last = self.loaded_range()
        try:
            want_start, want_end = _date(start) or first, _date(end) or last
        except ValueError:
            return _error("dates must be YYYY-MM-DD", "Write dates like 2016-12-01.")
        note = ""
        if want_end < first or want_start > last:
            return {
                "rows": [],
                "dates": {"start": str(want_start), "end": str(want_end)},
                "note": f"No data for these dates: the loaded data covers {first} to {last}.",
            }
        use_start, use_end = max(want_start, first), min(want_end, last)
        if (use_start, use_end) != (want_start, want_end):
            note = f"Only {first} to {last} is loaded, so {use_start} to {use_end} was used."
        windowed = any(" OVER " in self._metric(m)["expression"]["sql"].upper() for m in metrics)
        if windowed:  # month-over-month compares whole months only
            use_start, use_end = use_start.replace(day=1), _month_end(use_end)
        try:
            sql, params = compile_query(
                self.model,
                metrics,
                group_by or [],
                filters or {},
                use_start,
                use_end,
                catalog=self.catalog,
            )
            # Groups other than dates come biggest first, so a cut at MAX_ROWS keeps the top ones.
            ranked = bool(group_by) and not any(g.startswith("dim_date.") for g in group_by)
            if ranked:
                sql = f'SELECT * FROM ({sql}) ORDER BY "{metrics[0]}" DESC NULLS LAST'  # noqa: S608
            rows, cut = db.fetch(self.con, sql, params)
        except ValueError as failure:
            return _error(str(failure), HINT_NAMES)
        except db.QueryError as failure:
            return _error(str(failure), HINTS[failure.kind])
        shown = _inline(sql, params)
        refs = [r.split(".")[0] for r in [*(group_by or []), *(filters or {})]]
        datasets = [self.metric_dataset[metrics[0]]["name"]]
        datasets += sorted({r for r in refs if r not in datasets})
        self.last_query = {"sql": shown, "datasets": datasets, "governed": True}
        out = {
            "rows": rows,
            "dates": {"start": str(use_start), "end": str(use_end)},
            "sql": shown,
            "definitions": [
                {"metric": m, "meaning": self._metric(m).get("description", "")} for m in metrics
            ],
        }
        if cut:
            out["cut"] = (
                f"only the top {db.MAX_ROWS} rows by {metrics[0]} are shown"
                if ranked
                else f"only the first {db.MAX_ROWS} rows are shown"
            )
        if note:
            out["note"] = note
        return out

    def sample_values(self, field: str) -> dict:
        dataset, _, name = field.partition(".")
        ds = self.datasets.get(dataset)
        spec = next((f for f in ds["fields"] if f["name"] == name), None) if ds else None
        if spec is None:
            return _error(f"unknown field {field}", HINT_NAMES)
        column = spec["expression"]["sql"]
        sql = (
            f'SELECT "{column}" AS value, count(*) AS n FROM {self.catalog}.{table_name(ds)} '  # noqa: S608
            f'WHERE "{column}" IS NOT NULL GROUP BY 1 ORDER BY n DESC, 1 LIMIT 20'
        )
        try:
            rows, _ = db.fetch(self.con, sql)
        except db.QueryError as failure:
            return _error(str(failure), HINTS[failure.kind])
        return {"field": field, "values": [r["value"] for r in rows]}

    def run_readonly_sql(self, sql: str) -> dict:
        allowed = {table_name(d) for d in self.model["datasets"]}
        reason = check_sql(sql, allowed)
        if reason:
            return _error(f"refused: {reason}", "Prefer query_metric; it covers governed metrics.")
        try:
            rows, cut = db.fetch(self.con, sql)
        except db.QueryError as failure:
            return _error(str(failure), HINTS[failure.kind])
        self.last_query = {"sql": sql, "datasets": [], "governed": False}
        out = {"rows": rows, "sql": sql, "label": LABEL_UNGOVERNED}
        if cut:
            out["cut"] = f"only the first {db.MAX_ROWS} rows are shown"
        return out

    def explain_result(self) -> dict:
        first, last = self.loaded_range()
        out = {
            "loaded_range": {"start": str(first), "end": str(last)},
            "ossie_version": ossie_version(),
        }
        if self.last_query:
            out.update(self.last_query)
        else:
            out["note"] = "No query has run in this turn yet."
        return out

    def ask_user(self, question: str, choices: list[str]) -> dict:
        choices = [choices] if isinstance(choices, str) else choices
        self.choices = [str(c) for c in choices][:3]
        return {"shown": True, "instruction": "End your turn now with the question as your reply."}

    # ------------------------------------------------------------------ dispatch

    def _metric(self, name: str) -> dict:
        return next(m for m in self.metric_dataset[name]["metrics"] if m["name"] == name)

    def call(self, name: str, arguments: str | dict | None) -> dict:
        """Run one tool call from the model; anything malformed becomes an error it can act on."""
        args = arguments if arguments is not None else {}
        try:
            for _ in range(2):  # some models encode the arguments twice
                if isinstance(args, str):
                    args = json.loads(args) if args.strip() else {}
        except ValueError:
            result = _error("the arguments are not valid JSON", "Send a JSON object.")
        else:
            method = getattr(self, name, None) if name in TOOL_NAMES else None
            if method is None:
                result = _error(f"unknown tool {name}", f"The tools are {TOOL_NAMES}.")
            elif not isinstance(args, dict):
                result = _error("the arguments must be a JSON object", "Send a JSON object.")
            else:
                try:
                    result = method(**args)
                except TypeError:
                    params = SPEC_BY_NAME[name]["function"]["parameters"]["properties"]
                    result = _error(f"wrong arguments for {name}", f"Parameters: {list(params)}.")
                except Exception as failure:  # noqa: BLE001 - a bad value must not end the turn
                    result = _error(f"{name} failed: {failure}", HINT_NAMES)
        self.calls.append(
            {"name": name, "args": args, "result": result, "ok": "error" not in result}
        )
        return result


def _fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


_STRINGS = {"type": "array", "items": {"type": "string"}}
SPECS = [
    _fn("list_metrics", "List every governed metric: name, dataset, meaning, synonyms.", {}, []),
    _fn(
        "describe_dataset",
        "A metric dataset's metrics (full meaning) and the 'dataset.field' names you can group "
        "or filter by, with their meaning.",
        {"dataset": {"type": "string", "description": "e.g. fct_sessions"}},
        ["dataset"],
    ),
    _fn(
        "query_metric",
        "Compute governed metrics, all from one dataset, optionally grouped and filtered. Use it "
        "for every number. Dates YYYY-MM-DD, inclusive; omitted dates mean all loaded data. "
        "Month-over-month metrics (*_mom_change) need group_by ['dim_date.month_start'].",
        {
            "metrics": {**_STRINGS, "description": "metric names from list_metrics"},
            "group_by": {**_STRINGS, "description": "'dataset.field' names"},
            "filters": {
                "type": "object",
                "description": "'dataset.field' -> allowed values, spelled as sample_values shows",
                "additionalProperties": _STRINGS,
            },
            "start": {"type": "string", "description": "first day, YYYY-MM-DD"},
            "end": {"type": "string", "description": "last day, YYYY-MM-DD"},
        },
        ["metrics"],
    ),
    _fn(
        "sample_values",
        "The most common values of one field (up to 20), to spell a filter value exactly.",
        {
            "field": {
                "type": "string",
                "description": "'dataset.field', e.g. dim_device.device_category",
            }
        },
        ["field"],
    ),
    _fn(
        "run_readonly_sql",
        "Fallback when no governed metric fits: one SELECT over the Gold tables (fct_sessions, "
        "dim_channel, ...). The answer must say it is not a governed metric.",
        {"sql": {"type": "string"}},
        ["sql"],
    ),
    _fn(
        "explain_result",
        "The last query's SQL, datasets, the loaded date range and the semantic model version.",
        {},
        [],
    ),
    _fn(
        "ask_user",
        "Ask a short clarifying question with 2 or 3 choices when the question could mean "
        "different things; then end your turn.",
        {"question": {"type": "string"}, "choices": {**_STRINGS, "description": "2 or 3 choices"}},
        ["question", "choices"],
    ),
]
SPEC_BY_NAME = {s["function"]["name"]: s for s in SPECS}
TOOL_NAMES = list(SPEC_BY_NAME)
