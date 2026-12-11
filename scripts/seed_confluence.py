"""Publish the sample articles in kb/ to a Confluence space, so the bot reads them from Confluence.

    python scripts/seed_confluence.py            # uses CONFLUENCE_* settings from .env
    python scripts/seed_confluence.py --update   # also push edits to pages that already exist
Creates the space if it does not exist, a page per category under the space home page, and
files each article under its category (from its "category:" line), with labels. Pages whose
title already exists are moved under their category and keep their text, or with --update are
replaced by the local version as a new page version. The home page lists the categories.
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpdesk.config import settings  # noqa: E402
from helpdesk.knowledge import load_local  # noqa: E402


def md_to_storage(md: str) -> str:
    """Tiny Markdown subset -> Confluence storage XHTML (headings, lists, paragraphs, links)."""
    out, list_tag = [], None

    def inline(t: str) -> str:
        t = html.escape(t)
        return re.sub(r"(https?://[^\s<]+)", r'<a href="\1">\1</a>', t)

    def close_list():
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = None

    for line in md.splitlines():
        if line.startswith("## "):
            close_list(); out.append(f"<h2>{inline(line[3:])}</h2>")
        elif m := re.match(r"^\d+\.\s+(.*)", line):
            if list_tag != "ol":
                close_list(); out.append("<ol>"); list_tag = "ol"
            out.append(f"<li>{inline(m.group(1))}</li>")
        elif line.startswith("- "):
            if list_tag != "ul":
                close_list(); out.append("<ul>"); list_tag = "ul"
            out.append(f"<li>{inline(line[2:])}</li>")
        elif line.strip():
            close_list(); out.append(f"<p>{inline(line)}</p>")
        else:
            close_list()
    close_list()
    return "".join(out)


# Category pages, in the order they appear in the space. Each article's "category:" picks its parent.
CATEGORIES = [
    ("hiring", "Hiring and new positions", "IT setup for new hires, equipment by role, contractors and students, new providers, interviews"),
    ("onboarding", "Onboarding new staff", "First day sign-in, first-week checklist, Epic training, badges, phone apps, Slack and Teams, remote staff"),
    ("offboarding", "Offboarding, leave and role changes", "Departures, returning equipment, mailbox and files, leave of absence, transfers, name changes"),
    ("accounts", "Accounts, passwords and access", "Password reset and rules, MFA, badge tap-in, shared drives, disabled accounts"),
    ("clinical", "Clinical applications", "Epic sign-in and downtime, Epic printing, PACS images, EPCS, dictation, telehealth"),
    ("devices", "Computers, printers and devices", "Slow computers, WOWs, barcode scanners, docks and monitors, printers, scanning"),
    ("network", "Network, Wi-Fi and remote access", "Staff and guest Wi-Fi, no network, VPN and Citrix"),
    ("email", "Email, calendar and Teams", "Outlook problems, shared mailboxes and calendars, distribution lists, Teams meetings"),
    ("phones", "Phones, Vocera and Secure Chat", "Vocera badges, desk phones and voicemail, Epic Secure Chat"),
    ("security", "Security and privacy", "Patient information in chat, phishing, lost devices, secure email, USB drives"),
    ("howto", "How-to guides", "Install software, map drives, out-of-office, clear the browser cache, screenshots"),
    ("support", "Getting IT help", "Contacts and hours, opening a ticket, the IT status page"),
]
CHILDREN_MACRO = '<ac:structured-macro ac:name="children" ac:schema-version="2" />'


def home_page_body() -> str:
    rows = "".join(
        f'<li><ac:link><ri:page ri:content-title="{html.escape(title)}" /></ac:link>: {html.escape(desc)}</li>'
        for _, title, desc in CATEGORIES
    )
    return (
        f"<p>How-to articles and fixes from {html.escape(settings.org_name)} IT. The IT Helpdesk bot in Slack "
        "answers from these pages, so keeping them current keeps its answers current.</p>"
        f"<h2>Browse by category</h2><ul>{rows}</ul>"
        f"<h2>Need help now?</h2><p>Ask in #it-help in Slack, or call the Service Desk at "
        f"{html.escape(settings.service_desk_phone)} (option 1 if it affects patient care).</p>"
    )


def main() -> None:
    base, key = settings.confluence_base_url, settings.confluence_space_key
    if not settings.confluence_enabled:
        sys.exit("Set CONFLUENCE_BASE_URL, CONFLUENCE_SPACE_KEY, ATLASSIAN_EMAIL and ATLASSIAN_API_TOKEN in .env")
    s = requests.Session()
    s.auth = (settings.atlassian_email, settings.atlassian_api_token)
    s.headers.update({"Accept": "application/json", "Content-Type": "application/json"})
    update = "--update" in sys.argv[1:]

    r = s.get(f"{base}/wiki/api/v2/spaces", params={"keys": key}); r.raise_for_status()
    if not r.json()["results"]:
        r = s.post(f"{base}/wiki/rest/api/space", json={"key": key, "name": f"{settings.org_name} IT Knowledge Base"})
        r.raise_for_status(); print(f"Created space {key}")
        r = s.get(f"{base}/wiki/api/v2/spaces", params={"keys": key}); r.raise_for_status()
    space = r.json()["results"][0]
    space_id, home_id = space["id"], str(space["homepageId"])

    existing: dict[str, dict] = {}
    url = f"{base}/wiki/api/v2/spaces/{space_id}/pages"
    params: dict | None = {"limit": 250}
    while url:
        r = s.get(url, params=params); r.raise_for_status(); params = None
        existing.update({p["title"]: p for p in r.json()["results"]})
        nxt = r.json().get("_links", {}).get("next")
        url = f"{base}{nxt}" if nxt else ""

    def create(title: str, body: str, parent: str) -> str:
        r = s.post(f"{base}/wiki/api/v2/pages", json={
            "spaceId": space_id, "status": "current", "title": title, "parentId": parent,
            "body": {"representation": "storage", "value": body},
        })
        r.raise_for_status()
        return str(r.json()["id"])

    def replace_body(page_id: str, title: str, body: str) -> bool:
        r = s.get(f"{base}/wiki/api/v2/pages/{page_id}", params={"body-format": "storage"}); r.raise_for_status()
        page = r.json()
        if page["body"]["storage"]["value"] == body:
            return False
        r = s.put(f"{base}/wiki/api/v2/pages/{page_id}", json={
            "id": page_id, "status": "current", "title": title,
            "body": {"representation": "storage", "value": body},
            "version": {"number": page["version"]["number"] + 1, "message": "Synced from kb/"},
        })
        r.raise_for_status()
        return True

    def move_under(page: dict, parent: str) -> None:
        if str(page.get("parentId")) != parent:
            r = s.put(f"{base}/wiki/rest/api/content/{page['id']}/move/append/{parent}"); r.raise_for_status()
            print(f"  moved  {page['title']}")

    def label(page_id: str, *names: str) -> None:
        r = s.post(f"{base}/wiki/rest/api/content/{page_id}/label",
                   json=[{"prefix": "global", "name": n} for n in names])
        r.raise_for_status()

    # Category pages under the space home page; their only content lists their articles.
    parents: dict[str, str] = {}
    for slug, title, _ in CATEGORIES:
        if title in existing:
            parents[slug] = str(existing[title]["id"])
            move_under(existing[title], home_id)
        else:
            parents[slug] = create(title, CHILDREN_MACRO, home_id)
            print(f"  added  category {title}")
        label(parents[slug], "category", slug)

    for a in load_local(settings.kb_dir):
        parent = parents.get(a.category, home_id)
        body = md_to_storage(a.body)
        if a.title in existing:
            page = existing[a.title]
            move_under(page, parent)
            if update and replace_body(str(page["id"]), a.title, body):
                print(f"  updated {a.title}")
            page_id = str(page["id"])
        else:
            page_id = create(a.title, body, parent)
            print(f"  added  {a.title}")
        label(page_id, a.category, "it-kb")

    home = existing.get(next((t for t, p in existing.items() if str(p["id"]) == home_id), ""), {})
    if home and replace_body(home_id, home["title"], home_page_body()):
        print("  updated home page")


if __name__ == "__main__":
    main()
