from helpdesk.jira import Ticket
from helpdesk.llm import Answer
from helpdesk.router import Intent
from helpdesk.service import HelpdeskService
from helpdesk.slack_ui import FEEDBACK_BLOCK_ID, render_reply, ticket_blocks


class SpyAnswerer:
    def __init__(self):
        self.questions = []

    def answer(self, question, passages):
        self.questions.append(question)
        return Answer(text="Do the thing.", confidence="high", sources=passages[:1])


class FakeJira:
    def __init__(self):
        self.created = []

    def create_ticket(self, **kw):
        self.created.append(kw)
        return Ticket(key="ITHELP-7", url="https://x.atlassian.net/browse/ITHELP-7")


def make(kb, settings, analytics, jira=None):
    spy = SpyAnswerer()
    return HelpdeskService(settings, kb, spy, analytics, jira), spy


def test_phi_never_reaches_the_model(kb, settings, analytics):
    svc, spy = make(kb, settings, analytics)
    reply = svc.handle("MRN 1234567 won't load", "U1")
    assert reply.kind == "phi_blocked" and reply.ephemeral
    assert spy.questions == []
    assert analytics.summary()["phi_blocked"] == 1


def test_password_is_answered_without_the_model(kb, settings, analytics):
    svc, spy = make(kb, settings, analytics)
    reply = svc.handle("I forgot my password", "U1")
    assert reply.kind == "quick" and reply.intent is Intent.PASSWORD
    assert spy.questions == []
    _, blocks = render_reply(reply, settings)
    urls = [e.get("url") for b in blocks if b["type"] == "actions" for e in b["elements"]]
    assert settings.password_reset_url in urls


def test_clinical_question_declined(kb, settings, analytics):
    svc, spy = make(kb, settings, analytics)
    assert svc.handle("max dose of acetaminophen", "U1").kind == "clinical"
    assert spy.questions == []


def test_question_goes_to_model_with_feedback_buttons(kb, settings, analytics):
    svc, spy = make(kb, settings, analytics)
    reply = svc.handle("label printer prints blank", "U1")
    assert reply.kind == "answer" and spy.questions == ["label printer prints blank"]
    _, blocks = render_reply(reply, settings)
    fb = [b for b in blocks if b.get("block_id") == FEEDBACK_BLOCK_ID][0]
    assert [e["action_id"] for e in fb["elements"]] == ["helpful_yes", "helpful_no", "escalate_urgent"]
    assert all(e["value"] == reply.interaction_id for e in fb["elements"])


def test_urgent_puts_escalation_first(kb, settings, analytics):
    svc, _ = make(kb, settings, analytics)
    reply = svc.handle("Epic won't open and the patient is waiting", "U1")
    assert reply.urgent
    _, blocks = render_reply(reply, settings)
    fb = [b for b in blocks if b.get("block_id") == FEEDBACK_BLOCK_ID][0]
    assert fb["elements"][0]["action_id"] == "escalate_urgent"


def test_ticket_includes_question_and_marks_outcome(kb, settings, analytics):
    jira = FakeJira()
    svc, _ = make(kb, settings, analytics, jira)
    reply = svc.handle("badge reader is dead at nurse station 3", "U1")
    ticket = svc.open_ticket(reply.interaction_id, "Dr. Test", urgent=True, slack_link="https://slack/x")
    assert ticket.key == "ITHELP-7"
    sent = jira.created[0]
    assert sent["question"] == "badge reader is dead at nurse station 3"
    assert sent["urgent"] and sent["bot_answer"] == "Do the thing."
    stats = analytics.summary()
    assert stats["tickets"] == 1 and stats["deflection_pct"] == 0
    blocks = ticket_blocks([{"type": "section"}, {"block_id": FEEDBACK_BLOCK_ID}], ticket, True, settings)
    assert all(b.get("block_id") != FEEDBACK_BLOCK_ID for b in blocks)
    assert "ITHELP-7" in blocks[-1]["text"]["text"]


def test_resolved_counts_as_deflected(kb, settings, analytics):
    svc, _ = make(kb, settings, analytics)
    r = svc.handle("citrix won't open from home", "U1")
    svc.mark_resolved(r.interaction_id)
    s = analytics.summary()
    assert s["resolved"] == 1 and s["deflection_pct"] == 100
    assert s["top_topics"][0][0].startswith("VPN")


def test_ticket_without_jira_returns_none(kb, settings, analytics):
    svc, _ = make(kb, settings, analytics, jira=None)
    r = svc.handle("printer jammed", "U1")
    assert svc.open_ticket(r.interaction_id, "x") is None


