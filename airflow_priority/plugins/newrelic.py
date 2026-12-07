from functools import lru_cache
from json import loads

from newrelic_telemetry_sdk import GaugeMetric, MetricClient

from ..common import BackendContext, DagStatus, get_config_option
from ..constants import NewRelicDefaultMetric

__all__ = ("send_metric",)


@lru_cache
def get_client() -> MetricClient:
    return MetricClient(get_config_option("newrelic", "api_key"))


def send_metric(dag_id: str, priority: int, tag: DagStatus, context: BackendContext) -> None:
    metric = get_config_option("newrelic", "metric", default=NewRelicDefaultMetric)
    tags = get_config_option("newrelic", "tags", default="{}")
    tags = loads(tags) if isinstance(tags, str) else tags
    tags = {
        "application": "airflow",
        "priority": str(priority),
        "dag": dag_id,
        **tags,
    }
    metrics = []
    if tag != "success" or context.get("emit_success", True):
        metrics.append(GaugeMetric(f"{metric}.p{priority}.{tag}", 1, tags=tags))

    if tag == "success":
        if "running" in context:
            # If the task was running before, we need to decrement the running metric
            metrics.append(
                GaugeMetric(
                    f"{metric}.p{priority}.running",
                    -1,
                    tags=tags,
                )
            )
            context.pop("running", None)
        if "failed" in context:
            # If the task was failed before, we need to decrement the failed metric
            metrics.append(GaugeMetric(f"{metric}.p{priority}.failed", -1, tags=tags))
            context.pop("failed", None)
        context.clear()
    elif tag == "failed":
        # If the task was running before, we need to decrement the running metric
        if "running" in context:
            metrics.append(GaugeMetric(f"{metric}.p{priority}.running", -1, tags=tags))
            context.pop("running", None)
        if "success" in context:
            # If the task was successful before, we need to decrement the success metric
            metrics.append(GaugeMetric(f"{metric}.p{priority}.success", -1, tags=tags))
            context.pop("success", None)
        context["failed"] = True
    elif tag == "running":
        if "success" in context:
            # If the task was successful before, we need to decrement the success metric
            metrics.append(GaugeMetric(f"{metric}.p{priority}.success", -1, tags=tags))
            context.pop("success", None)
        if "failed" in context:
            # If the task was failed before, we need to decrement the failed metric
            metrics.append(GaugeMetric(f"{metric}.p{priority}.failed", -1, tags=tags))
            context.pop("failed", None)
        context["running"] = True
    if metrics:
        get_client().send_batch(metrics)
