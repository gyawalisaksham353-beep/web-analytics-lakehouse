# Airflow with this project's pinned packages, in two Python environments:
#
#   Airflow's own    libraries that tasks import (duckdb, pyiceberg)
#   /opt/dbt-venv    dbt, which needs an older `pathspec` than Airflow allows

FROM apache/airflow:3.4.1-python3.12@sha256:b988b8debfe3aa993395fb5d276547e50c0e4dd38f53ecac457cb38586b8e3e7

COPY constraints-3.4.1-3.12.txt requirements-airflow.txt requirements-dbt.lock /tmp/requirements/

# 1. Task libraries. Airflow's constraints keep its own packages at the versions
#    it was tested with. They also pin DuckDB 2.0, which this project does not
#    allow, so that line is dropped.
RUN grep -v -i '^duckdb==' /tmp/requirements/constraints-3.4.1-3.12.txt > /tmp/constraints-no-duckdb.txt \
 && uv pip install --no-cache \
      "apache-airflow==3.4.1" \
      -r /tmp/requirements/requirements-airflow.txt \
      -c /tmp/constraints-no-duckdb.txt

# 2. dbt.
USER root
RUN mkdir -p /opt/dbt-venv && chown airflow:0 /opt/dbt-venv
USER airflow
RUN uv venv --python /usr/local/bin/python3 /opt/dbt-venv \
 && uv pip install --no-cache --python /opt/dbt-venv/bin/python \
      -r /tmp/requirements/requirements-dbt.lock

# 3. DuckDB extensions, so tasks never download them. `iceberg` needs `avro`.
#    Containers run as another user in group 0, which must be able to read them.
RUN python -c "import duckdb; c = duckdb.connect(); [c.install_extension(e) for e in ('ducklake', 'iceberg', 'avro', 'httpfs', 'postgres')]" \
 && chmod -R g+rX /home/airflow/.duckdb

ENV PATH="${PATH}:/opt/dbt-venv/bin"
