"""whereami for pillar-b / team-1.

Prints, and returns as XCom, the data plane, cloud, region and pod this task
ran on. KubernetesExecutor deletes the worker pod after the run, so the XCom
(task instance > XCom tab in the UI) is the durable copy.
"""

from __future__ import annotations

import pendulum
from airflow.sdk import dag, task

TEAM = "team-1"


@dag(
    dag_id="pillar_b_team_1_whereami",
    schedule="*/30 * * * *",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    is_paused_upon_creation=False,
    tags=["whereami", "pillar-b", "team-1"],
)
def whereami():
    @task
    def report() -> dict:
        # Imported inside the task so a parse never depends on the helper.
        from common.whereami import collect, render

        info = collect(__file__)
        info["team"] = TEAM
        print(render(info))
        return info

    report()


whereami()
