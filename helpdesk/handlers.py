"""Slack event, command and button handlers (Bolt for Python)."""
from __future__ import annotations

import logging
import re
import threading
import time

from slack_bolt import App
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from . import phi, slack_ui
from .router import looks_resolved
from .service import HelpdeskService

log = logging.getLogger(__name__)

THINKING_EMOJI = "hourglass_flowing_sand"
# Reactions on the user's original question, so anyone scanning the channel sees how it ended.
RESOLVED_EMOJI = "white_check_mark"
TICKET_EMOJI = "ticket"
URGENT_EMOJI = "rotating_light"
MENTION = re.compile(r"<@[A-Z0-9]+>")


def _try(fn, *args, **kwargs):
    """Best-effort Slack call (reactions, permalinks): never let a cosmetic failure break a reply."""
    try:
        return fn(*args, **kwargs)
    except SlackApiError as e:
        log.debug("Slack call %s failed: %s", getattr(fn, "__name__", fn), e.response.get("error"))
        return None


class _Threads:
    """Which question each bot thread belongs to (in memory, 24 h), so a "that worked" reply in the
    thread can mark the right question resolved."""
    TTL = 24 * 3600

    def __init__(self):
        self._items: dict[str, dict] = {}
        self._lock = threading.Lock()

    def put(self, channel: str, thread_ts: str, **item) -> None:
        now = time.time()
        with self._lock:
            self._items = {k: v for k, v in self._items.items() if now - v["t"] < self.TTL}
            self._items[f"{channel}:{thread_ts}"] = {**item, "t": now}

    def pop(self, channel: str, thread_ts: str) -> dict | None:
        with self._lock:
            return self._items.pop(f"{channel}:{thread_ts}", None)

    def get(self, channel: str, thread_ts: str) -> dict | None:
        with self._lock:
            return self._items.get(f"{channel}:{thread_ts}")


