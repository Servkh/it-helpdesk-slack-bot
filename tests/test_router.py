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


def test_staff_changes_and_it_department_count_as_it_requests():
    from helpdesk.router import looks_like_it_problem
    for t in ["Sarah's last day is Friday, what do I need to do?", "new nurse starting Monday",
              "what does IT need for a transfer?", "she's going on leave of absence next week",
              "how do I get the S drive back", "lost the shared drive"]:
        assert looks_like_it_problem(t), t
    for t in ["the new manager starts monday, say hi", "is it raining?", "lunch is here", "it was a long shift",
              "long drive home tonight"]:
        assert not looks_like_it_problem(t), t