# ---- auto mode: plain channel messages without an @mention -------------------------------
import pytest  # noqa: E402


@pytest.mark.parametrize("chatter", [
    "thanks for the help everyone",
    "lunch is here in the break room",
    "the staff meeting moved to 3pm",
    "ok",
    "hi",
    "symptoms of sepsis in elderly patients",
])
def test_auto_mode_stays_silent_on_chatter(kb, settings, analytics, chatter):
    svc, spy = make(kb, settings, analytics)
    assert svc.handle(chatter, "U1", auto=True) is None
    assert spy.questions == []  # no AI call spent on chatter
    assert analytics.summary()["total"] == 0


@pytest.mark.parametrize("question,kind", [
    ("I forgot my password again", "quick"),
    ("Epic says my session is already in use", "answer"),
    ("my badge does not work on the reader", "answer"),
])
def test_auto_mode_answers_it_questions(kb, settings, analytics, question, kind):
    svc, _ = make(kb, settings, analytics)
    assert svc.handle(question, "U1", auto=True).kind == kind


def test_auto_mode_still_warns_about_phi(kb, settings, analytics):
    svc, _ = make(kb, settings, analytics)
    assert svc.handle("MRN 1234567 chart won't open", "U1", auto=True).kind == "phi_blocked"


def test_auto_mode_silent_when_model_finds_nothing(kb, settings, analytics):
    class NothingAnswerer:
        def answer(self, q, p):
            return Answer(text="Not in the docs.", confidence="none")
    svc = HelpdeskService(settings, kb, NothingAnswerer(), analytics)
    assert svc.handle("great job on the audit team", "U1", auto=True) is None
    assert svc.handle("great job on the audit team", "U1").kind == "answer"  # direct asks still get a reply


def test_auto_mode_replies_when_docs_miss_but_user_needs_help(kb, settings, analytics):
    class GapAnswerer:
        def answer(self, q, p):
            return Answer(text="Our articles don't cover this; flagging for IT.", confidence="none", needs_human=True)
    svc = HelpdeskService(settings, kb, GapAnswerer(), analytics)
    assert svc.handle("Hi, I can't sign in to telehealth", "U1", auto=True).kind == "answer"


class GapAnswer:
    """Model says: not in the docs, but this person needs IT."""
    def answer(self, q, p):
        return Answer(text="Our articles don't cover this.", confidence="none", needs_human=True)


def test_uncovered_request_is_flagged_for_an_automatic_ticket(kb, settings, analytics):
    jira = FakeJira()
    svc = HelpdeskService(settings, kb, GapAnswer(), analytics, jira)
    reply = svc.handle("The fax server in radiology keeps rejecting outbound faxes", "U1")
    assert reply.kind == "no_docs"
    ticket = svc.open_ticket(reply.interaction_id, "Dr. Lee", urgent=reply.urgent)
    assert ticket.key == "ITHELP-7"
    assert "fax server" in jira.created[0]["question"]


def test_uncovered_request_without_jira_falls_back_to_buttons(kb, settings, analytics):
    svc = HelpdeskService(settings, kb, GapAnswer(), analytics, None)
    assert svc.handle("The fax server in radiology keeps rejecting outbound faxes", "U1").kind == "answer"


def test_chatter_never_gets_a_ticket(kb, settings, analytics):
    class Chatter:
        def answer(self, q, p):
            return Answer(text="Not IT.", confidence="none", needs_human=False)
    svc = HelpdeskService(settings, kb, Chatter(), analytics, FakeJira())
    assert svc.handle("thanks so much for the printer help earlier", "U1").kind == "answer"
    assert svc.handle("great job on the audit team everyone", "U1", auto=True) is None


def test_no_docs_ticket_message(settings):
    from helpdesk.slack_ui import no_docs_ticket
    fallback, blocks = no_docs_ticket(Ticket(key="ITS-12", url="https://x/browse/ITS-12"), False, settings)
    text = blocks[0]["text"]["text"]
    assert "couldn't find a guide" in text and "ITS-12" in text and "follow up directly in the ticket" in text


def test_channel_message_with_weak_match_but_it_wording_gets_a_ticket(kb, settings, analytics):
    svc = HelpdeskService(settings, kb, GapAnswer(), analytics, FakeJira())
    assert svc.handle("Outlook keeps crashing when I open attachments", "U1", auto=True).kind == "no_docs"
    assert svc.handle("anyone know if the parking garage is open late tonight?", "U1", auto=True) is None
