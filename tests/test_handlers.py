"""Slack handler wiring, with a fake Bolt app and a fake Slack client (no network)."""
from helpdesk import handlers
from helpdesk.llm import Answer
from helpdesk.service import HelpdeskService


class FakeApp:
    def __init__(self):
        self.fns = {}

    def _reg(self, kind, name):
        def deco(f):
            self.fns[(kind, str(name))] = f
            return f
        return deco

    def event(self, n): return self._reg("event", n)
    def command(self, n): return self._reg("command", n)
    def action(self, n): return self._reg("action", n)


class FakeClient:
    def __init__(self):
        self.ephemeral, self.posted, self.reactions, self.updated = [], [], [], []

    def users_info(self, user): return {"user": {"profile": {"real_name": "Dr. Test"}}}
    def chat_getPermalink(self, channel, message_ts): return {"permalink": "https://slack/x"}
    def reactions_add(self, **k): self.reactions.append((k["timestamp"], k["name"]))
    def reactions_remove(self, **k): pass
    def chat_update(self, **k): self.updated.append(k)

    def chat_postMessage(self, **k):
        self.posted.append(k)
        return {"ts": "9.9"}
    def chat_postEphemeral(self, **k): self.ephemeral.append(k)


class NeverCalled:
    def answer(self, q, p):
        raise AssertionError("PHI must never reach the model")


def on_message(kb, settings, analytics, answerer=None):
    app = FakeApp()
    svc = HelpdeskService(settings, kb, answerer or NeverCalled(), analytics)
    handlers.register(app, svc, kb_source=lambda: "test")
    return app.fns[("event", "message")]


PHI = "Here is the medical record acct #00412345 and the user's DOB is 05/20/1987 I need to find other matches"


def test_phi_warning_in_channel_is_visible_not_hidden_in_a_thread(kb, settings, analytics):
    client = FakeClient()
    on_message(kb, settings, analytics)({"channel": "C1", "user": "U1", "ts": "1.1", "text": PHI}, client, {"bot_user_id": "UB"})
    assert len(client.ephemeral) == 1 and not client.posted
    assert client.ephemeral[0]["user"] == "U1"
    assert client.ephemeral[0]["thread_ts"] is None  # shown in the channel, where the user is looking


def test_phi_in_a_thread_reply_is_warned_in_that_thread(kb, settings, analytics):
    client = FakeClient()
    event = {"channel": "C1", "user": "U1", "ts": "2.2", "thread_ts": "1.1", "text": PHI}
    on_message(kb, settings, analytics)(event, client, {"bot_user_id": "UB"})
    assert len(client.ephemeral) == 1 and client.ephemeral[0]["thread_ts"] == "1.1"


def test_ordinary_thread_replies_are_still_ignored(kb, settings, analytics):
    client = FakeClient()
    event = {"channel": "C1", "user": "U1", "ts": "2.2", "thread_ts": "1.1", "text": "my printer is offline again"}
    on_message(kb, settings, analytics)(event, client, {"bot_user_id": "UB"})
    assert not client.ephemeral and not client.posted


class FakeAdmin:
    deleted = []
    fail = False

    def __init__(self, token): pass

    def chat_delete(self, channel, ts):
        from slack_sdk.errors import SlackApiError
        if FakeAdmin.fail:
            raise SlackApiError("nope", {"error": "cant_delete_message"})
        FakeAdmin.deleted.append((channel, ts))


def admin_on_message(kb, settings, analytics, monkeypatch, fail=False):
    import dataclasses
    FakeAdmin.deleted, FakeAdmin.fail = [], fail
    monkeypatch.setattr(handlers, "WebClient", FakeAdmin)
    return on_message(kb, dataclasses.replace(settings, slack_user_token="xoxp-test"), analytics)


def test_phi_message_is_deleted_and_sender_gets_a_redacted_copy(kb, settings, analytics, monkeypatch):
    client = FakeClient()
    admin_on_message(kb, settings, analytics, monkeypatch)({"channel": "C1", "user": "U1", "ts": "1.1", "text": PHI}, client, {"bot_user_id": "UB"})
    assert FakeAdmin.deleted == [("C1", "1.1")]
    shown = " ".join(b["text"]["text"] for b in client.ephemeral[0]["blocks"] if b.get("text"))
    assert "I removed your message" in shown
    assert "00412345" not in shown and "05/20/1987" not in shown and "[removed]" in shown


