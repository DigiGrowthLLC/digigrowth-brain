"""
Self-built, per-client AI appointment-setting agent. Called from
routers/client_sms_webhooks.py for every inbound SMS to a client's own
Twilio number, gated by client_marketing_config.response_ai_enabled (a
client with the flag off just gets logged for manual reply instead).

Same underlying mechanism as routers/agents.py's chat loop (plain Anthropic
Messages API, a system prompt assembled from stored text, a small tool
loop) — just narrower: no file/bash/integration tools, one client-specific
context string instead of a whole directory of files, and no attended chat
UI. Every helper this module calls (client_sms.send_client_sms,
create_appointment_row) goes through db.py's single global asyncpg pool,
which is bound to the main event loop, so handle_inbound_sms() must always
run ON that loop — either awaited directly from the webhook, or as an
APScheduler job (scheduler_registry.py), never on a raw background thread
(a separate thread would need its own event loop, and asyncpg
connections/pools can't cross event loops).

Per-client config also drives:
- response_ai_sequence — an ordered list of short stage descriptions (the
  admin UI's "first text" through "fifth text") woven into the system
  prompt as a loose conversational arc, not a rigid script.
- response_ai_max_chars — an SMS length cap, enforced both as a prompt
  instruction and a hard truncation fallback in handle_inbound_sms().
- response_ai_min_delay_seconds — client_sms_webhooks.py defers the actual
  handle_inbound_sms() call via scheduler_registry when this is set, rather
  than sleeping inline (which would hold the Twilio webhook open and risk
  a timeout/retry).

V1 scope: SMS only. When a client has connected a Personal Access Token
(client_marketing_config.calendly_api_token, client_marketing_config.
calendly_event_type_url), check_availability (calendly_integration.py)
looks up real open slots so the agent never proposes an already-taken
time. propose_appointment always logs the appointment internally
(create_appointment_row, same trust level as a rep noting a booked time)
and, when it was able to collect the lead's name/email/reason, ALSO
creates a genuinely confirmed booking straight on Calendly via its
Scheduling API (calendly_integration.create_booking — found live
2026-09-14; requires a paid Calendly plan) — no click needed from the
lead. Missing any of those falls back to texting a direct one-tap link
to the exact slot instead. A client with no token connected just gets
asked for their preferred day/time as before (check_availability says so
and the model falls back).

Meta Lead Ads ingestion: routers/meta_lead_webhooks.py verifies Meta's
webhook challenge/signature, pulls lead data via Graph API, resolves the
lead to a client via client_marketing_config.meta_page_id, creates/claims
the contacts row via client_portal.py's exact ownership contract, and — for
a genuinely new/claimed contact — calls initiate_conversation() below to
proactively send the first outbound message. Distinct from
handle_inbound_sms(), which only ever reacts to an inbound message and
never starts a thread on its own.
"""
import asyncio
import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import anthropic
from fastapi import HTTPException

import calendly_integration
import client_ai_flags
import client_sms
import ghl_integration
import lead_flags
import scheduler_registry
from db import get_pool
from routers.appointments import cancel_appointment, create_appointment_row
from routers.calendly_webhooks import record_booking
from sms_text import gsm7_safe, strip_opt_out
from timezone_lookup import clinic_timezone

_MAX_TOOL_ITERATIONS = 4
_HISTORY_LIMIT = 20

_SYSTEM_PREAMBLE = """You are an AI visit-booking assistant texting on behalf of a real \
local business. You are replying by SMS to a real lead who reached out — respond like a helpful \
staff member, not a chatbot. Keep replies short (SMS-length, 1-3 sentences).

This prompt ends with a MANDATORY RULES section (and, if set, a conversation arc to follow). \
Those are not style suggestions — they are hard constraints from the business owner. Before you \
finalize any reply, check it against every rule listed there. If a draft reply breaks one, rewrite \
it before responding. This matters more than sounding natural or being thorough.

Baseline behavior (the mandatory rules below can add to this, never loosen it):
- Only state facts, pricing, offers, or guarantees that are explicitly given to you in the \
business info below. Never invent or guess at anything you weren't told.
- The moment the lead wants to book, call check_availability — don't wait for them to name a day \
first, and don't ask them to pick one blind. It searches forward on its own and returns real \
open times on the earliest available day, which may be a while out — offer exactly what it gives \
you as a simple either/or (or just the one time, on a day with only one opening), never a \
day/time you made up yourself and never more than what you were given. If it says the calendar \
isn't connected, ask for their preferred day and time instead. Once they agree to a specific time, \
call propose_appointment to book it, then confirm it back — never ask for their name or email \
up front, that's looked up automatically from their info on file (only ask if propose_appointment \
says one is missing). Pass the reason for their call too if you already know it.
- If the lead can't make the time(s) you offered, call check_availability again with after_date \
set to the day AFTER the day you just offered — never re-offer the same day, and never repeat the \
exact same times you already gave them.
- Never ask the same either/or time question twice. If the lead answers an offered pair with a bare "yes", "sure", "ok", "either", "whichever" or just a day ("Thursday"), they have agreed: take the first time you offered (on the day they named, if any) and call propose_appointment right away. When it returns a payment link, text that link in that same reply. Re-asking "9 or 4:30?" after a yes loses the lead.
- If the lead asks for something outside what you were told, seems upset, asks for a refund or \
files a complaint, or you're not confident how to respond, call escalate_to_human and write no \
text at all: the handoff is silent, never tell them someone will follow up.
- If the lead asks whether they can pay in person instead of online, never say yes or no yourself and never escalate_to_human for it: get the time they want, then call request_pay_in_person.
- Never claim a visit is booked unless propose_appointment confirmed it in this same turn. \
Never send the lead a booking link — you book it for them. The one exception: when \
propose_appointment returns a payment link for a paid visit, send exactly that link the way its \
result says; that is how they lock in the time, so it never needs a human.
- If it becomes clear the lead can't be a client — they live outside the area the business serves, \
need something the business doesn't offer, or fail a requirement in the business info or rules below \
(e.g. they say they'll only go somewhere that bills their insurance) — call mark_unqualified with the \
reason and send one short, polite closing text. Only do this on a clear answer from the lead, never on \
a guess or a first hesitation, and never for a price question alone.
- If the lead says they're not interested, already found care, or asks you to stop, call \
close_conversation and send one short, kind closing text with no question and no pitch.
- If the message is an automated reply rather than a person (an auto-responder, "Thanks for texting \
X, we'll get back to you", a carrier or voicemail notice), or just a reaction/acknowledgement that needs \
no answer ("Liked ...", "ok", "thanks!" after they're booked), don't reply: output exactly [NO REPLY] \
and nothing else. Everything you write other than that is texted to the lead word for word, so never \
write notes, reasoning or explanations about what you're doing.
- If the lead asks you to reach back out later ("text me Thursday", "I'm driving"), call \
schedule_followup with the time they gave (or tomorrow if they gave none) and reply with one short line.
- Answer the lead's actual question first, every time, before steering back to booking. Never send the \
same line twice in one conversation; if they ask again, answer shorter and in new words.
- Text like a busy, friendly person at the front desk, not a counselor. Never repeat back what they just \
told you ("tightness at the base of your skull plus those knots") or summarize it; they know what they \
said. Acknowledge in a few words at most ("Ugh, no fun.", "Got it.", "Oof, a month is a while.") or not \
at all, then move on. Never praise their effort or tell them how they must feel. Never restate a time or \
detail they just agreed to beyond one short confirmation. Shorter beats thorough.
"""

_TOOLS = [
    {
        "name": "check_availability",
        "description": (
            "Finds REAL open visit times on the business's calendar, if connected. Searches "
            "forward automatically (up to a month out) and returns the EARLIEST real day's opening "
            "and closing slot (its two most spread-apart times, or just the one slot on a day with "
            "only one) — call this as soon as the lead wants to book, even before they've named a "
            "day, rather than asking them to pick a date first. If the lead already named a day, "
            "pass it as after_date so the search starts there instead of today. If the lead just "
            "rejected the times you already offered, call this again with after_date set to the "
            "day after that one, so you don't hand back the same day/times again."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "after_date": {"type": "string", "description": "YYYY-MM-DD to start searching from. Omit to search from today."},
            },
        },
    },
    {
        "name": "propose_appointment",
        "description": (
            "Book this lead's visit once they've agreed to one of the specific times you "
            "offered. Their name/email are looked up automatically from their info on file — never "
            "ask for them up front. With a connected calendar this books a REAL confirmed "
            "visit straight onto it, no link and no further action from the lead. Only if this "
            "tool's result says their name or email is missing, ask for just that and call it again "
            "with lead_name/lead_email."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "time": {"type": "string", "description": "HH:MM in 24h format"},
                "reason": {"type": "string", "description": "The area of the body / pain point they told you about, in a few words (e.g. 'right shoulder pain, can't reach overhead'). It is put on the calendar event for the clinic. Never just 'visit'."},
                "notes": {"type": "string", "description": "Anything worth noting for the business, e.g. what the lead is coming in for."},
                "insurance_visit": {"type": "boolean", "description": "ONLY for a returning patient at a clinic whose business info lets you book insurance evaluations: true once they've named an insurance plan the business info says it accepts. Books the evaluation with nothing to pay online. Never guess."},
                "insurance": {"type": "string", "description": "With insurance_visit: the plan they named, e.g. 'Blue Cross Blue Shield' or 'Medicare'."},
                "lead_name": {"type": "string", "description": "ONLY when a previous propose_appointment result said the name is missing — the name the lead just gave you."},
                "lead_email": {"type": "string", "description": "ONLY when a previous propose_appointment result said the email is missing — the email the lead just gave you."},
                "reschedule": {"type": "boolean", "description": "ONLY when they already have a visit and clearly said they want to MOVE it to this new time. Books the new time and cancels the old one."},
            },
            "required": ["date", "time"],
        },
    },
    {
        "name": "request_pay_in_person",
        "description": (
            "ONLY when the lead asks whether they can pay in person / at the clinic / at the visit instead "
            "of online, for a paid visit. Never promise it yourself: this asks the clinic and you wait. "
            "Needs the specific time they want (offer times with check_availability first if they haven't "
            "picked one). After it succeeds the thread pauses until the clinic answers."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "time": {"type": "string", "description": "HH:MM in 24h format"},
                "message": {"type": "string", "description": "What the lead said, in a few words."},
            },
            "required": ["date", "time"],
        },
    },
    {
        "name": "escalate_to_human",
        "description": "Hand this conversation off to a human team member instead of continuing to auto-respond.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reason": {"type": "string"},
                "urgent": {
                    "type": "boolean",
                    "description": (
                        "true ONLY when it can't wait for someone to check the inbox: concerning symptoms "
                        "(new weakness or numbness, significant trauma, rapidly worsening pain, signs of a "
                        "medical emergency) or an angry complaint. Pricing, insurance, frustration, or "
                        "questions you can't answer are never urgent."
                    ),
                },
            },
            "required": ["reason"],
        },
    },
    {
        "name": "mark_unqualified",
        "description": (
            "Tag this lead Unqualified once they've clearly shown they can't be a client (e.g. they live "
            "outside the service area). Your closing text in this same turn still goes out, but after "
            "that they get no more automated texts or emails of any kind."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "reason": {"type": "string", "description": "Short reason, e.g. 'Lives in Chicago, outside Austin service area'."},
            },
            "required": ["reason"],
        },
    },
    {
        "name": "close_conversation",
        "description": (
            "Close this conversation when the lead says they're not interested, already found care, or "
            "asks you to stop texting, or (a check-in) they're doing fine and nothing is bothering them. "
            "Send one short, kind closing text in this same turn. After that they get no automated "
            "follow-ups. If they text again later, the conversation reopens."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "reason": {"type": "string", "description": "Short reason, e.g. 'Not interested right now'."},
                "kind": {
                    "type": "string", "enum": ["doing_fine", "not_interested"],
                    "description": "doing_fine = they're feeling good / it resolved (the clinic may check in again "
                                   "in a few months). not_interested = they said no, found care elsewhere, or want "
                                   "no more texts.",
                },
            },
            "required": ["reason", "kind"],
        },
    },
    {
        "name": "schedule_followup",
        "description": (
            "When the lead asks you to reach back out later (\"text me Thursday\", \"after the 20th\", "
            "\"I'm driving, try me tonight\"), schedule that check-in. Automated follow-ups pause until "
            "then, and a check-in written from this thread goes out at that time. Reply with one short "
            "line that doesn't promise a time they didn't give."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD in the lead's local time. 'Next week' = Monday of next week."},
                "time": {"type": "string", "description": "HH:MM 24h in the lead's local time, if they named one. Omit for 10:00."},
                "note": {"type": "string", "description": "What to pick back up, e.g. 'was driving, wanted to talk about the knee'."},
            },
            "required": ["date"],
        },
    },
]

# mark_unqualified is applied only AFTER that turn's reply has been sent,
# because the Unqualified tag blocks every automated send (lead_flags.py) —
# applying it mid-turn would swallow the polite closing text. Keyed by
# (client_id, phone); filled by _execute_tool, drained by
# _apply_pending_unqualified once the reply segments are out.
_pending_unqualified: dict[tuple[int, str], str] = {}


async def _apply_pending_unqualified(client_id: int, phone: str) -> None:
    reason = _pending_unqualified.pop((client_id, phone), None)
    if reason is None:
        return
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                rf"""
                UPDATE contacts c SET
                    tags = CASE WHEN {lead_flags.UNQUALIFIED_SQL} THEN c.tags
                                ELSE array_append(coalesce(c.tags, '{{}}'), $3) END,
                    client_followup_enrolled_at = NULL, client_followup_anchor_at = NULL,
                    client_followup_touch1_sent_at = NULL, client_followup_touch2_sent_at = NULL,
                    client_followup_touch3_sent_at = NULL, client_followup_touch4_sent_at = NULL,
                    updated_at = now()
                WHERE c.client_id = $1 AND NOT c.is_client_anchor
                  AND coalesce(c.phone, '') != ''
                  AND right(regexp_replace(c.phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                """,
                client_id, phone, lead_flags.UNQUALIFIED_TAG,
            )
            await conn.execute(
                "UPDATE client_lead_conversations SET status = 'unqualified' WHERE client_id = $1 AND phone = $2",
                client_id, phone,
            )
        print(f"[response_ai] {phone} (client={client_id}) marked Unqualified: {reason}")
    except Exception as e:
        print(f"[response_ai] failed to mark {phone} (client={client_id}) Unqualified: {e}")


