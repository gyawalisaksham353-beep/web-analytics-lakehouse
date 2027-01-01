"""Publish Gold to PostgreSQL `serving` for Power BI: validate -> check_columns -> copy.

Runs when `transform` finishes without failures (it updates the Gold asset). The Ossie
file decides which tables are copied; a model that is invalid, or that names a column
Gold does not have, stops the run before anything is copied. The copy goes to a new
schema and replaces `serving.gold` in one transaction (see `publishing.serving`).
"""

from __future__ import annotations

import datetime as dt
import logging

from airflow.sdk import Asset, dag, task

log = logging.getLogger(__name__)


def log_failure(context: dict) -> None:
    """Log which task failed in which run."""
    log.error("%s failed in run %s", context["task_instance"].task_id, context.get("run_id"))


@dag(
    schedule=[Asset("gold_ga")],
    start_date=dt.datetime(2026, 12, 1, tzinfo=dt.UTC),
    catchup=False,
    max_active_runs=1,  # one writer of serving
    is_paused_upon_creation=True,
    default_args={
        "retries": 1,
        "retry_delay": dt.timedelta(minutes=2),
        "execution_timeout": dt.timedelta(minutes=15),
        "on_failure_callback": log_failure,
    },
    tags=["serving", "semantic"],
)
def publish():
    @task(retries=0)  # a broken model does not fix itself
    def validate() -> None:
        import subprocess
        import sys

        from semantic.drift import MODEL_PATH

        validator = MODEL_PATH.parent / "vendor/ossie/validation/validate.py"
        result = subprocess.run(  # noqa: S603 - fixed paths
            [sys.executable, str(validator), str(MODEL_PATH)],
            capture_output=True,
            text=True,
            check=False,
        )
        log.info(result.stdout + result.stderr)
        if result.returncode != 0:
            raise RuntimeError("Ossie model is invalid")

    @task(retries=0)
    def check_columns() -> None:
        from publishing.serving import connect
        from semantic.drift import load_model, missing_columns

        with connect() as con:
            missing = missing_columns(load_model(), con)
        if missing:
            raise RuntimeError(f"Ossie fields missing in Gold: {missing}")

    @task
    def copy() -> dict[str, int]:
        from publishing.serving import connect, publish, tables_from_model
        from semantic.drift import load_model

        with connect() as con:
            counts = publish(con, tables_from_model(load_model()))
        log.info("serving.gold row counts: %s", counts)
        return counts

    validate() >> check_columns() >> copy()


publish()
