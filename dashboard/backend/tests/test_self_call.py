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


def row(hours_ago, attempts=0, first_after=None, spoke=False):
    created = NOW - timedelta(hours=hours_ago)
    first = created + timedelta(hours=first_after) if first_after is not None else None
    return {"id": "abc", "owner": "Sam", "phone": "+15551230000", "created_at": created, "self_call_warned_at": None,
            "first_called_at": first, "first_call_outcome": "no_answer" if first else None,
            "call_attempts": attempts, "call_spoke_at": first if spoke else None}


def test_self_answer_is_recognised_and_ai_answer_is_not():
    assert sc.is_self_answer(cs.LEAD_CALL_SELF) and not sc.is_self_answer(cs.LEAD_CALL_AI) and not sc.is_self_answer(None)
    assert "recommended" not in cs.LEAD_CALL_AI.lower()


def test_question_states_the_rule_short_and_the_penalty():
    q = next(q for q in cs.INTAKE_QUESTIONS if q["key"] == "lead_calls")
    assert "within 24 hours" in q["label"] and "at least 3 times within 7 days" in q["label"] and "pick up" not in q["label"]
    assert "guarantee no longer applies" in cs.LEAD_CALL_SELF


def test_text_and_call_agents_are_separate_boxes_and_reminders_is_its_own():
    by = {c["id"]: c for c in cs.CHOICES}
    assert by["ai_text"]["services"] == ["ai_text"] and by["ai_voice"]["services"] == ["ai_voice"]
    assert by["ai_reminders"]["services"] == ["ai_reminders"] and "ai_agent" not in by
    assert "ai_reminders" in cs.SERVICE_IDS
    assert cs.expand(["ai_text"]) == ["funnel", "online_booking", "ai_text"]  # text-only client gets no call service


def test_call_question_shows_only_for_the_call_agent_and_requires_an_answer():
    q = next(q for q in cs.INTAKE_QUESTIONS if q["key"] == "lead_calls")
    assert q["services"] == ["ai_voice"] and not q.get("optional") and q["type"] == "choice"
    assert cs.applies(q["services"], cs.expand(["ai_voice"])) and not cs.applies(q["services"], cs.expand(["ai_text"]))
    assert cs.clean_answers(["ai_voice"], {"lead_calls": cs.LEAD_CALL_SELF}) == {"lead_calls": cs.LEAD_CALL_SELF}
    assert cs.clean_answers(["ai_voice"], {"lead_calls": "something else"}) == {}


def test_visit_description_is_required_long_and_right_after_the_offers():
    keys = [q["key"] for q in cs.INTAKE_QUESTIONS]
    assert keys.index("visit_description") == keys.index("offers_ok") + 1
    q = next(q for q in cs.INTAKE_QUESTIONS if q["key"] == "visit_description")
    assert q["label"] == "What will this visit look like for your patients?" and not q.get("optional") and q["min_chars"] >= 80
    long = "x" * 5000
    assert len(cs.clean_answers(["followup"], {"visit_description": long})["visit_description"]) == 5000


def test_lead_status_covers_the_whole_sequence():
    st = lambda r: sc._state(r, NOW)["status"]  # noqa: E731
    assert st(row(5)) == "pending" and sc._state(row(5), NOW)["hours_left"] == 19.0
    assert st(row(25)) == "overdue"
    assert st(row(30, attempts=1, first_after=2)) == "in_progress"
    assert st(row(80, attempts=2, first_after=2)) == "in_progress"     # 3.3 days in: still inside the 7 days
    assert st(row(180, attempts=2, first_after=2)) == "incomplete"     # 7 days passed, only 2 calls
    assert st(row(80, attempts=3, first_after=2)) == "called"          # 3 attempts done
    assert st(row(30, attempts=1, first_after=2, spoke=True)) == "in_progress"  # reaching them doesn't end it: 3 calls needed
    assert st(row(60, attempts=3, first_after=30)) == "late"           # first call came after 24h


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