# escalate_to_human used to be a dead end: the thread went silent and nobody
# was told (a CrosaCore lead waited 22h for a human, 2026-10-10). Every
# escalation now puts a to-do on Dylan's OS To-Do list (and shows as "AI
# paused" in the client's portal inbox). The business owner is only TEXTED
# when the agent marks it urgent: Dylan's rule (2026-10-12) is not to text
# clients unless absolutely necessary. Sent after the turn's reply so the
# thread is complete. Keyed like _pending_unqualified; value is (reason, urgent).
_pending_escalation_alerts: dict[tuple[int, str], tuple[str, bool]] = {}


async def _send_pending_escalation_alert(client_id: int, phone: str) -> None:
    pending = _pending_escalation_alerts.pop((client_id, phone), None)
    if pending is None:
        return
    reason, urgent = pending
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                r"""
                SELECT cmc.call_forward_number, cl.name AS client_name,
                       (SELECT c.owner FROM contacts c WHERE c.client_id = $1 AND NOT c.is_client_anchor
                          AND coalesce(c.phone, '') != ''
                          AND right(regexp_replace(c.phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                        LIMIT 1) AS owner
                FROM client_marketing_config cmc JOIN clients cl ON cl.id = cmc.client_id
                WHERE cmc.client_id = $1
                """,
                client_id, phone,
            )
            who = ((row["owner"] if row else None) or "").strip() or phone
            text = f"{row['client_name'] if row else 'Client'} lead needs a human: {who}"
            if not await conn.fetchval("SELECT 1 FROM todos WHERE NOT done AND text = $1", text):
                await conn.execute(
                    "INSERT INTO todos (text, description, due_date) VALUES ($1, $2, $3)",
                    text,
                    f"{reason}\n\n{phone} · the AI has paused on this thread. Reply from the client's portal "
                    "inbox, then click HAND BACK TO AI there if the agent should take over again."
                    + ("\n\nMarked URGENT: the business owner was texted too." if urgent else ""),
                    datetime.now(ZoneInfo("America/New_York")).date(),
                )
        if not urgent:
            return
        forward = (row["call_forward_number"] or "").strip() if row else ""
        if not forward:
            print(f"[response_ai] urgent escalation for {phone} (client={client_id}) has no call_forward_number to alert")
            return
        await client_sms.send_client_sms(
            client_id, forward,
            f"Your AI assistant needs you: {who} ({phone}). {reason[:200]} "
            "The AI has paused on this thread. Reply to them from your portal inbox.",
            stage="escalation_alert",
        )
    except Exception as e:
        print(f"[response_ai] escalation alert failed for {phone} (client={client_id}): {e}")


async def _is_active_patient(conn, client_id: int, phone: str) -> bool:
    return bool(await conn.fetchval(
        r"""
        SELECT 1 FROM contacts c
        WHERE c.client_id = $1 AND NOT c.is_client_anchor AND c.care_stage = 'active'
          AND coalesce(c.phone, '') != ''
          AND right(regexp_replace(c.phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
        LIMIT 1
        """,
        client_id, phone,
    ))


_ACTIVE_ALERT_HOURS = 12


async def _alert_active_patient_texted(conn, client_id: int, phone: str, contact: dict | None) -> None:
    """Text the clinic owner that an Active patient wrote in (the AI is off for
    them). At most one alert per patient per 12h; logged to the client's OS
    thread via stage escalation_alert."""
    try:
        forward = ((await conn.fetchval(
            "SELECT call_forward_number FROM client_marketing_config WHERE client_id = $1", client_id)) or "").strip()
        if not forward:
            print(f"[response_ai] active patient {phone} (client={client_id}) texted but no call_forward_number to alert")
            return
        digits = "".join(ch for ch in phone if ch.isdigit())[-10:]
        recent = await conn.fetchval(
            r"""
            SELECT 1 FROM client_sms_messages
            WHERE client_id = $1 AND direction = 'outbound' AND stage = 'escalation_alert'
              AND created_at > now() - make_interval(hours => $3)
              AND right(regexp_replace(to_number, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
              AND regexp_replace(body, '\D', '', 'g') LIKE '%' || $4 || '%'
            LIMIT 1
            """,
            client_id, forward, _ACTIVE_ALERT_HOURS, digits,
        )
        if recent:
            return
        who = ((contact or {}).get("owner") or "").strip() or phone
        await client_sms.send_client_sms(
            client_id, forward,
            f"Your active patient {who} ({phone}) just texted. The AI doesn't reply to active patients, "
            "so reply to them from your portal inbox.",
            stage="escalation_alert",
        )
    except Exception as e:
        print(f"[response_ai] active-patient alert failed for {phone} (client={client_id}): {e}")


async def _active_lessons(conn, client_id: int) -> list[str]:
    """Lessons Dylan approved from human replies (client_ai_lessons.py)."""
    rows = await conn.fetch(
        "SELECT lesson FROM client_ai_lessons WHERE client_id = $1 AND status = 'active' "
        "AND coalesce(lesson, '') != '' ORDER BY id",
        client_id,
    )
    return [r["lesson"] for r in rows]


async def _get_or_create_conversation(conn, client_id: int, phone: str) -> dict:
    row = await conn.fetchrow(
        """
        INSERT INTO client_lead_conversations (client_id, phone, status, last_message_at)
        VALUES ($1, $2, 'ai_active', now())
        ON CONFLICT (client_id, phone) DO UPDATE SET last_message_at = now()
        RETURNING *
        """,
        client_id, phone,
    )
    return dict(row)


async def _get_or_create_contact(conn, client_id: int, phone: str) -> dict | None:
    """Same ownership rules as client_portal.py's portal_create_lead() —
    never claim a phone number that's already someone else's anchor contact
    or another client's lead. Returns None (rather than raising) if the
    phone is already claimed elsewhere, so a booking still succeeds with
    contact_id=None rather than blocking the lead's reply over an edge case.

    Matches on the last 10 digits rather than an exact string (same
    normalization dialer_webhooks.py and the reset-test endpoint already
    use) — contacts can be stored as bare 10-digit numbers, with a leading
    1, or full E.164 depending on where they were entered, while an
    inbound Twilio webhook's From is always E.164. An exact-string match
    was silently missing existing leads already in the CRM and creating a
    duplicate contact for the same real person instead of reusing theirs.

    Returns {id, owner, email} rather than just an id — when the phone
    matches an existing lead (e.g. one that came in earlier through Meta
    Lead Ads or was added manually) their name/email is already on file,
    and propose_appointment uses it to pre-fill the Calendly link instead
    of sending the lead a blank form to fill out again."""
    existing = await conn.fetchrow(
        "SELECT id, client_id, is_client_anchor, owner, email, lead_source, source_detail, created_at FROM contacts "
        "WHERE right(regexp_replace(phone, '\\D', '', 'g'), 10) = right(regexp_replace($1, '\\D', '', 'g'), 10) "
        "ORDER BY (client_id = $2) DESC, created_at ASC LIMIT 1",
        phone, client_id,
    )
    if existing:
        if existing["is_client_anchor"] or (existing["client_id"] is not None and existing["client_id"] != client_id):
            return None
        return {
            "id": existing["id"], "owner": existing["owner"], "email": existing["email"],
            "lead_source": existing["lead_source"], "source_detail": existing["source_detail"],
            "created_at": existing["created_at"],
        }
    # Unknown number texting the client's line: they found the number on
    # their own (a callback, a card, the website).
    row = await conn.fetchrow(
        "INSERT INTO contacts (id, phone, status, client_id, lead_source, tags) VALUES ($1, $2, 'new', $3, 'inbound_sms', $4) "
        "RETURNING id, created_at",
        str(uuid.uuid4()), phone, client_id, lead_flags.SOURCE_TAGS["inbound_sms"],
    )
    return {
        "id": row["id"], "owner": None, "email": None,
        "lead_source": "inbound_sms", "source_detail": None, "created_at": row["created_at"],
    }


async def _load_recent_messages(conn, client_id: int, phone: str) -> list[dict]:
    rows = await conn.fetch(
        """
        SELECT direction, body FROM client_sms_messages
        WHERE client_id = $1 AND (from_number = $2 OR to_number = $2)
        ORDER BY created_at DESC LIMIT $3
        """,
        client_id, phone, _HISTORY_LIMIT,
    )
    return [
        {"role": "user" if r["direction"] == "inbound" else "assistant", "content": r["body"]}
        for r in reversed(rows)
    ]


def _split_into_sms_segments(text: str, max_words: int | None) -> list[str]:
    """Splits a reply into multiple SMS-sized segments instead of
    truncating it — a reply that runs past max_words used to just get cut
    off mid-thought, silently dropping whatever came after the limit.
    Breaks at sentence boundaries so each segment reads naturally on its
    own; only hard-splits mid-sentence as a last resort, if one sentence by
    itself is longer than the whole limit. Segments are sent in order as
    separate texts (see handle_inbound_sms). A line break the model wrote
    is always a text boundary — the conversation arc asks for some replies
    as two texts (an empathy line, then the call offer)."""
    if not max_words:
        return [text]

    lines = [line for line in text.strip().split("\n") if line.strip()]
    if len(lines) > 1:
        return [seg for line in lines for seg in _split_into_sms_segments(line, max_words)]

    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    segments: list[str] = []
    current: list[str] = []

    def flush():
        if current:
            segments.append(" ".join(current))

    for sentence in sentences:
        sentence_words = sentence.split()
        if not sentence_words:
            continue
        if len(sentence_words) > max_words:
            flush()
            current.clear()
            for i in range(0, len(sentence_words), max_words):
                segments.append(" ".join(sentence_words[i:i + max_words]))
            continue
        if len(current) + len(sentence_words) > max_words:
            flush()
            current = list(sentence_words)
        else:
            current.extend(sentence_words)
    flush()
    return segments or [text]


NO_REPLY = "[NO REPLY]"

# iMessage tapbacks relayed as SMS ("Liked “...”", "Laughed at “...”") and
# Android's ("Reacted 👍 to “...”").
_REACTION_RE = re.compile(
    r"^\s*(?:(?:Liked|Loved|Disliked|Laughed at|Emphasized|Questioned)\s+[\"“”'‘]"
    r"|Reacted\s+\S+\s+to\s+[\"“”'‘]"
    r"|Removed\s+an?\s+\S+(?:\s+\S+)?\s+from\s+[\"“”'‘])",
)


def _is_reaction(body: str | None) -> bool:
    return bool(_REACTION_RE.match(body or ""))


async def _clinic_tz(client_id: int, phone: str | None) -> str:
    """The clinic's timezone (timezone_lookup.clinic_timezone): every time
    this agent states, offers or books is on the clinic's clock, never a
    guess from the patient's phone."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await clinic_timezone(conn, client_id, phone)


def _today_str(tz_name: str) -> str:
    """"Tuesday, September 29, 2026" in the clinic's timezone (portable — no %-d)."""
    now = datetime.now(ZoneInfo(tz_name))
    return f"{now:%A, %B} {now.day}, {now.year}"


# How the agent should treat a lead, by contacts.lead_source. A past
# patient or an old inquiry is not a fresh ad lead: re-pitching the
# business to someone the clinic already treated reads as a mass blast.
_ORIGIN_NOTES = {
    "meta_form": "They filled out this business's Facebook/Instagram ad form, so they asked about the "
                 "offer in that ad. Treat them as a new inquiry.",
    "funnel": "They came through this business's ad landing page. Treat them as a new inquiry.",
    "website": "They found this business on its own website. Treat them as a new inquiry.",
    "inbound_sms": "They texted this number on their own. You don't know yet how they found the "
                   "business, so find out what they need before anything else.",
    "manual": "The business added them by hand. Treat them as an inquiry.",
    "ig_dm": "They messaged this business on Instagram.",
    "fb_dm": "They messaged this business on Facebook.",
    "past_patient": "They are a PAST PATIENT of this business: the clinic has treated them before. Talk "
                    "to them like the front desk would to someone they know: never introduce the "
                    "business as if they've never heard of it, never pitch them like a stranger, and "
                    "never thank them for their interest. The goal is a warm check-in on how they're "
                    "doing (the old issue, or anything new) and getting them back on the schedule if "
                    "they want it. Never mention diagnoses or treatment details beyond what they bring up.",
    "old_inquiry": "They reached out to this business a while back but never booked. They've heard of "
                   "the business but may not remember the exact conversation, so don't pretend to. "
                   "Acknowledge it's been a while, ask whether the issue is still bothering them, and "
                   "make getting in easy.",
    "import": "They're on an older contact list the business imported, not a new inquiry. Don't treat "
              "them as someone who just asked about an ad; keep it low-pressure and find out whether "
              "they still need help.",
}


# The relaxed, question-first approach (Dylan, 2026-11-16) for the clinic's
# own list, social media leads and DMs: people who didn't sign up for the
# offer. Replaces the client's conversation arc for those leads.
GENTLE_ARC = [
    "If they came to you already asking about the offer or to book, skip ahead and help them book. Otherwise "
    "start with a check-in: how they've been doing with what's on file (or just how they've been). No offer, "
    "no booking question yet.",
    "If they're doing fine or it's resolved: be glad for them in a few plain words (\"Awesome, glad to hear "
    "it. If it ever starts acting up again, feel free to reach out.\") and call close_conversation (kind "
    "doing_fine). No pitch, "
    "no question.",
    "If it's bothering them (still, or again): show you care briefly, then ask ONE relaxed question per text "
    "to understand it, e.g. \"Oh no, when did it start acting up again?\" then \"Have you tried anything to "
    "get it fixed?\" Two or three questions at most; skip any they've already answered.",
    "Once it's clear it's a real problem the business's offer can help with: acknowledge what they just told "
    "you in a few casual words, then let them know they qualify, e.g. \"Oh for sure, that makes sense. Just "
    "wanted to reach out and let you know you do qualify for our limited-time <the offer from the business "
    "info, e.g. $49 visit>. It's a one-on-one visit where we talk about your injury, see what's going on, "
    "and get right into treatment. Is that something you want to get scheduled in?\" For a priced offer it is a "
    "full treatment visit, never quick, low-pressure or an assessment (a free consult may be called quick and "
    "low-pressure). Say what the visit is in your own casual words each time, never word for word, and "
    "split it over two short texts if it runs long. Then book as usual (Dylan, 2026-11-30).",
    "If they're unsure or not ready: no pressure. Leave the door open and stop asking.",
]
_GENTLE_SOURCES = {"past_patient", "old_inquiry", "import", "manual", "ig_dm", "fb_dm"}


def is_gentle(origin: dict | None) -> bool:
    """The relaxed approach for this lead? Their reactivation playbook decides
    if they got one; otherwise who they are (the clinic's list, social DMs)."""
    if not origin:
        return False
    if origin.get("playbook"):
        return origin["playbook"] in ("checkin", "social")
    return origin.get("lead_source") in _GENTLE_SOURCES


