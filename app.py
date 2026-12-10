"""Entry point: python app.py

Runs the IT helpdesk bot over Slack Socket Mode (no public URL needed).
"""
from __future__ import annotations

import logging
import sys
import threading

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from helpdesk.analytics import Analytics
from helpdesk.config import settings
from helpdesk.confluence import ConfluenceClient
from helpdesk.handlers import register
from helpdesk.jira import JiraClient
from helpdesk.knowledge import KnowledgeBase, load_local
from helpdesk.llm import Answerer
from helpdesk.service import HelpdeskService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("helpdesk")

REFRESH_SECONDS = 3600
_kb_source = "local Markdown"


def load_kb() -> KnowledgeBase:
    """Confluence when configured; the bundled Markdown articles otherwise (or if Confluence fails)."""
    global _kb_source
    if settings.confluence_enabled:
        try:
            client = ConfluenceClient(settings.confluence_base_url, settings.atlassian_email, settings.atlassian_api_token)
            articles = client.load_space(settings.confluence_space_key)
            if articles:
                _kb_source = f"Confluence space {settings.confluence_space_key}"
                return KnowledgeBase(articles)
            log.warning("Confluence space is empty; using local articles")
        except Exception:
            log.exception("Confluence load failed; using local articles")
    _kb_source = "local Markdown"
    return KnowledgeBase(load_local(settings.kb_dir))


def refresh_loop(service: HelpdeskService, stop: threading.Event) -> None:
    while not stop.wait(REFRESH_SECONDS):
        service.kb = load_kb()
        log.info("Knowledge base refreshed: %d articles from %s", len(service.kb), _kb_source)


def main() -> None:
    missing = [n for n, v in {"SLACK_BOT_TOKEN": settings.slack_bot_token, "SLACK_APP_TOKEN": settings.slack_app_token}.items() if not v]
    if missing:
        sys.exit(f"Missing {', '.join(missing)}. Copy .env.example to .env and fill it in (see README).")

    kb = load_kb()
    log.info("Knowledge base: %d articles, %d sections from %s", len(kb), len(kb.passages), _kb_source)

    jira = None
    if settings.jira_enabled:
        jira = JiraClient(settings.jira_base_url, settings.atlassian_email, settings.atlassian_api_token,
                          settings.jira_project_key, settings.jira_issue_type)
        log.info("Jira tickets go to project %s", settings.jira_project_key)
    else:
        log.warning("Jira not configured: 'open a ticket' will show the Service Desk number instead")

    service = HelpdeskService(
        settings, kb,
        Answerer(settings.org_name, settings.claude_model, settings.claude_effort),
        Analytics(settings.db_path), jira,
    )
    app = App(token=settings.slack_bot_token)
    register(app, service, kb_source=lambda: _kb_source)

    stop = threading.Event()
    threading.Thread(target=refresh_loop, args=(service, stop), daemon=True).start()
    log.info("IT helpdesk bot is running (Ctrl+C to stop)")
    try:
        SocketModeHandler(app, settings.slack_app_token).start()
    finally:
        stop.set()


if __name__ == "__main__":
    main()
