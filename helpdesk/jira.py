"""Create IT tickets in Jira / Jira Service Management (REST API v3)."""
from __future__ import annotations

from dataclasses import dataclass

import requests


@dataclass(frozen=True)
class Ticket:
    key: str
    url: str


def _adf(paragraphs: list[str]) -> dict:
    """Atlassian Document Format body made of plain paragraphs."""
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paragraphs if p
        ],
    }


class JiraClient:
    def __init__(self, base_url: str, email: str, api_token: str, project_key: str,
                 issue_type: str = "Task", timeout: float = 20.0):
        self.base_url = base_url.rstrip("/")
        self.project_key = project_key
        self.issue_type = issue_type
        self.session = requests.Session()
        self.session.auth = (email, api_token)
        self.session.headers.update({"Accept": "application/json", "Content-Type": "application/json"})
        self.timeout = timeout

    def create_ticket(self, *, summary: str, reporter_name: str, question: str,
                      bot_answer: str = "", urgent: bool = False, slack_link: str = "") -> Ticket:
        labels = ["slack-helpdesk-bot"] + (["patient-care-impact"] if urgent else [])
        description = [
            f"Reported in Slack by {reporter_name}.",
            "URGENT: the user says this is blocking patient care." if urgent else "",
            f"Question: {question}",
            f"Bot's suggested answer (did not resolve it): {bot_answer}" if bot_answer else "",
            f"Slack conversation: {slack_link}" if slack_link else "",
        ]
        payload = {
            "fields": {
                "project": {"key": self.project_key},
                "issuetype": {"name": self.issue_type},
                "summary": (("[URGENT] " if urgent else "") + summary)[:250],
                "description": _adf(description),
                "labels": labels,
            }
        }
        resp = self.session.post(f"{self.base_url}/rest/api/3/issue", json=payload, timeout=self.timeout)
        if resp.status_code >= 400:
            raise RuntimeError(f"Jira returned {resp.status_code}: {resp.text[:300]}")
        key = resp.json()["key"]
        return Ticket(key=key, url=f"{self.base_url}/browse/{key}")
