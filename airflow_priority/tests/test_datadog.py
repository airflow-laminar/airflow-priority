from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

from datadog_api_client.v2.model.metric_intake_type import MetricIntakeType
from datadog_api_client.v2.model.metric_payload import MetricPayload
from datadog_api_client.v2.model.metric_point import MetricPoint
from datadog_api_client.v2.model.metric_resource import MetricResource
from datadog_api_client.v2.model.metric_series import MetricSeries

from airflow_priority.tracker import Tracker


def test_datadog(airflow_config, dag_run):
    now = datetime.now(UTC)
    with (
        patch("airflow_priority.plugins.datadog.ApiClient"),
        patch("airflow_priority.plugins.datadog.MetricsApi") as mock_metrics_api,
        patch("airflow_priority.plugins.datadog.datetime") as datetime_mock,
    ):
        datetime_mock.now.return_value = now
        mock_metrics_api.return_value.submit_metrics = MagicMock(return_value={"errors": []})

        from airflow_priority.plugins.datadog import send_metric

        # Call the function to test
        send_metric("UNIT TEST", 1, "running", {})

        # Assert that the ApiClient was called
        assert mock_metrics_api.return_value.submit_metrics.call_count == 1
        mock_metrics_api.return_value.submit_metrics.assert_called_once_with(
            body=MetricPayload(
                series=[
                    MetricSeries(
                        metric="custom.metric.p1.running",
                        points=[
                            MetricPoint(
                                timestamp=int(now.timestamp()),
                                value=1.0,
                            )
                        ],
                        resources=[MetricResource(name="UNIT TEST", type="dag")],
                        tags=["application:airflow", "priority:1", "dag:UNIT TEST", "environment:test"],
                        type=MetricIntakeType.GAUGE,
                    )
                ]
            )
        )


def test_datadog_send_sequence(airflow_config, dag_run):
    now = datetime.now(UTC)
    with (
        patch("airflow_priority.plugins.datadog.ApiClient"),
        patch("airflow_priority.plugins.datadog.MetricsApi") as mock_metrics_api,
        patch("airflow_priority.plugins.datadog.datetime") as datetime_mock,
    ):
        datetime_mock.now.return_value = now
        mock_metrics_api.return_value.submit_metrics = MagicMock(return_value={"errors": []})

        tracker = Tracker()
        tracker.register(backend="datadog", necessary_configs=[])

        tracker.running(dag_run)
        tracker.failed(dag_run)
        tracker.running(dag_run)
        tracker.success(dag_run)

        assert mock_metrics_api.return_value.submit_metrics.call_count == 4


def test_datadog_alt(airflow_config_alt, dag_run_p3):
    now = datetime.now(UTC)
    with (
        patch("airflow_priority.plugins.datadog.ApiClient"),
        patch("airflow_priority.plugins.datadog.MetricsApi") as mock_metrics_api,
        patch("airflow_priority.plugins.datadog.datetime") as datetime_mock,
    ):
        datetime_mock.now.return_value = now
        mock_metrics_api.return_value.submit_metrics = MagicMock(return_value={"errors": []})

        tracker = Tracker()
        tracker.register(backend="datadog", necessary_configs=[])

        tracker.running(dag_run_p3)
        tracker.failed(dag_run_p3)
        tracker.running(dag_run_p3)
        tracker.success(dag_run_p3)

        assert mock_metrics_api.return_value.submit_metrics.call_count == 0


def test_datadog_uses_success_priority_and_adjusts_failure_metric(airflow_config, dag_run):
    dag_run.dag.tags = ["P1F", "P4S"]
    with patch("airflow_priority.plugins.datadog.ApiClient"), patch("airflow_priority.plugins.datadog.MetricsApi") as metrics_api:
        submit = metrics_api.return_value.submit_metrics
        submit.return_value = {"errors": []}
        tracker = Tracker()
        tracker.register("datadog", [])
        tracker.thresholds["datadog"] = 5
        tracker.failed(dag_run)
        tracker.success(dag_run)

    assert [(sample.metric, sample.points[0].value) for delivery in submit.call_args_list for sample in delivery.kwargs["body"].series] == [
        ("custom.metric.p1.failed", 1),
        ("custom.metric.p1.failed", -1),
        ("custom.metric.p4.success", 1),
    ]
