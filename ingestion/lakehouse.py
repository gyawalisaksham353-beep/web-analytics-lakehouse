"""Lakehouse storage: staging files and Iceberg tables.

Nothing here knows about Google Analytics, so any dataset can use it.
"""

from __future__ import annotations

import contextlib
import datetime as dt
from urllib.parse import urlparse

import pyarrow as pa
import pyarrow.parquet as pq
from pyarrow import fs
from pyiceberg.catalog import Catalog, load_catalog
from pyiceberg.exceptions import NamespaceAlreadyExistsError, NoSuchTableError
from pyiceberg.expressions import EqualTo
from pyiceberg.table import Table
from pyiceberg.transforms import MonthTransform

from ingestion.config import Settings

# --- Staging files ---


def connect_staging(settings: Settings) -> fs.FileSystem:
    """Open object storage as the ingest user."""
    endpoint = urlparse(settings.s3_endpoint)
    return fs.S3FileSystem(
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        endpoint_override=endpoint.netloc,
        scheme=endpoint.scheme,
        region="local-01",  # required by S3 clients, ignored by our server
    )


def write_file(filesystem: fs.FileSystem, path: str, rows: pa.Table) -> None:
    """Save rows as one Parquet file, replacing any file at that path."""
    pq.write_table(rows, path, filesystem=filesystem)


def read_file(filesystem: fs.FileSystem, path: str) -> pa.Table:
    """Read one Parquet file."""
    return pq.read_table(path, filesystem=filesystem)


# --- Iceberg tables ---


def connect_catalog(settings: Settings) -> Catalog:
    """Open the Iceberg REST catalog."""
    return load_catalog(
        settings.warehouse,
        type="rest",
        uri=settings.catalog_uri,
        warehouse=settings.warehouse,
    )


def create_table(
    catalog: Catalog, name: str, schema: pa.Schema, partition_by_month: str | None = None
) -> None:
    """Create a table, optionally partitioned by the month of a date column."""
    namespace, _ = name.split(".")
    with contextlib.suppress(NamespaceAlreadyExistsError):
        catalog.create_namespace(namespace)

    # A transaction, so the table never exists without its partitioning.
    with catalog.create_table_transaction(name, schema) as transaction:
        if partition_by_month:
            with transaction.update_spec() as spec:
                spec.add_field(partition_by_month, MonthTransform(), f"{partition_by_month}_month")


def get_or_create_table(
    catalog: Catalog, name: str, schema: pa.Schema, partition_by_month: str | None = None
) -> Table:
    """Load a table, creating it first if it does not exist."""
    try:
        return catalog.load_table(name)
    except NoSuchTableError:
        create_table(catalog, name, schema, partition_by_month)
        return catalog.load_table(name)


def replace_date(table: Table, rows: pa.Table, column: str, date: dt.date) -> None:
    """Replace all rows of one date with `rows`, in a single commit.

    Columns that are new in `rows` are added to the table first.
    """
    with table.transaction() as transaction:
        with transaction.update_schema() as schema:
            schema.union_by_name(rows.schema)
        transaction.overwrite(rows, overwrite_filter=EqualTo(column, date))


def count_date(table: Table, column: str, date: dt.date) -> int:
    """Count the rows of one date."""
    scan = table.scan(row_filter=EqualTo(column, date), selected_fields=(column,))
    return scan.to_arrow().num_rows
