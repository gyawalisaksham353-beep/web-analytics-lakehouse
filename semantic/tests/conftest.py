import os
from pathlib import Path

import duckdb
import pytest


@pytest.fixture(scope="session")
def gold_con():
    """Gold built by dbt's ci target on the one-day fixture (make semantic-check builds it)."""
    ci_dir = os.environ.get("DBT_CI_DIR", Path(__file__).parents[2] / ".ci")
    path = Path(ci_dir) / "ga_ci_gold.duckdb"
    if not path.exists():
        if os.environ.get("REQUIRE_FIXTURE_GOLD"):  # CI: a skip would hide drift
            pytest.fail(f"no fixture Gold at {path}")
        pytest.skip(f"no fixture Gold at {path}: run `make semantic-check`")
    con = duckdb.connect()
    con.execute(f"ATTACH '{path}' AS gold (READ_ONLY)")
    yield con
    con.close()
