"""Detect likely protected health information (PHI) before a message goes anywhere.

If a message looks like it contains PHI, the bot does not send it to the AI model, does not
store its text, and asks the user to rephrase. Pattern matching is a safety net, not a
guarantee: it is tuned to catch common identifiers while letting normal IT questions through.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_DATE = r"\b(?:\d{1,2}[/-]\d{1,2}[/-](?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2})\b"

PATTERNS: dict[str, re.Pattern[str]] = {
    "Social Security number": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "medical record number": re.compile(r"\b(?:mrn|medical record(?: number| no\.?)?|acct|account)\s*[:#]?\s*\d{5,}\b", re.I),
    "date of birth": re.compile(rf"\b(?:dob|d\.o\.b\.?|date of birth|born)\b[^.\n]{{0,15}}{_DATE}", re.I),
    "patient name": re.compile(
        # Keywords are case-insensitive; the name itself must be two capitalized words.
        r"\b(?i:patient|pt\.?)\s*(?i:name\s*)?(?i:is|:|named|called)?\s+(?i:mr\.?\s|mrs\.?\s|ms\.?\s)?[A-Z][a-z]+\s+[A-Z][a-z]+"
    ),
    "patient date": re.compile(rf"\b(?:patient|pt)\b[^.\n]{{0,40}}{_DATE}", re.I),
    "phone number tied to a patient": re.compile(r"\b(?:patient|pt)\b[^.\n]{0,40}\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b", re.I),
}


@dataclass(frozen=True)
class PhiResult:
    found: bool
    kinds: tuple[str, ...] = ()


def scan(text: str) -> PhiResult:
    kinds = tuple(name for name, pattern in PATTERNS.items() if pattern.search(text))
    return PhiResult(found=bool(kinds), kinds=kinds)


def redact(text: str) -> str:
    """The message with every identifier match replaced, so the sender can repost it safely."""
    for pattern in PATTERNS.values():
        text = pattern.sub("[removed]", text)
    return text
