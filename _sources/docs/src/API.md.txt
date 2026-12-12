---
myst:
  heading_anchors: 3
---

# API reference

`airflow_priority` exports configuration models, priority tags, configuration
lookup, and default metric/source constants. Listener and tracker APIs live in
`airflow_priority.plugin` and `airflow_priority.tracker`.

## Priorities and state events

| Priority    | Failure tag and alias | Success tag |
| ----------- | --------------------- | ----------- |
| 1 (highest) | `P1F`, `P1`           | `P1S`       |
| 2           | `P2F`, `P2`           | `P2S`       |
| 3           | `P3F`, `P3`           | `P3S`       |
| 4           | `P4F`, `P4`           | `P4S`       |
| 5 (lowest)  | `P5F`, `P5`           | `P5S`       |

Tag matching is case-insensitive. `get_priorities(dag_run)` returns the first
recognized priority per outcome in the DAG's tag iteration order, keyed by
`failed` and `success`. `has_priority_tag(dag_run)` returns the DAG ID and
the first recognized priority, or `None` for the priority if no tag matches.

A failure tag uses the legacy lifecycle for running, failure, and recovery.
A success tag emits a standalone notification or positive gauge sample on
success. When both are present, the success priority replaces the standalone
success notification or positive success sample at the failure priority.
Recovery updates and metric adjustments still use the failure priority. Each
priority must meet the backend's threshold for its own delivery.

`DagStatus` contains `running`, `success`, and `failed`. The plugin's corresponding
DagRun listener functions forward those events to the singleton tracker.
`AirflowPriorityPlugin.listeners` registers the listener module through the
`airflow.plugins` package entry point. This is DAG-run observation, not task
callback registration.

## Configuration lookup

`get_config_option(section, key="", required=True, default=None)` is cached.
Backend options use this precedence:

1. A non-null field on `extensions.priority.<section>` loaded from `$AIRFLOW_HOME/dags/config/config.yaml`.
1. `[priority.<section>]` with option `<key>`, through Airflow's configuration parser.
1. `[priority]` with option `<section>_<key>`.
1. The supplied default.

With an empty key, the lookup starts with a scalar or collection field on
`extensions.priority`, then checks `[priority]` for option `<section>`.
Missing required values raise `AirflowPriorityConfigurationOptionNotFound`.
Configuration-loading errors other than a missing configuration folder can
propagate during plugin initialization.

Typed YAML boolean fields are converted to lowercase `"true"` and `"false"`
strings for backend flag parsing. Datadog tag lists and New Relic tag mappings
remain typed values. Native INI tags use comma-separated strings for Datadog
and JSON-object strings for New Relic.

The global INI threshold defaults to `5`. A backend's explicit threshold
overrides it. `BaseConfiguration.threshold`, inherited by all typed backend
models, defaults to `6`; that model default also takes precedence over the
global INI threshold. Priorities numerically greater than a backend's threshold
are skipped for that backend only.

## Success run types

`success_run_types` accepts a comma-separated list in `[priority]` or a list
of strings in `extensions.priority`. Omit it or leave it empty to allow all
run types. Use the run-type values from the deployed Airflow version, such
as `scheduled`, `manual`, and `backfill`.

A nonempty list restricts standalone success notifications and positive
success metrics across all backends. A run must have a matching type to
produce these alerts or samples. Failure and running events, recovery
updates, and prior gauge adjustments still follow the failure priority.
The viewer uses its selected run type for preview and test delivery.

## Backends

Backends with an extra listed below need that extra installed. Registration
requires the options listed below. `PriorityConfiguration` contains optional
fields named `aws`, `datadog`, `discord`, `email`, `logfire`, `newrelic`, `opsgenie`,
`pagerduty`, `slack`, and `symphony`; each defaults to `None`.

