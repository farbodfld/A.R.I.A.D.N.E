"""Copied from phd-assistant tests/test_gmail_parse.py (+ auto reply detection from test_mail_quality.py);
adapted: times are aware UTC."""
from datetime import datetime, timezone

from ariadne.mail.parse import parse_message, strip_quoted
from tests.fakes import make_msg

ME = "applicant@example.com"


def test_parse_plain_and_direction():
    raw = make_msg("m1", "t1", "Dr Jane Doe <J.Doe@Uni.ac.uk>", ME, "Re: PhD enquiry",
                   "Thanks Ada.\n\nOn Mon, 13 Oct 2026 Ada wrote:\n> old text", datetime(2026, 10, 14, 9, 0))
    e = parse_message(raw, ME)
    assert e.sender == "j.doe@uni.ac.uk" and e.sender_name == "Dr Jane Doe"
    assert e.direction == "in" and e.body == "Thanks Ada."
    assert e.sent_at == datetime(2026, 10, 14, 9, 0, tzinfo=timezone.utc)


def test_parse_html_and_outgoing():
    raw = make_msg("m2", "t1", ME, "j.doe@uni.ac.uk", "PhD enquiry",
                   "<p>Dear Dr Doe,</p><p>I am writing&nbsp;about</p>", datetime(2026, 10, 13), html=True)
    e = parse_message(raw, ME)
    assert e.direction == "out" and e.to == ["j.doe@uni.ac.uk"]
    assert "Dear Dr Doe," in e.body and "<p>" not in e.body


def test_strip_quoted_keeps_the_reply():
    assert strip_quoted("Yes, please apply.\n\n-----Original Message-----\nFrom: x") == "Yes, please apply."


def test_parse_detects_auto_reply():
    a = parse_message(make_msg("a", "t", "x@exeter.ac.uk", ME, "Automatic reply: PhD enquiry", "away",
                               datetime(2026, 10, 2)), ME)
    b = parse_message(make_msg("b", "t", "x@exeter.ac.uk", ME, "Re: PhD", "away", datetime(2026, 10, 2),
                               headers={"Auto-Submitted": "auto-replied"}), ME)
    c = parse_message(make_msg("c", "t", "x@exeter.ac.uk", ME, "Re: PhD", "happy to talk", datetime(2026, 10, 2)), ME)
    assert a.auto_reply and b.auto_reply and not c.auto_reply
