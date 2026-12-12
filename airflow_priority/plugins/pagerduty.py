from functools import lru_cache

from pagerduty import EventsApiV2Client

from ..common import BackendContext, DagStatus, get_config_option
from ..constants import PagerDutyDefaultSource

__all__ = ("send_metric",)

#: Failure dedup keys this process triggered and has not resolved.
_open_keys: set[str] = set()


@lru_cache
def get_client() -> EventsApiV2Client:
    return EventsApiV2Client(routing_key=get_config_option("pagerduty", "routing_key"))


_severity_map: dict[int, str] = {
    1: "critical",
    2: "error",
    3: "warning",
    4: "info",
    5: "info",
}


def _dedup_key(dag_id: str, priority: int) -> str | None:
    template = get_config_option("pagerduty", "dedup_key", required=False)
    return str(template).format(dag_id=dag_id, priority=priority) if template else None


def send_metric(dag_id: str, priority: int, tag: DagStatus, context: BackendContext) -> None:
    client = get_client()
    # Success alerts stay separate from the failure alert they would otherwise merge into.
    dedup_key = None if context.get("emit_success") else _dedup_key(dag_id, priority)

    summary = f'A P{priority} DAG "{dag_id}" has been marked "{tag}"'
    base_source = get_config_option("pagerduty", "source", default=PagerDutyDefaultSource)
    source = f"{base_source}.p{priority}.{tag}"
    update_message = get_config_option("pagerduty", "update", default="true").lower() == "true"

    if "{tag}" in source and "{priority}" in source:
        source = source.format(tag=tag, priority=priority)
    elif "{tag}" in source:
        source = source.format(tag=tag)
    elif "{priority}" in source:
        source = source.format(priority=priority)

    if tag == "failed" or (tag == "success" and context.get("emit_success")):
        create_dedup_key = client.trigger(
            summary=summary,
            source=source,
            dedup_key=dedup_key,
            severity=_severity_map[priority],
            custom_details=context.get("run", {}),
            links=[{"href": context["run"]["url"], "text": "Open DAG run"}] if context.get("run", {}).get("url") else [],
        )
        context[tag] = create_dedup_key
        if tag == "failed" and dedup_key:
            _open_keys.add(dedup_key)

    # A configured key identifies the DAG's open failure alert across runs; otherwise only this run's alert is known.
    failed_dedup_key = dedup_key if dedup_key in _open_keys else context.get("failed")

    # Update the failure message
    if tag != "failed" and update_message and failed_dedup_key is not None:
        if tag == "running":
            # acknowledge the alert
            client.acknowledge(failed_dedup_key)
            context[tag] = failed_dedup_key

        if tag == "success":
            # close the alert
            client.resolve(failed_dedup_key)
            _open_keys.discard(failed_dedup_key)
            context[tag] = failed_dedup_key

    # On success, blank out the context
    if tag == "success":
        context.clear()
