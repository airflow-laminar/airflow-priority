from importlib import import_module
from logging import getLogger
from typing import TYPE_CHECKING, Literal, NamedTuple, cast

if TYPE_CHECKING:
    from airflow.models.dagrun import DagRun

from .common import (
    AirflowPriorityConfigurationOptionNotFound,
    BackendContext,
    DagContextIdentifier,
    DagStatus,
    SendMetricFunction,
    get_config_option,
    get_priorities,
    get_run_details,
)

_log = getLogger(__name__)


class PriorityRoute(NamedTuple):
    backend: str
    priority: int
    threshold: int
    emit_success: bool | None
    success_filtered: bool = False

    @property
    def eligible(self) -> bool:
        return self.priority <= self.threshold and not (self.emit_success is True and self.success_filtered)


class Tracker:
    def __init__(self):
        self.dagruns: dict[DagContextIdentifier, BackendContext] = {}
        self.backends: dict[str, SendMetricFunction] = {}
        self.thresholds: dict[str, int] = {}

    def register(
        self,
        backend: str,
        necessary_configs: list[tuple[str, str]],
    ):
        if backend in self.backends:
            _log.warning(f"Backend '{backend}' is already registered. Skipping registration.")
            return

        _log.info(f"Registering backend '{backend}' with necessary configs: {necessary_configs}")

        # Ensure all configs are set
        for config in necessary_configs:
            try:
                get_config_option(*config)
            except AirflowPriorityConfigurationOptionNotFound:
                _log.warning(
                    f"Configuration option '{config[0]}.{config[1]}' is not set for backend '{backend}'. Metrics will not be sent for this backend."
                )
                return

        # Import the backend
        try:
            module = import_module(f"airflow_priority.plugins.{backend}")
        except ImportError:
            _log.exception(f"Failed to import plugin for backend '{backend}'. Metrics will not be sent for this backend")
            return

        # register
        self.backends[backend] = module.send_metric

        # set threshold if available
        self.thresholds[backend] = int(get_config_option(backend, "threshold", default=get_config_option("threshold", default=5)))

    def routes(self, priorities: dict[Literal["failed", "success"], int], tag: DagStatus, run_type: str | None = None):
        failure = priorities.get("failed")
        success = priorities.get("success")
        configured = get_config_option("success_run_types", required=False) if tag == "success" else None
        values = configured.split(",") if isinstance(configured, str) else configured or ()
        allowed = {value.strip().lower() for value in values if value.strip()}
        success_filtered = bool(allowed) and getattr(run_type, "value", run_type) not in allowed
        for backend in self.backends:
            threshold = self.thresholds.get(backend, 5)
            if failure is not None:
                emit_success = False if tag == "success" and (success is not None or success_filtered) else None
                yield PriorityRoute(backend, failure, threshold, emit_success, success_filtered)
            if success is not None and tag == "success":
                yield PriorityRoute(backend, success, threshold, True, success_filtered)

    def _dispatch(self, dag_run: "DagRun", tag: DagStatus):
        run_type = getattr(dag_run, "run_type", None)
        routes = [route for route in self.routes(get_priorities(dag_run), tag, run_type) if route.eligible]
        if not routes:
            return

        dag_id = cast(str, dag_run.dag_id)
        run_details = get_run_details(dag_run)
        for route in routes:
            if route.emit_success is True:
                context: BackendContext = {}
            else:
                context = self.dagruns.setdefault((route.backend, cast(int, dag_run.id)), {})
            context["run"] = run_details.copy()
            if route.emit_success is None:
                context.pop("emit_success", None)
            else:
                context["emit_success"] = route.emit_success
            self._send(route.backend, self.backends[route.backend], dag_id, route.priority, tag, context)

    def _send(self, backend: str, sender: SendMetricFunction, dag_id: str, priority: int, tag: DagStatus, context: BackendContext):
        _log.info(f"DAG {tag.capitalize()}: {dag_id} / P{priority}")
        try:
            sender(dag_id, priority, tag, context)
        except Exception:  # noqa: BLE001
            _log.exception(f"Failed to send {tag} metric for DAG {dag_id} with priority {priority} on backend {backend}")

    def running(self, dag_run: "DagRun"):
        self._dispatch(dag_run, "running")

    def success(self, dag_run: "DagRun"):
        self._dispatch(dag_run, "success")

    def failed(self, dag_run: "DagRun"):
        self._dispatch(dag_run, "failed")


# Single instance of Tracker
tracker_inst = Tracker()


tracker_inst.register(
    backend="aws",
    necessary_configs=[
        ("aws", "region"),
    ],
)


tracker_inst.register(
    backend="datadog",
    necessary_configs=[
        ("datadog", "api_key"),
    ],
)


tracker_inst.register(
    backend="discord",
    necessary_configs=[
        ("discord", "token"),
        ("discord", "channel"),
    ],
)

tracker_inst.register(
    backend="email",
    necessary_configs=[
        ("email", "to"),
    ],
)

tracker_inst.register(
    backend="logfire",
    necessary_configs=[
        ("logfire", "token"),
    ],
)

tracker_inst.register(
    backend="newrelic",
    necessary_configs=[
        ("newrelic", "api_key"),
    ],
)

tracker_inst.register(
    backend="opsgenie",
    necessary_configs=[
        ("opsgenie", "api_key"),
    ],
)

tracker_inst.register(
    backend="pagerduty",
    necessary_configs=[
        ("pagerduty", "routing_key"),
    ],
)

tracker_inst.register(
    backend="slack",
    necessary_configs=[
        ("slack", "token"),
        ("slack", "channel"),
    ],
)

tracker_inst.register(
    backend="symphony",
    necessary_configs=[
        ("symphony", "room_name"),
        ("symphony", "message_create_url"),
        ("symphony", "cert_file"),
        ("symphony", "key_file"),
        ("symphony", "session_auth"),
        ("symphony", "key_auth"),
        ("symphony", "room_search_url"),
    ],
)