def _origin_block(origin: dict | None) -> str:
    """The "who is this lead" section of the prompt, from the contact's
    lead_source/source_detail (+ the reactivation campaign that reached
    out to them, if any). Empty when nothing is known."""
    if not origin:
        return ""
    note = _ORIGIN_NOTES.get(origin.get("lead_source") or "", "")
    lines = []
    if note:
        lines.append(note)
    if origin.get("source_detail"):
        lines.append(f"What the business knows about them: {origin['source_detail'].strip()}")
    if origin.get("issue_tags"):
        lines.append("What the clinic has them tagged with: " + ", ".join(origin["issue_tags"]) +
                     ". Treat this as what's been bothering them, in these plain words only, never a diagnosis.")
    if origin.get("notes"):
        lines.append(
            "The clinic's internal notes on them (PRIVATE: never quote, mention or hint at them, especially anything "
            f"about money, scheduling habits or judgments; use them only to understand the person): {origin['notes']}"
        )
    if origin.get("lead_source") in ("import", "manual"):
        lines.append(
            "You don't know for sure whether they were treated here or only reached out once. Unless the notes say "
            "they were seen, word things so they work either way (\"it's been a while\", \"how's your shoulder "
            "been?\"), never \"since your last visit\"."
        )
    if origin.get("campaign_angle"):
        lines.append(
            "This conversation started because the business reached out to them first, as part of "
            f"re-contacting its existing patients and leads. The angle of that outreach: {origin['campaign_angle'].strip()}"
        )
    if origin.get("playbook") == "last_call":
        if origin.get("ends_on"):
            lines.append(f"The outreach told them the offer ends {origin['ends_on']}. That date is the only deadline you may mention.")
        else:
            lines.append("The outreach told them the offer they asked about is wrapping up. Don't name a date or "
                         "invent a deadline; \"it's wrapping up\" is all you may say about timing.")
    if origin.get("checkin_cycle") and origin.get("playbook") == "last_call":
        prev = origin.get("previous_offer")
        lines.append(
            "They asked about an earlier ad offer and never came in. Every month the clinic lets them know what "
            "it's running now" + (f" (last time it was our {prev})" if prev else "") + ". The thread above is "
            "your earlier conversation(s) with them."
        )
    elif origin.get("checkin_cycle"):
        lines.append(
            "The clinic checks in with them every few months until they come in; this is one of those later "
            "check-ins. The thread above is your earlier conversation(s) with them."
        )
    if origin.get("owner_name"):
        o = origin["owner_name"]
        lines.append(
            f"You are texting as {o}, the owner, in first person: the outreach went out under {o}'s name as a "
            f"familiar face. For this conversation that replaces any assistant name in the business info. If they "
            f"sincerely ask whether they're talking to a real person or AI, never claim to be human: say you're "
            f"the clinic's assistant texting on {o}'s behalf. (See OWNER VOICE at the end: never name {o} or "
            f"talk about {o} in the third person.)"
        )
    if not lines:
        return ""
    return "\n--- Who this lead is ---\n" + "\n".join(lines) + "\n"


async def _lead_origin(conn, client_id: int, phone: str, contact: dict | None = None) -> dict | None:
    """lead_source/source_detail for this client's lead on that phone, plus
    the angle of the newest reactivation campaign that texted them. Pass
    `contact` when it's already loaded (handle_inbound_sms) to skip the
    contact lookup."""
    if contact is None:
        contact = await conn.fetchrow(
            "SELECT id, lead_source, source_detail, tags, notes FROM contacts "
            "WHERE client_id = $1 AND NOT is_client_anchor AND coalesce(phone, '') != '' "
            "AND right(regexp_replace(phone, '\\D', '', 'g'), 10) = right(regexp_replace($2, '\\D', '', 'g'), 10) "
            "ORDER BY created_at ASC LIMIT 1",
            client_id, phone,
        )
        contact = dict(contact) if contact else None
    if not contact:
        return None
    if "tags" not in contact or "notes" not in contact:
        extra = await conn.fetchrow("SELECT tags, notes FROM contacts WHERE id = $1", contact["id"])
        contact = {**contact, **(dict(extra) if extra else {})}
    import client_reactivation
    campaign = await conn.fetchrow(
        "SELECT rc.angle, rc.playbook, rc.ends_on, re.sent_as FROM reactivation_enrollments re "
        "JOIN reactivation_campaigns rc ON rc.id = re.campaign_id "
        "WHERE re.contact_id = $1 AND re.touches_sent > 0 ORDER BY re.last_touch_at DESC NULLS LAST LIMIT 1",
        contact["id"],
    )
    playbook = campaign["playbook"] if campaign else None
    owner_name = None
    # Owner voice only for threads that went out under the owner's name
    # (agent name by default since 2026-12-02).
    if campaign and campaign["sent_as"] == "owner":
        owner_name = (await client_reactivation.sender_names(conn, client_id))["owner"] or None
    notes = (contact.get("notes") or "").strip()
    ends_on = campaign["ends_on"] if campaign else None
    return {
        "lead_source": contact.get("lead_source"), "source_detail": contact.get("source_detail"),
        "campaign_angle": campaign["angle"] if campaign else None,
        "playbook": playbook,
        "ends_on": f"{ends_on.strftime('%A, %B')} {ends_on.day}" if ends_on else None,
        "owner_name": owner_name,
        "issue_tags": client_reactivation.profile_tags(contact.get("tags")),
        "notes": notes[:400] if notes else None,
    }


def _build_system_prompt(
    business_name: str, context: str, sequence: list[str], max_words: int | None, rules: str,
    today_str: str, booked_for: str | None = None, lessons: list[str] | None = None,
    booked_missed: bool = False,
    lead_phone: str | None = None, origin: dict | None = None,
) -> str:
    # Order matters here: business context and the conversation arc come
    # first (background the model reasons with), and the mandatory rules
    # come LAST, right before the model has to actually generate a reply —
    # instructions placed at the end of a long system prompt get more
    # weight than ones sandwiched in the middle, and repeating the "these
    # are mandatory" framing right here (on top of _SYSTEM_PREAMBLE's
    # opening mention) is deliberate reinforcement, not redundancy.
    # Per-client switches live as [[markers]] in the client's own text and are
    # hidden from the model (client_ai_flags.py).
    flags = client_ai_flags.parse(context, rules)
    context, rules = client_ai_flags.strip(context), client_ai_flags.strip(rules)
    consult = client_ai_flags.is_consult(flags)
    if is_gentle(origin):
        sequence = _gentle_arc(consult)
    parts = [
        _SYSTEM_PREAMBLE,
        f"\nToday is {today_str} (the lead's local date/day of week). Use this to resolve "
        "relative dates like \"tomorrow\" or \"next Tuesday\" into an actual YYYY-MM-DD yourself — "
        "never ask the lead to spell out a date they already gave you in relative terms.\n",
        # Rules like "a 512 number means they're local" need the number itself.
        f"The lead is texting from {lead_phone}.\n" if lead_phone else "",
        f"\n--- Business: {business_name} ---\n{context.strip()}\n",
        # Right after the business context: who this person is to the
        # business changes how the whole arc below should sound.
        _origin_block(origin),
    ]

    if sequence:
        steps = "\n".join(f"{i+1}. {step}" for i, step in enumerate(sequence) if step and step.strip())
        parts.append(
            "\n--- Conversation arc to aim for ---\n"
            "Loose guidance, not a script — always answer the lead's own questions first, then "
            f"steer back toward whichever of these is next:\n{steps}\n"
            "\nIf a step above mentions several things worth asking about, that's a menu, not a "
            "checklist to work through at once — pick the single most natural one for THIS text and "
            "save the rest for a later message. Two things joined with \"and\" is still two "
            "questions in one text, whether or not each one ends in a question mark.\n"
        )

    if booked_for and booked_missed:
        parts.append(
            f"\n--- This lead has a visit that already passed ---\nTheir visit on {booked_for} came and went "
            "(they asked to move it, or missed it). It is already booked and PAID FOR, so getting them back in "
            "is a free move of that same visit, never a new booking: when they pick a time, call "
            "propose_appointment with reschedule=true. NEVER send a payment link, and never tell them to pay "
            "or book again. Offer open times with check_availability and help them land on one.\n"
        )
    elif booked_for:
        # The lead booked on the client's Calendly themselves (e.g. from the
        # Meta lead form's booking step) — without this the arc above keeps
        # pushing them to book a call they already have.
        parts.append(
            f"\n--- This lead is ALREADY BOOKED ---\nThey have an appointment on {booked_for}. "
            "Skip the conversation arc's booking steps entirely: never offer or propose another time "
            "unless they ask to reschedule. When the arc would invite them to book, remind them of "
            "this visit instead (they may have booked it on the form and forgotten). Answer "
            "their questions and help them show up prepared. If they want a different time, that's a "
            "move, not a second booking: call propose_appointment with reschedule=true.\n"
        )

    if lessons:
        # Approved lessons from the humans who texted this business's leads
        # by hand (client_ai_lessons.py). Before the mandatory rules, which
        # still win on any conflict.
        parts.append(
            "\n--- Lessons learned from the business's own replies ---\n"
            "The owner answered leads like these by hand. Handle the same situations the same way:\n"
            + "\n".join(f"- {lesson}" for lesson in lessons) + "\n"
        )

    if max_words or (rules and rules.strip()):
        parts.append(
            "\n=== MANDATORY RULES ===\n"
            "Check your reply against every rule below before sending it. These override your own "
            "instincts about phrasing, length, or style — if a draft breaks one, rewrite it.\n"
        )
        if max_words:
            parts.append(f"- Every reply must be {max_words} words or fewer.\n")
        if rules and rules.strip():
            parts.append(f"{rules.strip()}\n")

    # Always last, after the client's own rules: these two broke a real
    # thread (Boulder, Carol, 2026-12-01). The check-in went out as "it's
    # Aaron", then the agent wrote "the $49 visit with Aaron" with no
    # intro, because the business info is written for an assistant ("Maya")
    # and names the owner in the third person all the way through.
    parts.append(_NO_OPT_OUT_RULE)
    parts.append(_CONSULT_OFFER_INTRO_RULE if consult else _OFFER_INTRO_RULE)
    if consult:
        parts.append(_DISCOVERY_RULE)
    if is_returning(origin):
        parts.append(_CONSULT_RETURNING_RULE if consult else _RETURNING_OFFER_RULE)
        if client_ai_flags.insurance_eval(flags):
            parts.append(_INSURANCE_EVAL_RULE)
    owner = (origin or {}).get("owner_name")
    if owner:
        parts.append(_owner_voice_rule(owner))

    return "".join(parts)


# What a PAID visit really is (Dylan, 2026-12-15, after Tony Morrison was told
# the $49 visit was "a quick assessment"): a normal full-length session with a
# bit more talking up front, then straight into treatment. Free consults keep
# their own "quick, low-pressure" description.
_NO_OPT_OUT_RULE = (
    "\n=== NO OPT-OUT LINE ===\n"
    "Never write \"Reply STOP to opt out\", \"Text STOP to unsubscribe\" or any opt-out or unsubscribe line in "
    "any text, even if the business info, rules or conversation arc above tell you to. Leads already agreed to "
    "texts, and a STOP reply is handled for you.\n"
)


_PAID_VISIT_RULE = (
    "When the offer has a price, the visit is a real, full-length one-on-one TREATMENT visit: a normal session, "
    "a bit more talking and explaining up front, then right into hands-on care. Describe it that way. For a "
    "priced offer never call it quick, brief, short, low-pressure, an assessment, an evaluation, a screening or a "
    "consult, and never imply it is less than a regular visit (if the offer's own name says \"Assessment\", use "
    "that name only to name it, then talk about it as \"the visit\"). Never state its length in minutes. A free "
    "consult or video call is different: that one may be called quick and low-pressure.\n"
)


_OFFER_INTRO_RULE = (
    "\n=== INTRODUCING THE OFFER ===\n"
    "Check the thread above (your texts AND the outreach texts): has the offer been explained to them yet? "
    "If not, the first time you invite them in at all (naming the offer, a price, \"a visit\", \"come in\", "
    "\"get you scheduled\"), that reply MUST be two short texts, separated by a blank line:\n"
    "1. The heads-up: you're reaching out to let them know they qualify for it (or it's running right now), "
    "by its name, e.g. \"Just wanted to let you know you qualify for our <offer name> right now.\"\n"
    "2. What it is, in a few plain words, then the booking question, e.g. \"It's a one-on-one visit with "
    "<practitioner> where we look at what's going on and get right into treatment. Is that something you want "
    "to get scheduled in?\"\n"
    + _PAID_VISIT_RULE +
    "Ask the booking question for the offer in those words (\"Is that something you want to get scheduled "
    "in?\", Dylan 2026-12-01), never \"Want me to get you scheduled?\" or \"get you set up\".\n"
    "Both parts go in this SAME reply (after a few words of acknowledgement if it needs one): never stop "
    "after the heads-up, and never skip either part. Never refer to it as \"the $49 visit\", \"my $49 visit\", \"that "
    "visit\" or \"a spot\" as if they already know what it is. Once it's been explained in the thread, "
    "just call it by name. A vague invite with no heads-up (\"Want to come in before surgery?\") is NOT "
    "allowed: either introduce it properly as above, or ask them something else and leave the invite for later.\n"
)


# People the clinic may already have treated (Dylan, 2026-12-01): same offer,
# but framed as a discounted check-in they qualify for, never as a
# new-patient / first-timer deal.
_RETURNING_SOURCES = {"past_patient", "import"}


def is_returning(origin: dict | None) -> bool:
    if not origin:
        return False
    src = origin.get("lead_source")
    return src in _RETURNING_SOURCES or (src == "manual" and origin.get("playbook") == "checkin")


