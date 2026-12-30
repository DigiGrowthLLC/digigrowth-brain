"""Per-client services (2026-11-17): what DigiGrowth actually does for each
client, so their portal and Marketing Setup only show what applies.

A new client's portal opens on a short intake (routers/client_portal.py
/intake, IntakeGate in ClientPortal.jsx) before anything else: a checklist
of SERVICES plus a few INTAKE_QUESTIONS the Get Started questionnaire
doesn't ask. The answers land on clients.services (JSONB list of ids) and
clients.portal_intake, and filter:
  - the portal's Setup Steps (onboarding_action_items.services),
  - the portal's Launch Progress (launch_checklist_items.services),
  - the Get Started questionnaire sections (SECTION_SERVICES below),
  - the OS Marketing Setup steps (setup_steps.STEPS "services").
An item with no services listed applies to everyone; otherwise it shows
when the client has at least one of them.

clients.services NULL = never answered: falls back to the package
(service_package) defaults, which is how clients from before this shipped
keep their full checklist. clients.intake_required is false for those
clients (db.py migration) so they aren't gated; Dylan can re-ask any client
from Marketing Setup (ASK AGAIN), which clears intake_completed_at.
"""
from __future__ import annotations

import json

# Every service the checklists know about (step/item tags in the OS use these).
ALL_SERVICES = [
    {"id": "paid_ads", "label": "Paid ads on Facebook & Instagram",
     "hint": "We run ads that bring you new patient leads."},
    {"id": "social_media", "label": "Social media management",
     "hint": "We post to your Facebook and Instagram for you."},
    {"id": "funnel", "label": "Landing page / booking funnel (every client)",
     "hint": "A page on their own web address that turns visitors into booked visits."},
    {"id": "online_booking", "label": "Online booking page (every client)",
     "hint": "Patients pick a time themselves and it lands on their calendar."},
    {"id": "ai_text", "label": "AI booking agent: texts",
     "hint": "Texts new leads within minutes, answers questions and books them."},
    {"id": "ai_voice", "label": "AI booking agent: calls",
     "hint": "Calls new leads within minutes of them reaching out."},
    {"id": "dm_agent", "label": "AI replies to Facebook & Instagram DMs",
     "hint": "Answers your DMs and books the people who message you."},
    {"id": "reactivation", "label": "Past patient reactivation",
     "hint": "We text the past patients and old inquiries you upload into your portal to bring them back in. Only the people you submit are contacted."},
    {"id": "followup", "label": "Booking confirmations & follow-up texts",
     "hint": "Booking confirmations and no-show / cancellation follow-ups."},
    {"id": "ai_reminders", "label": "AI appointment reminders",
     "hint": "Reminder texts, a reply-to-confirm, and an AI confirmation call to anyone who hasn't confirmed."},
]
SERVICE_IDS = [s["id"] for s in ALL_SERVICES]

# Every client gets these; they're never asked about.
ALWAYS = ["funnel", "online_booking"]
# What the client (and Dylan's Services card) actually ticks. A choice can
# stand for several services: the AI agent is one box for texts + calls.
CHOICES = [
    {"id": "paid_ads", "label": "Paid ads on Facebook & Instagram",
     "hint": "We run ads that bring you new patient leads.", "services": ["paid_ads"]},
    {"id": "social_media", "label": "Social media management",
     "hint": "We post to your Facebook and Instagram for you.", "services": ["social_media"]},
    {"id": "ai_text", "label": "AI text booking agent",
     "hint": "Texts new leads within minutes, answers questions and books them.",
     "services": ["ai_text"]},
    {"id": "ai_voice", "label": "AI call booking agent",
     "hint": "Calls new leads within minutes and books them on the phone.",
     "services": ["ai_voice"]},
    {"id": "dm_agent", "label": "AI replies to Facebook & Instagram DMs",
     "hint": "Answers your DMs and books the people who message you.", "services": ["dm_agent"]},
    {"id": "reactivation", "label": "Past patient reactivation",
     "hint": "We text the past patients and old inquiries you upload into your portal to bring them back in. Only the people you submit are contacted.", "services": ["reactivation"]},
    {"id": "followup", "label": "Booking confirmations & follow-up texts",
     "hint": "Booking confirmations and no-show / cancellation follow-ups.", "services": ["followup"]},
    {"id": "ai_reminders", "label": "AI appointment reminders",
     "hint": "Reminder texts, a reply-to-confirm, and an AI confirmation call to anyone who hasn't confirmed.",
     "services": ["ai_reminders"]},
]
SERVICES = CHOICES  # what the intake shows


def expand(choice_ids) -> list[str]:
    """Ticked choices -> the services they stand for, plus the ALWAYS ones."""
    out = list(ALWAYS)
    for c in CHOICES:
        if c["id"] in (choice_ids or []):
            out += [x for x in c["services"] if x not in out]
    return out


def to_choices(services) -> list[str]:
    return [c["id"] for c in CHOICES if set(c["services"]) & set(services or [])]

PACKAGE_DEFAULTS = {
    "growth": SERVICE_IDS,
    "foundations": ["funnel", "online_booking", "ai_text", "reactivation", "followup"],
}

