from unittest.mock import MagicMock, patch

import pytest
from opsgenie_sdk import (
    SuccessResponse,
)

from airflow_priority.tracker import Tracker


def test_opsgenie(airflow_config, dag_run):
    with (
        patch("airflow_priority.plugins.opsgenie.get_client") as get_client_mock,
    ):
        mock_client = MagicMock()
        get_client_mock.return_value = mock_client
        mock_client.get_request_status.return_value = MagicMock(data=MagicMock(alert_id="alert-1234567890"))
        mock_client.create_alert.return_value = SuccessResponse(request_id="request-1234567890", api_client=mock_client)

        from airflow_priority.plugins.opsgenie import send_metric

        # Call the function to test
        send_metric("UNIT TEST", 1, "running", {})
        send_metric("UNIT TEST", 1, "failed", {})
        send_metric("UNIT TEST", 1, "running", {})
        send_metric("UNIT TEST", 1, "success", {})

        assert mock_client.create_alert.call_count == 1
        assert mock_client.get_request_status.call_count == 1


def test_opsgenie_sequence(airflow_config, dag_run):
    with (
        patch("airflow_priority.plugins.opsgenie.get_client") as get_client_mock,
    ):
        mock_client = MagicMock()
        get_client_mock.return_value = mock_client
        mock_client.get_request_status.return_value = MagicMock(data=MagicMock(alert_id="alert-1234567890"))
        mock_client.create_alert.return_value = SuccessResponse(request_id="request-1234567890", api_client=mock_client)
        mock_client.acknowledge_alert.return_value = SuccessResponse(request_id="request-1234567890", api_client=mock_client)
        mock_client.close_alert.return_value = SuccessResponse(request_id="request-1234567890", api_client=mock_client)

        tracker = Tracker()
        tracker.register(backend="opsgenie", necessary_configs=[])

        tracker.running(dag_run)
        tracker.failed(dag_run)
        tracker.running(dag_run)
        tracker.success(dag_run)

        assert mock_client.get_request_status.call_count == 3
        assert mock_client.create_alert.call_count == 1
        assert mock_client.acknowledge_alert.call_count == 1
        assert mock_client.close_alert.call_count == 1


def test_opsgenie_creates_success_alert(airflow_config, dag_run):
    dag_run.dag.tags = ["P3S"]
    with patch("airflow_priority.plugins.opsgenie.get_client") as get_client:
        client = get_client.return_value
        client.create_alert.return_value = SuccessResponse(request_id="request-1", api_client=client)
        client.get_request_status.return_value.data.alert_id = "success-alert"
        tracker = Tracker()
        tracker.register("opsgenie", [])

        tracker.success(dag_run)
        tracker.running(dag_run)
        tracker.failed(dag_run)

        client.create_alert.assert_called_once()
        alert = client.create_alert.call_args.kwargs["create_alert_payload"]
        assert alert.priority == "P3"
        assert alert.message == 'A P3 DAG "UNIT TEST" has been marked "success"'
        client.acknowledge_alert.assert_not_called()
        client.close_alert.assert_not_called()


@pytest.fixture
def opsgenie_alias(airflow_config):
    from airflow.configuration import conf

    from airflow_priority.plugins import opsgenie

    conf.set("priority.opsgenie", "alias", "{dag_id}.p{priority}")
    opsgenie._open_aliases.clear()
    yield
    opsgenie._open_aliases.clear()


def _run(run_id, dag_run_id):
    from airflow.models.dagrun import DagRun

    run = DagRun("UNIT TEST", run_id=run_id)
    run.id = dag_run_id
    run.dag = MagicMock(tags=["P1"])
    return run


def test_opsgenie_alias_groups_failures_and_closes_from_a_later_run(opsgenie_alias):
    with patch("airflow_priority.plugins.opsgenie.get_client") as get_client:
        client = get_client.return_value
        for method in ("create_alert", "acknowledge_alert", "close_alert"):
            getattr(client, method).return_value = SuccessResponse(request_id="request-1", api_client=client)
        client.get_request_status.return_value.data.alert_id = "alert-1"
        tracker = Tracker()
        tracker.register("opsgenie", [])
        first, second, third = _run("first", 1), _run("second", 2), _run("third", 3)

        tracker.failed(first)
        tracker.running(second)
        tracker.failed(second)
        tracker.running(third)
        tracker.success(third)
        tracker.running(_run("fourth", 4))

        aliases = [call.kwargs["create_alert_payload"].alias for call in client.create_alert.call_args_list]
        assert aliases == ["UNIT TEST.p1", "UNIT TEST.p1"]
        acks = client.acknowledge_alert.call_args_list
        assert [(call.kwargs["identifier"], call.kwargs["identifier_type"]) for call in acks] == [("UNIT TEST.p1", "alias")] * 2
        client.close_alert.assert_called_once()
        assert client.close_alert.call_args.kwargs["identifier"] == "UNIT TEST.p1"
        assert client.close_alert.call_args.kwargs["identifier_type"] == "alias"


def test_opsgenie_alias_does_not_apply_to_success_alerts(opsgenie_alias, dag_run):
    dag_run.dag.tags = ["P3S"]
    with patch("airflow_priority.plugins.opsgenie.get_client") as get_client:
        client = get_client.return_value
        client.create_alert.return_value = SuccessResponse(request_id="request-1", api_client=client)
        tracker = Tracker()
        tracker.register("opsgenie", [])

        tracker.success(dag_run)

        assert client.create_alert.call_args.kwargs["create_alert_payload"].alias is None
        client.close_alert.assert_not_called()


def test_opsgenie_without_alias_updates_only_its_own_run(airflow_config):
    from airflow_priority.plugins import opsgenie

    opsgenie._open_aliases.clear()
    with patch("airflow_priority.plugins.opsgenie.get_client") as get_client:
        client = get_client.return_value
        for method in ("create_alert", "acknowledge_alert", "close_alert"):
            getattr(client, method).return_value = SuccessResponse(request_id="request-1", api_client=client)
        client.get_request_status.return_value.data.alert_id = "alert-1"
        tracker = Tracker()
        tracker.register("opsgenie", [])

        tracker.failed(_run("first", 1))
        tracker.running(_run("second", 2))
        tracker.success(_run("second", 2))

        assert client.create_alert.call_args.kwargs["create_alert_payload"].alias is None
        client.acknowledge_alert.assert_not_called()
        client.close_alert.assert_not_called()
