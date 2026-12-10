"""Answer a question from knowledge-base passages with Claude.

The model only sees the retrieved passages and must cite them. Structured output gives the bot
a machine-readable verdict (confidence, whether a human is needed) alongside the answer text.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

import anthropic

from .knowledge import Passage

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the IT helpdesk assistant for {org}, a healthcare organization. \
You answer staff questions in Slack. Most users are physicians, nurses and clinic staff between \
patients, often on a phone, so they need the fix fast.

Answer only from the numbered knowledge-base passages in the user message. If the passages do \
not cover the question, say so plainly in one sentence and set confidence to "none"; do not \
guess, and do not invent URLs, phone numbers or menu names.

How to write the answer:
- Lead with the fix. Use at most 5 short numbered steps; no preamble, no restating the question.
- Use Slack mrkdwn: *bold* for buttons and menu names, plain URLs. No headings or tables.
- Keep it under 120 words.
- Never ask for or accept a password, MFA code or patient details.

You help with IT only. If asked for clinical, medication or diagnostic advice, decline in one \
sentence and point to the clinical resources the user normally uses.

Set needs_human to true when the fix requires IT staff (hardware swap, access approval, \
identity verification, an outage), the user is blocked from caring for a patient, or the user \
describes a real IT problem or request that the passages don't cover. Set it to false for \
thanks, small talk and messages that aren't asking IT for anything."""

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "description": "Slack mrkdwn answer for the user"},
        "confidence": {"type": "string", "enum": ["high", "low", "none"]},
        "sources": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "Numbers of the passages the answer relies on",
        },
        "needs_human": {"type": "boolean"},
    },
    "required": ["answer", "confidence", "sources", "needs_human"],
    "additionalProperties": False,
}


@dataclass
class Answer:
    text: str
    confidence: str  # high | low | none
    sources: list[Passage] = field(default_factory=list)
    needs_human: bool = False
    model_used: bool = True


def build_user_message(question: str, passages: list[Passage]) -> str:
    blocks = [
        f'<passage n="{i}" title="{p.label}">\n{p.text}\n</passage>' for i, p in enumerate(passages, 1)
    ]
    kb = "\n\n".join(blocks) if blocks else "(no matching passages)"
    return f"<knowledge_base>\n{kb}\n</knowledge_base>\n\n<question>\n{question}\n</question>"


def fallback_answer(passages: list[Passage]) -> Answer:
    """Used when the AI call fails: show the best-matching article so the user is not left empty-handed."""
    if not passages:
        return Answer(text="I couldn't find this in the IT knowledge base.", confidence="none", model_used=False)
    top = passages[0]
    snippet = top.text if len(top.text) < 600 else top.text[:600].rsplit("\n", 1)[0] + "\n…"
    return Answer(
        text=f"Here's the closest article I found:\n*{top.label}*\n{snippet}",
        confidence="low",
        sources=[top],
        model_used=False,
    )


class Answerer:
    def __init__(self, org_name: str, model: str = "claude-opus-5-5", effort: str = "low",
                 client: anthropic.Anthropic | None = None):
        self.client = client or anthropic.Anthropic()
        self.model = model
        self.effort = effort
        self.system = SYSTEM_PROMPT.format(org=org_name)

    def answer(self, question: str, passages: list[Passage]) -> Answer:
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=4000,
                system=self.system,
                messages=[{"role": "user", "content": build_user_message(question, passages)}],
                output_config={
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": ANSWER_SCHEMA},
                },
                # If a safety classifier declines, the API retries on a fallback model in the same call.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIConnectionError:
            log.exception("Claude API unreachable")
            return fallback_answer(passages)
        except anthropic.RateLimitError:
            log.warning("Claude API rate limited after retries")
            return fallback_answer(passages)
        except anthropic.APIStatusError as e:
            log.error("Claude API error %s: %s", e.status_code, e.message)
            return fallback_answer(passages)

        if response.stop_reason in ("refusal", "max_tokens"):
            log.warning("Claude stopped with %s (request %s)", response.stop_reason, response._request_id)
            return fallback_answer(passages)

        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            log.error("Unparseable model output (request %s)", response._request_id)
            return fallback_answer(passages)

        cited = [passages[n - 1] for n in data.get("sources", []) if 1 <= n <= len(passages)]
        return Answer(
            text=data["answer"].strip(),
            confidence=data["confidence"],
            sources=cited,
            needs_human=bool(data["needs_human"]),
        )
