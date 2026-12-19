"""Prepare storage and the Iceberg catalog for Bronze. Safe to run repeatedly.

Steps (each skipped if already done):
  1. Create the MinIO bucket that holds the lakehouse files.
  2. Bootstrap Lakekeeper (one-time server initialisation).
  3. Create the Bronze warehouse: a named location in the bucket that
     Lakekeeper manages Iceberg tables in.

Run with the stack up:  make bootstrap
Settings come from environment variables (loaded from .env by the Makefile).
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

import s3fs

# Addresses as seen from the host (this script) ...
MINIO_HOST_URL = f"http://localhost:{os.environ.get('MINIO_API_PORT', '9000')}"
LAKEKEEPER_URL = f"http://localhost:{os.environ.get('LAKEKEEPER_PORT', '8181')}"
# ... and as seen from inside the Docker network (Lakekeeper itself).
MINIO_INTERNAL_URL = "http://minio:9000"

# Lakekeeper's default project when running without authentication.
DEFAULT_PROJECT_ID = "00000000-0000-0000-0000-000000000000"


def api(method: str, path: str, body: dict | None = None) -> dict:
    """Call the Lakekeeper management API and return the JSON response ({} if empty)."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(  # noqa: S310 (see comment below)
        LAKEKEEPER_URL + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    # S310: URL is always http://localhost:<port>, built above; no user-supplied scheme.
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        raw = response.read()
    return json.loads(raw) if raw else {}


def ensure_bucket(bucket: str) -> None:
    """Create the MinIO bucket if it does not exist."""
    fs = s3fs.S3FileSystem(
        key=os.environ["MINIO_ROOT_USER"],
        secret=os.environ["MINIO_ROOT_PASSWORD"],
        endpoint_url=MINIO_HOST_URL,
    )
    if fs.exists(bucket):
        print(f"bucket '{bucket}': already exists")
    else:
        fs.mkdir(bucket)
        print(f"bucket '{bucket}': created")


def ensure_bootstrapped() -> None:
    """Bootstrap Lakekeeper once; later calls see bootstrapped=true and skip."""
    if api("GET", "/management/v1/info").get("bootstrapped"):
        print("lakekeeper: already bootstrapped")
        return
    api("POST", "/management/v1/bootstrap", {"accept-terms-of-use": True})
    print("lakekeeper: bootstrapped")


def ensure_warehouse(name: str, bucket: str) -> None:
    """Create the warehouse if no warehouse with this name exists."""
    existing = api("GET", "/management/v1/warehouse").get("warehouses", [])
    if any(w.get("name") == name for w in existing):
        print(f"warehouse '{name}': already exists")
        return
    api(
        "POST",
        "/management/v1/warehouse",
        {
            "warehouse-name": name,
            "project-id": DEFAULT_PROJECT_ID,
            "storage-profile": {
                "type": "s3",
                "bucket": bucket,
                "key-prefix": name,  # files go to s3://<bucket>/<name>/...
                "endpoint": MINIO_INTERNAL_URL,
                "region": "local-01",  # MinIO ignores it, the S3 API requires one
                "path-style-access": True,  # MinIO: http://host/bucket/key
                "flavor": "s3-compat",
                # Vend short-lived credentials via MinIO's STS endpoint,
                # as in Lakekeeper's official minimal example.
                "sts-enabled": True,
                "sts-endpoint": MINIO_INTERNAL_URL,
            },
            # Credentials Lakekeeper itself uses. Stored encrypted in Postgres.
            # TODO (open issue): replace root with a dedicated MinIO user.
            "storage-credential": {
                "type": "s3",
                "credential-type": "access-key",
                "access-key-id": os.environ["MINIO_ROOT_USER"],
                "secret-access-key": os.environ["MINIO_ROOT_PASSWORD"],
            },
        },
    )
    print(f"warehouse '{name}': created at s3://{bucket}/{name}/")


def main() -> None:
    bucket = os.environ.get("LAKEHOUSE_BUCKET", "lakehouse")
    warehouse = os.environ.get("LAKEKEEPER_WAREHOUSE", "bronze")
    try:
        ensure_bucket(bucket)
        ensure_bootstrapped()
        ensure_warehouse(warehouse, bucket)
    except urllib.error.HTTPError as err:
        # Show Lakekeeper's error body: it says what was wrong with the request.
        raise SystemExit(f"Lakekeeper API error {err.code}: {err.read().decode()}") from err


if __name__ == "__main__":
    main()
