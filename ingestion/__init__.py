"""Ingestion: copy Google Analytics sessions from BigQuery into Bronze.

    config.py      table names and connection settings
    source.py      reading BigQuery
    lakehouse.py   staging files and Iceberg tables, for any dataset
    pipeline.py    the three steps: extract -> load -> audit

Every step works on one `partition_date`, because the source has one table per
date. The Airflow DAG (airflow/dags/ingest_ga.py) decides which dates run.
"""
