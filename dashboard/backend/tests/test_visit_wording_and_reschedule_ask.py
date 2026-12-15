"""Corrections from Boulder (2026-12-15):
- Tony Morrison was told the $49 visit is "a quick assessment". A paid visit is a
  full treatment visit, so the AI prompt must never describe it as quick or an
  assessment, and the booking autofill must not shrink it to 30 minutes.
- Bill asked to reschedule but never picked a time, then got "starts in about an
  hour". A text asking to move a visit has to be recognised so reminders hold.
Run: python -m pytest dashboard/backend/tests/test_visit_wording_and_reschedule_ask.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import booking_autofill  # noqa: E402
import response_ai as ra  # noqa: E402


def test_offer_prompts_never_call_a_paid_visit_quick():
    # The example wording the AI copies must not say quick/low-pressure/assessment;
    # the one allowed mention is the rule that bans it for priced offers.
    intro = ra._OFFER_INTRO_RULE.replace(ra._PAID_VISIT_RULE, "")
    gentle = " ".join(ra.GENTLE_ARC).replace("never quick, low-pressure or an assessment (a free consult may be "
                                              "called quick and low-pressure)", "")
    for text in (intro, gentle):
        low = text.lower()
        assert "quick" not in low and "assessment" not in low and "low-pressure" not in low, text
    assert "treatment" in ra._PAID_VISIT_RULE.lower()


def test_autofill_does_not_force_a_paid_visit_to_30_minutes():
    assert "ALWAYS 30 minutes" not in booking_autofill._SYSTEM
    assert "60 minutes" in booking_autofill._SYSTEM


def test_reschedule_asks_are_recognised():
    for ok in ("Reschedule please / Later in day", "can we move it to friday", "Can't make it Monday",
               "I need a different time", "can I reschedule my appointment?", "have to cancel"):
        assert ra._RESCHEDULE_ASK.search(ok), ok
    for no in ("Yes", "sounds good see you then", "what's the address", "330",
               "I called the other day about parking", "see you the other day lol"):
        assert not ra._RESCHEDULE_ASK.search(no), no
