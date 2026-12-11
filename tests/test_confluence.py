from helpdesk.confluence import storage_to_text
from helpdesk.knowledge import Article, split_sections


def test_storage_to_text_keeps_structure():
    html = (
        "<p>Intro &amp; overview</p><h2>Reset it</h2><ol><li>Open the portal</li><li>Verify</li></ol>"
        "<h2>Tips</h2><ul><li>Never share it</li></ul>"
    )
    text = storage_to_text(html)
    assert "Intro & overview" in text
    assert "## Reset it" in text
    assert "1. Open the portal" in text and "2. Verify" in text
    assert "- Never share it" in text
    sections = split_sections(Article(id="1", title="T", url="", body=text))
    assert [s.heading for s in sections] == ["", "Reset it", "Tips"]


def test_load_space_skips_home_page_and_empty_category_pages():
    from helpdesk.confluence import ConfluenceClient

    class FakeResp:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data

    def page(pid, title, html):
        return {"id": pid, "title": title, "body": {"storage": {"value": html}}, "_links": {"webui": f"/p/{pid}"}}

    client = ConfluenceClient("https://x.atlassian.net", "e", "t")
    responses = [
        {"results": [{"id": "9", "homepageId": "1"}]},
        {"results": [
            page("1", "Home", "<h2>Welcome</h2><p>Browse by category.</p>"),
            page("2", "Onboarding new staff", '<ac:structured-macro ac:name="children" />'),
            page("3", "Your first day", "<h2>First sign-in</h2><p>Change your password.</p>"),
        ], "_links": {}},
    ]
    client.session.get = lambda *a, **k: FakeResp(responses.pop(0))
    assert [a.title for a in client.load_space("ITKB")] == ["Your first day"]
