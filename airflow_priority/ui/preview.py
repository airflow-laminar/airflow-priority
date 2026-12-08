import json
from collections import defaultdict
from dataclasses import dataclass
from logging import getLogger
from typing import Literal

from airflow.models.dag import DagModel, DagTag
from airflow.models.log import Log
from airflow.models.serialized_dag import SerializedDagModel
from airflow.utils.session import create_session
from airflow.utils.types import DagRunType
from sqlalchemy import func, select

from ..common import BackendContext, PriorityTags, get_config_option, priorities_for_tags, priority_tags
from ..tracker import PriorityRoute, tracker_inst

Outcome = Literal["failed", "success"]
RUN_TYPES = tuple(item.value for item in DagRunType)
DEFAULT_RUN_TYPE = DagRunType.SCHEDULED.value
_log = getLogger(__name__)
_metric_backends = {"aws", "datadog", "logfire", "newrelic"}
_incident_backends = {"opsgenie", "pagerduty"}


@dataclass(frozen=True)
class PreviewRow:
    route: PriorityRoute
    destination: str
    decision: str
    testable: bool


def priority_dag_ids() -> list[str]:
    """List active DAGs that have at least one priority tag."""
    active = DagModel.is_stale.is_(False) if hasattr(DagModel, "is_stale") else DagModel.is_active.is_(True)
    with create_session() as session:
        return list(
            session.scalars(
                select(DagTag.dag_id)
                .join(DagModel, DagModel.dag_id == DagTag.dag_id)
                .where(active, func.upper(DagTag.name).in_(PriorityTags))
                .distinct()
                .order_by(DagTag.dag_id)
            )
        )


def _destination(backend: str, priority: int, outcome: Outcome) -> str:
    if backend == "email":
        recipients = get_config_option("email", "to", required=False, default="")
        return ", ".join(recipients) if isinstance(recipients, list) else str(recipients)
    if backend in {"slack", "discord", "symphony"}:
        key = "room_name" if backend == "symphony" else "channel"
        destination = ""
        for option in (key, f"{key}_{outcome}", f"{key}_P{priority}", f"{key}_{outcome}_P{priority}"):
            destination = get_config_option(backend, option, required=False, default=destination)
        return str(destination)
    return {
        "pagerduty": "Configured PagerDuty service",
        "opsgenie": "Configured Opsgenie integration",
        "aws": "CloudWatch",
        "datadog": "Datadog",
        "logfire": "Logfire",
        "newrelic": "New Relic",
    }.get(backend, backend)


def preview(dag_id: str, outcome: Outcome, run_type: str = DEFAULT_RUN_TYPE) -> tuple[list[PreviewRow], list[str]] | None:
    dag = SerializedDagModel.get_dag(dag_id)
    if dag is None:
        return None
    tags = tuple(dag.tags or ())
    priority_groups = defaultdict(set)
    for name, priority in priority_tags(tags):
        priority_groups["success" if name.endswith("S") else "failure"].add(priority)
    conflicts = [
        f"Multiple {group} priorities. The first matching tag in Airflow's order takes precedence."
        for group, values in priority_groups.items()
        if len(values) > 1
    ]

    configured = get_config_option("test_alert_backends", required=False, default="")
    allowed = {name.strip() for name in configured.split(",")}
    rows = []
    for route in tracker_inst.routes(priorities_for_tags(tags), outcome, run_type):
        backend = route.backend
        send = backend not in _metric_backends and (
            outcome == "failed"
            or route.emit_success is True
            or (
                route.emit_success is None
                and backend not in _incident_backends
                and get_config_option(backend, "send_success", default="false").lower() == "true"
            )
        )
        if route.priority > route.threshold:
            decision = f"Filtered by P{route.threshold} threshold"
        elif not route.eligible:
            decision = "Filtered by success run type"
        elif backend in _metric_backends:
            decision = "Adjust prior gauges" if route.emit_success is False else "Publish metric"
        elif send:
            decision = "Send notification"
        else:
            update_key = "update" if backend in _incident_backends else "update_message"
            update_default = "true" if backend in _incident_backends else "false"
            updates = get_config_option(backend, update_key, default=update_default).lower() == "true"
            decision = "Update a prior failure if available" if updates else "Standalone success disabled"
        if route.eligible and route.success_filtered:
            decision = f"{decision} · Success filtered by run type"
        rows.append(
            PreviewRow(
                route=route,
                destination=_destination(backend, route.priority, outcome if send or backend in _metric_backends else "failed"),
                decision=decision,
                testable=send and route.eligible and backend in allowed,
            )
        )
    return rows, conflicts


def test_delivery(dag_id: str, outcome: Outcome, row: PreviewRow, owner: str, display_name: str, *, run_type: str = DEFAULT_RUN_TYPE) -> bool:
    route = row.route
    context: BackendContext = {"run": {"dag_id": dag_id}}
    if route.emit_success is not None:
        context["emit_success"] = route.emit_success
    try:
        tracker_inst.backends[route.backend](f"[TEST] {dag_id}", route.priority, outcome, context)
    except Exception:  # noqa: BLE001
        # Provider exceptions can contain credentials or private payloads.
        _log.warning("Priority test delivery failed for %s on %s", dag_id, route.backend)
        sent = False
    else:
        sent = True

    with create_session() as session:
        session.add(
            Log(
                event="priority_test_alert",
                dag_id=dag_id,
                owner=owner,
                owner_display_name=display_name,
                extra=json.dumps({"backend": route.backend, "priority": route.priority, "outcome": outcome, "run_type": run_type, "accepted": sent}),
            )
        )
    return sent
