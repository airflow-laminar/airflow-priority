from functools import partial
from importlib.metadata import version

from .preview import DEFAULT_RUN_TYPE, RUN_TYPES, Outcome, preview, priority_dag_ids, test_delivery
from .view import render_page


def _page(dag_id, outcome, can_read, can_send, operation=None, owner="", display_name="", csrf_token="", *, run_type=DEFAULT_RUN_TYPE):
    if outcome not in ("failed", "success"):
        return 422, render_page(message="Select failure or success.")
    if run_type not in RUN_TYPES:
        return 422, render_page(message="Select an available run type.")
    dag_ids = [option for option in priority_dag_ids() if can_read(option)]
    if not dag_id:
        if operation:
            return 422, render_page(message="Enter a DAG ID.")
        return 200, render_page(outcome=outcome, dag_ids=dag_ids, run_type=run_type)
    if not can_read(dag_id):
        return 403, render_page(outcome=outcome, dag_ids=dag_ids, run_type=run_type, message="DAG read access is required.")
    result = preview(dag_id, outcome, run_type)
    if result is None:
        return 404, render_page(dag_id, outcome, dag_ids=dag_ids, run_type=run_type, message="DAG not found.")
    rows, conflicts = result
    permitted = can_send(dag_id)
    render = partial(render_page, dag_id, outcome, rows, conflicts, can_send=permitted, csrf_token=csrf_token, dag_ids=dag_ids, run_type=run_type)
    if operation:
        if not permitted:
            return 403, render_page(
                dag_id, outcome, rows, conflicts, message="Task-instance edit access is required.", dag_ids=dag_ids, run_type=run_type
            )
        row = next((row for row in rows if row.testable and (row.route.backend, str(row.route.priority)) == operation), None)
        if row is None:
            return 409, render(message="The selected test route is unavailable.")
        if not test_delivery(dag_id, outcome, row, owner, display_name, run_type=run_type):
            return 502, render(message="The sender reported a delivery error. Check its configuration.")
        return 200, render(message="The sender accepted the test alert.")
    return 200, render()


_menu = {"name": "Priority Alerts", "href": "/airflow-priority/"}
if int(version("apache-airflow").split(".", 1)[0]) >= 3:
    from typing import Annotated

    from airflow.api_fastapi.app import get_auth_manager
    from airflow.api_fastapi.auth.managers.models.base_user import BaseUser
    from airflow.api_fastapi.auth.managers.models.resource_details import AccessView, DagAccessEntity, DagDetails as ApiDagDetails
    from airflow.api_fastapi.core_api.security import get_user, requires_access_view
    from airflow.models import DagModel
    from fastapi import Depends, FastAPI, Form, Request
    from fastapi.responses import HTMLResponse

    app = FastAPI(dependencies=[Depends(requires_access_view(AccessView.WEBSITE))], docs_url=None, redoc_url=None, openapi_url=None)
    User = Annotated[BaseUser, Depends(get_user)]

    def _authorized_page(user, dag_id, outcome, operation=None, *, run_type=DEFAULT_RUN_TYPE):
        manager = get_auth_manager()

        def read(dag_id):
            return manager.is_authorized_dag(method="GET", details=ApiDagDetails(id=dag_id, team_name=DagModel.get_team_name(dag_id)), user=user)

        def edit(dag_id):
            return manager.is_authorized_dag(
                method="PUT",
                access_entity=DagAccessEntity.TASK_INSTANCE,
                details=ApiDagDetails(id=dag_id, team_name=DagModel.get_team_name(dag_id)),
                user=user,
            )

        status, html = _page(dag_id, outcome, read, edit, operation, user.get_id(), user.get_name(), run_type=run_type)
        return HTMLResponse(html, status_code=status, headers={"Cache-Control": "no-store"})

    @app.get("/", response_class=HTMLResponse)
    def home(user: User, dag_id: str = "", outcome: Outcome = "failed", run_type: str = DEFAULT_RUN_TYPE):
        return _authorized_page(user, dag_id, outcome, run_type=run_type)

    @app.post("/", response_class=HTMLResponse)
    def send(
        request: Request,
        user: User,
        dag_id: Annotated[str, Form()],
        outcome: Annotated[Outcome, Form()],
        backend: Annotated[str, Form()],
        priority: Annotated[str, Form()],
        run_type: Annotated[str, Form()] = DEFAULT_RUN_TYPE,
    ):
        if request.headers.get("Origin") != f"{request.url.scheme}://{request.url.netloc}":
            return HTMLResponse(render_page(message="Submit the test from Priority Alerts."), status_code=403)
        return _authorized_page(user, dag_id, outcome, (backend, priority), run_type=run_type)

    plugin_views = {
        "fastapi_apps": [{"app": app, "url_prefix": "/airflow-priority", "name": "Priority Alerts"}],
        "external_views": [dict(_menu, destination="nav", category="browse", url_route="airflow-priority")],
    }
else:
    from airflow.auth.managers.models.resource_details import DagAccessEntity, DagDetails
    from airflow.www.auth import get_auth_manager as get_web_auth_manager, has_access_view
    from flask import Blueprint, make_response, request
    from flask_wtf.csrf import generate_csrf

    bp = Blueprint("priority_alerts", __name__, url_prefix="/airflow-priority")

    @bp.route("/", methods=["GET", "POST"])
    @has_access_view()
    def home():
        manager = get_web_auth_manager()

        def read(dag_id):
            return manager.is_authorized_dag(method="GET", details=DagDetails(id=dag_id))

        def edit(dag_id):
            return manager.is_authorized_dag(method="PUT", access_entity=DagAccessEntity.TASK_INSTANCE, details=DagDetails(id=dag_id))

        if request.method == "POST":
            if request.headers.get("Origin") != request.host_url.rstrip("/"):
                return make_response(render_page(message="Submit the test from Priority Alerts."), 403)
            form = request.form
            status, html = _page(
                form.get("dag_id", ""),
                form.get("outcome", ""),
                read,
                edit,
                (form.get("backend", ""), form.get("priority", "")),
                manager.get_user_id(),
                manager.get_user_display_name(),
                generate_csrf(),
                run_type=form.get("run_type", DEFAULT_RUN_TYPE),
            )
        else:
            status, html = _page(
                request.args.get("dag_id", ""),
                request.args.get("outcome", "failed"),
                read,
                edit,
                csrf_token=generate_csrf(),
                run_type=request.args.get("run_type", DEFAULT_RUN_TYPE),
            )
        response = make_response(html, status)
        response.headers["Cache-Control"] = "no-store"
        return response

    plugin_views = {"flask_blueprints": [bp], "appbuilder_menu_items": [dict(_menu, category="Browse")]}
