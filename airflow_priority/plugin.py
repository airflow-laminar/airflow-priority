import sys
from importlib.util import find_spec
from typing import ClassVar

from airflow.listeners import hookimpl
from airflow.models.dagrun import DagRun
from airflow.plugins_manager import AirflowPlugin

from .tracker import tracker_inst

_viewer = {}
if find_spec("spaday") is not None:
    from .ui.airflow import plugin_views as _viewer


@hookimpl
def on_dag_run_running(dag_run: DagRun, msg: str):
    tracker_inst.running(dag_run)


@hookimpl
def on_dag_run_success(dag_run: DagRun, msg: str):
    tracker_inst.success(dag_run)


@hookimpl
def on_dag_run_failed(dag_run: DagRun, msg: str):
    tracker_inst.failed(dag_run)


class AirflowPriorityPlugin(AirflowPlugin):
    name = "AirflowPriorityPlugin"
    listeners: ClassVar[list] = [sys.modules[__name__]]  # ty: ignore[incompatible-attribute-override]

    fastapi_apps: list = _viewer.get("fastapi_apps", [])
    external_views: list = _viewer.get("external_views", [])
    flask_blueprints: list = _viewer.get("flask_blueprints", [])
    appbuilder_menu_items: list = _viewer.get("appbuilder_menu_items", [])
