"""Slack Block Kit layouts. Pure functions: data in, blocks out."""
from __future__ import annotations

from .config import Settings
from .jira import Ticket
from .knowledge import Passage
from .router import Intent
from .service import Reply

FEEDBACK_BLOCK_ID = "feedback"


def _section(text: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def _context(text: str) -> dict:
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": text}]}


def _link_button(text: str, url: str, action_id: str, style: str | None = None) -> dict:
    btn = {"type": "button", "text": {"type": "plain_text", "text": text, "emoji": True},
           "url": url, "action_id": action_id}
    if style:
        btn["style"] = style
    return btn


def _sources_line(sources: list[Passage]) -> str:
    seen: dict[str, str] = {}
    for p in sources:
        a = p.article
        seen.setdefault(a.title, f"<{a.url}|{a.title}>" if a.url else a.title)
    return "📄 Source: " + " · ".join(seen.values()) if seen else ""


def feedback_actions(iid: str, urgent: bool) -> dict:
    urgent_btn = {
        "type": "button", "action_id": "escalate_urgent", "value": iid, "style": "danger",
        "text": {"type": "plain_text", "text": "🚨 Blocking patient care", "emoji": True},
        "confirm": {
            "title": {"type": "plain_text", "text": "Page IT on-call?"},
            "text": {"type": "mrkdwn", "text": "This opens an urgent ticket and alerts the on-call engineer. Use it when you can't care for a patient."},
            "confirm": {"type": "plain_text", "text": "Yes, page on-call"},
            "deny": {"type": "plain_text", "text": "Cancel"},
        },
    }
    buttons = [
        {"type": "button", "action_id": "helpful_yes", "value": iid, "style": "primary",
         "text": {"type": "plain_text", "text": "✅ That fixed it", "emoji": True}},
        {"type": "button", "action_id": "helpful_no", "value": iid,
         "text": {"type": "plain_text", "text": "🎫 Still stuck, open a ticket", "emoji": True}},
        urgent_btn,
    ]
    if urgent:  # put the escalation first when the message sounds urgent
        buttons = [urgent_btn] + buttons[:2]
    return {"type": "actions", "block_id": FEEDBACK_BLOCK_ID, "elements": buttons}


def render_reply(reply: Reply, s: Settings) -> tuple[str, list[dict]]:
    """Returns (fallback_text, blocks)."""
    if reply.kind == "phi_blocked":
        text = (
            f"⚠️ *Please don't share patient information here.* Your message looks like it includes a {reply.text}. "
            "I didn't read or store it.\n"
            "Delete the message and ask again without patient details, for example: "
            "_\"The orders tab won't load for one patient in the ED.\"_\n"
            f"If it's urgent, call the Service Desk at *{s.service_desk_phone}*, option 1."
        )
        return "Please don't share patient information in Slack.", [_section(text)]

    if reply.kind == "greeting":
        return greeting(s)

    if reply.kind == "clinical":
        text = (
            "I'm the IT helpdesk bot, so I can't help with clinical or medication questions. "
            "Please use your usual clinical references or ask a colleague or pharmacy.\n"
            "If a *system* is getting in the way (Epic, printers, access), tell me what's happening."
        )
        return text, [_section(text)]

    if reply.kind == "quick":
        if reply.intent is Intent.PASSWORD:
            text = (
                "*Reset your password or unlock your account* (2 minutes, works 24/7):\n"
                "1. Open the self-service portal below.\n"
                "2. Enter your username and verify with Authenticator or a text code.\n"
                "3. Wait 5 minutes, then sign in again on every device, including your phone's mail app.\n"
                "_IT will never ask for your password in Slack._"
            )
            buttons = [_link_button("🔑 Reset password", s.password_reset_url, "open_reset", "primary")]
        else:
            text = (
                "*Set up MFA on a new phone:*\n"
                "• Still have the old phone? Add the new one from *Security info* below, approve a test sign-in, then remove the old one.\n"
                f"• Old phone lost or wiped? Call the Service Desk at *{s.service_desk_phone}* for a temporary access pass.\n"
                "• Approvals not arriving? Open Authenticator and pull down to refresh, or use the 6-digit code."
            )
            buttons = [_link_button("📱 Security info", s.mfa_setup_url, "open_mfa", "primary")]
        blocks = [_section(text), {"type": "actions", "elements": buttons}]
        if line := _sources_line(reply.sources):
            blocks.append(_context(line))
        blocks.append(feedback_actions(reply.interaction_id, reply.urgent))
        return text, blocks

    # AI answer from the knowledge base
    ans = reply.answer
    assert ans is not None
    blocks = [_section(ans.text)]
    notes = []
    if line := _sources_line(reply.sources):
        notes.append(line)
    if not ans.model_used and ans.confidence != "none":
        notes.append("⚡ AI assistant unavailable, showing the closest article")
    if notes:
        blocks.append(_context("   ".join(notes)))
    if ans.confidence == "none":
        blocks.append(_section("I can open a ticket so a person from IT follows up."))
    elif ans.needs_human:
        blocks.append(_context("This one usually needs IT staff. If the steps don't work, open a ticket below."))
    blocks.append(feedback_actions(reply.interaction_id, reply.urgent))
    return ans.text, blocks


def resolved_blocks(original_blocks: list[dict]) -> list[dict]:
    kept = [b for b in original_blocks if b.get("block_id") != FEEDBACK_BLOCK_ID]
    return kept + [_context("✅ Glad that worked! Marked as resolved.")]


def phi_removed(kinds: str, redacted: str, s: Settings) -> tuple[str, list[dict]]:
    """Private note after the bot deleted a message that contained patient information."""
    text = (
        f"🔒 *I removed your message because it looked like it included a {kinds}.* "
        "Patient information can't be shared in Slack, and nothing was sent to the AI or stored.\n"
        "Here it is without those details, so you can post it again:"
    )
    quoted = "\n".join("> " + line for line in redacted.splitlines()) or ">"
    blocks = [_section(text), _section(quoted),
              _context(f"Urgent? Call the Service Desk at {s.service_desk_phone}, option 1.")]
    return "I removed your message because it contained patient information.", blocks


def no_docs_ticket(ticket: Ticket, urgent: bool, s: Settings) -> tuple[str, list[dict]]:
    """Reply when the knowledge base has no guide and a ticket was opened automatically."""
    text = (f"I couldn't find a guide for this, so I've created a ticket for you: *<{ticket.url}|{ticket.key}>*.\n"
            "The IT team will follow up directly in the ticket.")
    if urgent:
        text += f"\nIf a patient is waiting, call the Service Desk at *{s.service_desk_phone}*, option 1."
    return f"I couldn't find a guide for this, so I've created ticket {ticket.key}.", [_section(text)]


def ticket_blocks(original_blocks: list[dict], ticket: Ticket | None, urgent: bool, s: Settings) -> list[dict]:
    kept = [b for b in original_blocks if b.get("block_id") != FEEDBACK_BLOCK_ID]
    if ticket:
        msg = f"🎫 Ticket <{ticket.url}|{ticket.key}> opened. IT will follow up with you here or by phone."
    else:
        msg = f"🎫 Ticket creation isn't connected in this demo. Please call the Service Desk at *{s.service_desk_phone}*."
    if urgent:
        msg = f"🚨 *Urgent:* on-call IT has been alerted. {msg}\nIf you don't hear back in 10 minutes, call *{s.service_desk_phone}*, option 1."
    return kept + [_section(msg)]


def oncall_alert(user_id: str, ticket: Ticket | None, permalink: str) -> tuple[str, list[dict]]:
    ref = f"<{ticket.url}|{ticket.key}>" if ticket else "(no ticket: Jira not configured)"
    text = f"🚨 Patient-care-impacting IT issue from <@{user_id}>. Ticket {ref}."
    if permalink:
        text += f" <{permalink}|Open conversation>"
    return text, [_section(text)]


def greeting(s: Settings) -> tuple[str, list[dict]]:
    text = (
        f"👋 Hi! I'm the {s.org_name} IT helpdesk bot. Ask me anything IT-related in plain words, for example:\n"
        "• _I forgot my password_\n• _Epic says my session is already in use_\n"
        "• _Label printer prints blank labels_\n• _How do I connect from home?_\n"
        "Please don't include patient details."
    )
    return text, [_section(text), quick_actions(s)]


def quick_actions(s: Settings) -> dict:
    return {
        "type": "actions",
        "elements": [
            _link_button("🔑 Reset password", s.password_reset_url, "open_reset", "primary"),
            _link_button("📱 MFA / new phone", s.mfa_setup_url, "open_mfa"),
            _link_button("🧾 IT portal", s.it_portal_url, "open_portal"),
        ],
    }


def home_view(s: Settings, stats: dict | None, kb_size: int, kb_source: str) -> dict:
    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": f"{s.org_name} IT Helpdesk", "emoji": True}},
        _section(
            "Message me here (*Messages* tab), mention me in a channel, or type `/ithelp your question`.\n"
            f"Urgent and affecting patient care? Call *{s.service_desk_phone}*, option 1."
        ),
        quick_actions(s),
        _context(f"🔒 Don't share patient information. Answers come from {kb_size} IT articles ({kb_source})."),
    ]
    if stats is not None:
        topics = "\n".join(f"• {t} ({c})" for t, c in stats["top_topics"]) or "_No questions yet_"
        blocks += [
            {"type": "divider"},
            {"type": "header", "text": {"type": "plain_text", "text": f"IT team dashboard · last {stats['days']} days"}},
            {"type": "section", "fields": [
                {"type": "mrkdwn", "text": f"*Questions*\n{stats['total']}"},
                {"type": "mrkdwn", "text": f"*Solved without a ticket*\n{stats['deflection_pct']}%"},
                {"type": "mrkdwn", "text": f"*Confirmed fixed*\n{stats['resolved']}"},
                {"type": "mrkdwn", "text": f"*Tickets opened*\n{stats['tickets']}"},
                {"type": "mrkdwn", "text": f"*Urgent (patient care)*\n{stats['urgent']}"},
                {"type": "mrkdwn", "text": f"*Blocked for patient info*\n{stats['phi_blocked']}"},
            ]},
            _section(f"*Top topics*\n{topics}"),
            _context("Only IT admins see this section. Question text is never stored."),
        ]
    return {"type": "home", "blocks": blocks}