def test_if_delete_fails_the_sender_is_asked_to_delete_it(kb, settings, analytics, monkeypatch):
    client = FakeClient()
    admin_on_message(kb, settings, analytics, monkeypatch, fail=True)({"channel": "C1", "user": "U1", "ts": "1.1", "text": PHI}, client, {"bot_user_id": "UB"})
    assert "Delete the message" in client.ephemeral[0]["blocks"][0]["text"]["text"]



class Helpful:
    def answer(self, q, p):
        return Answer(text="Restart the printer.", confidence="high", sources=p[:1])


def make_app(kb, settings, analytics, answerer, jira=None):
    app = FakeApp()
    svc = HelpdeskService(settings, kb, answerer, analytics, jira)
    handlers.register(app, svc, kb_source=lambda: "test")
    return app


def ask(app, client, text="The label printer on 3 West prints blank labels"):
    app.fns[("event", "message")]({"channel": "C1", "user": "U1", "ts": "1.1", "text": text}, client, {"bot_user_id": "UB"})


def button(app, action, client, iid, question_ts="1.1"):
    body = {"actions": [{"value": iid}], "user": {"id": "U1"},
            "container": {"channel_id": "C1", "message_ts": "9.9"},
            "message": {"thread_ts": question_ts, "blocks": []}}
    app.fns[("action", action)](ack=lambda: None, body=body, client=client, respond=lambda **k: None)


def test_that_fixed_it_button_adds_a_check_mark(kb, settings, analytics):
    app, client = make_app(kb, settings, analytics, Helpful()), FakeClient()
    button(app, "helpful_yes", client, "abc")
    assert ("1.1", "white_check_mark") in client.reactions


def test_ticket_buttons_add_ticket_or_urgent_reactions(kb, settings, analytics):
    from tests.test_service import FakeJira
    app, client = make_app(kb, settings, analytics, Helpful(), FakeJira()), FakeClient()
    button(app, "helpful_no", client, "a1")
    button(app, "escalate_urgent", client, "a2")
    assert ("1.1", "ticket") in client.reactions and ("1.1", "rotating_light") in client.reactions


def test_automatic_ticket_adds_ticket_reaction(kb, settings, analytics):
    from tests.test_service import FakeJira, GapAnswer
    app, client = make_app(kb, settings, analytics, GapAnswer(), FakeJira()), FakeClient()
    ask(app, client, "Outlook keeps crashing when I open attachments")
    assert ("1.1", "ticket") in client.reactions


def test_thats_good_reply_in_thread_resolves_the_question(kb, settings, analytics):
    app, client = make_app(kb, settings, analytics, Helpful()), FakeClient()
    ask(app, client)
    reply = {"channel": "C1", "user": "U1", "ts": "2.2", "thread_ts": "1.1", "text": "that worked, thanks!"}
    app.fns[("event", "message")](reply, client, {"bot_user_id": "UB"})
    assert ("1.1", "white_check_mark") in client.reactions
    assert client.updated and client.updated[0]["ts"] == "9.9"  # the answer's buttons become "resolved"


def test_still_broken_or_someone_else_does_not_resolve(kb, settings, analytics):
    app, client = make_app(kb, settings, analytics, Helpful()), FakeClient()
    ask(app, client)
    for user, text in [("U1", "thanks but it's still not working"), ("U2", "that worked for me too")]:
        app.fns[("event", "message")]({"channel": "C1", "user": user, "ts": "2.2", "thread_ts": "1.1", "text": text},
                                       client, {"bot_user_id": "UB"})
    assert ("1.1", "white_check_mark") not in client.reactions


def test_resolved_phrases():
    from helpdesk.router import looks_resolved
    for t in ["that worked, thanks!", "It works now", "all good now", "perfect", "thanks", "thank you so much", "that's good", "fixed it", "resolved"]:
        assert looks_resolved(t), t
    for t in ["still not working", "didn't work", "thanks but same error", "it worked yesterday but not today", "printer is offline"]:
        assert not looks_resolved(t), t
