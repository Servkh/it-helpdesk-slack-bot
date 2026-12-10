"""Publish the sample articles in kb/ to a Confluence space, so the bot reads them from Confluence.

    python scripts/seed_confluence.py            # uses CONFLUENCE_* settings from .env
    python scripts/seed_confluence.py --update   # also push edits to pages that already exist
Creates the space if it does not exist. Pages whose title already exists are skipped, or with
--update replaced by the local version as a new page version.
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


def main() -> None:
    base, key = settings.confluence_base_url, settings.confluence_space_key
    if not settings.confluence_enabled:
        sys.exit("Set CONFLUENCE_BASE_URL, CONFLUENCE_SPACE_KEY, ATLASSIAN_EMAIL and ATLASSIAN_API_TOKEN in .env")
    s = requests.Session()
    s.auth = (settings.atlassian_email, settings.atlassian_api_token)
    s.headers.update({"Accept": "application/json", "Content-Type": "application/json"})

    r = s.get(f"{base}/wiki/api/v2/spaces", params={"keys": key}); r.raise_for_status()
    if r.json()["results"]:
        space_id = r.json()["results"][0]["id"]
    else:
        r = s.post(f"{base}/wiki/rest/api/space", json={"key": key, "name": f"{settings.org_name} IT Knowledge Base"})
        r.raise_for_status(); space_id = str(r.json()["id"])
        print(f"Created space {key}")

    r = s.get(f"{base}/wiki/api/v2/spaces/{space_id}/pages", params={"limit": 250}); r.raise_for_status()
    existing = {p["title"]: p["id"] for p in r.json()["results"]}
    update = "--update" in sys.argv[1:]
    for a in load_local(settings.kb_dir):
        if a.title in existing and update:
            page_id = existing[a.title]
            r = s.get(f"{base}/wiki/api/v2/pages/{page_id}", params={"body-format": "storage"}); r.raise_for_status()
            page, body = r.json(), md_to_storage(a.body)
            if page["body"]["storage"]["value"] == body:
                print(f"  same   {a.title}"); continue
            r = s.put(f"{base}/wiki/api/v2/pages/{page_id}", json={
                "id": page_id, "status": "current", "title": a.title,
                "body": {"representation": "storage", "value": body},
                "version": {"number": page["version"]["number"] + 1, "message": "Synced from kb/"},
            })
            r.raise_for_status()
            print(f"  updated {a.title}"); continue
        if a.title in existing:
            print(f"  skip   {a.title}"); continue
        r = s.post(f"{base}/wiki/api/v2/pages", json={
            "spaceId": space_id, "status": "current", "title": a.title,
            "body": {"representation": "storage", "value": md_to_storage(a.body)},
        })
        r.raise_for_status()
        print(f"  added  {a.title}")


if __name__ == "__main__":
    main()
