"""Clinic calls its own new leads (Dylan, 2026-12-30): 24h window or the guarantee is forfeited.
Run: python -m pytest dashboard/backend/tests/test_self_call.py"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import client_services as cs  # noqa: E402
import client_voice_agent as va  # noqa: E402
import self_call as sc  # noqa: E402

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)


def row(hours_ago, called_after=None):
    created = NOW - timedelta(hours=hours_ago)
    return {"id": 1, "owner": "Sam", "phone": "+15551230000", "created_at": created, "self_call_warned_at": None,
            "first_called_at": created + timedelta(hours=called_after) if called_after is not None else None,
            "first_call_outcome": "spoke" if called_after is not None else None}


def test_self_answer_is_recognised_and_ai_answer_is_not():
    assert sc.is_self_answer(cs.LEAD_CALL_SELF) and not sc.is_self_answer(cs.LEAD_CALL_AI) and not sc.is_self_answer(None)


def test_self_option_tells_them_the_guarantee_is_lost_if_they_miss():
    assert "24 hours" in cs.LEAD_CALL_SELF and "guarantee no longer applies" in cs.LEAD_CALL_SELF


def test_intake_asks_only_when_the_ai_agent_is_ticked_and_requires_an_answer():
    q = next(q for q in cs.INTAKE_QUESTIONS if q["key"] == "lead_calls")
    assert set(q["services"]) == {"ai_agent", "ai_voice"} and not q.get("optional") and q["type"] == "choice"
    # The portal form tests the TICKED choice ids; the backend tests the expanded services. Both must show it.
    assert cs.applies(q["services"], cs.expand(["ai_agent"])) and cs.applies(q["services"], ["ai_agent"])
    assert not cs.applies(q["services"], cs.expand(["followup"]))
    assert cs.clean_answers(["ai_voice"], {"lead_calls": cs.LEAD_CALL_SELF}) == {"lead_calls": cs.LEAD_CALL_SELF}
    assert cs.clean_answers(["ai_voice"], {"lead_calls": "something else"}) == {}
    assert cs.clean_answers(["followup"], {"lead_calls": cs.LEAD_CALL_SELF}) == {}


def test_lead_status_pending_overdue_called_late():
    assert sc._state(row(5), NOW)["status"] == "pending" and sc._state(row(5), NOW)["hours_left"] == 19.0
    assert sc._state(row(25), NOW)["status"] == "overdue"
    assert sc._state(row(30, called_after=2), NOW)["status"] == "called"
    assert sc._state(row(40, called_after=30), NOW)["status"] == "late"


def test_ai_first_call_is_off_for_self_call_clients():
    cfg = {"lead_call_mode": "self", "voice_agent_enabled": True, "retell_agent_id": "a",
           "twilio_number": "+1", "twilio_subaccount_sid": "x"}
    assert "calls new leads itself" in va._ready(cfg, "ads")
    assert "calls new leads itself" not in (va._ready({**cfg, "lead_call_mode": "ai"}, "ads") or "")


def test_a_resubmit_without_the_answer_never_flips_the_mode():
    import asyncio

    class Conn:
        async def fetchval(self, *a): return "self"
        async def execute(self, *a): raise AssertionError("must not write")
    assert asyncio.run(sc.apply_intake_choice(Conn(), 1, None, True)) == "self"
