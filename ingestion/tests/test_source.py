"""Reading one date from BigQuery: query shape, dry run first, byte limit."""

import datetime as dt

import pyarrow as pa
import pytest

from ingestion import source

DATE = dt.date(2016, 11, 25)


class FakeJob:
    def __init__(self, total_bytes_processed: int, rows: pa.Table):
        self.total_bytes_processed = total_bytes_processed
        self._rows = rows

    def to_arrow(self, create_bqstorage_client: bool) -> pa.Table:
        assert create_bqstorage_client is False
        return self._rows


class FakeClient:
    """Records every query as (sql, config) and answers with a fixed estimate."""

    def __init__(self, estimated_bytes: int):
        self.estimated_bytes = estimated_bytes
        self.calls = []
        self.rows = pa.table({"date": ["20161125"]})

    def query(self, sql, job_config):
        self.calls.append((sql, job_config))
        return FakeJob(self.estimated_bytes, self.rows)


def test_query_filters_on_the_table_suffix_as_a_parameter():
    config = source.query_config(DATE, dry_run=False)

    assert "_TABLE_SUFFIX = @table_suffix" in source.QUERY
    assert "20161125" not in source.QUERY  # the date is never pasted into the SQL
    (parameter,) = config.query_parameters
    assert (parameter.name, parameter.value) == ("table_suffix", "20161125")


def test_every_query_has_the_byte_limit():
    for dry_run in (True, False):
        config = source.query_config(DATE, dry_run=dry_run)
        assert config.maximum_bytes_billed == source.MAX_BYTES_PER_DATE


def test_dry_run_comes_first_then_the_real_query():
    client = FakeClient(estimated_bytes=19 * 1000**2)

    rows = source.read_date(client, DATE)

    assert [config.dry_run for _sql, config in client.calls] == [True, False]
    assert rows is client.rows


def test_a_query_over_the_limit_is_refused_before_it_runs():
    client = FakeClient(estimated_bytes=source.MAX_BYTES_PER_DATE + 1)

    with pytest.raises(source.QueryTooLargeError):
        source.read_date(client, DATE)

    assert [config.dry_run for _sql, config in client.calls] == [True]  # no real query
