from functools import lru_cache
from html import escape
from ssl import CERT_NONE, create_default_context

from slack_sdk import WebClient

from ..common import BackendContext, DagStatus, format_message, get_config_option, should_send_message

__all__ = ("send_metric",)


@lru_cache
def get_client() -> WebClient:
    if get_config_option("slack", "nossl", default="false").lower() == "true":
        unsafe_context = create_default_context()
        unsafe_context.check_hostname = False
        unsafe_context.verify_mode = CERT_NONE
        return WebClient(token=get_config_option("slack", "token"), ssl=unsafe_context)
    return WebClient(token=get_config_option("slack", "token"))


@lru_cache
def get_channel_id(tag: DagStatus, priority: int) -> str:
    # First, grab the default channel
    channel_name = get_config_option("slack", "channel", default="")

    # Next, grab the channel name for the tag, if it exists
    channel_name = get_config_option("slack", f"channel_{tag}", default=channel_name)

    # Try the channel name for the priority, if it exists
    channel_name = get_config_option("slack", f"channel_P{priority}", default=channel_name)

    # And finally, try the channel name for tag + priority, if it exists
    channel_name = get_config_option("slack", f"channel_{tag}_P{priority}", default=channel_name)

    # Lookup the channel ID
    cursor = None
    while True:
        conversations = get_client().conversations_list(types=["public_channel", "private_channel"], cursor=cursor)
        data = conversations.data
        assert isinstance(data, dict)
        if not data["ok"]:
            break
        for channel in data["channels"]:
            if channel["name"] == channel_name:
                return channel["id"]
        cursor = data.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    raise RuntimeError(f"Slack channel not found: {channel_name}")


def send_metric(dag_id: str, priority: int, tag: DagStatus, context: BackendContext) -> None:
    send_running = get_config_option("slack", "send_running", default="false").lower() == "true"
    send_success = get_config_option("slack", "send_success", default="false").lower() == "true"
    update_message = get_config_option("slack", "update_message", default="false").lower() == "true"

    running_color = get_config_option("slack", "running_color", default="#ffff00")
    failed_color = get_config_option("slack", "failed_color", default="#ff0000")
    success_color = get_config_option("slack", "success_color", default="#00ff00")

    client = get_client()

    if should_send_message(tag, context, send_running=send_running, send_success=send_success):
        # Send a message to the corresponding channel
        channel = get_channel_id(tag, priority)
        context[tag] = client.chat_postMessage(
            channel=channel,
            attachments=[
                {
                    "mrkdwn_in": ["text"],
                    "text": escape(format_message(dag_id, priority, tag, context), quote=False),
                    "color": running_color if tag == "running" else failed_color if tag == "failed" else success_color,
                }
            ],
        )

    # Update the failure message
    if tag != "failed" and update_message and "failed" in context:
        channel = get_channel_id("failed", priority)
        failed_context = context["failed"]
        failed_message_ts = failed_context.get("ts")
        if failed_message_ts:
            # Update the message for the failed DAG
            client.chat_update(
                channel=channel,
                ts=failed_message_ts,
                attachments=[
                    {
                        "mrkdwn_in": ["text"],
                        "color": running_color if tag == "running" else success_color,
                        "text": escape(format_message(dag_id, priority, tag, context), quote=False),
                    }
                ],
            )

    # On success, blank out the context
    if tag == "success":
        context.clear()
