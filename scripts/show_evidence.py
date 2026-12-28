"""Print evidence for the guide's Iceberg acceptance criteria, read from Bronze.

1. Partition pruning: files Iceberg plans to read for one day and one month vs all files.
2. Schema change: the table's schema versions and the columns each later version added.
3. Time travel: the row count of one date at an old snapshot and now.

Read only. Run it with `make evidence` (inside the Airflow container).
"""

import datetime as dt

from pyiceberg.expressions import And, EqualTo, GreaterThanOrEqual, LessThan
from pyiceberg.schema import index_by_name

from ingestion.config import load_settings
from ingestion.lakehouse import connect_catalog

TABLE = "ga.sessions"
DAY = dt.date(2016, 11, 25)


def main() -> None:
    table = connect_catalog(load_settings()).load_table(TABLE)

    print("== 1. Partition pruning (partition spec:", table.spec(), ")")
    month = And(
        GreaterThanOrEqual("date", dt.date(2016, 11, 1)), LessThan("date", dt.date(2016, 12, 1))
    )
    all_files = len(list(table.scan().plan_files()))
    for label, row_filter in (
        ("one day 2016-11-25", EqualTo("date", DAY)),
        ("November 2016", month),
    ):
        planned = len(list(table.scan(row_filter=row_filter).plan_files()))
        print(f"  {label:<20} files planned: {planned:>4} of {all_files}")

    print("\n== 2. Schema versions")
    schemas = sorted(table.schemas().values(), key=lambda s: s.schema_id)
    previous: set[str] = set()
    for schema in schemas:
        # index_by_name lists nested columns twice (with and without .element); keep one
        names = {n for n in index_by_name(schema) if ".element" not in n}
        added = sorted(names - previous) if previous else []
        print(f"  schema {schema.schema_id}: {len(names)} columns (nested included)", end="")
        print(f", added: {', '.join(added)}" if added else "")
        previous = names
    print(f"  current schema id: {table.schema().schema_id}")

    print(f"\n== 3. Time travel: rows of {DAY} at each snapshot that changed them")
    print("  (a reload is one overwrite: a delete snapshot, 0 rows, then an append)")
    snapshots = sorted(table.snapshots(), key=lambda s: s.timestamp_ms)
    print(f"  snapshots in the table: {len(snapshots)}")
    day_rows = None
    for snapshot in snapshots:
        rows = (
            table.scan(
                row_filter=EqualTo("date", DAY),
                selected_fields=("date",),
                snapshot_id=snapshot.snapshot_id,
            )
            .to_arrow()
            .num_rows
        )
        if rows != day_rows:
            when = dt.datetime.fromtimestamp(snapshot.timestamp_ms / 1000, dt.UTC)
            print(f"  snapshot {snapshot.snapshot_id} at {when:%Y-%m-%d %H:%M} UTC: {rows} rows")
            day_rows = rows
    now = table.scan(row_filter=EqualTo("date", DAY), selected_fields=("date",))
    print(f"  now: {now.to_arrow().num_rows} rows")


if __name__ == "__main__":
    main()
