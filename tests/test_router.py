import pytest

from helpdesk.router import Intent, route


@pytest.mark.parametrize("text,intent", [
    ("I forgot my password", Intent.PASSWORD),
    ("my account is locked", Intent.PASSWORD),
    ("password expired and I can't log in", Intent.PASSWORD),
    ("got a new phone, authenticator not working", Intent.MFA),
    ("MFA push not arriving", Intent.MFA),
    ("what's the pediatric dose of amoxicillin", Intent.CLINICAL),
    ("symptoms of sepsis", Intent.CLINICAL),
    ("where is the dosing calculator in Epic", Intent.QUESTION),
    ("label printer prints blank", Intent.QUESTION),
    ("hi", Intent.GREETING),
])
def test_intents(text, intent):
    assert route(text).intent is intent


def test_urgent_detection():
    assert route("Epic won't load and the patient is waiting").urgent
    assert route("whole unit can't print wristbands, urgent").urgent
    assert not route("how do I connect from home").urgent


def test_problem_wording_detected_without_matching_docs():
    from helpdesk.router import looks_like_it_problem
    for t in ["Outlook keeps crashing when I open attachments", "the wifi on 4 north keeps dropping",
              "I can’t sign in to telehealth", "Can I get Acrobat installed?"]:
        assert looks_like_it_problem(t), t
    for t in ["happy birthday Maria!!", "anyone know if the parking garage is open late tonight?"]:
        assert not looks_like_it_problem(t), t
