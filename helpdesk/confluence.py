"""Load IT articles from a Confluence Cloud space (REST API v2)."""
from __future__ import annotations

import logging
from html.parser import HTMLParser

import requests

from .knowledge import Article

log = logging.getLogger(__name__)


class _StorageToText(HTMLParser):
    """Convert Confluence storage format (XHTML) to the Markdown-ish text the index expects:
    headings become '## ' lines so articles split into sections the same way local files do."""

    BLOCK = {"p", "div", "br", "tr", "table", "ul", "ol", "blockquote", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._ol_counter: list[int] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"h1", "h2", "h3", "h4"}:
            self.parts.append("\n## ")
        elif tag == "ol":
            self._ol_counter.append(0)
        elif tag == "ul":
            self._ol_counter.append(-1)
        elif tag == "li":
            if self._ol_counter and self._ol_counter[-1] >= 0:
                self._ol_counter[-1] += 1
                self.parts.append(f"\n{self._ol_counter[-1]}. ")
            else:
                self.parts.append("\n- ")
        elif tag in self.BLOCK:
            self.parts.append("\n")
        elif tag == "td":
            self.parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"h1", "h2", "h3", "h4"} or tag in self.BLOCK:
            self.parts.append("\n")
        if tag in {"ol", "ul"} and self._ol_counter:
            self._ol_counter.pop()

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def text(self) -> str:
        lines = [" ".join(line.split()) for line in "".join(self.parts).splitlines()]
        out: list[str] = []
        for line in lines:
            if line or (out and out[-1]):
                out.append(line)
        return "\n".join(out).strip()


def storage_to_text(html: str) -> str:
    parser = _StorageToText()
    parser.feed(html)
    return parser.text()


class ConfluenceClient:
    def __init__(self, base_url: str, email: str, api_token: str, timeout: float = 20.0):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.auth = (email, api_token)
        self.session.headers["Accept"] = "application/json"
        self.timeout = timeout

    def _get(self, path_or_url: str, **params: object) -> dict:
        url = path_or_url if path_or_url.startswith("http") else f"{self.base_url}{path_or_url}"
        resp = self.session.get(url, params=params or None, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def space(self, space_key: str) -> dict:
        data = self._get("/wiki/api/v2/spaces", keys=space_key)
        if not data.get("results"):
            raise LookupError(f"Confluence space '{space_key}' not found or not visible to this token")
        return data["results"][0]

    def space_id(self, space_key: str) -> str:
        return self.space(space_key)["id"]

    def load_space(self, space_key: str) -> list[Article]:
        space = self.space(space_key)
        sid, homepage = space["id"], str(space.get("homepageId") or "")
        articles: list[Article] = []
        next_url: str | None = f"/wiki/api/v2/spaces/{sid}/pages"
        params: dict[str, object] = {"body-format": "storage", "limit": 100, "status": "current"}
        while next_url:
            data = self._get(next_url, **params)
            params = {}  # the 'next' link already carries the cursor and filters
            for page in data.get("results", []):
                if str(page["id"]) == homepage:
                    continue  # the space home page is navigation, not an article
                body = storage_to_text(page.get("body", {}).get("storage", {}).get("value", ""))
                if not body:
                    continue  # skip empty parent/overview pages
                articles.append(
                    Article(
                        id=str(page["id"]),
                        title=page["title"],
                        url=f"{self.base_url}/wiki{page.get('_links', {}).get('webui', '')}",
                        body=body,
                        category="confluence",
                    )
                )
            nxt = data.get("_links", {}).get("next")
            next_url = f"{self.base_url}{nxt}" if nxt else None
        log.info("Loaded %d Confluence pages from space %s", len(articles), space_key)
        return articles
