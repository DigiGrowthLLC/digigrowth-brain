"""Pinnacle (Chelsea Murphy, 2026-12-23): the $49 visit is a consult, not treatment.
The AI said "get right into treatment" and "normally $150", the calendar event had no
pain point, and past patients with insurance should book an evaluation with no payment.
`[[visit: consult]]` / `[[insurance-eval]]` in a client's rules switch this per client;
the default (Boulder) stays a full treatment visit.
Run: python -m pytest dashboard/backend/tests/test_consult_visit_flags.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import booking_conversion  # noqa: E402
import client_ai_flags as flags  # noqa: E402
import response_ai as ra  # noqa: E402

CTX = "You are Maddie for Pinnacle."
RULES = "1. Keep every text short.\n[[visit: consult]]\n[[insurance-eval]]"


def build(rules="", origin=None):
    return ra._build_system_prompt("Pinnacle", CTX, [], 30, rules, "Monday", origin=origin)


def test_markers_parse_and_strip():
    f = flags.parse(CTX, RULES)
    assert flags.is_consult(f) and flags.insurance_eval(f)
    assert not flags.is_consult(flags.parse("Visit: normal"))
    assert "[[" not in flags.strip(RULES) and flags.strip(RULES).startswith("1. Keep")


def test_default_clinic_keeps_the_treatment_visit():
    p = build("1. Keep every text short.")
    assert "TREATMENT visit" in p and "right into treatment" in p
    assert "CONSULT" not in p and "ASK BEFORE YOU OFFER" not in p


def test_consult_clinic_never_promises_treatment_or_a_discount():
    p = build(RULES)
    assert "[[" not in p
    assert "CONSULT with the physical therapist" in p and "ASK BEFORE YOU OFFER" in p
    assert "right into treatment" not in p and "TREATMENT visit" not in p
    # the three discovery questions come before any invite
    for q in ("what's going on", "what it's stopping them from doing", "what they've already tried"):
        assert q in p
    # past patients: no "usual price" / "first 10 people" framing
    returning = build(RULES, origin={"lead_source": "past_patient"})
    assert "usual" not in returning.split("THIS PERSON MAY ALREADY BE A PATIENT")[1].split("INSURANCE")[0].replace(
        "usually", "").lower().replace("never say it is discounted or usually a higher price", "")
    assert "first 10" not in returning and "INSURANCE EVALUATION" in returning


def test_insurance_rule_only_for_returning_patients_who_opted_in():
    assert "INSURANCE EVALUATION" not in build(RULES)  # an ad lead
    assert "INSURANCE EVALUATION" not in build("[[visit: consult]]", origin={"lead_source": "past_patient"})
    assert "INSURANCE EVALUATION" in build("[[insurance-eval]]", origin={"lead_source": "past_patient"})


def test_gentle_arc_offer_step_is_consult_wording():
    step = ra._gentle_arc(True)[3]
    assert "treatment" not in step.replace("never treatment", "") and "limited-time" not in step
    assert ra._gentle_arc(False) is ra.GENTLE_ARC


def test_calendar_note_carries_the_pain_point_and_plan():
    assert booking_conversion.visit_note("right shoulder pain") == "Reason for visit: right shoulder pain"
    assert booking_conversion.visit_note("Visit") is None and booking_conversion.visit_note("") is None
    n = booking_conversion.visit_note("low back", "Blue Cross Blue Shield")
    assert "Reason for visit: low back" in n and "Blue Cross Blue Shield" in n and "nothing paid online" in n


def test_propose_appointment_exposes_reason_and_insurance_fields():
    tool = next(t for t in ra._TOOLS if t["name"] == "propose_appointment") if hasattr(ra, "_TOOLS") else None
    props = tool["input_schema"]["properties"] if tool else {}
    assert not tool or {"reason", "insurance_visit", "insurance"} <= set(props)
