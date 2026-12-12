from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from airflow_priority.tracker import Tracker


@pytest.mark.parametrize("event", ["running", "success", "failed"])
def test_backend_threshold_does_not_skip_later_backends(event):
    tracker = Tracker()
    filtered = Mock()
    eligible = Mock()
    tracker.backends = {"filtered": filtered, "eligible": eligible}
    tracker.thresholds = {"filtered": 2, "eligible": 5}
    run = SimpleNamespace(id=42, dag_id="priority-routing", dag=SimpleNamespace(tags=["P3"]))

    getattr(tracker, event)(run)

    filtered.assert_not_called()
    eligible.assert_called_once_with(run.dag_id, 3, event, tracker.dagruns[("eligible", run.id)])


@pytest.mark.parametrize("event", ["running", "success", "failed"])
def test_backend_error_does_not_skip_later_backends(event, caplog):
    tracker = Tracker()
    broken = Mock(side_effect=RuntimeError("Backend unavailable"))
    eligible = Mock()
    tracker.backends = {"broken": broken, "eligible": eligible}
    run = SimpleNamespace(id=42, dag_id="priority-routing", dag=SimpleNamespace(tags=["P3"]))

    getattr(tracker, event)(run)

    assert "Backend unavailable" in caplog.text
    eligible.assert_called_once()


@pytest.mark.parametrize(
    "tags, expected",
    [
        (["P1", "P1F"], [(1, "running", None), (1, "failed", None), (1, "success", None)]),
        (["p3s"], [(3, "success", True)]),
        (["P4S", "P1F"], [(1, "running", None), (1, "failed", None), (1, "success", False), (4, "success", True)]),
        (["P2F", "P2S"], [(2, "running", None), (2, "failed", None), (2, "success", False), (2, "success", True)]),
        (["P0F", "P6S", "P1[fail]"], []),
    ],
)
def test_dispatches_priorities_by_outcome(tags, expected, dag_run):
    tracker = Tracker()
    delivered = []

    def sender(dag_id, priority, tag, context):
        assert dag_id == "priority-routing"
        assert context["run"]["run_id"] == "test-run"
        delivered.append((priority, tag, context.get("emit_success")))

    tracker.backends = {"test": sender}
    dag_run.dag_id = "priority-routing"
    dag_run.run_id = "test-run"
    dag_run.dag.tags = tags

    tracker.running(dag_run)
    tracker.failed(dag_run)
    tracker.success(dag_run)

    assert delivered == expected


def test_mixed_priorities_apply_thresholds_and_isolate_context(dag_run):
    tracker = Tracker()
    received = {}

    def backend(name):
        def send(dag_id, priority, tag, context):
            if tag == "failed":
                context["failed"] = name
            received[(name, priority, tag)] = dict(context)

        return send

    tracker.backends = {name: backend(name) for name in ("restrictive", "inclusive")}
    tracker.thresholds = {"restrictive": 2, "inclusive": 4}
    dag_run.dag.tags = ["P1F", "P4S"]

    tracker.failed(dag_run)
    tracker.success(dag_run)

    assert received["restrictive", 1, "success"]["failed"] == "restrictive"
    assert received["inclusive", 1, "success"]["failed"] == "inclusive"
    assert ("restrictive", 4, "success") not in received
    assert received["inclusive", 4, "success"] == {"run": {"dag_id": dag_run.dag_id}, "emit_success": True}


def test_cloudwatch_uses_outcome_priority_without_duplicate_success(airflow_config, dag_run):
    dag_run.dag.tags = ["P1F", "P4S"]
    with patch("airflow_priority.plugins.aws.get_client") as get_client:
        tracker = Tracker()
        tracker.register("aws", [])
        tracker.failed(dag_run)
        tracker.success(dag_run)

    samples = [
        (sample["MetricName"], sample["Value"])
        for delivery in get_client.return_value.put_metric_data.call_args_list
        for sample in delivery.kwargs["MetricData"]
    ]
    assert samples == [("priority_failed", 1), ("priority_success.p1.failed", -1), ("priority_success", 4)]


def test_suppressed_failure_skips_notifications_but_not_metrics(dag_run_p3):
    from airflow_priority import tracker as tracker_module

    tracker = Tracker()
    metric, incident, chat = Mock(), Mock(), Mock()
    tracker.backends = {"datadog": metric, "opsgenie": incident, "slack": chat}

    with patch.object(tracker_module, "_failure_suppressed", return_value=True) as suppressed:
        tracker.running(dag_run_p3)
        suppressed.assert_not_called()
        for sender in (metric, incident, chat):
            sender.reset_mock()
        tracker.failed(dag_run_p3)

    suppressed.assert_called_once_with(dag_run_p3)
    metric.assert_called_once()
    incident.assert_not_called()
    chat.assert_not_called()


def test_suppression_lookup_error_still_notifies(dag_run_p3, caplog):
    tracker = Tracker()
    incident = Mock()
    tracker.backends = {"opsgenie": incident}

    with patch("sqlalchemy.orm.object_session", side_effect=RuntimeError("database unavailable")):
        tracker.failed(dag_run_p3)

    incident.assert_called_once()
    assert "Failed to check airflow_priority_suppress" in caplog.text