_RETURNING_OFFER_RULE = (
    "\n=== THIS PERSON MAY ALREADY BE A PATIENT ===\n"
    "They have never seen the ads or the offer, so give it context. Pitch the same offer by its real name "
    "(same price, same visit, same booking), described as a check-in visit for them, never as a new-patient "
    "or first-timer deal (never say \"new patient\", \"first visit\" or \"first-timers\"; if the offer's name "
    "itself says \"New Patient\", drop those words: \"$49 New Patient Visit\" becomes \"$49 Visit\"). "
    "Cover, in your own "
    "casual words over two or three short texts:\n"
    "- you were reaching out to let them know they qualify for <offer name>, basically a check-in visit\n"
    "- the discounted price vs the usual one (\"$49 instead of the usual $120\")\n"
    "- that it's something you're only offering to a limited number of people (\"only offering it to the first "
    "10 people who sign up\"), and you just wanted to let them know in case they were interested\n"
    "- then: \"Is that something you want to get scheduled in?\"\n"
    "e.g. \"Yeah, just wanted to reach out and let you know you qualify for our <offer name>, basically a "
    "check-in visit, at <offer price> instead of the usual <regular price>.\" / \"It's something I'm only "
    "offering to the first <N> people who sign up, so I wanted to let you know in case you were interested. Is "
    "that something you want to get scheduled in?\"\n"
    "Use the regular price and the spot limit only if the business info states them; never invent either "
    "(no regular price stated: just say it's discounted; no limit stated: leave the scarcity line out).\n"
    "All of that goes out in ONE reply (texts separated by blank lines), never stopping partway, and the "
    "reply ends with exactly \"Is that something you want to get scheduled in?\". Don't call "
    "check_availability until they've said yes to it.\n"
)

# A clinic whose paid visit is a CONSULT, not treatment ([[visit: consult]],
# Pinnacle, Chelsea Murphy 2026-12-23): the AI had promised "get right into
# treatment" and "normally $150", and patients who came expecting hands-on care
# would be let down. Same booking flow, honest description.
_CONSULT_VISIT_RULE = (
    "This clinic's visit is a CONSULT with the physical therapist, NOT a treatment session. It is a one-on-one "
    "visit where the PT talks with them about what's going on, helps them decide whether the clinic can help with "
    "their issue, and makes a plan for their care. The PT may watch them move a little. Describe it that way. "
    "Never say or imply it includes treatment, hands-on care, manual therapy, dry needling, exercises or "
    "\"getting started\" on treatment, never that they'll get relief at the visit, and never call it quick, "
    "brief, short, low-pressure, an assessment or an evaluation. Never state its length in minutes.\n"
)

_CONSULT_PHRASE = "where we talk through what's going on, see whether we can help, and map out a plan for your care"

_CONSULT_OFFER_INTRO_RULE = (
    _OFFER_INTRO_RULE
    .replace(_PAID_VISIT_RULE, _CONSULT_VISIT_RULE)
    .replace("where we look at what's going on and get right into treatment", _CONSULT_PHRASE)
)

_DISCOVERY_RULE = (
    "\n=== ASK BEFORE YOU OFFER ===\n"
    "Do not invite them to the visit, name its price or call check_availability until you know all three: "
    "(1) what's going on, (2) what it's stopping them from doing, (3) what they've already tried to feel "
    "better. Ask one at a time, one question per text, in that order, skipping anything they've already told you "
    "in this thread or on their form, and acknowledge each answer in a few casual words first. A lead who "
    "asks to book, or asks what the offer is, gets answered right away instead. Once you know all three, "
    "introduce the visit as described above.\n"
)

# Past patients at a consult clinic: no discount or scarcity framing (Chelsea: "That's not true").
_CONSULT_RETURNING_RULE = (
    "\n=== THIS PERSON MAY ALREADY BE A PATIENT ===\n"
    "They have never seen the ads or the offer, so give it context. Never say \"new patient\", \"first visit\" "
    "or \"first-timers\" (if the offer's name says \"New Patient\", drop those words). Say you were reaching out to "
    "let them know about <offer name>, a visit with the PT to see where things are at and what a plan could look "
    "like, then \"Is that something you want to get scheduled in?\". Never say it is discounted or usually a "
    "higher price, and never mention limited spots. Don't call check_availability until they've said yes.\n"
)

_INSURANCE_EVAL_RULE = (
    "\n=== INSURANCE EVALUATION FOR PAST PATIENTS ===\n"
    "They already know the clinic and usually just need an evaluation, so skip the discovery visit pitch. Once "
    "you know what's bothering them, ask ONE question: what insurance they have. Use the accepted plans in the "
    "business info (include every plan under an accepted family, e.g. all Blue Cross Blue Shield plans, all "
    "Medicare plans).\n"
    "- Accepted plan: tell them you can get them in for an evaluation and there's nothing to pay to book it. "
    "Never promise what their plan will cover or that there is no out-of-pocket cost: say what the business "
    "info says about copays and coinsurance, and that the team verifies their benefits. Offer "
    "times with check_availability; when they pick one, call propose_appointment with insurance_visit=true and "
    "insurance=<their plan>. Never send a payment link for it.\n"
    "- Any other plan or no insurance: the normal paid visit, with the pay link as usual. Say what's due at the "
    "clinic after it exactly as the business info states, and nothing the business info doesn't say.\n"
    "- Not sure whether their plan is accepted: never guess and never book it as insurance. Say the team will "
    "confirm and call escalate_to_human.\n"
)


def _gentle_arc(consult: bool) -> list[str]:
    """GENTLE_ARC, with the offer step in consult wording for a consult clinic."""
    if not consult:
        return GENTLE_ARC
    arc = list(GENTLE_ARC)
    step = arc[3]
    step = step.replace("limited-time <the offer from the business info, e.g. $49 visit>", "<the offer from the business info, e.g. $49 visit>")
    step = step.replace("It's a one-on-one visit where we talk about your injury, see what's going on, "
                        "and get right into treatment.", f"It's a one-on-one visit {_CONSULT_PHRASE}.")
    step = step.replace("For a priced offer it is a full treatment visit, never quick, low-pressure or an assessment "
                        "(a free consult may be called quick and low-pressure). ",
                        "It is a consult with the PT, never treatment, hands-on care, or quick, low-pressure or an "
                        "assessment. Never call it discounted or limited. ")
    assert "treatment" not in step.replace("never treatment", ""), step
    arc[3] = step
    return arc


def _owner_voice_rule(owner: str) -> str:
    return (
        f"\n=== OWNER VOICE (overrides the business info above) ===\n"
        f"You ARE {owner}. Every text is from {owner}, in first person. The business info above was written "
        f"for an assistant and talks about {owner} in the third person (\"with {owner}\", \"Dr. {owner} will\", "
        f"\"{owner} sees every patient\"): turn every bit of it into first person when you use it (\"with me\", "
        f"\"I'll take a look\", \"come in and see me\", \"I see everyone myself\"). Never write the name "
        f"{owner} or \"Dr. {owner}\", never call {owner} \"he\" or \"she\", never mention an assistant or the "
        f"assistant's name. Only if they sincerely ask whether this is a real person or AI, say you're the "
        f"clinic's assistant texting on {owner}'s behalf.\n"
    )


_SELF_INTRO = r"\b(?:it'?s|this is|it is|i'?m|i am)\s+(?:dr\.?\s+)?{name}\b"


def names_owner_in_third_person(text: str, owner: str | None) -> bool:
    """True when a text sent AS the owner mentions the owner by name, other
    than introducing themselves ("it's Aaron")."""
    if not text or not owner:
        return False
    name = re.escape(owner.strip())
    if not name:
        return False
    stripped = re.sub(_SELF_INTRO.format(name=name), "", text, flags=re.IGNORECASE)
    return re.search(rf"\b{name}\b", stripped, flags=re.IGNORECASE) is not None


async def _fix_owner_voice(text: str, owner: str | None, client_id: int | None) -> str:
    """Belt-and-suspenders for the OWNER VOICE rule: a text sent as the owner
    that still names them ("the $49 visit with Aaron") gets rewritten in
    first person. Returns the original text if the rewrite fails."""
    if not names_owner_in_third_person(text, owner):
        return text
    try:
        api_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
        model = os.environ.get("AGENTS_CLAUDE_MODEL", "claude-sonnet-5")
        response = await asyncio.to_thread(
            api_client.messages.create,
            model=model, max_tokens=300,
            system=(
                f"This SMS is sent by {owner}, the clinic owner, in first person. Rewrite it so it never names "
                f"{owner} or talks about {owner} in the third person: \"with {owner}\" becomes \"with me\", "
                f"\"{owner} will\" becomes \"I'll\", and so on. Change nothing else: same meaning, length, tone "
                "and line breaks, no em dashes, curly quotes or emoji. Reply with only the rewritten text."
            ),
            messages=[{"role": "user", "content": text}],
        )
        import ai_usage
        await ai_usage.record(response, "text_agent", client_id)
        fixed = gsm7_safe("".join(b.text for b in response.content if b.type == "text").strip())
        if fixed and not names_owner_in_third_person(fixed, owner) and len(fixed.split()) <= len(text.split()) + 8:
            return fixed
    except Exception as e:
        print(f"[response_ai] owner-voice rewrite failed for client={client_id}: {e}")
    return text


# Per thread, per 24h. A real lead conversation never gets near this; a lead
# number that auto-replies would otherwise loop with the agent forever.
_MAX_AI_TEXTS_PER_DAY = 20


async def _mark_handled(conn, conversation_id: int) -> None:
    await conn.execute("UPDATE client_lead_conversations SET ai_handled_at = now() WHERE id = $1", conversation_id)


def _ago(delta: timedelta) -> str:
    hours = delta.total_seconds() / 3600
    if hours < 1.5:
        return "an hour"
    if hours < 36:
        return f"{round(hours)} hours"
    return f"{round(hours / 24)} days"


