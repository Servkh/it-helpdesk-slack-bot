import pytest

from helpdesk.knowledge import Article, KnowledgeBase, split_sections


@pytest.mark.parametrize("question,expected_title_word", [
    ("I forgot my password", "password"),
    ("Epic says session already in use", "Epic"),
    ("badge reader doesn't recognize my badge", "Badge"),
    ("dragon not picking up my mic", "Dictation"),
    ("wristband labels print blank", "Printers"),
    ("how do I work from home on call", "VPN"),
    ("new resident starting monday needs access", "access"),
    ("who do I call after hours", "contact"),
    ("patient can't join the video visit", "Telehealth"),
    ("employee leaving friday what do I do", "leaving"),
    ("we have a new hire starting next week, what does IT need?", "new hire"),
    ("how do I set my out of office", "out-of-office"),
    ("guest wifi for patient family", "Wi-Fi"),
    ("can't see xray images in epic", "images"),
    ("vocera badge won't log in", "Vocera"),
    ("how do I install acrobat", "software"),
    ("got a suspicious email, is it phishing", "phishing"),
])
def test_top_result_is_the_right_article(kb, question, expected_title_word):
    top = kb.search(question, k=1)
    assert top, question
    assert expected_title_word.lower() in top[0].article.title.lower()


def test_unrelated_question_finds_nothing(kb):
    assert kb.search("quantum chromodynamics lattice") == []


def test_sections_split_on_headings():
    a = Article(id="x", title="T", url="", body="intro\n## One\nfirst\n## Two\nsecond")
    parts = split_sections(a)
    assert [p.heading for p in parts] == ["", "One", "Two"]
    assert parts[1].label == "T › One"


def test_loads_all_sample_articles(kb):
    assert len(kb) == 61
    assert all(a.title and a.body for a in kb.articles)


def test_empty_kb_is_safe():
    assert KnowledgeBase([]).search("password") == []


def test_every_article_has_a_known_category(kb):
    known = {"hiring", "onboarding", "offboarding", "accounts", "clinical", "devices", "network",
             "email", "phones", "security", "howto", "support"}
    assert {a.category for a in kb.articles} <= known
