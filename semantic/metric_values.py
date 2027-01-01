"""Print every metric for one month from serving.gold: the SQL side of the SQL/DAX parity check.

Compare with the same measures in Power BI (a card per measure, filtered to the month) after a
refresh. Run in Airflow: make metric-values MONTH=2016-12
"""

import argparse
import datetime as dt

from publishing.serving import connect
from semantic.compile import MONTH, compile_query
from semantic.drift import load_model


def month_values(con, model: dict, month: dt.date) -> dict[str, object]:
    """Every metric for the month, each dataset in one query."""
    last = (month.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    values = {}
    for dataset in model["datasets"]:
        names = [m["name"] for m in dataset.get("metrics", [])]
        if not names:
            continue
        sql, params = compile_query(
            model, names, [MONTH], start=month, end=last, catalog="serving.gold"
        )
        row = con.execute(sql, params).fetchone()
        values.update(zip(names, row[1:], strict=True))
    return values


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="YYYY-MM")
    month = dt.date.fromisoformat(parser.parse_args().month + "-01")
    with connect() as con:
        for name, value in month_values(con, load_model(), month).items():
            print(f"{name:34} {value}")


if __name__ == "__main__":
    main()
