import json
import re
from contextlib import ExitStack, nullcontext
from html import unescape
from importlib.metadata import version
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from airflow_priority.tracker import Tracker


@pytest.fixture
def viewer():
    pytest.importorskip("spaday")
    from airflow_priority.ui import airflow as ui, preview as preview_module

    tracker = Tracker()
    tracker.backends = {"email": Mock(), "pagerduty": Mock(), "datadog": Mock()}
    tracker.thresholds = {"pagerduty": 2}
    manager = Mock(is_authorized_dag=Mock(side_effect=lambda **kwargs: kwargs["method"] == "GET" and kwargs["details"].id != "private-reports"))
    session = Mock()

    def option(section, key="", required=True, default=None):
        return {"test_alert_backends": "email", "email.to": "alerts@example.test"}.get(f"{section}.{key}" if key else section, default)

    with ExitStack() as stack:
        stack.enter_context(patch.object(ui, "priority_dag_ids", return_value=["private-reports", "reports"]))
        stack.enter_context(patch.object(preview_module, "tracker_inst", tracker))
        stack.enter_context(patch.object(preview_module, "get_config_option", side_effect=option))
        stack.enter_context(patch("airflow_priority.tracker.get_config_option", return_value="scheduled"))
        stack.enter_context(patch.object(preview_module, "create_session", return_value=nullcontext(session)))
        stack.enter_context(patch.object(preview_module.SerializedDagModel, "get_dag", return_value=SimpleNamespace(tags=["P1F", "P2F", "P4S"])))
        if int(version("apache-airflow").split(".", 1)[0]) >= 3:
            from fastapi.params import Depends
            from fastapi.testclient import TestClient

            user = Mock(get_id=lambda: "17", get_name=lambda: "Operator")
            stack.enter_context(patch.object(ui, "get_auth_manager", return_value=manager))
            stack.enter_context(patch.object(ui.DagModel, "get_team_name", return_value=None))
            stack.callback(ui.app.dependency_overrides.clear)
            ui.app.dependency_overrides[ui.get_user] = lambda: user
            route_dependency = ui.app.router.dependencies[0]
            assert isinstance(route_dependency, Depends)
            website = route_dependency.dependency
            assert website is not None
            ui.app.dependency_overrides[website] = lambda: None
            client = TestClient(ui.app, base_url="http://localhost")
            path = "/"
        else:
            from flask import Flask
            from flask_wtf.csrf import CSRFProtect

            app = Flask(__name__)
            app.secret_key = "test-session"
            app.register_blueprint(ui.bp)
            CSRFProtect(app)
            manager.get_user_id.return_value = "17"
            manager.get_user_display_name.return_value = "Operator"
            stack.enter_context(patch.object(ui, "get_web_auth_manager", return_value=manager))
            stack.enter_context(patch("airflow.www.auth.get_auth_manager", return_value=manager))
            client = app.test_client()
            path = "/airflow-priority/"
        yield client, path, manager, tracker, session


def _html(response):
    return response.text if hasattr(response, "text") else response.get_data(as_text=True)


def test_preview_displays_outcome_thresholds_and_conflicts_without_sending(viewer):
    client, path, manager, tracker, _ = viewer
    home = _html(client.get(path))
    assert 'list="priority-dags"' in home
    assert '<option value="reports">' in home
    assert "private-reports" not in home

    response = client.get(f"{path}?dag_id=reports&outcome=success")
    assert response.status_code == 200
    html = _html(response)
    assert "alerts@example.test" in html
    assert "Multiple failure priorities" in html
    assert "Filtered by P2 threshold" in html
    assert "Update a prior failure if available" in html
    assert "Publish metric" in html
    assert "Send test alert" not in html

    response = client.get(f"{path}?dag_id=reports&outcome=success&run_type=manual")
    assert response.status_code == 200
    html = _html(response)
    assert 'title="Run type"' in html
    assert "Filtered by success run type" in html
    assert "Update a prior failure if available" in html
    assert all(not sender.called for sender in tracker.backends.values())

    manager.is_authorized_dag.side_effect = None
    manager.is_authorized_dag.return_value = False
    assert client.get(f"{path}?dag_id=reports").status_code == 403


def test_test_alert_requires_permission_origin_and_eligible_route(viewer):
    client, path, manager, tracker, session = viewer
    form = {"dag_id": "reports", "outcome": "success", "backend": "email", "priority": "4"}
    headers = {"Origin": "http://localhost"}
    manager.is_authorized_dag.side_effect = None
    manager.is_authorized_dag.return_value = True
    response = client.get(f"{path}?dag_id=reports&outcome=success")
    assert response.status_code == 200
    html = _html(response)
    assert 'aria-haspopup="dialog"' in html
    assert "<dialog" in html.split("</table>", 1)[1]
    assert 'Send "[TEST] reports" as P4 success to alerts@example.test?' in unescape(html)
    csrf = re.search(r'name="csrf_token" value="([^"]*)"', html)
    assert csrf is not None
    form["csrf_token"] = csrf.group(1)
    assert client.post(path, data=form).status_code == 403
    manager.is_authorized_dag.side_effect = lambda **kwargs: kwargs["method"] == "GET"
    assert client.post(path, data=form, headers=headers).status_code == 403
    manager.is_authorized_dag.side_effect = None
    assert client.post(path, data={**form, "backend": "pagerduty"}, headers=headers).status_code == 409
    assert client.post(path, data={**form, "run_type": "manual"}, headers=headers).status_code == 409
    assert all(not sender.called for sender in tracker.backends.values())

    result = client.post(path, data=form, headers=headers)
    assert result.status_code == 200
    assert "accepted the test alert" in _html(result)
    tracker.backends["email"].assert_called_once_with("[TEST] reports", 4, "success", {"run": {"dag_id": "reports"}, "emit_success": True})
    assert tracker.dagruns == {}
    event = session.add.call_args.args[0]
    assert event.event == "priority_test_alert"
    assert event.owner == "17"
    assert json.loads(event.extra) == {"backend": "email", "priority": 4, "outcome": "success", "run_type": "scheduled", "accepted": True}

    tracker.backends["email"].side_effect = RuntimeError("private provider error")
    result = client.post(path, data=form, headers=headers)
    assert result.status_code == 502
    assert "private provider error" not in _html(result)
    assert json.loads(session.add.call_args.args[0].extra)["accepted"] is False
