"""Fast, rule-based routing that runs before the AI model.

- Password and MFA questions get instant self-service buttons (most common requests).
- "Patient is waiting" style messages are flagged urgent so the escalate button is shown first.
- Clinical questions are declined: this is an IT bot, not a clinical decision tool.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Intent(str, Enum):
    PASSWORD = "password"
    MFA = "mfa"
    CLINICAL = "clinical"
    GREETING = "greeting"
    QUESTION = "question"


_PASSWORD = re.compile(
    r"\b(forgot|forgotten|reset|change|expired?|locked|lock(?:ed)? out|unlock)\b.{0,30}\b(password|passcode|account|login)\b"
    r"|\b(password|account)\b.{0,30}\b(forgot|forgotten|reset|expired?|locked|not working)\b",
    re.I,
)
_MFA = re.compile(r"\b(mfa|2fa|two[- ]factor|authenticator|verification code|new phone|lost (?:my )?phone)\b", re.I)
_URGENT = re.compile(
    r"\b(patient (?:is )?waiting|can'?t (?:chart|document|place orders?)|code (?:blue|stroke)|stat\b|emergency|"
    r"in (?:surgery|the or|clinic) now|urgent|asap|whole (?:unit|floor|department))\b",
    re.I,
)
_CLINICAL = re.compile(
    r"\b(dos(?:e|age|ing)|mg/kg|contraindicat\w*|diagnos\w*|differential|treat(?:ment)? for|prescribe|"
    r"drug interaction|side effects?|symptoms? of|lab values?|normal range)\b",
    re.I,
)
_IT_WORDS = re.compile(r"\b(epic|order set|print|login|access|template|smartphrase|screen|button|error|app|portal)\b", re.I)
# Wording that signals a tech problem or request even when no help article matches it, so a
# channel message like "Outlook keeps crashing" still reaches the model (and can get a ticket).
_PROBLEM = re.compile(
    r"\b(can'?t|can\u2019t|cannot|won'?t|won\u2019t|isn'?t|isn\u2019t|doesn'?t|doesn\u2019t|not (?:working|loading|opening|connecting|printing|syncing)"
    r"|error|crash\w*|broken|offline|frozen|freez\w*|stuck|keeps|dropping|slow|fail\w*|install\w*|access|log ?in|sign ?in|reset|unlock"
    r"|[sh]:? drive|shared drive|network drive|jam(?:med|s)?|(?:is|are|went|goes|going) down|outage|password|locked out|mfa|authenticator|badge|vocera|citrix|epic"
    r"|printers?|scanners?|outlook|email|wi-?fi|network|vpn|laptop|computer|monitor|phone|fax|teams|zoom|software|license)\b",
    re.I,
)


# Staff starting, leaving or changing roles: IT requests even without "problem" wording.
_STAFF_CHANGE = re.compile(
    r"\b(last day|leaving|resign\w*|terminat\w*|offboard\w*|onboard\w*|leave of absence|out of office"
    r"|new (?:hire|employee|staff|nurse|doctor|physician|provider|resident|student|contractor)s?)\b",
    re.I,
)
# "IT" in capitals is the department, not the pronoun ("what does IT need from me?").
_MENTIONS_IT = re.compile(r"\bIT\b")


def looks_like_it_problem(text: str) -> bool:
    return bool(_PROBLEM.search(text) or _STAFF_CHANGE.search(text) or _MENTIONS_IT.search(text))


_GREETING = re.compile(r"^\s*(hi|hello|hey|help|good (?:morning|afternoon|evening))[!. ]*$", re.I)


@dataclass(frozen=True)
class Route:
    intent: Intent
    urgent: bool = False


def route(text: str) -> Route:
    urgent = bool(_URGENT.search(text))
    if _GREETING.match(text):
        return Route(Intent.GREETING)
    # "How do I find the dosing calculator in Epic?" is an IT question, so IT words win.
    if _CLINICAL.search(text) and not _IT_WORDS.search(text):
        return Route(Intent.CLINICAL)
    if _MFA.search(text):
        return Route(Intent.MFA, urgent)
    if _PASSWORD.search(text):
        return Route(Intent.PASSWORD, urgent)
    return Route(Intent.QUESTION, urgent)


# A reply in the bot's thread saying the answer worked ("that fixed it, thanks", "all good now").
_RESOLVED = re.compile(
    r"\b(work(?:ed|s|ing) now|(?:that|it|this) (?:worked|works|helped|fixed it|did it|did the trick)|fixed|"
    r"resolved|solved|sorted|all good|all set|good now|perfect|(?:that'?s|it'?s|that\u2019s|it\u2019s) good|"
    r"thanks?(?: you)?(?: so much)?[!. ]*$|thx|ty)\b",
    re.I,
)
_STILL_BROKEN = re.compile(
    r"\b(not|n'?t|n\u2019t|still|no luck|didn'?t|doesn'?t|isn'?t|same (?:issue|problem|error)|again|but)\b", re.I)


def looks_resolved(text: str) -> bool:
    return bool(_RESOLVED.search(text)) and not _STILL_BROKEN.search(text)