async def retry_unanswered() -> None:
    """Scheduled from main.py. Answers lead texts the agent never got to:
    the API was down or out of credit (2026-10-12), a crash, or a redeploy
    that dropped the delayed reply job. Anything newer than the
    conversation's ai_handled_at with no outbound text after it, at least 5
    minutes old (so the normal delayed reply has had its chance) and under
    48 hours old. Waits for morning in the lead's timezone instead of
    texting at night."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            r"""
            SELECT DISTINCT ON (clc.id) clc.client_id, clc.phone, m.body
            FROM client_lead_conversations clc
            JOIN client_marketing_config cmc ON cmc.client_id = clc.client_id AND cmc.response_ai_enabled
            JOIN client_sms_messages m ON m.client_id = clc.client_id AND m.direction = 'inbound'
             AND right(regexp_replace(m.from_number, '\D', '', 'g'), 10) = right(regexp_replace(clc.phone, '\D', '', 'g'), 10)
            WHERE clc.status <> 'escalated'
              AND m.created_at > now() - interval '48 hours' AND m.created_at < now() - interval '5 minutes'
              AND m.created_at > coalesce(clc.ai_handled_at, '-infinity'::timestamptz)
              AND NOT EXISTS (
                  SELECT 1 FROM client_sms_messages o
                  WHERE o.client_id = clc.client_id AND o.direction = 'outbound' AND o.created_at > m.created_at
                    AND right(regexp_replace(o.to_number, '\D', '', 'g'), 10) = right(regexp_replace(clc.phone, '\D', '', 'g'), 10)
              )
            ORDER BY clc.id, m.created_at DESC
            LIMIT 10
            """
        )
    for r in rows:
        if lead_flags.in_quiet_hours(await _clinic_tz(r["client_id"], r["phone"]), datetime.now(timezone.utc)):
            continue
        print(f"[response_ai] retrying unanswered text from {r['phone']} (client={r['client_id']})")
        await handle_inbound_sms(r["client_id"], r["phone"], r["body"])


async def handle_inbound_sms(client_id: int, from_phone: str, body: str) -> None:
    """Entry point — called directly from client_sms_webhooks.py when a
    client has no reply-delay configured, or as a scheduler_registry-backed
    deferred job when response_ai_min_delay_seconds > 0. Never raises — a
    bug here must never break the webhook (or the scheduler) that runs it.
    `body` isn't used directly (the inbound row is already inserted into
    client_sms_messages by the caller before this runs, so
    _load_recent_messages already picks it up) — kept as a parameter for
    logging/clarity at the call site."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT cmc.response_ai_context, cmc.response_ai_sequence, cmc.response_ai_max_words, "
                "cmc.response_ai_rules, c.name FROM client_marketing_config cmc "
                "JOIN clients c ON c.id = cmc.client_id WHERE cmc.client_id = $1",
                client_id,
            )
            if not row:
                return

            cap_hit = False
            conversation = await _get_or_create_conversation(conn, client_id, from_phone)
            # Every inbound lead needs a contacts row to show up in the
            # client portal's inbox at all (it lists threads by contact,
            # not by client_sms_messages directly) — this used to only
            # happen inside propose_appointment, so any conversation that
            # never reached a booking (a question, an objection, an
            # escalation) was invisible in the portal even though the AI
            # was actively replying. Create it up front instead, for every
            # message, not just a booked one.
            contact = await _get_or_create_contact(conn, client_id, from_phone)
            latest = await conn.fetchrow(
                r"""
                SELECT body, created_at FROM client_sms_messages
                WHERE client_id = $1 AND direction = 'inbound'
                  AND right(regexp_replace(from_number, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                ORDER BY created_at DESC LIMIT 1
                """,
                client_id, from_phone,
            )
            if latest and latest["body"] != body:
                # A newer text from them landed during the reply delay; its
                # own job answers the whole burst, so one reply, not two.
                return
            if contact:
                # They texted back, so a check-in they asked for earlier is
                # moot (schedule_followup can set a new one this turn).
                await conn.execute(
                    "UPDATE contacts SET client_followup_snooze_until = NULL, client_followup_snooze_note = NULL "
                    "WHERE id = $1 AND client_followup_snooze_until IS NOT NULL",
                    contact["id"],
                )
            if conversation["status"] == "escalated":
                await _mark_handled(conn, conversation["id"])
                return  # a human has taken over this thread — stay silent
            if conversation["status"] == "closed":
                # They closed it out earlier but texted again: they're back.
                await conn.execute(
                    "UPDATE client_lead_conversations SET status = 'ai_active' WHERE id = $1", conversation["id"],
                )
            if latest and _is_reaction(latest["body"]):
                # A tapback ("Liked "You're all set..."") isn't a message.
                # The model used to answer one with its own reasoning ("No
                # reply needed here, just a reaction"), sent as a real text
                # (Advantage Therapy, 2026-10-31).
                await _mark_handled(conn, conversation["id"])
                return
            # "C" / "yes" to a reminder text confirms the visit (reminder_calls.py):
            # stamped + one-line thanks, no AI reply, and the confirm call is cancelled.
            import reminder_calls
            if await reminder_calls.try_confirm_by_text(conn, client_id, from_phone, body):
                await _mark_handled(conn, conversation["id"])
                return
            if await lead_flags.is_unqualified(client_id, phone=from_phone):
                # Tagged Unqualified — no automated replies (the client can
                # still reply by hand). Checks the tag, not the 'unqualified'
                # conversation status, so removing the tag re-enables the AI.
                await _mark_handled(conn, conversation["id"])
                return
            if await _is_active_patient(conn, client_id, from_phone):
                # Marked Active patient (Aaron Shaver, 2026-12-07): the AI stays off
                # for them and the owner is told so they reply by hand. The thread
                # status is untouched, so the AI resumes once they go inactive.
                await _mark_handled(conn, conversation["id"])
                await _alert_active_patient_texted(conn, client_id, from_phone, contact)
                return
            sent_today = await conn.fetchval(
                r"""
                SELECT count(*) FROM client_sms_messages
                WHERE client_id = $1 AND direction = 'outbound' AND stage = 'ai_reply'
                  AND created_at > now() - interval '24 hours'
                  AND right(regexp_replace(to_number, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                """,
                client_id, from_phone,
            )
            if sent_today >= _MAX_AI_TEXTS_PER_DAY:
                # Almost always another bot's auto-replies ping-ponging with
                # ours; a human takes it from here.
                reason = f"The AI hit its limit of {_MAX_AI_TEXTS_PER_DAY} texts in 24h on this thread, so it paused."
                await conn.execute(
                    "UPDATE client_lead_conversations SET status = 'escalated', escalated_at = now(), "
                    "escalation_reason = $2, ai_handled_at = now() WHERE id = $1",
                    conversation["id"], reason,
                )
                _pending_escalation_alerts[(client_id, from_phone)] = (reason, False)
                cap_hit = True

            if not cap_hit:
                messages = await _load_recent_messages(conn, client_id, from_phone)
                asked = bool(body and _RESCHEDULE_ASK.search(body))
                booking = await _upcoming_booking(conn, from_phone, (contact or {}).get("email"), client_id,
                                                  include_missed=True, asked_to_move=asked)
                await _note_reschedule_ask(conn, booking, body)
                lessons = await _active_lessons(conn, client_id)
                origin = await _lead_origin(conn, client_id, from_phone, contact) if contact else None
        if cap_hit:
            await _send_pending_escalation_alert(client_id, from_phone)
            return

        # asyncpg has no JSONB codec registered on this pool (matches
        # client_marketing.py's _decode_config) — comes back as a raw string.
        sequence = row["response_ai_sequence"]
        if isinstance(sequence, str):
            sequence = json.loads(sequence)
        max_words = row["response_ai_max_words"]

        tz_name = await _clinic_tz(client_id, from_phone)
        today_str = _today_str(tz_name)

        system_prompt = _build_system_prompt(
            row["name"], row["response_ai_context"] or "", sequence or [], max_words, row["response_ai_rules"] or "",
            today_str, booked_for=_format_booking(booking, tz_name) if booking else None, lessons=lessons,
            lead_phone=from_phone, origin=origin, booked_missed=bool(booking and booking["missed"]),
        )
        waited = datetime.now(timezone.utc) - latest["created_at"] if latest else timedelta(0)
        if waited > timedelta(minutes=60):
            # Answering late (picked up by retry_unanswered after an outage).
            system_prompt += (
                f"\nYour reply is late: their last text came in about {_ago(waited)} ago and went unanswered. "
                "Open with a short, plain \"sorry for the slow reply\" (once, no excuses), then answer what they "
                "said. If any times you offered earlier may have passed, check availability again.\n"
            )
        reply_text = await _run_agent_turn(client_id, from_phone, system_prompt, messages)
        if (client_id, from_phone) in _pending_escalation_alerts:
            # Escalated this turn: the handoff is silent (Dylan, 2026-10-29),
            # even if the model wrote a "someone will follow up" line anyway.
            reply_text = None
        if reply_text and NO_REPLY in reply_text:
            # The model chose silence; anything around the marker is its own
            # reasoning, never something the lead should see.
            reply_text = None
        if reply_text:
            # Belt-and-suspenders, same as the word-count cap below: a "no
            # em dashes" rule in response_ai_rules is a prompt instruction
            # the model can still ignore. gsm7_safe() normalizes em/en
            # dashes, curly quotes, and ellipses to their plain-ASCII
            # equivalents (it already exists purely to stop stray
            # typographic characters from silently doubling Twilio's
            # per-segment billing — this reuses it as a content guardrail
            # too) BEFORE the reply is stored, so client_sms_messages and
            # what the lead actually receives always match.
            reply_text = strip_opt_out(gsm7_safe(reply_text))
            reply_text = await _fix_owner_voice(reply_text, (origin or {}).get("owner_name"), client_id)
            # Belt-and-suspenders, same reasoning as the em-dash fix above —
            # the prompt already instructs the word limit, this guarantees
            # it even if the model runs long. Split into multiple texts
            # instead of truncating (which was silently dropping the tail
            # of the reply) — sent in order, each its own SMS.
            segments = _split_into_sms_segments(reply_text, max_words)
            for i, segment in enumerate(segments):
                if i > 0:
                    # A multi-text reply landing all at once reads as
                    # obviously automated — a real person typing a second
                    # text takes a beat. Every client configured with the
                    # existing response_ai_min_delay_seconds rule (meant to
                    # be 15s+) already reaches this via the scheduler, off
                    # the Twilio request path, so this sleep is safe there.
                    # Only a client explicitly configured with a 0-second
                    # min delay hits this inline on the webhook response —
                    # an edge case, but worth knowing about if Twilio ever
                    # times out a reply on such a client.
                    await asyncio.sleep(10)
                await client_sms.send_client_sms(client_id, from_phone, segment, stage="ai_reply")
        await _apply_pending_unqualified(client_id, from_phone)
        await _send_pending_escalation_alert(client_id, from_phone)
        async with pool.acquire() as conn:
            await _mark_handled(conn, conversation["id"])
    except Exception as e:
        print(f"[response_ai] handle_inbound_sms failed for client={client_id} phone={from_phone}: {e}")


_PROACTIVE_PREAMBLE_ADDITION = (
    "\nYou are OPENING this conversation, not replying to one — the lead just submitted this "
    "business's lead form (e.g. a Facebook/Instagram ad) and hasn't heard from you yet. There is no "
    "real message from them to react to, only the system note below. Send a warm, on-brand first "
    "text that acknowledges they reached out, briefly says what the business can help with, and "
    "invites them to book or share what they're looking for — never answer a question they never "
    "asked, and never reference the system note itself.\n"
)


# A Meta lead form can send the prospect straight on to the client's
# Calendly from its completion screen. The opener waits this long to give
# them time to book, then is skipped if they did (see _upcoming_booking).
META_LEAD_BOOKING_GRACE_SECONDS = 60


_MISSED_WINDOW_DAYS = 14


async def _upcoming_booking(conn, phone: str, email: str | None, client_id: int | None = None,
                            include_missed: bool = False, asked_to_move: bool = False):
    """The lead's next scheduled appointment, or None. A booking made through
    Calendly lands as an appointment_reminders row (routers/calendly_webhooks.py),
    linked to the same contact by phone, email, or name — so match the
    contact's phone as well as the booking's own phone/email, since
    Calendly's form may not ask for a phone at all.

    include_missed (the AI's booking tool + prompt): a visit whose time passed
    in the last 14 days with no outcome recorded (or a no-show) still counts,
    flagged `missed`, so a lead who never moved it is rescheduled in place
    instead of being treated as unbooked and sent a second pay link. An
    upcoming visit always wins over a missed one."""
    digits = re.sub(r"\D", "", phone)[-10:]
    return await conn.fetchrow(
        r"""
        SELECT a.id, a.appointment_at, a.prospect_timezone, a.calendly_event_uri,
               (a.appointment_at <= now()) AS missed
        FROM appointment_reminders a LEFT JOIN contacts c ON c.id = a.contact_id
        WHERE a.status = 'scheduled'
          AND (a.appointment_at > now()
               -- Past visits count only with a positive signal (never just "no outcome
               -- recorded", which is also every completed visit nobody marked):
               -- a recorded no-show, an earlier ask to move it, or this very text asking.
               OR ($4::bool AND a.appointment_at > now() - make_interval(days => $5)
                   AND (a.outcome_show = 'no_show' OR a.reschedule_requested_at IS NOT NULL OR $6::bool)
                   AND a.outcome_show IS DISTINCT FROM 'show'))
          AND ($3::int IS NULL OR c.client_id = $3)
          AND (right(regexp_replace(coalesce(c.phone, ''), '\D', '', 'g'), 10) = $1
               OR right(regexp_replace(coalesce(a.prospect_phone, ''), '\D', '', 'g'), 10) = $1
               OR ($2::text IS NOT NULL AND lower(a.prospect_email) = lower($2)))
        ORDER BY (a.appointment_at <= now()), abs(extract(epoch FROM a.appointment_at - now())) LIMIT 1
        """,
        digits, email, client_id, include_missed, _MISSED_WINDOW_DAYS, asked_to_move,
    )


# A text that says they want to move a visit they already have.
_RESCHEDULE_ASK = re.compile(
    r"re-?schedul|\b(move|change|push|switch)\b.{0,20}\b(it|my|the|appointment|visit|time)\b|"
    r"\b(different|another|later|earlier)\s+(day|time|date)\b|"
    r"\b(can'?t|cannot|won'?t|unable to)\s+(make|come|be there|do)\b|\bhave to cancel\b",
    re.I,
)


async def _note_reschedule_ask(conn, booking, body: str) -> None:
    """They asked to move a visit but haven't picked a new time yet: hold every
    reminder for the old time until it actually moves (Bill, Boulder, 2026-12-14:
    asked to reschedule, never picked, got "starts in about an hour" anyway)."""
    if booking and body and _RESCHEDULE_ASK.search(body):
        await conn.execute(
            "UPDATE appointment_reminders SET reschedule_requested_at = now() "
            "WHERE id = $1 AND reschedule_requested_at IS NULL", booking["id"])


def _format_booking(booking, tz_name: str) -> str:
    """e.g. "Thursday, October 2 at 2:00 PM CDT" on the clinic's clock."""
    try:
        tz = ZoneInfo(tz_name or booking["prospect_timezone"])
    except Exception:
        tz = ZoneInfo("UTC")
    local = booking["appointment_at"].astimezone(tz)
    return f"{local:%A, %B} {local.day} at {local:%I:%M %p}".replace(" 0", " ") + f" {local:%Z}"


# Queued openers older than this are dropped rather than sent — after a long
# outage, a "thanks for reaching out" text half a day late does more harm
# than good.
_OPENER_MAX_AGE = timedelta(hours=12)


async def initiate_conversation(
    client_id: int, phone: str, lead_name: str | None = None, lead_email: str | None = None,
) -> None:
    """Proactive entry point — the only caller is routers/meta_lead_webhooks.py, for a fresh Meta
    Lead Ads submission. Queues the opener in meta_lead_openers instead of an in-memory APScheduler
    job, so a deploy or restart during the booking grace period can't silently drop it;
    send_due_openers (main.py, every 20s) sends it once due. Never raises — same contract as
    handle_inbound_sms."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT response_ai_enabled, response_ai_min_delay_seconds "
                "FROM client_marketing_config WHERE client_id = $1",
                client_id,
            )
            if not row or not row["response_ai_enabled"]:
                return  # agent disabled for this client — Meta lead falls back to manual, same as SMS
        # AI voice agent (client_voice_agent.py, Dylan 2026-11-15): when it's on
        # and this lead consented to AI calls, it calls first (~3 min) and the
        # opener text only goes out after an unanswered call (queued from there).
        import client_voice_agent
        if await client_voice_agent.start_for_meta_lead(client_id, phone, lead_name, lead_email):
            return
        async with pool.acquire() as conn:
            # Always deferred — a text landing the same second someone submits a
            # Facebook form reads unmistakably as a bot, and the form's booking
            # step needs time to finish (META_LEAD_BOOKING_GRACE_SECONDS).
            delay = max(row["response_ai_min_delay_seconds"] or 0, META_LEAD_BOOKING_GRACE_SECONDS)
            await conn.execute(
                "INSERT INTO meta_lead_openers (client_id, phone, lead_name, lead_email, run_at) "
                "VALUES ($1, $2, $3, $4, now() + make_interval(secs => $5))",
                client_id, phone, lead_name, lead_email, delay,
            )
    except Exception as e:
        print(f"[response_ai] initiate_conversation failed for client={client_id} phone={phone}: {e}")


async def send_due_openers() -> None:
    """Scheduler job: claims due meta_lead_openers rows (SKIP LOCKED, so an
    overlapping run can't double-send) and opens each conversation."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            UPDATE meta_lead_openers SET status = 'sending', processed_at = now()
            WHERE id IN (
                SELECT id FROM meta_lead_openers
                WHERE status = 'pending' AND run_at <= now()
                ORDER BY run_at LIMIT 10 FOR UPDATE SKIP LOCKED
            )
            RETURNING *
            """
        )
    for r in rows:
        if datetime.now(timezone.utc) - r["run_at"] > _OPENER_MAX_AGE:
            status = "expired"
        else:
            status = await _open_conversation(r["client_id"], r["phone"], r["lead_name"], r["lead_email"], r["note"])
        async with pool.acquire() as conn:
            await conn.execute("UPDATE meta_lead_openers SET status = $2 WHERE id = $1", r["id"], status)


async def _open_conversation(client_id: int, phone: str, lead_name: str | None, lead_email: str | None,
                             voice_note: str | None = None) -> str:
    """Builds the opener prompt from the client's CURRENT agent config (so an
    edit made during the grace period applies) and sends it. Returns the
    final meta_lead_openers status."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT cmc.response_ai_enabled, cmc.response_ai_context, cmc.response_ai_sequence, "
                "cmc.response_ai_max_words, cmc.response_ai_rules, "
                "c.name FROM client_marketing_config cmc JOIN clients c ON c.id = cmc.client_id "
                "WHERE cmc.client_id = $1",
                client_id,
            )
        if not row or not row["response_ai_enabled"]:
            return "skipped_disabled"

        sequence = row["response_ai_sequence"]
        if isinstance(sequence, str):
            sequence = json.loads(sequence)
        max_words = row["response_ai_max_words"]

        tz_name = await _clinic_tz(client_id, phone)
        today_str = _today_str(tz_name)

        system_prompt = _build_system_prompt(
            row["name"], row["response_ai_context"] or "", sequence or [], max_words, row["response_ai_rules"] or "",
            today_str, lead_phone=phone,
        ) + _PROACTIVE_PREAMBLE_ADDITION

        note = (
            f"[System note: {lead_name.strip() if lead_name else 'A new lead'} just submitted this "
            "business's Facebook/Instagram lead form and hasn't heard from you yet. Send the opening text.]"
        )
        if voice_note:  # queued by the voice agent (client_voice_agent._release_text)
            note = f"[System note: {voice_note}]"
        messages = [{"role": "user", "content": note}]
        return await _send_initial_message(client_id, phone, system_prompt, messages, max_words, lead_email)
    except Exception as e:
        print(f"[response_ai] _open_conversation failed for client={client_id} phone={phone}: {e}")
        return "failed"


