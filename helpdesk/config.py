"""Settings loaded from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    org_name: str = field(default_factory=lambda: _env("ORG_NAME", "Northside Health"))

    # Slack
    slack_bot_token: str = field(default_factory=lambda: _env("SLACK_BOT_TOKEN"))
    slack_app_token: str = field(default_factory=lambda: _env("SLACK_APP_TOKEN"))
    # Optional: a workspace admin's user token (scope chat:write), used only to delete messages
    # that contain patient data. Without it the bot can only ask the sender to delete them.
    slack_user_token: str = field(default_factory=lambda: _env("SLACK_USER_TOKEN"))
    oncall_channel: str = field(default_factory=lambda: _env("ONCALL_CHANNEL"))
    # Answer plain channel messages (no @mention) in channels the bot has been invited to.
    auto_answer: bool = field(default_factory=lambda: _env("AUTO_ANSWER", "on").lower() in {"on", "true", "1", "yes"})
    admin_user_ids: tuple[str, ...] = field(
        default_factory=lambda: tuple(u for u in _env("ADMIN_USER_IDS").split(",") if u)
    )

    # Claude
    claude_model: str = field(default_factory=lambda: _env("CLAUDE_MODEL", "claude-opus-5-5"))
    claude_effort: str = field(default_factory=lambda: _env("CLAUDE_EFFORT", "low"))

    # Knowledge sources
    kb_dir: Path = field(default_factory=lambda: Path(_env("KB_DIR", str(ROOT / "kb"))))
    confluence_base_url: str = field(default_factory=lambda: _env("CONFLUENCE_BASE_URL").rstrip("/"))
    confluence_space_key: str = field(default_factory=lambda: _env("CONFLUENCE_SPACE_KEY"))

    # Jira / Jira Service Management
    jira_base_url: str = field(default_factory=lambda: _env("JIRA_BASE_URL").rstrip("/"))
    jira_project_key: str = field(default_factory=lambda: _env("JIRA_PROJECT_KEY"))
    jira_issue_type: str = field(default_factory=lambda: _env("JIRA_ISSUE_TYPE", "Task"))
    atlassian_email: str = field(default_factory=lambda: _env("ATLASSIAN_EMAIL"))
    atlassian_api_token: str = field(default_factory=lambda: _env("ATLASSIAN_API_TOKEN"))

    # Self-service links shown on quick-action buttons
    password_reset_url: str = field(
        default_factory=lambda: _env("PASSWORD_RESET_URL", "https://passwordreset.example.org")
    )
    mfa_setup_url: str = field(
        default_factory=lambda: _env("MFA_SETUP_URL", "https://mysignins.example.org/security-info")
    )
    it_portal_url: str = field(default_factory=lambda: _env("IT_PORTAL_URL", "https://itportal.example.org"))
    service_desk_phone: str = field(default_factory=lambda: _env("SERVICE_DESK_PHONE", "555-0100"))

    db_path: Path = field(default_factory=lambda: Path(_env("DB_PATH", str(ROOT / "data" / "helpdesk.db"))))

    @property
    def confluence_enabled(self) -> bool:
        return bool(self.confluence_base_url and self.confluence_space_key and self.atlassian_api_token)

    @property
    def jira_enabled(self) -> bool:
        return bool(self.jira_base_url and self.jira_project_key and self.atlassian_api_token)


settings = Settings()
