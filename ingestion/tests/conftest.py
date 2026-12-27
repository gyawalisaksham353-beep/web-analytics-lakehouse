"""Run the real pipeline offline: local files, a local Iceberg catalog, a fake BigQuery."""

import datetime as dt

import pyarrow as pa
import pytest
from pyarrow import fs
from pyiceberg.catalog.memory import InMemoryCatalog

from ingestion import lakehouse, source
from ingestion.config import Settings


class FakeBigQuery:
    """Holds source tables by date; tests change them to simulate the source."""

    def __init__(self):
        self.tables: dict[str, pa.Table] = {}
        self.reported_rows: dict[str, int] = {}  # overrides the metadata row count

    def add(self, date: dt.date, row_count: int) -> str:
        name = source.table_id(date)
        self.tables[name] = pa.table(
            {
                "date": [f"{date:%Y%m%d}"] * row_count,
                "fullVisitorId": [str(i) for i in range(row_count)],
                "hits": [[{"hitNumber": 1}, {"hitNumber": 2}]] * row_count,
            }
        )
        return name

    def count_rows(self, _client, table: str) -> int:
        return self.reported_rows.get(table, self.tables[table].num_rows)

    def read_date(self, _client, date: dt.date) -> pa.Table:
        return self.tables[source.table_id(date)]


@pytest.fixture
def bigquery(monkeypatch) -> FakeBigQuery:
    fake = FakeBigQuery()
    monkeypatch.setattr(source, "connect", lambda _project: None)
    monkeypatch.setattr(source, "count_rows", fake.count_rows)
    monkeypatch.setattr(source, "read_date", fake.read_date)
    return fake


@pytest.fixture
def catalog(tmp_path, monkeypatch) -> InMemoryCatalog:
    local = InMemoryCatalog("test", warehouse=f"file://{tmp_path}/warehouse")
    monkeypatch.setattr(lakehouse, "connect_catalog", lambda _settings: local)
    return local


@pytest.fixture
def settings(tmp_path, monkeypatch) -> Settings:
    # Unlike S3, a disk needs the folder to exist before a file is written.
    s3_write_file = lakehouse.write_file

    def disk_write_file(filesystem, path, rows):
        filesystem.create_dir(path.rsplit("/", 1)[0])
        s3_write_file(filesystem, path, rows)

    disk = fs.SubTreeFileSystem(str(tmp_path), fs.LocalFileSystem())
    monkeypatch.setattr(lakehouse, "write_file", disk_write_file)
    monkeypatch.setattr(lakehouse, "connect_staging", lambda _settings: disk)
    return Settings(
        gcp_project="project",
        catalog_uri="uri",
        warehouse="bronze",
        bucket="lakehouse",
        s3_endpoint="http://s3:9000",
        s3_access_key="user",
        s3_secret_key="secret",  # noqa: S106 (not a real secret)
    )
