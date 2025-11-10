import os
from datetime import datetime
import pendulum
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from etls import spotify_etl

from airflow.sdk import dag, task

@task
def perform_etl():
    try:
        spotify_etl.run_spotify_etl()
    except Exception as e:
        print(f"ETL process failed: {e}")
        raise e

@task
def do_nothing():
    print("ETL process completed successfully. No further action needed.")

@dag(
    schedule=None,
    start_date=pendulum.datetime(2025, 11,9, tz="UTC"),
    catchup=False,
    tags=["spotify", "etl"]
)
def spotify_etl_dag():
    perform_etl()
    do_nothing()

spotify_etl_dag()
