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
