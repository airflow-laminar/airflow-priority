from airflow.utils.email import send_email

from ..common import BackendContext, DagStatus, format_message, get_config_option, should_send_message

__all__ = ("send_metric",)


def send_metric(dag_id: str, priority: int, tag: DagStatus, context: BackendContext) -> None:
    enabled = tag != "failed" and get_config_option("email", f"send_{tag}", default="false").lower() == "true"
    if not should_send_message(tag, context, send_running=enabled, send_success=enabled):
        return
    send_email(
        to=get_config_option("email", "to"),
        subject=f'[Airflow P{priority}] DAG "{dag_id}" {tag}',
        html_content=f"<p>{format_message(dag_id, priority, tag, context, html=True)}</p>",
    )
