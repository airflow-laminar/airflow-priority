from unittest.mock import MagicMock, patch

from airflow_priority.tracker import Tracker


def test_logfire(airflow_config, dag_run):
    with (
        patch("airflow_priority.plugins.logfire.get_gauges") as mock_gauges,
    ):
        mock_gauges.return_value = {("running", 1): MagicMock()}

        from airflow_priority.plugins.logfire import send_metric

        # Call the function to test
        send_metric("UNIT TEST", 1, "running", {})

        assert mock_gauges.return_value[("running", 1)].set.call_count == 1


def test_logfire_sequence(airflow_config, dag_run):
    with (
        patch("airflow_priority.plugins.logfire.get_gauges") as mock_gauges,
    ):
        mock_gauges.return_value = {
            ("running", 1): MagicMock(),
            ("success", 1): MagicMock(),
            ("failed", 1): MagicMock(),
        }

        tracker = Tracker()
        tracker.register(backend="logfire", necessary_configs=[])

        tracker.running(dag_run)
        tracker.failed(dag_run)
        tracker.running(dag_run)
        tracker.success(dag_run)

        assert mock_gauges.return_value[("running", 1)].set.call_count == 4
        assert mock_gauges.return_value[("failed", 1)].set.call_count == 2
        assert mock_gauges.return_value[("success", 1)].set.call_count == 1


def test_logfire_uses_success_priority(airflow_config, dag_run):
    from unittest.mock import call

    dag_run.dag.tags = ["P1F", "P4S"]
    with patch("airflow_priority.plugins.logfire.get_gauges") as get_gauges:
        gauges = {(state, priority): MagicMock() for state, priority in [("failed", 1), ("success", 1), ("success", 4)]}
        get_gauges.return_value = gauges
        tracker = Tracker()
        tracker.register("logfire", [])
        tracker.failed(dag_run)
        tracker.success(dag_run)

    assert gauges["failed", 1].set.call_args_list == [call(1), call(-1)]
    gauges["success", 1].set.assert_not_called()
    gauges["success", 4].set.assert_called_once_with(1)
