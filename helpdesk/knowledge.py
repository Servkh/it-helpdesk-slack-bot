"""Knowledge base: load articles (local Markdown or Confluence), split them into
sections, and rank sections for a question with BM25.

BM25 keeps the demo dependency-free and fast. For a large wiki, swap `KnowledgeBase.search`
for a vector index; the rest of the bot only depends on `search()` returning `Passage`s.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

STOPWORDS = frozenset(
    """a an and are as at be but by can do does for from how i if in into is it its me my
    no not of on or our so that the their then there these this to was we what when where
    which who why will with you your i'm im cant can't dont don't won't get got have has
    hi hello hey thanks thank thx everyone anyone someone guys all just please know lol today
    tomorrow tonight yesterday here very really much""".split()
)

# Words clinicians use that don't appear in the docs' wording.
SYNONYMS = {
    "forgot": ["reset", "password"],
    "forgotten": ["reset", "password"],
    "locked": ["unlock", "locked"],
    "lockout": ["unlock", "locked"],
    "2fa": ["mfa", "authenticator"],
    "otp": ["mfa", "authenticator", "code"],
    "authenticator": ["mfa", "authenticator"],
    "ehr": ["epic"],
    "emr": ["epic"],
    "chart": ["epic"],
    "charting": ["epic"],
    "badge": ["badge", "tap"],
    "imprivata": ["badge", "tap"],
    "mic": ["microphone"],
    "dragon": ["dragon", "dictation"],
    "dictate": ["dictation"],
    "label": ["label", "printer"],
    "labels": ["label", "printer"],
    "wristband": ["label", "printer"],
    "home": ["remote", "vpn"],
    "remote": ["remote", "vpn", "citrix"],
    "telehealth": ["video", "visit"],
    "video": ["video", "visit"],
    "zoom": ["video", "visit"],
    "access": ["access", "request"],
    "permission": ["access", "request"],
    "oncall": ["call", "after", "hours"],
    "internet": ["network", "wifi"],
    "hire": ["new", "hire"],
    "hiring": ["new", "hire"],
    "onboard": ["new", "first", "day"],
    "onboarding": ["new", "first", "day"],
    "starting": ["new", "hire", "start"],
    "leaving": ["separation", "last", "day"],
    "quit": ["separation", "last", "day"],
    "resign": ["separation", "last", "day"],
    "resigned": ["separation", "last", "day"],
    "terminated": ["separation", "termination"],
    "fired": ["separation", "termination"],
    "offboarding": ["separation", "last", "day"],
    "ooo": ["automatic", "replies", "office"],
    "vacation": ["automatic", "replies", "leave"],
    "spam": ["phishing", "suspicious"],
    "weird": ["phishing", "suspicious"],
    "strange": ["phishing", "suspicious"],
    "sketchy": ["phishing", "suspicious"],
    "fake": ["phishing", "suspicious"],
    "suspicious": ["phishing", "suspicious"],
    "scam": ["phishing", "suspicious"],
    "xray": ["images", "pacs"],
    "imaging": ["images", "pacs"],
    "stolen": ["lost", "stolen"],
    "install": ["install", "software"],
}


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower().replace("wi-fi", "wifi"))
    out: list[str] = []
    for w in words:
        if w in STOPWORDS or len(w) < 2:
            continue
        out.append(_stem(w))
        out.extend(_stem(s) for s in SYNONYMS.get(w, []))
    return out


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


@dataclass(frozen=True)
class Article:
    id: str
    title: str
    url: str
    body: str
    category: str = "general"


@dataclass(frozen=True)
class Passage:
    article: Article
    heading: str
    text: str
    score: float = 0.0

    @property
    def label(self) -> str:
        return f"{self.article.title} › {self.heading}" if self.heading else self.article.title


def split_sections(article: Article) -> list[Passage]:
    """Split an article on '## ' headings; the intro (before any heading) is its own section."""
    passages: list[Passage] = []
    heading = ""
    buf: list[str] = []

    def flush() -> None:
        text = "\n".join(buf).strip()
        if text:
            passages.append(Passage(article=article, heading=heading, text=text))

    for line in article.body.splitlines():
        if line.startswith("## "):
            flush()
            heading, buf = line[3:].strip(), []
        else:
            buf.append(line)
    flush()
    return passages


def parse_markdown_file(path: Path) -> Article:
    raw = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    body = raw
    if raw.startswith("---"):
        _, front, body = raw.split("---", 2)
        for line in front.strip().splitlines():
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
    return Article(
        id=path.stem,
        title=meta.get("title", path.stem.replace("-", " ").title()),
        url=meta.get("url", ""),
        body=body.strip(),
        category=meta.get("category", "general"),
    )


def load_local(kb_dir: Path) -> list[Article]:
    return [parse_markdown_file(p) for p in sorted(kb_dir.glob("*.md"))]


class KnowledgeBase:
    """In-memory BM25 index over article sections."""

    k1 = 1.5
    b = 0.75

    def __init__(self, articles: list[Article]):
        self.articles = articles
        self.passages: list[Passage] = [p for a in articles for p in split_sections(a)]
        # Title and heading words count double: they describe what the section is about.
        self._docs = [
            tokenize(f"{p.article.title} {p.heading} " * 2 + p.text) for p in self.passages
        ]
        self._tf = [Counter(d) for d in self._docs]
        self._avgdl = sum(len(d) for d in self._docs) / max(len(self._docs), 1)
        df: Counter[str] = Counter()
        for d in self._docs:
            df.update(set(d))
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def __len__(self) -> int:
        return len(self.articles)

    def search(self, query: str, k: int = 4, min_score: float = 1.0) -> list[Passage]:
        terms = tokenize(query)
        if not terms:
            return []
        scored: list[tuple[float, int]] = []
        for i, tf in enumerate(self._tf):
            dl = len(self._docs[i])
            score = 0.0
            for t in set(terms):
                if t not in tf:
                    continue
                f = tf[t]
                score += self._idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self._avgdl))
            if score >= min_score:
                scored.append((score, i))
        scored.sort(reverse=True)
        p = self.passages
        return [
            Passage(article=p[i].article, heading=p[i].heading, text=p[i].text, score=round(s, 2))
            for s, i in scored[:k]
        ]
