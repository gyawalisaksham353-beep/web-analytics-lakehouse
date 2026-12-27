# Web Analytics Lakehouse + AI

A reproducible lakehouse and AI analyst for the Google Merchandise Store's web analytics. Daily Google
Analytics 360 sample data (BigQuery public dataset, Oct 2016 – Jan 2017) is ingested into Apache Iceberg
tables on S3-compatible storage (Bronze), cleaned and modelled with DuckDB and dbt into DuckLake (Silver
and Gold), orchestrated by Apache Airflow, and described once in an Apache Ossie semantic model that drives
both a Power BI report and a governed AI analyst answering questions in plain English.

> Status: Bronze ingestion works. Silver, Gold, the semantic layer, reports and the AI analyst do not exist yet.

---

## Setup from a clean clone

### Prerequisites

| Tool | Why | Notes |
|---|---|---|
| Docker Desktop with WSL 2 integration (or Docker Engine + Compose v2) | Runs every service | Allow ~6 GB RAM for Docker |
| [uv](https://docs.astral.sh/uv/) | Creates the Python environment | Installs Python 3.12 itself |
| `make`, `openssl` | Helper commands, password generation | Preinstalled on most Linux/WSL systems |
| Google Cloud SDK (`gcloud`) | BigQuery access through Application Default Credentials | Only needed for ingestion |
| ~10 GB free disk | Images (~5 GB) and data | On WSL, the limit is free space on the Windows drive |

**Never paste passwords, keys or tokens into chat, code or issues.** All secrets live in `.env`, which is
git-ignored and generated locally.

### Steps

Run from the repository root, in this order.

```bash
# 1. Python tools in .venv
make venv

# 2. Settings: creates .env with random passwords
make env

# 3. Google login, which the Airflow containers use to read BigQuery
gcloud auth application-default login
```

4. In `.env`, set `GCP_PROJECT` to your Google Cloud project ID.

```bash
# 5. Start all services (the first run also builds the Airflow image)
make up

# 6. Create the storage bucket, the ingest user and the Iceberg warehouse
make bootstrap
```

`make env`, `make up` and `make bootstrap` are safe to repeat.

### Services

| Service | URL / port | Purpose |
|---|---|---|
| Silo S3 API (service `minio`) | `http://localhost:9000` | Object storage for Iceberg and DuckLake files |
| Silo console | `http://localhost:9001` | Web UI (log in with `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` from `.env`) |
| PostgreSQL | `localhost:5432` | One database + role each for Lakekeeper, DuckLake Silver, DuckLake Gold, serving, Airflow |
| Lakekeeper | `http://localhost:8181` | Iceberg REST catalog for Bronze |
| Airflow | `http://localhost:8081` | Orchestration UI (user `admin`, password `AIRFLOW_ADMIN_PASSWORD` in `.env`) |

All host ports can be changed in `.env` (`MINIO_API_PORT`, `MINIO_CONSOLE_PORT`, `POSTGRES_PORT`,
`LAKEKEEPER_PORT`, `AIRFLOW_PORT`).

### Check health

```bash
make ps        # every long-running service should show "(healthy)"
make help      # list all commands
```

One-shot services (`minio-init`, `lakekeeper-migrate`, `airflow-init`) show `Exited (0)`; that is expected. The
admin client (service `mc`, Silo's `mcli`) is not started by `make up`; run it on demand, for example
`docker compose run --rm mc admin info local`.

### Load data into Bronze

```bash
make load DATE=2016-11-25                  # one date
make load FROM=2016-10-01 TO=2017-01-31    # a range, or the full backfill
```

The Airflow DAG `ingest_ga` runs once per date, in three steps:

1. **extract** copies that date's BigQuery table (`ga_sessions_YYYYMMDD`) to a staging file.
2. **load** replaces that date in the Iceberg table `ga.sessions`.
3. **audit** compares source and Bronze row counts, records them in `ga.ingest_audit`, and fails if they differ.

Loading a date again replaces it. Dates must be within 2016-10-01 .. 2017-01-31. Follow the runs in the Airflow UI.

To look at the files, open the Silo console (`http://localhost:9001`), bucket `lakehouse`, folder `bronze/`.
Lakekeeper names each table's folder by its ID, not its name.

### Developer checks

```bash
.venv/bin/pre-commit install   # run ruff and gitleaks automatically on every commit
make test                      # ingestion tests (no network or Docker needed)
make check-dags                # every DAG file imports in the running Airflow container
make lint                      # ruff lint + format check
make scan                      # gitleaks over the whole git history (output redacted)
```

### Known limitations

- **Object storage is Silo** (`pgsty/silo`), a community fork of MinIO, whose community edition was archived
  upstream in April 2026. The service, its volume and its settings keep the `minio` names. Local
  development only; never expose it.
- **The Bronze warehouse uses the storage root credentials**, as in Lakekeeper's official example. Only the
  staging area has a dedicated, least-privilege user (`ingest`) so far.
- Single-node services with no high availability; this is a development environment.

---

## Architecture

(to be written)

## Data model

(to be written)

## Evidence

(to be written)

## Demo script

(to be written)

## AI mistake log

| Date | Incorrect suggestion | Why wrong | How found | Correction |
|---|---|---|---|---|
| 2026-12-22 | Pinned `pyiceberg[pyarrow,s3fs]` as enough to write Bronze | Writing to a table with a `month` partition needs the `pyiceberg-core` extra (PyIceberg 0.12 computes partition transforms with it) | First `make load` failed with `NotInstalledError: pyiceberg_core needs to be installed` | Added the `pyiceberg-core` extra in `requirements-dev.in` and `docker/airflow/requirements-airflow.txt` |
| 2026-12-23 | Assumed `productQuantity` is set only on purchase rows, and tested for that | GA records units on every cart action: add to cart, checkout and remove from cart rows carry quantity too (5,578 rows over 8 days); only revenue is purchase-only | The new dbt test failed on 5,578 rows; breaking them down by action showed real data, not a bug | Test now checks revenue only on purchase rows and no quantity on the duplicate purchase hit; column documented as "units in the row's action" |
| 2026-12-23 | Suggested counting transactions from every hit with a transaction ID | Each purchase is tracked on two hits (same page, ≤ 1 ms apart) and only the first carries revenue; counting both gives 682 instead of 332 | Profiling Bronze before writing Silver | A transaction is a hit with an ID **and** revenue; keyed by session + hit number |
| 2026-12-25 | Switched extraction to a query on `ga_sessions_*` assuming it returns the same schema as one daily table | A wildcard query returns the union schema of all daily tables, which adds `clientId` and `hits.product.productCouponCode`; the reload evolved the Iceberg schema and DuckDB's Iceberg reader then crashed (`free(): invalid pointer`) reading older files without the nested column | `dbt build` crashed after reloading one day; reading each day directly showed only the not-reloaded days failed, and the table had two schema versions | Reloaded all 8 days through the query so every file has the same schema; 30 Silver tests pass and totals are unchanged |
| 2026-12-27 | Proposed detecting outdated Silver days by comparing each day's Bronze batch ID with Silver's, assuming every load gets a new batch ID | The batch ID is the Airflow run ID, and reloading a date reuses its run (`backfill__2016-11-25T00:00:00+00:00` ran again as attempts 2–4), so a reloaded day would keep its old batch ID and never be rebuilt | Reloaded 25 Nov and read the task logs before building the check | Make the batch ID unique per load before relying on it (open) |

## Self-reflection

(to be written)