| Backend        | Extra       | Required registration options                                                                             | Configuration model      |
| -------------- | ----------- | --------------------------------------------------------------------------------------------------------- | ------------------------ |
| AWS CloudWatch | `aws`       | `region`                                                                                                  | `AwsConfiguration`       |
| Datadog        | `datadog`   | `api_key`                                                                                                 | `DataDogConfiguration`   |
| Discord        | `discord`   | `token`, `channel`                                                                                        | `DiscordConfiguration`   |
| Email          | None        | `to`                                                                                                      | `EmailConfiguration`     |
| Logfire        | `logfire`   | `token`                                                                                                   | `LogfireConfiguration`   |
| New Relic      | `newrelic`  | `api_key`                                                                                                 | `NewRelicConfiguration`  |
| Opsgenie       | `opsgenie`  | `api_key`                                                                                                 | `OpsGenieConfiguration`  |
| PagerDuty      | `pagerduty` | `routing_key`                                                                                             | `PagerDutyConfiguration` |
| Slack          | `slack`     | `token`, `channel`                                                                                        | `SlackConfiguration`     |
| Symphony       | `symphony`  | `room_name`, `message_create_url`, `cert_file`, `key_file`, `session_auth`, `key_auth`, `room_search_url` | `SymphonyConfiguration`  |

### Metric backends

| Backend   | Fields and defaults                                                                            | Output                                                                                                                                                                                          |
| --------- | ---------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| AWS       | `region`: model default `us-east-1`; `namespace`: `Airflow/Custom`; `metric`: `priority_{tag}` | Metric name substitutes the state for `{tag}`. Dimensions include `environment` from `AIRFLOW_ENV_NAME` or `unknown`, DAG ID, and priority. The initial sample's value is the numeric priority. |
| Datadog   | `host`: `https://api.datadoghq.com`; `metric`: `airflow.priority`; `tags`: model default `[]`  | `<metric>.p<priority>.<state>` gauge samples, with application, DAG, priority, and configured tags.                                                                                             |
| Logfire   | `metric`: `airflow.priority`; optional INI `environment`                                       | `<metric>.p<priority>.<state>` gauges. `environment` is not a field of `LogfireConfiguration`.                                                                                                  |
| New Relic | `metric`: `airflow.priority`; `tags`: model default `{}`                                       | `<metric>.p<priority>.<state>` gauge metrics with application, DAG, priority, and configured tags.                                                                                              |

Metric senders also adjust previously observed states using their context.
These adjustments depend on events seen in that process and do not establish
a durable global count. The state suffix is `success`, not `succeeded`.

### Messaging backends

Email uses Airflow's configured email backend, SMTP settings, and email connection.
`EmailConfiguration.to` accepts a recipient string or list; INI values use Airflow's
comma- or semicolon-separated recipient syntax. `send_running` and `send_success`
default to false. Failures always send. For a failure-tagged DAG, those flags
enable running messages and standalone recovery messages. A success tag
enables the success message at its own priority.
Each email contains the DAG ID, priority, and state. HTML content escapes the DAG ID.

Slack, Discord, and Symphony expose `send_running`, `send_success`, and
`update_message`, all defaulting to false. A success tag enables its success
notification independently of `send_success`. Enabling an update uses
failure context previously observed for the same DagRun in the same process.

Slack and Discord colors default to `#ffff00` for running, `#ff0000` for
failed, and `#00ff00` for success. Slack configuration also accepts the
INI-only `nossl` flag, default false, which disables TLS certificate
verification in its client.

Slack `channel` is a channel name without `#`; discovery follows the channel
listing's pagination. Discord `channel` is a numeric channel ID. Routing
overrides, in increasing precedence, are `channel_<state>`, `channel_P<n>`,
and `channel_<state>_P<n>`, above the base `channel`. Symphony uses the same
pattern with `room_name` and matches the selected room name in search results.

Symphony's `message_create_url` replaces `SID` with the selected room ID.
`session_auth` and `key_auth` are certificate-authentication endpoints;
`cert_file` and `key_file` are local certificate/key paths.

### Incident backends

PagerDuty triggers incidents for failures and explicitly tagged successes
using its `routing_key`. It stores the deduplication key for a failure. Severity maps P1 through P5 to `critical`,
`error`, `warning`, `info`, and `info`. `source` defaults to `airflow.priority`;
the sender appends `.p<priority>.<state>`.

