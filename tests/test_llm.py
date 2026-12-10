import json
from types import SimpleNamespace

import anthropic
import httpx2

from helpdesk.llm import Answerer, build_user_message


class FakeMessages:
    def __init__(self, response=None, exc=None):
        self.response, self.exc, self.calls = response, exc, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc:
            raise self.exc
        return self.response


def fake_client(messages):
    return SimpleNamespace(beta=SimpleNamespace(messages=messages))


def response(payload, stop_reason="end_turn"):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(stop_reason=stop_reason, _request_id="req_test",
                           content=[SimpleNamespace(type="text", text=text)])


def test_parses_structured_answer_and_maps_sources(kb):
    passages = kb.search("label printer blank", k=3)
    msgs = FakeMessages(response({"answer": "Recalibrate it.", "confidence": "high", "sources": [1, 9], "needs_human": False}))
    ans = Answerer("Org", client=fake_client(msgs)).answer("labels blank", passages)
    assert ans.text == "Recalibrate it." and ans.confidence == "high"
    assert ans.sources == [passages[0]]  # out-of-range source 9 is ignored
    call = msgs.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["fallbacks"] == "default"
    assert "<question>" in call["messages"][0]["content"]


def test_refusal_falls_back_to_top_article(kb):
    passages = kb.search("vpn from home", k=2)
    ans = Answerer("Org", client=fake_client(FakeMessages(response("", stop_reason="refusal")))).answer("q", passages)
    assert not ans.model_used and ans.sources == [passages[0]]


def test_api_error_falls_back(kb):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    exc = anthropic.APIConnectionError(request=req)
    ans = Answerer("Org", client=fake_client(FakeMessages(exc=exc))).answer("q", kb.search("printer", k=1))
    assert not ans.model_used and ans.confidence == "low"


def test_bad_json_falls_back(kb):
    ans = Answerer("Org", client=fake_client(FakeMessages(response("not json")))).answer("q", kb.search("printer", k=1))
    assert not ans.model_used


def test_user_message_numbers_passages(kb):
    msg = build_user_message("q", kb.search("printer", k=2))
    assert '<passage n="1"' in msg and '<passage n="2"' in msg