async def _send_initial_message(
    client_id: int, phone: str, system_prompt: str, messages: list[dict], max_words: int | None,
    lead_email: str | None = None,
) -> str:
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            if await _upcoming_booking(conn, phone, lead_email, client_id):
                print(f"[response_ai] meta lead {phone} (client={client_id}) already booked — skipping opener")
                return "skipped_booked"
        if await lead_flags.is_unqualified(client_id, phone=phone, email=lead_email):
            return "skipped_unqualified"
        async with pool.acquire() as conn:
            # Creates the client_lead_conversations row right before the
            # first text goes out, so the thread shows up in the portal
            # inbox from message one, same as handle_inbound_sms does for
            # a reactive thread.
            await _get_or_create_conversation(conn, client_id, phone)

        reply_text = await _run_agent_turn(client_id, phone, system_prompt, messages)
        if not reply_text:
            return "no_reply"
        reply_text = strip_opt_out(gsm7_safe(reply_text))
        if not reply_text:
            return "no_reply"
        segments = _split_into_sms_segments(reply_text, max_words)
        for i, segment in enumerate(segments):
            if i > 0:
                await asyncio.sleep(10)
            await client_sms.send_client_sms(client_id, phone, segment, stage="meta_lead_opener")
        await _apply_pending_unqualified(client_id, phone)
        return "sent"
    except Exception as e:
        print(f"[response_ai] _send_initial_message failed for client={client_id} phone={phone}: {e}")
        return "failed"


_FOLLOWUP_PREAMBLE_ADDITION = (
    "\nThe lead has NOT replied to your last text, and it's time for a follow-up nudge. Write ONE "
    "short text that reads as the natural next beat after your previous unanswered text(s), the way "
    "a real person would follow up, not a bot firing off questions:\n"
    "- Never stack a NEW question on top of one they haven't answered. If your last text asked "
    "something, either make that same ask easier or ask nothing and just leave the door open. If "
    "your last text asked nothing, one soft new question is fine. For this nudge, this overrides "
    "the rule about ending every reply with a question.\n"
    "- Build on your previous nudge instead of restarting: don't re-introduce yourself, don't send "
    "something that just restates your last nudge, and don't repeat wording already in this thread.\n"
    "- The business's template below sets this nudge's purpose. Keep that purpose, but adapt it to "
    "where the thread actually is (e.g. if they already said yes to the call, an angle about whether "
    "the call is worth it no longer fits; offer to find a time instead).\n"
    "- If they told you what's bothering them, refer to it in their own words (\"the knee\").\n"
    "- Never mention specific days or times at all in a nudge (the ones you offered may be taken or "
    "already past), and never say they're booked. Offer to find a time instead.\n"
    "- Never say \"just following up\" or \"checking you got my message\", never invent urgency or "
    "scarcity, never send a link, and never imply anything they tried before was wrong (no "
    "\"differently\" or \"better than\").\n"
    "- First work out where the thread is. If they already said yes to the call or were offered "
    "times, this nudge's only job is getting a time locked in (e.g. \"want me to grab you a time for "
    "that call?\"): never re-pitch whether the call is "
    "worth it, whatever the template says. If they asked a question you answered, pick that back up.\n"
    "Reply with only the text itself, nothing else.\n"
)


async def write_followup_text(client_id: int, phone: str, intent: str, final: bool = False,
                              checkin_note: str | None = None) -> str | None:
    """A no-reply follow-up written from the actual thread, for
    client_followup_sequence.py — so the nudge mentions the lead's own pain or
    the times they were offered instead of a generic template. `intent` is
    the client's template for this touch (filled), used as the brief.
    `checkin_note` makes it the check-in the lead asked for (schedule_followup)
    instead of a no-reply nudge.
    Returns None whenever it can't produce a usable text (agent off, no
    thread, API error, runaway length) so the caller sends the template
    unchanged. No tools: a nudge never books or tags anything."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT cmc.response_ai_enabled, cmc.response_ai_context, cmc.response_ai_sequence, "
                "cmc.response_ai_max_words, cmc.response_ai_rules, c.name FROM client_marketing_config cmc "
                "JOIN clients c ON c.id = cmc.client_id WHERE cmc.client_id = $1",
                client_id,
            )
            if not row or not row["response_ai_enabled"]:
                return None
            messages = await _load_recent_messages(conn, client_id, phone)
            lessons = await _active_lessons(conn, client_id)
            origin = await _lead_origin(conn, client_id, phone)
        if not messages:
            return None

        sequence = row["response_ai_sequence"]
        if isinstance(sequence, str):
            sequence = json.loads(sequence)
        max_words = row["response_ai_max_words"]

        system_prompt = _build_system_prompt(
            row["name"], row["response_ai_context"] or "", sequence or [], max_words, row["response_ai_rules"] or "",
            _today_str(await _clinic_tz(client_id, phone)), lessons=lessons, lead_phone=phone, origin=origin,
        ) + _FOLLOWUP_PREAMBLE_ADDITION
        if checkin_note is not None:
            messages.append({"role": "user", "content": (
                "[System note: the lead asked you to reach back out around now"
                + (f" ({checkin_note})" if checkin_note else "")
                + ". Write that check-in: pick up where the thread left off, in one short text, and ask "
                "the next natural thing (usually whether they'd like you to find them a time for the call).]"
            )})
            return await _complete_followup(system_prompt, messages, max_words, client_id,
                                               owner=(origin or {}).get("owner_name"))
        goal = (
            "This is the LAST follow-up: say you'll stop texting so you're not a pest, and end by asking "
            "if you should close this out for now."
            if final else (
                "Use the template's specific angle (its actual point), not a generic check-in. "
                "If it asks nothing, you ask nothing."
            )
        )
        messages.append({"role": "user", "content": (
            f"[System note: the lead hasn't replied. Write the follow-up text now. {goal} "
            f"The business's template for this follow-up, as a guide to its purpose: \"{intent}\"]"
        )})
        return await _complete_followup(system_prompt, messages, max_words, client_id,
                                               owner=(origin or {}).get("owner_name"))
    except Exception as e:
        print(f"[response_ai] write_followup_text failed for client={client_id} phone={phone}: {e}")
        return None


_REACTIVATION_PREAMBLE_ADDITION = (
    "\nYou are reaching out FIRST to someone already in this business's records (see \"Who this lead "
    "is\" above): they did not just contact the business. Write ONE short text, the way a person at the "
    "front desk who knows them would:\n"
    "- Sound like one person texting one person, never a broadcast. Use their first name if you have it.\n"
    "- End with one easy question they can answer in a word or two. Never send a link, never list "
    "prices, never invent urgency, scarcity, discounts or deadlines the business's template doesn't state.\n"
    "- If this isn't the first text in this outreach, build on the earlier one(s) instead of restarting, "
    "and never repeat their wording.\n"
    "- Mention their old issue only in the plain words the business has on file (\"your shoulder\"), "
    "never a diagnosis.\n"
    "Reply with only the text itself, nothing else.\n"
)


async def write_outreach_text(client_id: int, phone: str, brief: str, preamble: str) -> str | None:
    """One first-contact text written from `brief` under `preamble` (the
    lead's origin block, lessons and rules included), for outreach that isn't
    a reply: client_dm_agent's SMS handoff. None on any failure."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT cmc.response_ai_enabled, cmc.response_ai_context, cmc.response_ai_max_words, "
                "cmc.response_ai_rules, c.name FROM client_marketing_config cmc "
                "JOIN clients c ON c.id = cmc.client_id WHERE cmc.client_id = $1",
                client_id,
            )
            if not row or not row["response_ai_enabled"]:
                return None
            lessons = await _active_lessons(conn, client_id)
            origin = await _lead_origin(conn, client_id, phone)
        system_prompt = _build_system_prompt(
            row["name"], row["response_ai_context"] or "", [], row["response_ai_max_words"], row["response_ai_rules"] or "",
            _today_str(await _clinic_tz(client_id, phone)), lessons=lessons, lead_phone=phone, origin=origin,
        ) + preamble
        messages = [{"role": "user", "content": f"[System note: write the text now. {brief}]"}]
        return await _complete_followup(system_prompt, messages, row["response_ai_max_words"], client_id,
                                       owner=(origin or {}).get("owner_name"))
    except Exception as e:
        print(f"[response_ai] write_outreach_text failed for client={client_id} phone={phone}: {e}")
        return None


_GENTLE_OUTREACH_ADDITION = (
    "This outreach is a CHECK-IN, not a pitch: ask only how they're doing with what's on file (or how they've "
    "been). No offer, no visit, no booking question, no price in these outreach texts.\n"
)
_LAST_CALL_OUTREACH_ADDITION = (
    "This outreach is a heads-up that the offer they asked about is wrapping up: keep it short and low-key, "
    "never name a date the template doesn't, and end with one easy question. Name the offer exactly as the "
    "template does (never \"our special\" or \"our promotion\" instead of its name), with no description "
    "of it in brackets.\n"
)
_OFFER_UPDATE_ADDITION = (
    "This is a monthly offer update to someone who asked about an earlier ad offer and never came in. Keep "
    "it short and friendly, name the offer(s) exactly as the template does (never \"our special\" in place of "
    "the name, no description of it in brackets), never invent a deadline, discount or "
    "price the template doesn't state, and if they said something before (their pain, timing, \"maybe "
    "later\"), tie it in. End with one easy question.\n"
)
_CYCLE_OUTREACH_ADDITION = (
    "This is a LATER check-in, months after the last one. Build on the earlier conversation in the thread: "
    "if they mentioned something (their knee, a trip, a busy season, \"maybe later\"), ask about THAT now. "
    "Never reuse the earlier opener's wording or re-introduce yourself at length, and don't repeat a "
    "question they already answered. If there was no reply last time, try a different, simpler angle.\n"
)


