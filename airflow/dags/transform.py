"""Rebuild Silver and Gold after Bronze changes: plan -> build -> record.

Runs when ingest_ga updates the Bronze asset. Each run builds every Bronze date
that is new, reloaded, built with an older model, or failed before, so any number
of runs gives the same result. The work itself is in `transformation.pipeline`.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
from pathlib import Path

from airflow.sdk import Asset, dag, task

log = logging.getLogger(__name__)

# One slot, shared with `maintenance`: only one task at a time writes to Silver or Gold.
LAKE_WRITER_POOL = "lake_writer"


def log_failure(context: dict) -> None:
    """Log which task failed in which run."""
    log.error("%s failed in run %s", context["task_instance"].task_id, context.get("run_id"))


@dag(
    schedule=[Asset("bronze_ga_sessions")],
    start_date=dt.datetime(2026, 12, 1, tzinfo=dt.UTC),
    catchup=False,
    max_active_runs=1,  # one writer; events that arrive meanwhile share the next run
    is_paused_upon_creation=True,
    default_args={
        "retries": 1,
        "retry_delay": dt.timedelta(minutes=2),
        "execution_timeout": dt.timedelta(minutes=10),
        "on_failure_callback": log_failure,
    },
    tags=["silver", "gold"],
)
def transform():
    # Tasks import `pipeline` themselves: duckdb takes time to import, and
    # Airflow re-reads this file all the time.

    @task(pool=LAKE_WRITER_POOL)  # creates the control table
    def plan() -> dict:
        from transformation import pipeline

        return pipeline.plan(Path(os.environ["DBT_PROJECT_DIR"]))

    # A model change rebuilds all dates: about 6 minutes for Silver and 5 for Gold.
    @task(pool=LAKE_WRITER_POOL, execution_timeout=dt.timedelta(minutes=60))
    def build(planned: dict) -> dict[str, str]:
        from transformation import pipeline

        return pipeline.build(planned)

    # Also saves Gold's version for the AI analyst, if no date failed.
    # Gold changed: `publish` copies it to serving. Emitted only when this task succeeds.
    @task(pool=LAKE_WRITER_POOL, outlets=[Asset("gold_ga")])
    def record(planned: dict, failed: dict[str, str], run_id=None) -> None:
        from airflow.sdk.exceptions import AirflowFailException

        from transformation import pipeline

        pipeline.record(planned, failed, run_id)
        # Fail the run after recording, so a held-back date is visible in Airflow too.
        # No retry: a retry would only write the same rows again.
        if failed:
            raise AirflowFailException(f"not published, kept old rows: {sorted(failed)}")

    planned = plan()
    record(planned, build(planned))


transform()
