# How to create PagerDuty incidents for DAG outcomes

Install `airflow-priority[pagerduty]`. Obtain an Events API v2 routing key for an
existing PagerDuty service, then configure the Airflow components:

```ini
[priority.pagerduty]
routing_key = YOUR_EVENTS_ROUTING_KEY
source = airflow.priority
threshold = 2
update = true
```

Use `routing_key`; `api_key` is not the configuration option for this backend.
Restart Airflow components and trigger a failing P1/P2 test DAG. Confirm an
incident is created for its DAG ID and priority.

Add `P2S` to open a separate P2 incident on success. Use `P1F` with
`P2S` to pair a P1 failure incident with a P2 success incident. Both
priorities must meet this backend's threshold.

With `update=true`, later running/success events can acknowledge/resolve the
stored failure incident for the same DagRun in the same process. To test that path,
change the state of that existing run; a new run has a separate context.

To group a DAG's failures into one incident, set a `dedup_key` template. It
accepts `{dag_id}` and `{priority}`:

```ini
[priority.pagerduty]
dedup_key = {dag_id}.p{priority}
```

On MWAA, set the flat option `priority.pagerduty_dedup_key`. PagerDuty adds
repeated failures to the open alert with the same key. With `update=true`, the
next run of that DAG to start running acknowledges it and the next successful
run resolves it, even when those are different runs. Success-tag incidents do
not use the key.

See the [incident reference](API.md#incident-backends) for severity and source
formatting, and the [explanation](explanation.md) for context lifetime.
