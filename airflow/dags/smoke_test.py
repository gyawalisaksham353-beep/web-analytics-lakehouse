"""Smoke test: proves the scheduler can parse a DAG and run a task.

Trigger manually: docker compose exec airflow-scheduler airflow dags trigger smoke_test
"""

from datetime import datetime

from airflow.sdk import dag, task


@dag(schedule=None, start_date=datetime(2016, 10, 1), catchup=False, tags=["smoke"])
def smoke_test():
    @task
    def say_hello() -> str:
        message = "Airflow is running tasks"
        print(message)
        return message

    say_hello()


smoke_test()
