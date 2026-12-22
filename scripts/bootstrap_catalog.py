"""Prepare the Iceberg catalog (Lakekeeper): accept its terms, create the warehouse.

Safe to run repeatedly. Run it with `make bootstrap`, which loads .env and
creates the storage bucket first.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

LAKEKEEPER_URL = f"http://localhost:{os.environ['LAKEKEEPER_PORT']}/management/v1"
STORAGE_URL = "http://minio:9000"  # as Lakekeeper sees it, inside the Docker network
DEFAULT_PROJECT_ID = "00000000-0000-0000-0000-000000000000"


def call_api(method: str, path: str, body: dict | None = None) -> dict:
    """Call Lakekeeper's management API and return its JSON answer."""
    request = urllib.request.Request(  # noqa: S310 (the URL is always localhost)
        LAKEKEEPER_URL + path,
        data=json.dumps(body).encode() if body else None,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return json.loads(response.read() or "{}")


def ensure_bootstrapped() -> None:
    """Initialise the server, once."""
    if not call_api("GET", "/info")["bootstrapped"]:
        call_api("POST", "/bootstrap", {"accept-terms-of-use": True})
    print("lakekeeper: ready")


def ensure_warehouse(name: str, bucket: str) -> None:
    """Create the warehouse, which keeps its tables in s3://<bucket>/<name>/."""
    warehouses = call_api("GET", "/warehouse")["warehouses"]
    if name not in [warehouse["name"] for warehouse in warehouses]:
        call_api("POST", "/warehouse", warehouse_definition(name, bucket))
    print(f"warehouse {name}: ready")


def warehouse_definition(name: str, bucket: str) -> dict:
    """Where the warehouse stores its files, and the login Lakekeeper uses for them."""
    return {
        "warehouse-name": name,
        "project-id": DEFAULT_PROJECT_ID,
        "storage-profile": {
            "type": "s3",
            "flavor": "s3-compat",
            "bucket": bucket,
            "key-prefix": name,
            "endpoint": STORAGE_URL,
            "path-style-access": True,
            "region": "local-01",  # required, but ignored by our storage
            # Give clients temporary credentials instead of the login below.
            "sts-enabled": True,
            "sts-endpoint": STORAGE_URL,
        },
        # TODO: use a dedicated storage user instead of root.
        "storage-credential": {
            "type": "s3",
            "credential-type": "access-key",
            "access-key-id": os.environ["MINIO_ROOT_USER"],
            "secret-access-key": os.environ["MINIO_ROOT_PASSWORD"],
        },
    }


def main() -> None:
    try:
        ensure_bootstrapped()
        ensure_warehouse(os.environ["LAKEKEEPER_WAREHOUSE"], os.environ["LAKEHOUSE_BUCKET"])
    except urllib.error.HTTPError as error:
        # The response body says what was wrong with the request.
        raise SystemExit(f"Lakekeeper error {error.code}: {error.read().decode()}") from error


if __name__ == "__main__":
    main()
