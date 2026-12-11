"""The helpdesk's decision flow, independent of Slack so it can be unit-tested.

    message ─► PHI check ─► router ─► (password/MFA quick answer | clinical decline | KB search + Claude)
                                                                    │
                              ✅ resolved  ◄── user feedback ──►  ❌ / 🚨 Jira ticket (+ on-call alert)
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field

from . import phi
from .analytics import Analytics
from .config import Settings
from .jira import JiraClient, Ticket
from .knowledge import KnowledgeBase, Passage
from .llm import Answer, Answerer
from .router import Intent, looks_like_it_problem, route


log = logging.getLogger(__name__)


@dataclass
class Reply:
    kind: str  # phi_blocked | greeting | clinical | quick | answer | no_docs
    interaction_id: str
    text: str = ""
    answer: Answer | None = None
    urgent: bool = False
    intent: Intent = Intent.QUESTION
    ephemeral: bool = False
    sources: list[Passage] = field(default_factory=list)


@dataclass
class _Pending:
    question: str
    answer_text: str
    urgent: bool
    created: float


class _PendingStore:
    """Keeps the question in memory (never on disk) until the user gives feedback, so a ticket
    can include it. Entries expire after a day."""

    ttl = 24 * 3600

    def __init__(self) -> None:
        self._items: dict[str, _Pending] = {}
        self._lock = threading.Lock()

    def put(self, key: str, item: _Pending) -> None:
        with self._lock:
            now = time.time()
            self._items = {k: v for k, v in self._items.items() if now - v.created < self.ttl}
            self._items[key] = item

    def pop(self, key: str) -> _Pending | None:
        with self._lock:
            return self._items.pop(key, None)


class HelpdeskService:
    def __init__(self, settings: Settings, kb: KnowledgeBase, answerer: Answerer,
                 analytics: Analytics, jira: JiraClient | None = None):
        self.settings = settings
        self.kb = kb
        self.answerer = answerer
        self.analytics = analytics
        self.jira = jira
        self.pending = _PendingStore()

    # ---- incoming questions -------------------------------------------------------------
    # In channels the bot answers without being @mentioned, so it must stay quiet unless it has
    # something useful: a real question that clearly matches the knowledge base.
    AUTO_MIN_WORDS = 3
    # BM25 scores grow with the size of the knowledge base; 9.0 is tuned on the 61-article sample KB.
    AUTO_MIN_SCORE = 9.0

    def handle(self, text: str, user_id: str, auto: bool = False) -> Reply | None:
        """Answer a message. With auto=True (unprompted channel message) returns None when the
        bot should stay silent: small talk, clinical chatter, or nothing relevant in the docs."""
        iid = uuid.uuid4().hex[:12]
        text = text.strip()

        scan = phi.scan(text)
        if scan.found:
            self.analytics.record(iid, user_id, "phi", phi_blocked=True, outcome="phi_blocked")
            log.info("Blocked a message containing patient data (%s)", ", ".join(scan.kinds))
            return Reply(kind="phi_blocked", interaction_id=iid, ephemeral=True,
                         text=", ".join(scan.kinds))

        r = route(text)
        if auto and (r.intent in (Intent.GREETING, Intent.CLINICAL) or len(text.split()) < self.AUTO_MIN_WORDS):
            return None
        if r.intent is Intent.GREETING:
            return Reply(kind="greeting", interaction_id=iid, intent=r.intent)

        if r.intent is Intent.CLINICAL:
            self.analytics.record(iid, user_id, r.intent.value, outcome="declined")
            return Reply(kind="clinical", interaction_id=iid, intent=r.intent)

        if r.intent in (Intent.PASSWORD, Intent.MFA):
            # The most common requests: answer instantly with self-service buttons, no AI call.
            query = "reset forgotten password unlock account" if r.intent is Intent.PASSWORD else "mfa new phone authenticator"
            sources = self.kb.search(query, k=1)
            topic = sources[0].article.title if sources else r.intent.value
            self.analytics.record(iid, user_id, r.intent.value, topic=topic, confidence="high", urgent=r.urgent)
            self.pending.put(iid, _Pending(text, f"Self-service {r.intent.value} links", r.urgent, time.time()))
            return Reply(kind="quick", interaction_id=iid, intent=r.intent, urgent=r.urgent, sources=sources)

        passages = self.kb.search(text, k=4)
        weak_match = not passages or passages[0].score < self.AUTO_MIN_SCORE
        if auto and weak_match and not looks_like_it_problem(text):
            return None  # neither matches the docs nor sounds like IT trouble; don't spend an AI call on it
        # Ask the model even with no matching passages: it decides between chatter (stay quiet)
        # and a real request the docs don't cover (open a ticket).
        answer = self.answerer.answer(text, passages)
        # Unprompted channel message the docs don't cover: stay quiet if it's chatter, but if the
        # model says someone needs IT help ("can't sign in to telehealth"), reply and offer a ticket.
        if auto and answer.confidence == "none" and not answer.needs_human:
            return None
        topic = (answer.sources or passages or [None])[0]
        self.analytics.record(
            iid, user_id, r.intent.value,
            topic=topic.article.title if topic else "unknown",
            confidence=answer.confidence, urgent=r.urgent or answer.needs_human,
        )
        self.pending.put(iid, _Pending(text, answer.text, r.urgent, time.time()))
        # Not in the knowledge base but a real request for IT help: the handler opens a ticket
        # right away instead of asking the user to click a button.
        kind = "no_docs" if (answer.confidence == "none" and answer.needs_human and self.jira) else "answer"
        return Reply(kind=kind, interaction_id=iid, answer=answer, urgent=r.urgent,
                     intent=r.intent, sources=answer.sources)

    # ---- feedback buttons ---------------------------------------------------------------
    def mark_resolved(self, iid: str) -> None:
        self.pending.pop(iid)
        self.analytics.set_outcome(iid, "resolved")

    def open_ticket(self, iid: str, reporter_name: str, *, urgent: bool = False,
                    slack_link: str = "") -> Ticket | None:
        """Returns the ticket, or None when Jira isn't configured."""
        item = self.pending.pop(iid)
        question = item.question if item else "(question expired from memory; see Slack thread)"
        urgent = urgent or bool(item and item.urgent)
        if not self.jira:
            self.analytics.set_outcome(iid, "ticket")
            return None
        summary = f"Slack: {question.splitlines()[0][:120]}"
        ticket = self.jira.create_ticket(
            summary=summary, reporter_name=reporter_name, question=question,
            bot_answer=item.answer_text if item else "", urgent=urgent, slack_link=slack_link,
        )
        self.analytics.set_outcome(iid, "ticket", ticket.key)
        return ticket
