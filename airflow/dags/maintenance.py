"""Weekly clean-up of Silver and Gold: merge small files, drop versions older than 14 days.

The work itself is in `transformation.maintenance`. Bronze is not touched.
"""

from __future__ import annotations

import datetime as dt
import logging

from airflow.sdk import dag, task

log = logging.getLogger(__name__)

# One slot, shared with `transform`: only one task at a time writes to Silver or Gold.
LAKE_WRITER_POOL = "lake_writer"


def log_failure(context: dict) -> None:
    """Log which task failed in which run."""
    log.error("%s failed in run %s", context["task_instance"].task_id, context.get("run_id"))


@dag(
    schedule="@weekly",
    start_date=dt.datetime(2026, 12, 1, tzinfo=dt.UTC),
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=True,
    default_args={
        "retries": 1,
        "retry_delay": dt.timedelta(minutes=2),
        "execution_timeout": dt.timedelta(minutes=30),
        "on_failure_callback": log_failure,
    },
    tags=["silver", "gold"],
)
def maintenance():
    @task(pool=LAKE_WRITER_POOL)
    def maintain(layer: str) -> dict:
        from transformation import maintenance as work

        return work.maintain(work.connect(layer), layer)

    # Separate tasks, so a failure in one catalog does not stop the other.
    for layer in ("silver", "gold"):
        maintain.override(task_id=f"maintain_{layer}")(layer)


maintenance()
