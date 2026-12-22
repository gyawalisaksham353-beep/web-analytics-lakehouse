"""Table names, and connection settings from the environment (docker-compose.yml)."""

from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass, field

# Dates this project covers, both included.
WINDOW_START = dt.date(2016, 10, 1)
WINDOW_END = dt.date(2017, 1, 31)

# Iceberg tables in the Bronze warehouse: <namespace>.<table>.
SESSIONS_TABLE = "ga.sessions"
AUDIT_TABLE = "ga.ingest_audit"

# Folder in the bucket for extracted files waiting to be loaded.
STAGING_PREFIX = "staging/ga_sessions"


@dataclass(frozen=True)
class Settings:
    """Where to connect, and as whom."""

    gcp_project: str
    catalog_uri: str
    warehouse: str
    bucket: str
    s3_endpoint: str
    s3_access_key: str = field(repr=False)
    s3_secret_key: str = field(repr=False)


def load_settings() -> Settings:
    """Read the settings; a missing variable fails here, with its name."""
    return Settings(
        gcp_project=os.environ["GCP_PROJECT"],
        catalog_uri=os.environ["ICEBERG_CATALOG_URI"],
        warehouse=os.environ["LAKEKEEPER_WAREHOUSE"],
        bucket=os.environ["LAKEHOUSE_BUCKET"],
        s3_endpoint=os.environ["S3_ENDPOINT"],
        s3_access_key=os.environ["MINIO_INGEST_USER"],
        s3_secret_key=os.environ["MINIO_INGEST_PASSWORD"],
    )