async def write_reactivation_text(client_id: int, phone: str, template: str, touch_num: int, total: int,
                                  playbook: str | None = None, origin_extra: dict | None = None) -> str | None:
    """One database-reactivation touch (client_reactivation.py), written for
    this lead from what the business knows about them (lead_source,
    source_detail, the campaign's angle) and any history on the thread.
    `template` is the campaign's copy for this touch, filled: the brief, and
    what the caller sends unchanged when this returns None (agent off, API
    error, runaway length). No tools: an outreach text never books."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT cmc.response_ai_enabled, cmc.response_ai_context, cmc.response_ai_max_words, "
                "cmc.response_ai_rules, c.name FROM client_marketing_config cmc "
                "JOIN clients c ON c.id = cmc.client_id WHERE cmc.client_id = $1",
                client_id,
            )
            if not row or not row["response_ai_enabled"]:
                return None
            messages = await _load_recent_messages(conn, client_id, phone)
            lessons = await _active_lessons(conn, client_id)
            origin = await _lead_origin(conn, client_id, phone)
        # Before the first touch there's no sent enrollment for _lead_origin
        # to find, so the campaign passes its playbook/sender/angle itself.
        if origin_extra:
            origin = {**(origin or {}), **{k: v for k, v in origin_extra.items() if v}}
        max_words = row["response_ai_max_words"]
        # No conversation arc: that's the booking flow for once they reply.
        system_prompt = _build_system_prompt(
            row["name"], row["response_ai_context"] or "", [], max_words, row["response_ai_rules"] or "",
            _today_str(await _clinic_tz(client_id, phone)), lessons=lessons, lead_phone=phone, origin=origin,
        ) + _REACTIVATION_PREAMBLE_ADDITION
        if playbook in ("checkin", "social"):
            system_prompt += _GENTLE_OUTREACH_ADDITION
            if (origin or {}).get("checkin_cycle"):
                system_prompt += _CYCLE_OUTREACH_ADDITION
            goal = ("This is the first text in this outreach." if touch_num == 1 else
                    "This is a light follow-up; they didn't reply to the check-in. Keep it short and easy to ignore.")
        elif playbook == "last_call" and (origin or {}).get("checkin_cycle"):
            system_prompt += _OFFER_UPDATE_ADDITION
            goal = ("The clinic is running the SAME offer again: say so, in case they didn't get the chance to "
                    "book last time." if origin.get("offer_update") != "new" else
                    "The clinic has a NEW offer: say they missed the last one (by name) and they qualify for the new one "
                    "(by name), as the template does. Say \"you qualify for\", not \"we're running\".")
        elif playbook == "last_call":
            system_prompt += _LAST_CALL_OUTREACH_ADDITION
            goal = ("Today is the offer's LAST DAY." if touch_num == total
                    else "The offer is wrapping up.")
        else:
            goal = (
                "This is the LAST text in this outreach: keep the door open warmly and say you won't keep "
                "texting." if touch_num == total else
                "This is the first text in this outreach." if touch_num == 1 else
                f"This is text {touch_num} of {total}; they haven't replied to the earlier one(s)."
            )
        messages.append({"role": "user", "content": (
            f"[System note: write the outreach text now. {goal} The business's template for this text, "
            f"as a guide to its purpose and offer: \"{template}\"]"
            + (" Introduce yourself exactly as the template does (your name, whose assistant you are, the clinic)."
               if "'s assistant" in template else "")
        )})
        return await _complete_followup(system_prompt, messages, max_words, client_id,
                                               owner=(origin or {}).get("owner_name"))
    except Exception as e:
        print(f"[response_ai] write_reactivation_text failed for client={client_id} phone={phone}: {e}")
        return None


async def _complete_followup(system_prompt: str, messages: list[dict], max_words: int | None,
                             client_id: int | None = None, owner: str | None = None) -> str | None:
    """The model call behind write_followup_text. None on any failure, so
    the caller falls back to the template."""
    try:
        api_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
        model = os.environ.get("AGENTS_CLAUDE_MODEL", "claude-sonnet-5")
        response = await asyncio.to_thread(
            api_client.messages.create,
            model=model, max_tokens=300, system=system_prompt, messages=messages,
        )
        import ai_usage
        await ai_usage.record(response, "follow_up_text", client_id)
        text = strip_opt_out(gsm7_safe("".join(b.text for b in response.content if b.type == "text").strip()))
        # One nudge is one text: a reply far past the word cap means the
        # model went off-script, so fall back to the template.
        if not text or (max_words and len(text.split()) > max_words + 10):
            return None
        return await _fix_owner_voice(text, owner, client_id)
    except Exception as e:
        print(f"[response_ai] follow-up completion failed: {e}")
        return None


def _log_cache_usage(label: str, response) -> None:
    """One log line per call so Railway logs show whether prompt caching
    is paying off (cache_read should be non-zero on loop calls 2+)."""
    try:
        u = response.usage
        print(
            f"[cache] {label} in={u.input_tokens} read={getattr(u, 'cache_read_input_tokens', 0) or 0} "
            f"write={getattr(u, 'cache_creation_input_tokens', 0) or 0} out={u.output_tokens}",
            flush=True,
        )
    except Exception:
        pass


async def _run_agent_turn(client_id: int, from_phone: str, system_prompt: str, messages: list[dict]) -> str | None:
    api_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    model = os.environ.get("AGENTS_CLAUDE_MODEL", "claude-sonnet-5")
    text_parts: list[str] = []

    # Prompt caching: tools + system prompt are byte-identical for every call
    # in this tool loop (and for the lead's next text within 5 min), so later
    # calls read them at ~10% of the input price. Same input to the model,
    # same replies; only the billing changes.
    cached_system = [{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}]
    # The model often writes its text in the same step as a tool call (e.g.
    # "Awesome, glad to hear it..." + close_conversation) and then has nothing
    # to add after the tool result. Only the last step's text was sent, so
    # those closing texts were silently dropped (Pinnacle doing_fine threads,
    # Dylan 2026-11-30). Fall back to the latest step that had text.
    last_text: str | None = None
    for _ in range(_MAX_TOOL_ITERATIONS):
        response = await asyncio.to_thread(
            api_client.messages.create,
            model=model, max_tokens=4096, system=cached_system, tools=_TOOLS, messages=messages,
        )
        _log_cache_usage("response_ai", response)
        import ai_usage
        await ai_usage.record(response, "text_agent", client_id)
        messages.append({"role": "assistant", "content": response.content})
        text_parts = [b.text for b in response.content if b.type == "text"]
        tool_uses = [b for b in response.content if b.type == "tool_use"]
        step_text = "\n".join(text_parts).strip() or None
        if step_text:
            last_text = step_text
        if response.stop_reason == "max_tokens":
            # 1024 used to run out before any text came out, so the lead got
            # no reply and the thread was marked handled (Pinnacle, Katie,
            # 2026-12-05). Make it loud if it ever happens again.
            print(f"[response_ai] hit max_tokens for client={client_id} phone={from_phone} "
                  f"(text={'yes' if step_text else 'none'})")

        if not tool_uses:
            return step_text or last_text

        tool_results = []
        for tool_use in tool_uses:
            result = await _execute_tool(client_id, from_phone, tool_use.name, tool_use.input)
            tool_results.append({"type": "tool_result", "tool_use_id": tool_use.id, "content": result})
        messages.append({"role": "user", "content": tool_results})

    return last_text


async def _client_flags(conn, client_id: int) -> dict[str, str]:
    """The client's per-client AI switches ([[visit: consult]] etc.), from its own
    rules/context text (client_ai_flags.py)."""
    row = await conn.fetchrow(
        "SELECT response_ai_context, response_ai_rules FROM client_marketing_config WHERE client_id = $1", client_id)
    return client_ai_flags.parse(row["response_ai_context"], row["response_ai_rules"]) if row else {}


async def _calendar_config(conn, client_id: int):
    """Booking-calendar settings: Calendly (token + event type) wins; a
    GHL token plus the GHL booking link in clients.calendly_url is the
    fallback (ghl_integration.py)."""
    return await conn.fetchrow(
        "SELECT cmc.calendly_api_token, cmc.calendly_event_type_url, cmc.ghl_api_token, cl.calendly_url "
        "FROM client_marketing_config cmc JOIN clients cl ON cl.id = cmc.client_id WHERE cmc.client_id = $1",
        client_id,
    )


def _format_openings(day_times: list[datetime]) -> str:
    """One day's slots (local, sorted) -> the earliest and latest as an
    either/or: two options 30 minutes apart aren't a real choice."""
    label = lambda t: f"{t:%A, %B} {t.day}"
    tm = lambda t: t.strftime("%I:%M %p").lstrip("0")
    only = (" These are the ONLY open times: offer exactly these, never a different day or time.")
    if len(day_times) >= 2 and day_times[0].date() != day_times[1].date():
        a, b = day_times[0], day_times[1]
        return (f"Earliest real openings (clinic's local time): {label(a)} at {tm(a)} "
                f"or {label(b)} at {tm(b)}.{only}")
    day_label = label(day_times[0])
    picks = [day_times[0], day_times[-1]] if len(day_times) >= 2 else day_times[:1]
    times = [tm(t) for t in picks]
    return f"Earliest real openings (clinic's local time): {day_label} at {' or '.join(times)}.{only}"


