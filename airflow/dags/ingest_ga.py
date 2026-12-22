"""Ingest GA sessions into Bronze: extract -> load -> audit, one run per date.

One date, a range and a full backfill differ only in how many runs there are.
The work itself is in `ingestion.pipeline`; this file only schedules it.
"""

from __future__ import annotations

import datetime as dt
import logging

from airflow.sdk import Asset, dag, task

from ingestion.config import WINDOW_END, WINDOW_START, load_settings

log = logging.getLogger(__name__)

# This pool has one slot, so only one task at a time writes to the Bronze tables.
BRONZE_WRITER_POOL = "bronze_writer"


def log_failure(context: dict) -> None:
    """Log which task and date failed."""
    log.error("%s failed for %s", context["task_instance"].task_id, context.get("logical_date"))


@dag(
    schedule="@daily",
    start_date=dt.datetime.combine(WINDOW_START, dt.time(), dt.UTC),
    end_date=dt.datetime.combine(WINDOW_END, dt.time(), dt.UTC),
    catchup=False,  # load past dates only when asked to
    max_active_runs=2,  # every extract holds a full date in memory
    default_args={
        "retries": 2,
        "retry_delay": dt.timedelta(minutes=2),
        "execution_timeout": dt.timedelta(minutes=15),
        "on_failure_callback": log_failure,
    },
    tags=["bronze"],
)
def ingest_ga():
    # Tasks import `pipeline` themselves: its libraries take seconds to import,
    # and Airflow re-reads this file all the time.

    @task
    def extract(logical_date=None) -> dict:
        from ingestion import pipeline

        return pipeline.extract(logical_date.date(), load_settings())

    @task(pool=BRONZE_WRITER_POOL)
    def load(extracted: dict, logical_date=None, run_id=None) -> None:
        from ingestion import pipeline

        pipeline.load(logical_date.date(), extracted["staging_path"], run_id, load_settings())

    @task(pool=BRONZE_WRITER_POOL, outlets=[Asset("bronze_ga_sessions")])
    def audit(extracted: dict, logical_date=None, run_id=None) -> None:
        from ingestion import pipeline

        pipeline.audit(logical_date.date(), extracted["source_row_count"], run_id, load_settings())

    extracted = extract()
    load(extracted) >> audit(extracted)


ingest_ga()
