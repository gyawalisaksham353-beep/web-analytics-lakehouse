"""Source: the public Google Analytics sample in BigQuery, one table per date.

Each date is read with a SQL query on the wildcard table `ga_sessions_*`,
filtered on `_TABLE_SUFFIX` (decision 15). Every query is dry-run first: the
estimate is logged, and a query that would scan more than MAX_BYTES_PER_DATE is
refused before it runs. BigQuery enforces the same limit on the real query.
"""

from __future__ import annotations

import datetime as dt
import logging

import pyarrow as pa
from google.cloud import bigquery

log = logging.getLogger(__name__)

DATASET = "bigquery-public-data.google_analytics_sample"

# All columns: Bronze mirrors the source schema. The date is a query parameter,
# never pasted into the SQL text.
QUERY = """
SELECT *
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX = @table_suffix
"""

# One day scans about 19 MB (dry run of 2016-11-25: 0.019 GB). Ten times that
# leaves room for busier days and still stops a query that lost its filter
# (the whole dataset is about 7 GB).
MAX_BYTES_PER_DATE = 200 * 1000**2


class QueryTooLargeError(RuntimeError):
    """A query would scan more bytes than allowed."""


def connect(gcp_project: str) -> bigquery.Client:
    """Open BigQuery with the Application Default Credentials.

    Queries run (and are billed) in `gcp_project`; the data stays in the public dataset.
    """
    return bigquery.Client(project=gcp_project)


def table_id(partition_date: dt.date) -> str:
    """Name of the table for one date, e.g. <dataset>.ga_sessions_20161125."""
    return f"{DATASET}.ga_sessions_{partition_date:%Y%m%d}"


def count_rows(client: bigquery.Client, table_id: str) -> int:
    """Row count according to BigQuery's table metadata (free, no query)."""
    return client.get_table(table_id).num_rows


def query_config(partition_date: dt.date, *, dry_run: bool) -> bigquery.QueryJobConfig:
    """Settings for the query of one date: its table suffix and the byte limit."""
    return bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("table_suffix", "STRING", f"{partition_date:%Y%m%d}")
        ],
        dry_run=dry_run,
        use_query_cache=not dry_run,  # a cached result would hide the real estimate
        maximum_bytes_billed=MAX_BYTES_PER_DATE,
    )


def estimate_bytes(client: bigquery.Client, partition_date: dt.date) -> int:
    """Bytes the query of one date would scan, from a dry run (free)."""
    job = client.query(QUERY, job_config=query_config(partition_date, dry_run=True))
    return job.total_bytes_processed


def read_date(client: bigquery.Client, partition_date: dt.date) -> pa.Table:
    """Read all sessions of one date: dry run, check the size, then query."""
    estimated = estimate_bytes(client, partition_date)
    log.info("dry run %s: %.1f MB", partition_date, estimated / 1000**2)
    if estimated > MAX_BYTES_PER_DATE:
        raise QueryTooLargeError(
            f"{partition_date}: query would scan {estimated} bytes, limit {MAX_BYTES_PER_DATE}"
        )

    job = client.query(QUERY, job_config=query_config(partition_date, dry_run=False))
    # The faster Storage Read API needs a permission (readsessions.create) we do not rely on.
    return job.to_arrow(create_bqstorage_client=False)