# Anything that texts from the client's number needs A2P registration (the
# questionnaire's Legal section); anything that books needs their calendar.
TEXTING = ["ai_text", "ai_voice", "reactivation", "followup", "ai_reminders"]
BOOKING = ["online_booking", "funnel", "ai_text", "ai_voice"]
META = ["paid_ads", "social_media", "dm_agent"]

# Get Started questionnaire sections (frontend onboardingSections.js keys)
# that only apply to some services. Unlisted sections apply to everyone.
SECTION_SERVICES = {
    "legal": TEXTING,
    "current_marketing": ["paid_ads", "social_media", "funnel"],
}

LEAD_CALL_AI = "Our AI makes the calls"
LEAD_CALL_SELF = ("I'll make the calls myself. If I miss one of those windows, the guarantee no longer applies")

# Extra intake questions (not already in the Get Started questionnaire).
# `services`: shown only when one of these is checked. `type`: choice
# (single pick), multi (checkboxes) or text.
INTAKE_QUESTIONS = [
    # Which patient offers the clinic is OK running (Dylan, 2026-12-01). Asked of
    # everyone: the funnel + booking page always run an offer. Feeds the offer
    # picked on the sales call / Blueprint (client-context.md "## Offer").
    {"key": "offers_ok", "type": "multi", "services": None,
     "label": "Which of these offers are you okay with running?",
     # $49 options removed 2026-12-30 (Dylan): paid pre-visit offers haven't
     # worked for clients, so new clients are only offered free ones.
     "options": ["Free discovery call (phone)",
                 "Free discovery visit (in clinic)", "Free visit", "Free evaluation",
                 "Free injury screen", "Free workshop or class",
                 "Free second opinion"]},
    # In-depth description of the visit (Dylan, 2026-12-30), used in marketing copy so it never
    # promises more (or less) than the clinic really delivers.
    {"key": "visit_description", "type": "text", "services": None, "multiline": True, "rows": 9, "long": True,
     "label": "What will this visit look like for your patients?",
     "placeholder": ("Walk us through it, step by step, in as much detail as you can. Things like: how long it is, "
                     "who they see, what you ask them, whether there's a movement screen or physical exam, what tests or "
                     "equipment you use, whether any hands-on treatment happens or it's an assessment only, what they "
                     "leave with (a plan, exercises, a recommendation), what's free and what costs money, and anything "
                     "you are NOT willing to offer. The more detail, the more accurate your marketing."),
     "min_chars": 80},
    {"key": "offers_notes", "type": "text", "services": None, "optional": True, "multiline": True,
     "label": "Any other offer you'd be open to, or anything that's off-limits? (optional)",
     "placeholder": "e.g. Fine with a free screen, but no discounts on packages"},
    # Who makes the calls to new leads (Dylan, 2026-12-30). Only asked when the AI call agent is ticked.
    # Picking the second option turns the AI calls off and starts the call log in the portal
    # (self_call.py): first call within 24h, at least 3 tries within 3 days if they don't pick up,
    # else the guarantee is forfeited.
    {"key": "lead_calls", "type": "choice", "services": ["ai_voice"],
     "label": "Every new lead must be called within 24 hours, and at least 3 times (within 3 days) if they don't pick up. Who makes the calls?",
     "options": [LEAD_CALL_AI, LEAD_CALL_SELF]},
    {"key": "meta_assets", "type": "multi", "services": META,
     "label": "Which of these do you already have?",
     "options": ["Facebook business Page", "Instagram account", "Meta (Facebook) ad account",
                 "Meta Business Portfolio (Business Manager)", "None of these yet"]},
]


def _decode(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v


def effective(client: dict) -> list[str]:
    """The client's services: their intake answer, else their package's defaults."""
    chosen = _decode(client.get("services"))
    if isinstance(chosen, list):
        return [s for s in chosen if s in SERVICE_IDS]
    return list(PACKAGE_DEFAULTS.get(client.get("service_package") or "growth", SERVICE_IDS))


def applies(needed, have) -> bool:
    """needed: None/empty = everyone; else at least one in common."""
    return not needed or bool(set(needed) & set(have))


def intake_pending(client: dict) -> bool:
    return bool(client.get("intake_required")) and not client.get("intake_completed_at")


def clean_answers(services: list[str], answers: dict) -> dict:
    """Keep only answers to questions that applied, as plain strings/lists."""
    out = {}
    for q in INTAKE_QUESTIONS:
        if not applies(q["services"], services):
            continue
        if q.get("show_if") and answers.get(q["show_if"][0]) != q["show_if"][1]:
            continue
        v = answers.get(q["key"])
        if q["type"] == "choice" and q.get("options") and v not in q["options"]:
            continue
        if q["type"] == "multi":
            v = [o for o in (v or []) if o in q["options"]]
        else:
            v = str(v or "").strip()[:(8000 if q.get("long") else 2000)]
        if v:
            out[q["key"]] = v
    return out


def labels(ids) -> list[str]:
    by = {s["id"]: s["label"] for s in CHOICES}
    return [by[i] for i in ids if i in by]
