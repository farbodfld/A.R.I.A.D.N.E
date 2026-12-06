"""Copied from phd-assistant tests/test_text_checks.py; adapted: fabrication rules from the user's profile."""
from ariadne.onboarding.profile import Education, EnglishTest, ProfileData, Publication
from ariadne.rules.text_checks import (check_outgoing_text, find_dash_connectors, find_fabrications,
                                       find_meeting_requests, find_tone_problems, fix_dash_connectors)

MERIT = ProfileData(education=[Education(degree="MSc Data Science", institution="U", classification="Merit")],
                    do_not_mention=["Burger Barn"])


def test_dash_connectors_found():
    assert find_dash_connectors("I am excited — truly excited.")
    assert find_dash_connectors("My work - mostly on agents - fits well.")
    assert find_dash_connectors("Agents – and tools")


def test_allowed_dashes():
    assert not find_dash_connectors("I studied from 2019-2024 and 2019–2024.")
    assert not find_dash_connectors("state-of-the-art, semi-supervised, Hyperspectral-imaging.")


def test_dash_fix():
    assert fix_dash_connectors("I am ready — CV attached.") == "I am ready, CV attached."
    assert fix_dash_connectors("Work - mostly agents") == "Work, mostly agents"


def test_fabrications_follow_the_profile():
    kinds = lambda t, p=MERIT: [i.message for i in find_fabrications(t, p)]
    assert kinds("I graduated from my MSc with Distinction.")
    assert kinds("I graduated with first-class honours.")
    assert kinds("I published a paper on anomaly detection.")
    assert kinds("My IELTS score is 7.5.")
    assert kinds("I worked at Burger Barn for a year.")
    assert not kinds("I hold an MSc in Data Science with Merit.")
    rich = ProfileData(education=[Education(degree="BSc", institution="U", classification="First class")],
                       publications=[Publication(citation="A paper")], english_test=EnglishTest(name="IELTS", overall="8"))
    assert not kinds("I graduated with first-class honours, published a paper, and scored IELTS 8.", rich)
    assert find_fabrications("I graduated with Distinction.") == []        # no profile: generic checks only


def test_tone():
    assert find_tone_problems("Should I apply formally?")
    assert find_tone_problems("Do you recommend I apply?")
    assert not find_tone_problems("I am ready to submit a formal application.")


def test_combined():
    assert check_outgoing_text("Fine text, with commas.", MERIT, outreach=True) == []


def test_meeting_requests_are_flagged_in_outreach_only():
    for s in ["I would be grateful for a short conversation about the project.",
              "Would you be available for a quick call next week?",
              "I would welcome the opportunity to discuss the project with you.",
              "Could we arrange a meeting?", "I would love to speak with you."]:
        assert find_meeting_requests(s), s
    assert not find_meeting_requests("I am ready to submit a formal application, and my CV is attached.")
    text = "I would be grateful for a short conversation about the project."
    assert [i.kind for i in check_outgoing_text(text, outreach=True)] == ["meeting"]
    assert check_outgoing_text(text) == []          # replies may accept a meeting the supervisor offered
