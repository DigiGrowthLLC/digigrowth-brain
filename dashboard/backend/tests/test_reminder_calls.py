"""Reminder system v2 (Dylan, 2026-12-30): confirm-or-call. See docs/systems.md.
Run: python -m pytest dashboard/backend/tests/test_reminder_calls.py"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import client_voice_agent as va  # noqa: E402
import reminder_calls as rc  # noqa: E402

CFG = {"response_ai_context": "Clinic info", "response_ai_rules": "", "client_name": "Demo PT",
       "voice_agent_name": "", "voice_id": None, "voice_script_remind": None, "voice_script_ads": None,
       "voice_script_react": None, "voice_style": None, "voice_speed": None}


@pytest.mark.parametrize("text", ["C", "c", "Yes", "yes!", "Confirmed", "yep", "ok", "Yes I'll be there",
                                  "see you then", "sounds good", "Yeah, that works."])
def test_confirm_texts_confirm(text):
    assert rc.is_confirm_text(text)


@pytest.mark.parametrize("text", ["Can we move it to Friday?", "yes but I need to reschedule", "no", "what's the address",
                                  "C u later maybe not", "I can't make it", "", None])
def test_other_texts_never_confirm(text):
    assert not rc.is_confirm_text(text)


def test_holdout_is_the_previsit_20_percent():
    assert [i for i in range(1, 11) if rc.in_holdout(i)] == [5, 10]


def test_reminder_agent_tools_are_limited_and_include_confirm():
    names = [t["name"] for t in va._llm_body(CFG, "remind")["general_tools"]]
    assert {"confirm_visit", "cannot_make_it", "check_availability", "book_appointment", "end_call"} <= set(names)
    # A reminder call never sells, takes payment, transfers or books a callback.
    assert not {"check_payment", "transfer_to_clinic", "schedule_callback", "mark_unqualified"} & set(names)


def test_reminder_prompt_is_the_reminder_script_not_the_sales_script():
    prompt = va._llm_body(CFG, "remind")["general_prompt"]
    assert "make sure they can make it" in prompt and "pitch" not in prompt.lower()
    assert "appt_when" in va._llm_body(CFG, "remind")["default_dynamic_variables"]


def test_ready_uses_the_reminder_switch():
    cfg = {**CFG, "remind_voice_enabled": False, "remind_retell_agent_id": "a", "twilio_number": "+1", "twilio_subaccount_sid": "x"}
    assert va._ready(cfg, "remind") == "reminder voice agent off"
    assert va._agent_id(cfg, "remind") == "a"


def test_24h_text_gets_the_confirm_line():
    src = (Path(__file__).resolve().parent.parent / "client_appointment_reminders.py").read_text()
    assert "Reply C to confirm." in src and "hours_of[latest] == 24" in src


def test_confirm_only_counts_after_a_text_that_asked():
    assert rc.ASKED_RE.search("Hey Sam, your visit is tomorrow (Fri 10:00 AM). Reply C to confirm.")
    assert rc.ASKED_RE.search("Please reply YES to confirm your visit")
    assert not rc.ASKED_RE.search("Your visit is in about an hour. See you soon!")


def test_call_says_the_visit_time_relative_to_now_at_dial_time():
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/Chicago")
    now = datetime.now(tz)
    visit = (now + timedelta(days=1)).replace(hour=14, minute=0, second=0, microsecond=0)
    row = {"agent_kind": "remind", "source": "reminder", "lead_since": visit, "note": "stale text", "lead_name": "Sam Lee",
           "form_info": None}
    v = va._dynamic_vars(row, {"client_name": "Demo PT"}, tz)
    assert v["appt_when"] == "tomorrow at 2:00 PM"
    same_day = {**row, "lead_since": now.replace(hour=14, minute=0)}
    assert va._dynamic_vars(same_day, {"client_name": "Demo PT"}, tz)["appt_when"] == "today at 2:00 PM"


def test_at_risk_flag_is_three_hours_out():
    """Dylan 2026-12-31: an unconfirmed visit is flagged at 3h (the blueprint's show-up section says 3 hours)."""
    import reminder_calls
    from datetime import timedelta
    assert reminder_calls.RISK_WITHIN == timedelta(hours=3)