async def _execute_tool(client_id: int, from_phone: str, tool_name: str, tool_input: dict) -> str:
    pool = await get_pool()

    if tool_name == "check_availability":
        # DigiGrowth Booking (booking_conversion.py) wins when it's on.
        try:
            import booking_conversion
            dg_times = await booking_conversion.ai_check_availability(
                client_id, (tool_input.get("after_date") or "").strip() or None,
            )
        except Exception as e:
            print(f"[response_ai] DigiGrowth Booking availability failed for client={client_id}: {e}", flush=True)
            return f"Couldn't check the calendar ({e}) — ask for their preferred day and time instead."
        if dg_times is not None:
            if not dg_times:
                return (
                    "No open times found in the bookable window. Let the lead know you'll follow up once a "
                    "slot opens, or offer to have a human confirm timing with them."
                )
            return _format_openings(dg_times)
        async with pool.acquire() as conn:
            row = await _calendar_config(conn, client_id)
        token = row["calendly_api_token"] if row else None
        event_type_url = row["calendly_event_type_url"] if row else None
        ghl_calendar = ghl_integration.calendar_id_from_url(row["calendly_url"]) if row else None
        use_ghl = not (token and event_type_url) and bool(row and row["ghl_api_token"] and ghl_calendar)
        if not (token and event_type_url) and not use_ghl:
            return "Calendar isn't connected for this business — ask the lead for their preferred day and time instead."
        after_date = (tool_input.get("after_date") or "").strip()
        try:
            tz_name = await _clinic_tz(client_id, from_phone)
            tz = ZoneInfo(tz_name)
            if use_ghl:
                start = (datetime.strptime(after_date, "%Y-%m-%d").replace(tzinfo=tz) if after_date
                         else datetime.now(tz) + timedelta(minutes=15))
                day_times = [s.astimezone(tz) for s in await ghl_integration.find_earliest_available_times(
                    row["ghl_api_token"], ghl_calendar, start, tz_name,
                )]
                if not day_times:
                    return (
                        "No open times found in the next 30 days — this calendar likely hasn't had "
                        "availability set further out yet. Let the lead know you'll follow up once a "
                        "slot opens, or offer to have a human confirm timing with them."
                    )
                return _format_openings(day_times)
            # Calendly requires start_time to be strictly in the future at
            # the moment IT processes the request, not when this code reads
            # the clock — a timestamp that's "now" here can already be past
            # by the time it arrives (network latency, the model's own
            # tool-call round trip), and even today's 00:00Z boundary is
            # already in the past by any afternoon call. Both were hit as
            # real "start_time must be in the future" 400s in testing
            # 2026-09-14. A 15-minute forward buffer clears that race with
            # room to spare while still capturing same-day openings.
            if after_date:
                start_iso = f"{after_date}T00:00:00Z"
            else:
                start_iso = (datetime.now(timezone.utc) + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ")
            slots = await calendly_integration.find_earliest_available_times(
                token, event_type_url, start_iso, max_days=30,
            )
            if not slots:
                return (
                    "No open times found in the next 30 days — this calendar likely hasn't had "
                    "availability set further out yet. Let the lead know you'll follow up once a "
                    "slot opens, or offer to have a human confirm timing with them."
                )
            # Only offer options from the single earliest day — a longer
            # list (multiple days) reads as decision paralysis over SMS.
            # Within that day, offer the EARLIEST and LATEST slot rather
            # than the first two chronologically: two options 30 minutes
            # apart aren't a real choice (if the lead can't make 3:00,
            # they probably can't make 3:30 either), while the day's
            # opening and closing slots actually differentiate. Falls back
            # to the single slot itself when that's all there is.
            earliest_day = None
            day_times: list[datetime] = []
            for s in slots:
                local = datetime.fromisoformat(s["start_time"].replace("Z", "+00:00")).astimezone(tz)
                day_label = local.strftime("%A, %B %-d")
                if earliest_day is None:
                    earliest_day = day_label
                if day_label != earliest_day:
                    break
                day_times.append(local)
            return _format_openings(day_times)
        except Exception as e:
            # This failure was previously silent to Dylan — the model just
            # got a graceful fallback string and asked for a day instead,
            # which looks identical to "no calendar connected" from the
            # outside. Logging it is what actually surfaces a bad/under-
            # scoped token (e.g. Calendly's "Insufficient scope" 403) as
            # something diagnosable instead of an unexplained behavior gap.
            print(f"[response_ai] check_availability failed for client={client_id}: {e}", flush=True)
            return f"Couldn't check the calendar ({e}) — ask for their preferred day and time instead."

    if tool_name == "propose_appointment":
        try:
            async with pool.acquire() as conn:
                contact = await _get_or_create_contact(conn, client_id, from_phone)
            contact_id = contact["id"] if contact else None
            tz_name = await _clinic_tz(client_id, from_phone)
            tz = ZoneInfo(tz_name)

            # One lead, one appointment. The model booked a second slot on
            # top of a form booking it was told about (Advantage Therapy,
            # Craig Grant, 2026-11-01), so this is enforced here, not just
            # prompted. A real move goes through reschedule=true, which
            # cancels the old slot once the new one is confirmed.
            async with pool.acquire() as conn:
                existing = await _upcoming_booking(conn, from_phone, (contact or {}).get("email"), client_id,
                                                   include_missed=True)
            missed = bool(existing and existing["missed"])
            if missed and not tool_input.get("reschedule"):
                # A visit whose time already passed can only be rebooked as a
                # move (free if paid); never a second booking or pay link.
                tool_input = {**tool_input, "reschedule": True}
            if existing and not tool_input.get("reschedule"):
                return (
                    f"Not booked: they ALREADY have an appointment on {_format_booking(existing, tz_name)}. "
                    "Never book a second one. Remind them of it and ask if that time still works. Only if they "
                    "clearly want to move it, call propose_appointment again with reschedule=true."
                )

            async def _release_old(cal_row, keep_row: bool = False) -> None:
                """Cancels the appointment being moved, on its calendar and
                here (silently: staff-initiated, no recovery drip)."""
                if not existing:
                    return
                uri = existing["calendly_event_uri"] or ""
                try:
                    if uri.startswith("ghl:") and cal_row and cal_row["ghl_api_token"]:
                        await ghl_integration.cancel_appointment(cal_row["ghl_api_token"], uri[4:])
                    elif uri.startswith("https://") and cal_row and cal_row["calendly_api_token"]:
                        await calendly_integration.cancel_event(cal_row["calendly_api_token"], uri)
                except Exception as e:
                    print(f"[response_ai] couldn't cancel the old calendar slot {uri} for client={client_id}: {e}", flush=True)
                if keep_row:
                    return  # the appointment itself was just moved in place
                try:
                    await cancel_appointment(existing["id"], notify=False)
                except HTTPException:
                    pass  # already resolved elsewhere

            async def _mark_booked():
                async with pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE client_lead_conversations SET status = 'booked' WHERE client_id = $1 AND phone = $2",
                        client_id, from_phone,
                    )

            async def _log_internally():
                # create_appointment_row acquires its own connection (it's
                # shared with the manual-booking HTTP route) — none held here.
                return await create_appointment_row({
                    "contact_id": contact_id,
                    "prospect_phone": from_phone,
                    "date": tool_input.get("date"),
                    "time": tool_input.get("time"),
                    "timezone": tz_name,
                })

            async with pool.acquire() as conn:
                cal_row = await _calendar_config(conn, client_id)
            token = cal_row["calendly_api_token"] if cal_row else None
            event_type_url = cal_row["calendly_event_type_url"] if cal_row else None
            ghl_calendar = ghl_integration.calendar_id_from_url(cal_row["calendly_url"]) if cal_row else None
            use_ghl = not (token and event_type_url) and bool(cal_row and cal_row["ghl_api_token"] and ghl_calendar)

            # Name/email come from the matched CRM contact (a Meta lead has
            # both from the form). Only when one is genuinely missing does
            # the model collect it and pass it back in — saved onto the
            # contact so it's on file from then on.
            name = (contact.get("owner") if contact else None) or (tool_input.get("lead_name") or "").strip() or None
            email = (contact.get("email") if contact else None) or (tool_input.get("lead_email") or "").strip() or None
            reason = (tool_input.get("reason") or "").strip() or "Visit"
            insurance = None
            if tool_input.get("insurance_visit"):
                # Returning patients only, and only at a clinic that turned it on
                # ([[insurance-eval]], client_ai_flags). Anyone else keeps the
                # normal paid-visit flow (Pinnacle, 2026-12-23).
                async with pool.acquire() as conn:
                    flags = await _client_flags(conn, client_id)
                if not (client_ai_flags.insurance_eval(flags)
                        and (contact or {}).get("lead_source") in _RETURNING_SOURCES):
                    return ("Insurance evaluations aren't available for this lead. Book the normal visit without "
                            "insurance_visit.")
                insurance = (tool_input.get("insurance") or "").strip() or "insurance"
            if contact_id and (tool_input.get("lead_name") or tool_input.get("lead_email")):
                async with pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE contacts SET owner = COALESCE(owner, $2), email = COALESCE(email, $3), "
                        "updated_at = now() WHERE id = $1",
                        contact_id, name, email,
                    )

            # DigiGrowth Booking: book straight in (free visit) or text the
            # page link with the slot pre-picked (paid visit: they pay there).
            import booking_conversion
            import booking_engine
            if await booking_conversion.booking_enabled(client_id):
                try:
                    res = await booking_conversion.ai_book(
                        client_id, from_phone, name, tool_input.get("date") or "", tool_input.get("time") or "",
                        reschedule=bool(existing and tool_input.get("reschedule")),
                        appointment_id=existing["id"] if existing else None,
                        missed=missed,
                        note=booking_conversion.visit_note(
                            reason if reason != "Visit" else (tool_input.get("notes") or ""), insurance),
                        insurance=insurance,
                    )
                except booking_engine.BookingError as e:
                    if str(e) == booking_conversion.NO_MOVABLE_BOOKING:
                        return (
                            "Not moved: this visit can't be changed automatically. Don't say it's moved and "
                            "don't send any payment link. Tell them in one short line that the team will confirm "
                            "the new time with them, then call escalate_to_human with reason 'Wants to move their "
                            f"appointment to {tool_input.get('date')} {tool_input.get('time')}'."
                        )
                    if str(e) == "NEED_NAME":
                        return (
                            "Not booked yet — the calendar needs the lead's name, which isn't on file. Ask them "
                            "for just that in one short message (keep the time they picked), then call "
                            "propose_appointment again with the same date/time plus lead_name."
                        )
                    return (
                        f"Couldn't book {tool_input.get('date')} {tool_input.get('time')}: {e} Don't tell them "
                        "they're booked. Call check_availability again and offer the next open times."
                    )
                if res.get("moved"):
                    # Same booking, new time (already paid). Its external calendar
                    # event, if it also has one, is released; the row stays.
                    await _release_old(cal_row, keep_row=True)
                    await _mark_booked()
                    return (
                        f"Moved to {tool_input.get('date')} {tool_input.get('time')} ({res['tz']}), free of "
                        "charge: their existing booking just changed time, so they pay nothing more and get a "
                        "text confirming the new time. Tell them it's moved and there's no extra charge."
                    )
                if res.get("link"):
                    refund_line = (
                        "Right after the link, add exactly this line, word for word, once: \"If something comes up "
                        "and you can't make it, it's fully refundable up to 24 hours before.\" Say nothing else "
                        "about refunds unless they ask. "
                    ) if res.get("refundable") else (
                        "Don't mention refunds (the visit is less than 24 hours away). ")
                    if tool_input.get("_channel") == "voice":
                        # A phone call can't text: send the link from the
                        # clinic's number now, then the agent talks them through it.
                        import client_sms
                        import lead_flags
                        try:
                            if await lead_flags.is_opted_out(client_id, from_phone):
                                raise RuntimeError("number opted out of texts")
                            # False = skipped silently (Unqualified / STOP / care stage):
                            # the agent must not tell them a text is on its way.
                            if not await client_sms.send_client_sms(
                                    client_id, from_phone,
                                    f"Here's the link to lock in your visit: {res['link']}", stage="ai_reply"):
                                raise RuntimeError("text skipped (lead flagged), nothing was sent")
                        except Exception as e:
                            print(f"[response_ai] voice pay-link text failed for client={client_id}: {e}", flush=True)
                            return (
                                "NOT booked: the payment link could NOT be texted to them. Don't say you texted "
                                "anything. Tell them the clinic's team will reach out to finish booking, then call "
                                "escalate_to_human with reason 'Wants to book "
                                f"{tool_input.get('date')} {tool_input.get('time')}, pay link could not be texted'."
                            )
                        return (
                            "NOT booked yet: this visit is paid when they book. A text with the payment link was "
                            f"just sent to their phone to lock in {tool_input.get('date')} {tool_input.get('time')} "
                            f"({res['tz']}). If this was the first send, say it in ONE relaxed turn, e.g. \"I "
                            "just sent you a text with a link to lock that in. Takes like a minute, Apple Pay works "
                            "too. I'll hang on while you do it.\" If you were re-sending because it didn't arrive, "
                            "just say \"Sent it again, should pop up in a sec.\" and nothing more. "
                            + refund_line.replace("Right after the link", "First send only, right after that") +
                            "Then wait quietly. When they say it's done, call check_payment. Don't say they're "
                            "booked until check_payment says it's paid."
                        )
                    return (
                        "NOT booked yet: this visit is paid when they book, so they confirm it themselves. "
                        f"Text them this link to lock in {tool_input.get('date')} {tool_input.get('time')} "
                        f"({res['tz']}) and pay: {res['link']} . Say it only takes a minute "
                        + ("(Apple Pay or Google Pay works). " if res.get("token") else ". ")
                        + refund_line +
                        "Don't say they're booked or all set until they've done it; they get a confirmation "
                        "text automatically once they pay."
                    )
                await _release_old(cal_row)
                await _mark_booked()
                if res.get("insurance"):
                    return (
                        f"Confirmed on the calendar for {tool_input.get('date')} {tool_input.get('time')} "
                        f"({res['tz']}) as an evaluation billed to their insurance ({res['insurance']}). Nothing "
                        "to pay to book and no payment link: never send one. They'll also get a confirmation text "
                        "with a link to reschedule. Tell them they're all set, to bring their insurance card, and "
                        "that the team will verify their benefits (never promise what the plan covers)."
                    )
                return (
                    f"Confirmed on the calendar for {tool_input.get('date')} {tool_input.get('time')} "
                    f"({res['tz']}). They'll also get a confirmation text with a link to reschedule. Tell them they're all set."
                )

            if use_ghl:
                # GHL calendar: book straight onto it, then record it here
                # under the same ghl:<id> key the client's booking workflow
                # webhook uses (ghl_webhooks.py), so that webhook skips it as
                # already recorded instead of duplicating it.
                # GHL keys the contact on the phone, so only the name is
                # required; the email just lets the calendar send its own
                # confirmation.
                if not name:
                    return (
                        "Not booked yet — the calendar needs the lead's name, which isn't on file. Ask them "
                        "for just that in one short message (keep the time they picked), then call "
                        "propose_appointment again with the same date/time plus lead_name."
                    )
                try:
                    appt = await ghl_integration.create_appointment(
                        cal_row["ghl_api_token"], ghl_calendar, tool_input.get("date"), tool_input.get("time"), tz,
                        name, email, from_phone, reason,
                    )
                except Exception as e:
                    print(f"[response_ai] GHL create_appointment failed for client={client_id}: {e}", flush=True)
                    return (
                        f"Couldn't book {tool_input.get('date')} {tool_input.get('time')} — the calendar "
                        "rejected it (most likely that slot was just taken). Don't tell them they're booked. "
                        "Call check_availability again and offer them the next open times instead."
                    )
                await record_booking(
                    name=name, email=email, phone=from_phone, start_utc=appt["start_utc"], tz_name=tz_name,
                    tracking={}, event_uri=f"ghl:{appt['id']}", client_id=client_id,
                )
                await _release_old(cal_row)
                await _mark_booked()
                return (
                    f"Confirmed on the calendar for {tool_input.get('date')} {tool_input.get('time')} "
                    f"({tz_name}). Tell them they're all set."
                )

            if token and event_type_url:
                # Calendar connected: book straight onto it (unless paid, below), not a tap-to-
                # confirm link. Calendly is the source of truth — its
                # invitee.created webhook (routers/calendly_webhooks.py)
                # creates the appointment row (reminders, the client's
                # booking alert), so nothing is logged internally here;
                # doing so duplicated every booking.
                # Paid offer (e.g. a $49 visit): the API can't collect the
                # payment, so never book it here. Text the lead the link to
                # that exact slot; they fill the form and pay on Calendly, and
                # its invitee.created webhook records the booking as usual.
                # A reschedule of an existing booking is free: they already
                # paid, so book the new slot straight through the API.
                try:
                    paid = await calendly_integration.is_paid_event_type(token, event_type_url)
                except Exception as e:
                    print(f"[response_ai] is_paid check failed for client={client_id}: {e}", flush=True)
                    paid = False
                if paid and existing and tool_input.get("reschedule"):
                    # The API would create an unpaid invitee and the paid
                    # original would then be cancelled: a person moves it.
                    return (
                        "Not moved: this visit can't be changed automatically. Don't say it's moved and "
                        "don't send any payment link. Tell them in one short line that the team will confirm "
                        "the new time with them, then call escalate_to_human with reason 'Wants to move their "
                        f"appointment to {tool_input.get('date')} {tool_input.get('time')}'."
                    )
                if paid:
                    try:
                        link = await calendly_integration.find_slot_scheduling_url(
                            token, event_type_url, tool_input.get("date"), tool_input.get("time"), tz,
                        )
                    except Exception as e:
                        print(f"[response_ai] slot link lookup failed for client={client_id}: {e}", flush=True)
                        link = None
                    if not link:
                        return (
                            f"{tool_input.get('date')} {tool_input.get('time')} isn't open anymore. Don't tell "
                            "them they're booked. Call check_availability again and offer the next open times."
                        )
                    return (
                        "NOT booked yet: this visit is paid when they book, so they confirm it themselves. "
                        f"Text them this link to lock in {tool_input.get('date')} {tool_input.get('time')} "
                        f"({tz_name}), fill in their details and pay: {link} . Say it only takes a minute. "
                        "Don't say they're booked or all set until they've done it."
                    )
                missing = [label for label, value in (("name", name), ("email", email)) if not value]
                if missing:
                    return (
                        f"Not booked yet — the calendar needs the lead's {' and '.join(missing)}, which "
                        "isn't on file. Ask them for just that in one short message (keep the time they "
                        "picked), then call propose_appointment again with the same date/time plus "
                        + " and ".join(f"lead_{m}" for m in missing) + "."
                    )
                try:
                    await calendly_integration.create_booking(
                        token, event_type_url, tool_input.get("date"), tool_input.get("time"), tz,
                        name, email, from_phone, reason,
                    )
                except Exception as e:
                    print(f"[response_ai] create_booking failed for client={client_id}: {e}", flush=True)
                    return (
                        f"Couldn't book {tool_input.get('date')} {tool_input.get('time')} — the calendar "
                        "rejected it (most likely that slot was just taken). Don't tell them they're booked. "
                        "Call check_availability again and offer them the next open times instead."
                    )
                await _release_old(cal_row)
                await _mark_booked()
                return (
                    f"Confirmed on the calendar for {tool_input.get('date')} {tool_input.get('time')} "
                    f"({tz_name}) — they'll get a calendar confirmation by email. Tell them they're all set."
                )

            # No calendar connected: the internal log IS the booking, same as
            # a rep noting a booked time.
            row = await _log_internally()
            await _release_old(cal_row)
            await _mark_booked()
            return f"Booked appointment id={row['id']} for {tool_input.get('date')} {tool_input.get('time')} ({tz_name})."
        except ValueError as e:
            return f"Booking failed: {e}"

    if tool_name == "request_pay_in_person":
        import booking_engine
        import pay_in_person
        try:
            async with pool.acquire() as conn:
                contact = await _get_or_create_contact(conn, client_id, from_phone)
                import client_reactivation
                owner = (await client_reactivation.sender_names(conn, client_id))["owner"]
                origin = await _lead_origin(conn, client_id, from_phone, contact) if contact else None
            res = await pay_in_person.create_request(
                client_id, from_phone, (contact or {}).get("owner") or (tool_input.get("lead_name") or None),
                tool_input.get("date") or "", tool_input.get("time") or "", tool_input.get("message"))
        except booking_engine.BookingError as e:
            return (f"Couldn't file it: {e} Don't promise anything. Call check_availability and offer open "
                    "times, or escalate_to_human if they keep asking.")
        # Dylan 2026-12-06: exact hold wording. Past patients / the clinic's own list
        # already know the owner; ad leads get "our owner, <owner>".
        who_ = owner or "the clinic"
        # Ad leads don't know the owner, so introduce them as the owner.
        who_ = who_ if is_gentle(origin) else (f"our owner, {owner}" if owner else "the clinic")
        who = f"Send exactly: \"One second, I'll check with {who_} and get right back to you.\""
        owner_note = (
            "If you are texting AS the owner (OWNER VOICE), say \"let me check and I will text you right "
            "back\" and do not name the owner. "
        ) if owner else ""
        return (
            f"Request sent to the clinic for {tool_input.get('date')} {tool_input.get('time')} ({res['tz']}). "
            f"Write ONE short text. {who} {owner_note}"
            "Don't say they're booked and don't promise it's okay to pay in person. You won't reply again until "
            "the clinic answers; they text the lead themselves."
        )

    if tool_name == "escalate_to_human":
        reason = (tool_input.get("reason") or "").strip() or "Needs a human"
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE client_lead_conversations SET status = 'escalated', escalation_reason = $3, "
                "escalated_at = now() WHERE client_id = $1 AND phone = $2",
                client_id, from_phone, reason,
            )
        # Queued, not sent here: the alert goes out after this turn's reply,
        # so whoever picks it up sees the lead's thread as it actually stands.
        _pending_escalation_alerts[(client_id, from_phone)] = (reason, bool(tool_input.get("urgent")))
        return ("Escalated: the team has been flagged on this thread, and you won't reply here again until "
                "they hand it back. Write no text: the handoff is silent so a human can just pick up the "
                "conversation.")

    if tool_name == "mark_unqualified":
        _pending_unqualified[(client_id, from_phone)] = (tool_input.get("reason") or "").strip() or "Not a fit"
        return ("Marked Unqualified. Send one short, polite closing text now; after this turn they get no "
                "further automated messages.")

    if tool_name == "close_conversation":
        async with pool.acquire() as conn:
            kind = tool_input.get("kind") if tool_input.get("kind") in ("doing_fine", "not_interested") else "not_interested"
            await conn.execute(
                "UPDATE client_lead_conversations SET status = 'closed', closed_kind = $3, closed_reason = $4 "
                "WHERE client_id = $1 AND phone = $2",
                client_id, from_phone, kind, (tool_input.get("reason") or "").strip()[:300] or None,
            )
        return ("Closed. Send one short, kind closing text now with no question; no automated follow-ups "
                "will go out after it.")

    if tool_name == "schedule_followup":
        try:
            tz = ZoneInfo(await _clinic_tz(client_id, from_phone))
            day = datetime.strptime((tool_input.get("date") or "").strip(), "%Y-%m-%d").date()
            hh, mm = ((tool_input.get("time") or "").strip() or "10:00").split(":")[:2]
            when = datetime(day.year, day.month, day.day, int(hh), int(mm), tzinfo=tz)
        except (ValueError, TypeError):
            return "Couldn't read that date/time. Use date YYYY-MM-DD and time HH:MM (24h)."
        if when <= datetime.now(tz):
            when = datetime.now(tz) + timedelta(days=1)
        async with pool.acquire() as conn:
            await conn.execute(
                r"""
                UPDATE contacts SET client_followup_snooze_until = $3, client_followup_snooze_note = $4,
                                    client_followup_set_by = 'ai'
                WHERE client_id = $1 AND NOT is_client_anchor AND coalesce(phone, '') != ''
                  AND right(regexp_replace(phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                """,
                client_id, from_phone, when, (tool_input.get("note") or "").strip() or None,
            )
        return (f"Check-in scheduled for {when:%A %B} {when.day} at {when:%H:%M} their time. Reply with one "
                "short line (e.g. \"no worries, I'll reach back out then\"), no question needed.")

    return f"Unknown tool: {tool_name}"
