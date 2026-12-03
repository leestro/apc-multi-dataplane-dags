# apc-multi-dataplane-dags

Example DAGs for an Astro Private Cloud lab with one control plane and several data planes.

Each data plane runs one Airflow deployment, and each deployment git-syncs only its own folder:

```
pillars/
  pillar-a/        -> deployment on data plane 1 (git-sync subPath: pillars/pillar-a)
    common/        shared helper code for every team in the pillar
    team-1/
    team-2/
  pillar-b/        -> deployment on data plane 2
  pillar-c/        -> deployment on data plane 3
```

Every DAG (`<pillar>_<team>_whereami`) prints and returns, as XCom, the data plane, cloud, region, egress IP and pod it ran on.
The cloud and region come from the node's metadata server at runtime, so they show where the task really ran, not just what was configured.

Nothing in this repo is secret; git-sync clones it over HTTPS with no credentials.
