from unittest.mock import MagicMock, patch

import pytest

from airflow_priority.tracker import Tracker


def test_pagerduty(airflow_config, dag_run):
    with (
        patch("airflow_priority.plugins.pagerduty.get_client") as get_client_mock,
    ):
        mock_client = MagicMock()
        get_client_mock.return_value = mock_client
        mock_client.trigger.return_value = "123"

        from airflow_priority.plugins.pagerduty import send_metric

        # Call the function to test
        send_metric("UNIT TEST", 1, "running", {})
        send_metric("UNIT TEST", 1, "failed", {})
        send_metric("UNIT TEST", 1, "running", {})
        send_metric("UNIT TEST", 1, "success", {})

        assert mock_client.trigger.call_count == 1


def test_pagerduty_sequence(airflow_config, dag_run):
    with (
        patch("airflow_priority.plugins.pagerduty.get_client") as get_client_mock,
    ):
        mock_client = MagicMock()
        get_client_mock.return_value = mock_client
        mock_client.trigger.return_value = "123"

        tracker = Tracker()
        tracker.register(backend="pagerduty", necessary_configs=[])

        tracker.running(dag_run)
        tracker.failed(dag_run)
        tracker.running(dag_run)
        tracker.success(dag_run)

        assert mock_client.trigger.call_count == 1
        assert mock_client.acknowledge.call_count == 1
        assert mock_client.resolve.call_count == 1


def test_pagerduty_client_uses_routing_key():
    from airflow_priority.plugins.pagerduty import get_client

    get_client.cache_clear()
    try:
        with (
            patch("airflow_priority.plugins.pagerduty.get_config_option", return_value="routing"),
            patch("airflow_priority.plugins.pagerduty.EventsApiV2Client") as client,
        ):
            get_client()
        client.assert_called_once_with(routing_key="routing")
    finally:
        get_client.cache_clear()


@pytest.mark.parametrize(("run_type", "creates_success"), [("scheduled", True), ("manual", False), ("backfill", False)])
def test_pagerduty_filters_success_incidents_by_run_type(airflow_config, dag_run, run_type, creates_success):
    from unittest.mock import call

    from airflow.configuration import conf
    from airflow.utils.types import DagRunType

    conf.add_section("priority")
    conf.set("priority", "success_run_types", "scheduled, operator_triggered")
    dag_run.run_type = DagRunType(run_type)
    dag_run.dag.tags = ["P1F", "P4S"]
    with patch("airflow_priority.plugins.pagerduty.get_client") as get_client:
        client = get_client.return_value
        client.trigger.side_effect = ["failure-key", "success-key"]
        tracker = Tracker()
        tracker.register("pagerduty", [])

        tracker.failed(dag_run)
        tracker.running(dag_run)
        tracker.success(dag_run)

        actions = ["trigger", "acknowledge", "resolve"]
        if creates_success:
            actions.append("trigger")
        assert [entry[0] for entry in client.method_calls] == actions
        failure = client.trigger.call_args_list[0]
        assert failure.kwargs["severity"] == "critical"
        assert 'A P1 DAG "UNIT TEST" has been marked "failed"' == failure.kwargs["summary"]
        if creates_success:
            success = client.trigger.call_args_list[1]
            assert success.kwargs["severity"] == "info"
            assert 'A P4 DAG "UNIT TEST" has been marked "success"' == success.kwargs["summary"]
        assert call.acknowledge("failure-key") in client.method_calls
        assert call.resolve("failure-key") in client.method_calls


@pytest.fixture
def pagerduty_dedup_key(airflow_config):
    from airflow.configuration import conf

    from airflow_priority.plugins import pagerduty

    conf.set("priority.pagerduty", "dedup_key", "{dag_id}.p{priority}")
    pagerduty._open_keys.clear()
    yield
    pagerduty._open_keys.clear()


def _run(run_id, dag_run_id):
    from airflow.models.dagrun import DagRun

    run = DagRun("UNIT TEST", run_id=run_id)
    run.id = dag_run_id
    run.dag = MagicMock(tags=["P1"])
    return run


def test_pagerduty_dedup_key_groups_failures_and_resolves_from_a_later_run(pagerduty_dedup_key):
    from unittest.mock import call

    with patch("airflow_priority.plugins.pagerduty.get_client") as get_client:
        client = get_client.return_value
        client.trigger.return_value = "UNIT TEST.p1"
        tracker = Tracker()
        tracker.register("pagerduty", [])

        tracker.failed(_run("first", 1))
        tracker.running(_run("second", 2))
        tracker.failed(_run("second", 2))
        tracker.success(_run("third", 3))
        tracker.running(_run("fourth", 4))

        assert [entry.kwargs["dedup_key"] for entry in client.trigger.call_args_list] == ["UNIT TEST.p1", "UNIT TEST.p1"]
        assert [entry for entry in client.method_calls if entry[0] != "trigger"] == [call.acknowledge("UNIT TEST.p1"), call.resolve("UNIT TEST.p1")]


def test_pagerduty_without_dedup_key_updates_only_its_own_run(airflow_config):
    from airflow_priority.plugins import pagerduty

    pagerduty._open_keys.clear()
    with patch("airflow_priority.plugins.pagerduty.get_client") as get_client:
        client = get_client.return_value
        client.trigger.return_value = "generated"
        tracker = Tracker()
        tracker.register("pagerduty", [])

        tracker.failed(_run("first", 1))
        tracker.running(_run("second", 2))
        tracker.success(_run("second", 2))

        assert client.trigger.call_args.kwargs["dedup_key"] is None
        client.acknowledge.assert_not_called()
        client.resolve.assert_not_called()