Opsgenie creates alerts for failures and explicitly tagged successes using
its `api_key`. It stores the alert ID for a failure. `entity`
defaults to `airflow.priority`, followed by `.p<priority>.<state>`.
Both source/entity values can contain `{priority}` and `{tag}` substitutions.

Both backends' `update` flags default to true. A subsequent running event can
acknowledge the stored incident; success can resolve or close it. This requires
the same DagRun and process context. Independent DAG runs do not share incident
IDs or deduplication keys. A success incident is independent of failure
recovery. Handle its closure in PagerDuty or Opsgenie.

Opsgenie `alias` and PagerDuty `dedup_key` are optional templates formatted with
`{dag_id}` and `{priority}`. When set, failure alerts use the formatted key, and
the sender records keys it opened in a process-local set. A later running or
success event for any run of that DAG acknowledges or closes the alert by key.
Test alerts format the key from their `[TEST]` DAG ID, so they stay separate.
After a process restart the set is empty: the provider still groups new
failures, but the open alert must be closed in Opsgenie or PagerDuty.

### Suppressing failure alerts

A task can push an XCom with the key `airflow_priority_suppress`
(`airflow_priority.SUPPRESS_XCOM_KEY`) to mark its run's failure as expected,
for example during planned host downtime. When that run fails, the tracker skips
the notifying backends (Discord, email, Opsgenie, PagerDuty, Slack, and
Symphony). Metric backends still record the failure. The XCom value is not
read. If the lookup fails, the error is logged and alerts are sent.

## Tracker

`Tracker.register(backend, necessary_configs)` validates required configuration,
imports `airflow_priority.plugins.<backend>`, registers its `send_metric`
function, and records the threshold. Missing configuration or an unavailable
backend import leaves that backend unregistered.

`running(dag_run)`, `success(dag_run)`, and `failed(dag_run)` dispatch recognized
priority events to each eligible backend. Sender exceptions are logged and do
not stop later backends. There is no tracker-managed delivery queue or retry.

`backends` maps backend names to senders, `thresholds` maps names to integer
limits, and `dagruns` maps `(backend, DagRun.id)` to backend context dictionaries.
The dictionaries are process-local. Standalone success events get a fresh
context. At success, `context["emit_success"]` is `True` for a success-tag
delivery and `False` for the failure-priority recovery delivery when both tags
are present or the run type excludes a standalone success. Without that key, senders use their legacy behavior. Most senders clear the
context dictionary after success; tracker entries themselves remain in memory.

Before each delivery, `context["run"]` contains a fresh mapping with `dag_id` and,
when available, `run_id`, ISO-formatted `logical_date`, and `url`. Notification
backends include these details in their messages. Email and Symphony use escaped
HTML with a link; PagerDuty uses `custom_details` and an event link; Opsgenie uses
its description and details fields. Metric backends also receive metadata through context.

Run URLs preserve deployment prefixes and encode identifiers. Airflow 2 uses
`[webserver] base_url` with `/dags/<dag_id>/grid?dag_run_id=<run_id>`; Airflow 3
uses `[api] base_url` with `/dags/<dag_id>/runs/<run_id>`. A missing base URL or
run ID omits the link. A missing logical date omits that field.

`get_run_details(dag_run)` constructs this mapping. `format_message(dag_id, priority, tag, context, html=False)` formats the available details and accepts
an ordinary backend context with no run metadata.

Each sender has signature
`send_metric(dag_id, priority, tag, context)` and may mutate its context. The
singleton `tracker_inst` attempts to register all supported backends when the
tracker module is imported. Client and configuration caches require process
restart to pick up deployment changes.

## Generated API

```{eval-rst}
.. autosummary::
   :toctree: _build

   airflow_priority.PriorityConfiguration
   airflow_priority.AwsConfiguration
   airflow_priority.DataDogConfiguration
   airflow_priority.DiscordConfiguration
   airflow_priority.LogfireConfiguration
   airflow_priority.NewRelicConfiguration
   airflow_priority.OpsGenieConfiguration
   airflow_priority.PagerDutyConfiguration
   airflow_priority.SlackConfiguration
   airflow_priority.SymphonyConfiguration
   airflow_priority.common
   airflow_priority.plugin
   airflow_priority.tracker.Tracker

```
