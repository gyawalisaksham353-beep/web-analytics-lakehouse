"""Source: the public Google Analytics sample in BigQuery, one table per date.

Tables are read whole with `list_rows` instead of a SQL query, because our
account may not run queries (docs/DECISIONS.md, entry 1).
"""

from __future__ import annotations

import datetime as dt

import pyarrow as pa
from google.cloud import bigquery

DATASET = "bigquery-public-data.google_analytics_sample"


def connect(gcp_project: str) -> bigquery.Client:
    """Open BigQuery with the Application Default Credentials."""
    return bigquery.Client(project=gcp_project)


def table_id(partition_date: dt.date) -> str:
    """Name of the table for one date, e.g. <dataset>.ga_sessions_20161125."""
    return f"{DATASET}.ga_sessions_{partition_date:%Y%m%d}"


def count_rows(client: bigquery.Client, table_id: str) -> int:
    """Row count according to BigQuery, without reading the rows."""
    return client.get_table(table_id).num_rows


def read_table(client: bigquery.Client, table_id: str) -> pa.Table:
    """Read a whole table into memory."""
    # The faster Storage API would need another permission we do not have.
    return client.list_rows(table_id).to_arrow(create_bqstorage_client=False)
