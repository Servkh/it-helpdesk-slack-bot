import pytest

from helpdesk.phi import scan


@pytest.mark.parametrize("text", [
    "pt DOB 03/04/1961 can't open chart",
    "MRN 4482019 orders won't load",
    "MRN: 00123456",
    "Patient John Smith can't see his results in MyChart",
    "patient name is Maria Lopez",
    "SSN 123-45-6789",
    "patient called from 555-123-4567 about portal",
    "the patient seen on 11/02/2026 has no notes",
])
def test_flags_phi(text):
    assert scan(text).found


@pytest.mark.parametrize("text", [
    "I forgot my password",
    "Epic says my session is already in use",
    "label printer NH2-ER-LBL01 prints blank",
    "how do I start a video visit with a patient",
    "Dragon won't pick up my mic since 12/01",
    "Call the service desk at 555-0100?",
    "The orders tab won't load for one patient in the ED",
])
def test_lets_normal_questions_through(text):
    assert not scan(text).found


def test_redact_removes_every_identifier():
    from helpdesk.phi import redact
    out = redact("acct #00412345, DOB 05/20/1987, SSN 123-45-6789, patient John Smith")
    for secret in ("00412345", "05/20/1987", "123-45-6789", "John Smith"):
        assert secret not in out
