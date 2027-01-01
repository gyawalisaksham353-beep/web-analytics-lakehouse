"""Turn Ossie metrics into one DuckDB query (Ossie itself has no query engine).

Every formula comes from the model: this module only joins, filters and groups.
A query reads one fact dataset; group-by and filter fields are "dataset.field" on
that fact or on a dimension one many-to-one relationship away. Values are bound
as parameters, and identifiers are taken from the model only.
"""

import datetime as dt

from semantic.drift import table_name

MONTH = "dim_date.month_start"
_MONTH_EXPR = "DATE_TRUNC('month', session_date)"  # the ORDER BY of every _mom_change metric


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _scan(dataset: dict, catalog: str) -> str:
    """The dataset's table with its columns renamed to field names (metrics use field names)."""
    cols = ", ".join(f"{f['expression']['sql']} AS {_quote(f['name'])}" for f in dataset["fields"])
    return f"(SELECT {cols} FROM {catalog}.{table_name(dataset)})"  # noqa: S608 - identifiers from the model


def compile_query(
    model: dict,
    metrics: list[str],
    group_by: list[str] | None = None,
    filters: dict[str, list] | None = None,
    start: dt.date | None = None,
    end: dt.date | None = None,
    catalog: str = "gold.main",
) -> tuple[str, list]:
    """SQL and parameters for metrics by group_by, filtered; start and end inclusive.

    Rows are the group values in group_by order, then the metrics in metrics order.
    """
    group_by, filters = list(group_by or []), dict(filters or {})
    datasets = {d["name"]: d for d in model["datasets"]}
    owner = {m["name"]: d for d in model["datasets"] for m in d.get("metrics", [])}

    for name in metrics:
        if name not in owner:
            raise ValueError(f"unknown metric: {name}")
    if not metrics or len({owner[m]["name"] for m in metrics}) != 1:
        raise ValueError(f"metrics must come from one dataset: {metrics}")
    fact = owner[metrics[0]]
    formulas = {m["name"]: m["expression"]["sql"] for m in fact["metrics"]}
    windowed = any(" OVER " in formulas[m].upper() for m in metrics)
    if windowed and group_by != [MONTH]:
        raise ValueError(f"month-over-month metrics need group_by=['{MONTH}'] only")
    month_end = end and (end + dt.timedelta(days=1)).day == 1
    if windowed and ((start and start.day != 1) or (end and not month_end)):
        # DAX compares a partial month with the same days a month earlier; SQL cannot.
        raise ValueError(
            "month-over-month metrics compare whole months: start on a 1st, end on a last day"
        )

    joins = {
        r["to"]: r
        for r in model["relationships"]
        if r["from"] == fact["name"] and r["to"] != fact["name"]
    }

    def column(ref: str) -> str:
        """Resolve "dataset.field" to a column of the joined query, adding the join."""
        ds_name, _, field = ref.partition(".")
        ds = datasets.get(ds_name)
        if ds is None or field not in {f["name"] for f in ds["fields"]}:
            raise ValueError(f"unknown field: {ref}")
        if ds_name == fact["name"]:
            return f"f.{_quote(field)}"
        if ds_name not in joins:
            raise ValueError(f"{ref}: {ds_name} is not reachable from {fact['name']}")
        used.add(ds_name)
        return f"{_quote(ds_name)}.{_quote(field)}"

    used: set[str] = set()
    params: list = []
    where = []
    if start or end:
        low = start
        if windowed and start:  # read the previous month too, so the first month has a LAG
            low = (start.replace(day=1) - dt.timedelta(days=1)).replace(day=1)
        where.append("f.session_date BETWEEN ? AND ?")
        params += [low or dt.date.min, end or dt.date.max]
    for ref, values in filters.items():
        if not values:
            raise ValueError(f"filter {ref} has no values")
        if any(v is None for v in values):  # IN (NULL) matches nothing: a silent 0
            raise ValueError(f"filter {ref}: None is not a value (Gold uses 'Unknown')")
        where.append(f"{column(ref)} IN ({', '.join('?' for _ in values)})")
        params += list(values)

    keys = [] if windowed else [column(ref) for ref in group_by]
    base_cols = ["f.*"] + [f"{k} AS g{i}" for i, k in enumerate(keys)]
    from_ = [f"{_scan(fact, catalog)} AS f"]
    for name in sorted(used):
        rel = joins[name]
        on = " AND ".join(
            f"f.{_quote(a)} = {_quote(name)}.{_quote(b)}"
            for a, b in zip(rel["from_columns"], rel["to_columns"], strict=True)
        )
        from_.append(f"LEFT JOIN {_scan(datasets[name], catalog)} AS {_quote(name)} ON {on}")
    base = f"SELECT {', '.join(base_cols)} FROM {' '.join(from_)}"  # noqa: S608 - identifiers from the model
    if where:
        base += " WHERE " + " AND ".join(where)

    group_exprs = [_MONTH_EXPR] if windowed else [f"g{i}" for i in range(len(keys))]
    out = [f"{e} AS {_quote(ref)}" for e, ref in zip(group_exprs, group_by, strict=True)]
    if windowed:
        out[0] = f"CAST({_MONTH_EXPR} AS DATE) AS {_quote(MONTH)}"
    out += [f"{formulas[m]} AS {_quote(m)}" for m in metrics]
    sql = f"WITH base AS ({base}) SELECT {', '.join(out)} FROM base"  # noqa: S608 - identifiers from the model
    if group_exprs:
        sql += f" GROUP BY {', '.join(group_exprs)} ORDER BY {', '.join(group_exprs)}"
    if windowed:
        # LAG reads the previous ROW; a month with no rows would make it the wrong month.
        month = _quote(MONTH)
        gap = f"LAG({month}) OVER (ORDER BY {month}) = {month} - INTERVAL 1 MONTH"
        cols = [month] + [
            f"CASE WHEN {gap} THEN {_quote(m)} END AS {_quote(m)}"
            if " OVER " in formulas[m].upper()
            else _quote(m)
            for m in metrics
        ]
        sql = f"SELECT {', '.join(cols)} FROM ({sql})"  # noqa: S608 - identifiers from the model
        if start:
            sql = f"SELECT * FROM ({sql}) WHERE {month} >= ?"  # noqa: S608 - identifiers from the model
            params.append(start)
        sql += f" ORDER BY {month}"
    return sql, params
