"""Try the bot from the terminal, without Slack:

    python scripts/ask.py "I forgot my password"
    python scripts/ask.py --no-ai "label printer prints blank"   # search only, no Claude call
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpdesk.analytics import Analytics  # noqa: E402
from helpdesk.config import settings  # noqa: E402
from helpdesk.knowledge import KnowledgeBase, load_local  # noqa: E402
from helpdesk.llm import Answerer, fallback_answer  # noqa: E402
from helpdesk.service import HelpdeskService  # noqa: E402
from helpdesk.slack_ui import render_reply  # noqa: E402


class SearchOnly:
    def answer(self, question, passages):
        return fallback_answer(passages)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--no-ai", action="store_true", help="skip Claude, show the best article")
    args = parser.parse_args()

    kb = KnowledgeBase(load_local(settings.kb_dir))
    answerer = SearchOnly() if args.no_ai else Answerer(settings.org_name, settings.claude_model, settings.claude_effort)
    service = HelpdeskService(settings, kb, answerer, Analytics(Path(tempfile.mkdtemp()) / "cli.db"))

    print("Top matches:")
    for p in kb.search(args.question, k=3):
        print(f"  {p.score:6.2f}  {p.label}")
    reply = service.handle(args.question, "cli-user")
    text, blocks = render_reply(reply, settings)
    print(f"\n[{reply.kind}{' · urgent' if reply.urgent else ''}]\n{text}")
    buttons = [e["text"]["text"] for b in blocks if b["type"] == "actions" for e in b["elements"]]
    if buttons:
        print("\nButtons: " + " | ".join(buttons))


if __name__ == "__main__":
    main()