def register(app: App, service: HelpdeskService, kb_source: callable) -> None:
    s = service.settings
    # A workspace admin's token, used only to delete messages containing patient data (bots can't
    # delete other people's messages). Optional: without it the bot just asks the sender to delete.
    admin = WebClient(token=s.slack_user_token) if s.slack_user_token else None
    threads = _Threads()

    def react(client, channel: str, ts: str | None, name: str) -> None:
        if channel and ts:
            _try(client.reactions_add, channel=channel, timestamp=ts, name=name)

    def remove_phi_message(channel: str, ts: str) -> bool:
        if not admin:
            return False
        try:
            admin.chat_delete(channel=channel, ts=ts)
            return True
        except SlackApiError as e:
            log.warning("Couldn't delete a message with patient data: %s", e.response.get("error"))
            return False

    def display_name(client, user_id: str) -> str:
        info = _try(client.users_info, user=user_id)
        if not info:
            return user_id
        profile = info["user"].get("profile", {})
        return profile.get("real_name") or profile.get("display_name") or user_id

    def render(reply, client, user_id: str, channel: str = "", ts: str = "") -> tuple[str, list[dict]]:
        """Blocks for a reply. For no_docs, opens the Jira ticket first; if that fails the user
        gets the normal answer with the ticket buttons instead."""
        if reply.kind == "no_docs":
            link = _try(client.chat_getPermalink, channel=channel, message_ts=ts) if channel and ts else None
            permalink = link["permalink"] if link else ""
            try:
                ticket = service.open_ticket(reply.interaction_id, display_name(client, user_id),
                                             urgent=reply.urgent, slack_link=permalink)
            except Exception:
                log.exception("Automatic ticket creation failed")
                ticket = None
            if ticket:
                if reply.urgent and s.oncall_channel:
                    text, blocks = slack_ui.oncall_alert(user_id, ticket, permalink)
                    _try(client.chat_postMessage, channel=s.oncall_channel, text=text, blocks=blocks)
                react(client, channel, ts, URGENT_EMOJI if reply.urgent else TICKET_EMOJI)
                return slack_ui.no_docs_ticket(ticket, reply.urgent, s)
            reply.kind = "answer"
        return slack_ui.render_reply(reply, s)

    def answer_in_thread(event: dict, client, text: str, in_dm: bool, auto: bool = False) -> None:
        channel, user, ts = event["channel"], event["user"], event["ts"]
        thread_ts = event.get("thread_ts") or ts
        if not auto:  # in auto mode most messages get no reply, so don't flash a reaction on them
            _try(client.reactions_add, channel=channel, timestamp=ts, name=THINKING_EMOJI)
        try:
            reply = service.handle(text, user, auto=auto)
            if reply is None:
                return
            if reply.kind == "phi_blocked" and not in_dm and remove_phi_message(channel, ts):
                fallback, blocks = slack_ui.phi_removed(reply.text, phi.redact(text), s)
            else:
                fallback, blocks = render(reply, client, user, channel, ts)
            if reply.ephemeral and not in_dm:
                # PHI warning: only the sender sees it, so the rest of the channel isn't drawn to the message.
                # Post it where the user is looking: in the channel for a top-level message (an ephemeral
                # message in the empty thread under it would never be seen), or in the thread they're in.
                client.chat_postEphemeral(channel=channel, user=user, thread_ts=event.get("thread_ts"),
                                          text=fallback, blocks=blocks)
            else:
                posted = client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=fallback, blocks=blocks)
                if reply.kind in ("answer", "quick", "no_docs"):
                    threads.put(channel, thread_ts, iid=reply.interaction_id, user=user,
                                bot_ts=(posted or {}).get("ts"), blocks=blocks,
                                has_buttons=reply.kind != "no_docs")
        finally:
            _try(client.reactions_remove, channel=channel, timestamp=ts, name=THINKING_EMOJI)

    # ---- where questions come from -----------------------------------------------------
    def resolve_from_reply(event: dict, client) -> bool:
        """The asker replied "that worked" in the bot's thread: mark it resolved. True if handled."""
        channel, thread_ts = event["channel"], event.get("thread_ts")
        item = threads.get(channel, thread_ts) if thread_ts else None
        if not item or item["user"] != event.get("user") or not looks_resolved(event.get("text", "")):
            return False
        threads.pop(channel, thread_ts)
        service.mark_resolved(item["iid"])
        react(client, channel, thread_ts, RESOLVED_EMOJI)
        if item["has_buttons"] and item.get("bot_ts"):
            _try(client.chat_update, channel=channel, ts=item["bot_ts"], text="Marked as resolved",
                 blocks=slack_ui.resolved_blocks(item["blocks"]))
        return True

    @app.event("app_mention")
    def on_mention(event, client):
        text = MENTION.sub("", event.get("text", "")).strip()
        answer_in_thread(event, client, text or "hello", in_dm=False)

    @app.event("message")
    def on_message(event, client, context):
        if event.get("subtype") or event.get("bot_id"):
            return  # edits, joins, bot posts
        text = event.get("text", "")
        in_thread = bool(event.get("thread_ts")) and event.get("thread_ts") != event.get("ts")
        if in_thread and not phi.scan(text).found and resolve_from_reply(event, client):
            return
        if event.get("channel_type") == "im":
            answer_in_thread(event, client, text, in_dm=True)
            return
        # Plain message in a channel the bot was invited to (Slack only sends those).
        if not s.auto_answer or event.get("channel") == s.oncall_channel:
            return
        if f"<@{context.get('bot_user_id')}>" in text:
            return  # @mentions are handled by on_mention
        if event.get("thread_ts") and event.get("thread_ts") != event.get("ts"):
            # Replies inside a thread are people talking to each other, so the bot doesn't answer them,
            # but patient data posted there still gets the private warning.
            if phi.scan(text).found:
                answer_in_thread(event, client, text, in_dm=False, auto=True)
            return
        answer_in_thread(event, client, text, in_dm=False, auto=True)

    @app.command("/ithelp")
    def on_command(ack, command, respond, client):
        ack()
        text = command.get("text", "").strip()
        reply = service.handle(text or "hello", command["user_id"])
        fallback, blocks = render(reply, client, command["user_id"])
        respond(response_type="ephemeral", text=fallback, blocks=blocks)

    # ---- feedback buttons ---------------------------------------------------------------
    def _original_blocks(body: dict) -> list[dict]:
        return body.get("message", {}).get("blocks", [])

    def _permalink(client, body: dict) -> str:
        c = body.get("container", {})
        res = _try(client.chat_getPermalink, channel=c.get("channel_id", ""), message_ts=c.get("message_ts", ""))
        return res["permalink"] if res else ""

    def _question(body: dict) -> tuple[str, str | None]:
        """Channel and timestamp of the user's original question (the bot replies in its thread)."""
        return body.get("container", {}).get("channel_id", ""), body.get("message", {}).get("thread_ts")

    @app.action("helpful_yes")
    def on_resolved(ack, body, client, respond):
        ack()
        service.mark_resolved(body["actions"][0]["value"])
        channel, question_ts = _question(body)
        threads.pop(channel, question_ts or "")
        react(client, channel, question_ts, RESOLVED_EMOJI)
        respond(replace_original=True, text="Marked as resolved", blocks=slack_ui.resolved_blocks(_original_blocks(body)))

    def _open_ticket(body, client, respond, urgent: bool):
        iid = body["actions"][0]["value"]
        user_id = body["user"]["id"]
        permalink = _permalink(client, body)
        try:
            ticket = service.open_ticket(iid, display_name(client, user_id), urgent=urgent, slack_link=permalink)
        except Exception:
            log.exception("Ticket creation failed")
            respond(replace_original=False, text=(
                f"⚠️ I couldn't open a ticket automatically. Please call the Service Desk at *{s.service_desk_phone}*"
                + (", option 1." if urgent else ".")))
            return
        if urgent and s.oncall_channel:
            text, blocks = slack_ui.oncall_alert(user_id, ticket, permalink)
            _try(client.chat_postMessage, channel=s.oncall_channel, text=text, blocks=blocks)
        channel, question_ts = _question(body)
        react(client, channel, question_ts, URGENT_EMOJI if urgent else TICKET_EMOJI)
        respond(replace_original=True, text="Ticket opened",
                blocks=slack_ui.ticket_blocks(_original_blocks(body), ticket, urgent, s))

    @app.action("helpful_no")
    def on_not_resolved(ack, body, client, respond):
        ack()
        _open_ticket(body, client, respond, urgent=False)

    @app.action("escalate_urgent")
    def on_urgent(ack, body, client, respond):
        ack()
        _open_ticket(body, client, respond, urgent=True)

    @app.action(re.compile(r"^open_"))
    def on_link_button(ack):
        ack()  # link buttons open a URL in the browser; Slack still expects an ack

    # ---- App Home -----------------------------------------------------------------------
    @app.event("app_home_opened")
    def on_home(event, client):
        if event.get("tab") != "home":
            return
        user = event["user"]
        is_admin = not s.admin_user_ids or user in s.admin_user_ids
        stats = service.analytics.summary() if is_admin else None
        client.views_publish(user_id=user, view=slack_ui.home_view(s, stats, len(service.kb), kb_source()))
