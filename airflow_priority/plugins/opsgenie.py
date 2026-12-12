from functools import lru_cache
from time import sleep

from opsgenie_sdk import (
    AcknowledgeAlertPayload,
    AlertApi,
    ApiClient,
    ApiException,
    CloseAlertPayload,
    Configuration,
    CreateAlertPayload,
    SuccessResponse,
)

from ..common import BackendContext, DagStatus, format_message, get_config_option
from ..constants import OpsGenieDefaultEntity

__all__ = ("send_metric",)

#: Failure alert aliases this process created and has not closed.
_open_aliases: set[str] = set()


@lru_cache
def get_configuration() -> Configuration:
    conf = Configuration()
    conf.api_key["Authorization"] = get_config_option("opsgenie", "api_key")
    return conf


@lru_cache
def get_client() -> AlertApi:
    conf = get_configuration()
    api_client = ApiClient(configuration=conf)
    alert_api = AlertApi(api_client=api_client)
    return alert_api


def _alias(dag_id: str, priority: int) -> str | None:
    template = get_config_option("opsgenie", "alias", required=False)
    return str(template).format(dag_id=dag_id, priority=priority) if template else None


def send_metric(dag_id: str, priority: int, tag: DagStatus, context: BackendContext) -> None:
    alert_api = get_client()
    # Success alerts stay separate from the failure alert they would otherwise merge into.
    alias = None if context.get("emit_success") else _alias(dag_id, priority)

    message = f'A P{priority} DAG "{dag_id}" has been marked "{tag}"'
    base_entity = get_config_option("opsgenie", "entity", default=OpsGenieDefaultEntity)
    entity = f"{base_entity}.p{priority}.{tag}"
    update_message = get_config_option("opsgenie", "update", default="true").lower() == "true"

    if "{tag}" in entity and "{priority}" in entity:
        entity = entity.format(tag=tag, priority=priority)
    elif "{tag}" in entity:
        entity = entity.format(tag=tag)
    elif "{priority}" in entity:
        entity = entity.format(priority=priority)

    alert = CreateAlertPayload(
        message=message,
        description=format_message(dag_id, priority, tag, context),
        details=context.get("run", {}),
        tags=["airflow", "dag", dag_id, "priority", tag],
        entity=entity,
        priority=f"P{priority}",
        alias=alias,
    )

    if tag == "failed" or (tag == "success" and context.get("emit_success")):
        create_response = alert_api.create_alert(create_alert_payload=alert)
        if not isinstance(create_response, SuccessResponse):
            raise RuntimeError(f"Failed to create alert: {create_response}")
        for _ in range(5):
            try:
                response = alert_api.get_request_status(request_id=create_response.request_id)
            except ApiException:
                sleep(1)
            else:
                break
        else:
            raise RuntimeError(f"Failed to get request status for alert creation: {create_response.request_id}")
        context[tag] = response.data.alert_id
        if tag == "failed" and alias:
            _open_aliases.add(alias)

    # An alias identifies the DAG's open failure alert across runs; otherwise only this run's alert is known.
    if alias in _open_aliases:
        identifier, identifier_type = alias, "alias"
    else:
        identifier, identifier_type = context.get("failed"), "id"

    # Update the failure message
    if tag != "failed" and update_message and identifier is not None:
        if tag == "running":
            # acknowledge the alert
            acknowledge_response: SuccessResponse = alert_api.acknowledge_alert(
                identifier=identifier, identifier_type=identifier_type, acknowledge_alert_payload=AcknowledgeAlertPayload(note=tag)
            )
            if not isinstance(acknowledge_response, SuccessResponse):
                raise RuntimeError(f"Failed to acknowledge alert: {acknowledge_response}")
            for _ in range(5):
                try:
                    response = alert_api.get_request_status(request_id=acknowledge_response.request_id)
                except ApiException:
                    sleep(1)
                else:
                    break
            else:
                raise RuntimeError(f"Failed to get request status for alert creation: {acknowledge_response.request_id}")
            context[tag] = response.data.alert_id

        if tag == "success":
            # close the alert
            close_response: SuccessResponse = alert_api.close_alert(
                identifier=identifier, identifier_type=identifier_type, close_alert_payload=CloseAlertPayload(note=tag)
            )
            _open_aliases.discard(identifier)
            if not isinstance(close_response, SuccessResponse):
                raise RuntimeError(f"Failed to close alert: {close_response}")
            for _ in range(5):
                try:
                    response = alert_api.get_request_status(request_id=close_response.request_id)
                except ApiException:
                    sleep(1)
                else:
                    break
            else:
                raise RuntimeError(f"Failed to get request status for alert creation: {close_response.request_id}")
            context[tag] = response.data.alert_id

    # On success, blank out the context
    if tag == "success":
        context.clear()
