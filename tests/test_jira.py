from helpdesk.jira import JiraClient


class FakeResp:
    status_code = 201

    def json(self):
        return {"key": "ITHELP-1"}


def test_create_ticket_payload(monkeypatch):
    jc = JiraClient("https://x.atlassian.net/", "a@b.c", "tok", "ITHELP")
    sent = {}

    def post(url, json, timeout):
        sent.update(url=url, json=json)
        return FakeResp()

    monkeypatch.setattr(jc.session, "post", post)
    t = jc.create_ticket(summary="Slack: printer", reporter_name="Dr. A", question="printer", urgent=True)
    assert t.url == "https://x.atlassian.net/browse/ITHELP-1"
    f = sent["json"]["fields"]
    assert sent["url"].endswith("/rest/api/3/issue")
    assert f["project"]["key"] == "ITHELP" and f["summary"].startswith("[URGENT]")
    assert "patient-care-impact" in f["labels"]
    assert f["description"]["type"] == "doc"
