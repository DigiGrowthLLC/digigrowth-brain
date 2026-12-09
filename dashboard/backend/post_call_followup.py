"""Post-sales-call follow-up: recovers prospects who said they need time to think.

Started when Dylan saves a discovery call as Not closed with the reason
"Needs time to think" or "Checking with someone" (appointments.py PATCH ->
start_for_appointment). Dylan's own prospects only, never a clinic's patients.

Cadence (offsets from the click; research + decisions in docs/systems.md):
  1  0h    SMS + email  their Patient Acquisition Blueprint (speed: first follow-up
                         inside the same day is the biggest lever in the data)
  2  3d    SMS          short check-in, questions or decided?
  3  6d    email        answers the usual hesitations + offers a 10 min Q&A call
                         (also adds a To-Do for Dylan to call them, a call + voicemail
                         beats a 4th text)
  4  10d   SMS          no-oriented question ("did you decide to go another direction?")
  5  14d   SMS + email  closing the file, door stays open

Stops for good the moment the prospect replies (SMS or email), books any new call,
the outcome changes, or Dylan presses Stop. Texts and emails only go out 8am-8pm in
the prospect's own timezone. Touch 1 waits for the blueprint to exist (queued through
sales_tracking.queue_blueprint, built on Dylan's PC); if it isn't ready after 12h the
touch is skipped (never a text with no link), Dylan gets a To-Do and the check-ins continue.

Every template is GSM-7 (no em dash, curly quotes, emoji) and never explains how the
service works or quotes a price (context/offer.md wording rules).
"""

import asyncio
import json
from datetime import datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

import integrations
import sales_tracking
from db import get_pool
from merge_fields import first_name_from_owner

# Reasons Dylan can pick on a Not closed call. Only the first two start the flow.
REASONS = {
    "think": "Needs time to think",
    "partner": "Checking with someone",
    "price": "Budget",
    "not_fit": "Not a fit",
    "other": "Other",
}
FOLLOWUP_REASONS = ("think", "partner")

# (touch number, delay from start, channels)
TOUCHES = [
    (1, timedelta(hours=0), ("sms", "email")),
    (2, timedelta(days=3), ("sms",)),
    (3, timedelta(days=6), ("email",)),
    (4, timedelta(days=10), ("sms",)),
    (5, timedelta(days=14), ("sms", "email")),
]
SEND_WINDOW = (8, 20)             # prospect-local hours
BLUEPRINT_WAIT = timedelta(hours=12)

# {first_name} {blueprint_link} {link} (booking page, tagged by channel)
TEMPLATES = {
    1: {
        "sms": "Hey {first_name}, it's Dylan. Great talking today. Here's the blueprint we built for your practice so you can look it over whenever you're ready: {blueprint_link}",
        "subject": "Your practice's blueprint, {first_name}",
        "body": (
            "Hey {first_name},\n\n"
            "Great talking with you today. Take whatever time you need. I built this for your practice so "
            "you have everything in front of you while you think it over:\n\n"
            "{blueprint_link}\n\n"
            "If anything comes up, just reply here and I'll answer it.\n\nDylan"
        ),
    },
    2: {
        "sms": "Hey {first_name}, Dylan here. Any questions come up on the blueprint? Or have you had a chance to decide if this is the right fit for your practice?",
    },
    3: {
        "subject": "The questions most owners ask next",
        "body": (
            "Hey {first_name},\n\n"
            "Most owners I talk to hit the same few questions at this point: is the timing right, what "
            "happens if it doesn't work, and what does it actually take from my side. Happy to go through "
            "any of those with you, and I'll be straight about whether it fits.\n\n"
            "If a quick 10 minute call is easier than typing, grab a time here: {link}\n\n"
            "Or just reply with what's on your mind.\n\nDylan"
        ),
    },
    4: {
        "sms": "{first_name}, did you decide to go in a different direction with this? Totally fine if so, just want to know whether to keep this open for you.",
    },
    5: {
        "sms": "{first_name}, I'm going to close out your file so I'm not cluttering your phone. If the timing ever changes, just text me here and we'll pick it back up.",
        "subject": "Closing your file, {first_name}",
        "body": (
            "Hey {first_name},\n\n"
            "I haven't heard back, so I'll close this out on my end and stop following up. No hard feelings "
            "either way.\n\n"
            "If things change, reply here or book a time: {link}\n\nDylan"
        ),
    },
}

# dialer_settings key -> default, so the copy is editable like the No Show touches.
TEMPLATE_DEFAULTS = {}
for _n, _t in TEMPLATES.items():
    for _k, _v in _t.items():
        TEMPLATE_DEFAULTS[f"post_call_touch{_n}_{_k}"] = _v


async def ensure_schema(conn) -> None:
    await conn.execute("""
        ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS not_closed_reason TEXT;
        CREATE TABLE IF NOT EXISTS post_call_followups (
            id             SERIAL PRIMARY KEY,
            appointment_id INTEGER NOT NULL UNIQUE REFERENCES appointment_reminders(id) ON DELETE CASCADE,
            contact_id     TEXT,
            reason         TEXT NOT NULL,
            started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
            sent           JSONB NOT NULL DEFAULT '{}',   -- {"1": iso, ...}
            stopped_at     TIMESTAMPTZ,
            stop_reason    TEXT,                          -- replied / booked / outcome_changed / manual / completed
            blueprint_url  TEXT
        );
    """)


def _json(v) -> dict:
    if isinstance(v, dict):
        return v
    return json.loads(v) if v else {}


async def _templates() -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)", list(TEMPLATE_DEFAULTS))
    saved = {r["key"]: r["value"] for r in rows if r["value"]}
    return {k: saved.get(k, d) for k, d in TEMPLATE_DEFAULTS.items()}


def _fill(text: str, row: dict, blueprint_url: str | None, channel: str) -> str:
    return (text.replace("{first_name}", first_name_from_owner(row.get("prospect_name")))
            .replace("{blueprint_link}", blueprint_url or "")
            .replace("{link}", integrations.booking_link(channel)))


async def _todo_once(conn, text: str, description: str) -> None:
    await sales_tracking._todo_once(conn, text, description)


async def start_for_appointment(appt: dict) -> dict | None:
    """Called from the PATCH handler after a discovery call is saved as Not
    closed with a follow-up reason. Idempotent: one follow-up per appointment."""
    contact_id = appt.get("contact_id")
    reason = appt.get("not_closed_reason")
    if reason not in FOLLOWUP_REASONS or appt.get("call_type") != "discovery":
        return None
    pool = await get_pool()
    async with pool.acquire() as conn:
        if contact_id and await conn.fetchval(
            "SELECT client_id IS NOT NULL AND NOT is_client_anchor FROM contacts WHERE id = $1", contact_id):
            return None   # a clinic's own patient, never Dylan's pipeline
        if (appt.get("calendly_event_uri") or "").startswith("dgbook:"):
            return None
        row = await conn.fetchrow(
            """INSERT INTO post_call_followups (appointment_id, contact_id, reason) VALUES ($1, $2, $3)
               ON CONFLICT (appointment_id) DO UPDATE SET reason = EXCLUDED.reason,
                 -- Only a follow-up ended by an outcome change restarts. One the prospect
                 -- replied to, Dylan stopped, or that finished never re-sends.
                 started_at = CASE WHEN post_call_followups.stop_reason = 'outcome_changed' THEN now() ELSE post_call_followups.started_at END,
                 sent = CASE WHEN post_call_followups.stop_reason = 'outcome_changed' THEN '{}'::jsonb ELSE post_call_followups.sent END,
                 stopped_at = CASE WHEN post_call_followups.stop_reason = 'outcome_changed' THEN NULL ELSE post_call_followups.stopped_at END,
                 stop_reason = CASE WHEN post_call_followups.stop_reason = 'outcome_changed' THEN NULL ELSE post_call_followups.stop_reason END
               RETURNING *""",
            appt["id"], contact_id, reason)
    if contact_id:
        try:
            await sales_tracking.queue_blueprint(appt)   # reuses an existing page, else builds one on Dylan's PC
        except Exception as e:
            print(f"[post_call] blueprint queue failed for {appt['id']}: {e}", flush=True)
    try:
        await send_due()   # touch 1 goes out now, not at the next poll
    except Exception as e:
        print(f"[post_call] first send failed for {appt['id']}: {e}", flush=True)
    return dict(row)


async def stop_for_appointment(appointment_id: int, why: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE post_call_followups SET stopped_at = now(), stop_reason = $2 "
            "WHERE appointment_id = $1 AND stopped_at IS NULL", appointment_id, why)


async def stop_for_reply(phone: str | None = None, email: str | None = None) -> None:
    """Any inbound text or email from the prospect ends the sequence (a human takes over)."""
    if not phone and not email:
        return
    from routers import sms as sms_router
    pool = await get_pool()
    async with pool.acquire() as conn:
        if phone:
            await conn.execute(
                f"""UPDATE post_call_followups f SET stopped_at = now(), stop_reason = 'replied'
                    FROM appointment_reminders ar
                    WHERE ar.id = f.appointment_id AND f.stopped_at IS NULL
                    AND {sms_router._phone_match('ar.prospect_phone', '$1')}""", phone)
        if email:
            await conn.execute(
                """UPDATE post_call_followups f SET stopped_at = now(), stop_reason = 'replied'
                   FROM appointment_reminders ar
                   WHERE ar.id = f.appointment_id AND f.stopped_at IS NULL
                   AND lower(ar.prospect_email) = lower($1)""", email)


async def _blueprint_url(conn, contact_id: str | None) -> str | None:
    if not contact_id:
        return None
    job = await conn.fetchrow(
        "SELECT url FROM sales_blueprint_jobs WHERE contact_id = $1 AND status = 'done' AND url IS NOT NULL "
        "ORDER BY created_at DESC LIMIT 1", contact_id)
    if job:
        return job["url"]
    existing = await sales_tracking._existing_blueprint(conn, contact_id)
    return f"{sales_tracking.PAGES_BASE}/lp/{existing['slug']}" if existing else None


def _in_window(now_utc: datetime, tz_name: str | None) -> bool:
    try:
        tz = ZoneInfo(tz_name or "America/New_York")
    except Exception:
        tz = ZoneInfo("America/New_York")
    return SEND_WINDOW[0] <= now_utc.astimezone(tz).hour < SEND_WINDOW[1]


async def _send(row: dict, touch: int, channels: tuple, blueprint_url: str | None, templates: dict) -> tuple[int, int]:
    """Returns (channels attempted, channels that went out)."""
    from routers import sms as sms_router
    stage = f"post_call_touch{touch}"
    attempted = ok = 0
    if "sms" in channels:
        phone = (row.get("prospect_phone") or "").strip()
        text = _fill(templates.get(f"post_call_touch{touch}_sms", ""), row, blueprint_url, "sms").strip()
        if phone and text:
            attempted += 1
            try:
                sms_router._send_twilio(phone, text)
                pool = await get_pool()
                async with pool.acquire() as conn:
                    await sms_router._get_or_create_conversation(conn, phone)
                    await sms_router._store_message(conn, phone, "assistant", text, stage=stage, is_automated=True)
                ok += 1
            except Exception as e:
                print(f"[post_call] SMS failed for {phone}: {e}", flush=True)
    if "email" in channels:
        to = (row.get("prospect_email") or "").strip()
        subject = _fill(templates.get(f"post_call_touch{touch}_subject", ""), row, blueprint_url, "email").strip()
        body = _fill(templates.get(f"post_call_touch{touch}_body", ""), row, blueprint_url, "email").strip()
        if to and subject and body:
            attempted += 1
            try:
                res = await asyncio.to_thread(integrations.gmail_send, to, subject, body, is_automated=True)
                if str(res).startswith("Sent email"):
                    ok += 1
                else:
                    print(f"[post_call] email to {to} did not send: {res}", flush=True)
            except Exception as e:
                print(f"[post_call] email failed for {to}: {e}", flush=True)
    return attempted, ok


async def send_due() -> None:
    """Poller (every 5 min): sends at most one due touch per follow-up, in order."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT ar.*, f.id AS fid, f.started_at AS fu_started_at, f.sent AS fu_sent
               FROM post_call_followups f JOIN appointment_reminders ar ON ar.id = f.appointment_id
               WHERE f.stopped_at IS NULL""")
    if not rows:
        return
    templates = await _templates()
    now = datetime.now(dt_timezone.utc)
    for rec in rows:
        row = dict(rec)
        fid, started, sent = row["fid"], row["fu_started_at"], _json(row["fu_sent"])
        async with pool.acquire() as conn:
            # Outcome changed (closed, second call, cleared) or they booked again -> done.
            if row["outcome_close"] != "not_closed" or row.get("not_closed_reason") not in FOLLOWUP_REASONS:
                await conn.execute("UPDATE post_call_followups SET stopped_at = now(), stop_reason = 'outcome_changed' WHERE id = $1", fid)
                continue
            if row.get("contact_id") and await conn.fetchval(
                """SELECT 1 FROM appointment_reminders WHERE contact_id = $1 AND id != $2
                   AND status != 'canceled' AND created_at > $3 AND appointment_at > now() LIMIT 1""",
                row["contact_id"], row["id"], started):
                await conn.execute("UPDATE post_call_followups SET stopped_at = now(), stop_reason = 'booked' WHERE id = $1", fid)
                continue
            blueprint_url = await _blueprint_url(conn, row.get("contact_id"))
            await conn.execute("UPDATE post_call_followups SET blueprint_url = COALESCE($2, blueprint_url) WHERE id = $1", fid, blueprint_url)

        for num, delay, channels in TOUCHES:
            if str(num) in sent:
                continue
            if now < started + delay:
                break
            if not _in_window(now, row.get("prospect_timezone")):
                break
            if num == 1 and not blueprint_url:
                if now < started + BLUEPRINT_WAIT:
                    break   # touch 1 waits for the blueprint to be built
                # Never text "here's the blueprint:" with no link; Dylan sends it by hand.
                async with pool.acquire() as conn:
                    await _todo_once(conn, f"Blueprint not ready for {row.get('prospect_name') or 'prospect'}",
                                     "The post-call follow-up could not send the blueprint. Build it, then send the link by hand. The later check-ins continue.")
                channels = ()
            now_iso = now.isoformat()
            async with pool.acquire() as conn:
                # Atomic claim before sending, so the inline run and the poller can never both send this touch.
                claimed = await conn.fetchval(
                    "UPDATE post_call_followups SET sent = sent || jsonb_build_object($2::text, $3::text) "
                    "WHERE id = $1 AND NOT (sent ? $2::text) RETURNING id", fid, str(num), now_iso)
            if not claimed:
                break
            attempted, ok = await _send(row, num, channels, blueprint_url, templates) if channels else (0, 0)
            if attempted and not ok:
                # Nothing went out: release the claim and retry on the next poll, up to 3 tries.
                fails = int(sent.get(f"f{num}", 0)) + 1
                async with pool.acquire() as conn:
                    if fails < 3:
                        await conn.execute(
                            "UPDATE post_call_followups SET sent = (sent - $2::text) || jsonb_build_object($3::text, $4::int) WHERE id = $1",
                            fid, str(num), f"f{num}", fails)
                    else:
                        await _todo_once(conn, f"Follow-up touch {num} failed for {row.get('prospect_name') or 'prospect'}",
                                         "The text/email could not be sent 3 times (Twilio or Gmail error). Check the connection and message them by hand.")
                if fails < 3:
                    break
            async with pool.acquire() as conn:
                if num == 3:
                    await _todo_once(
                        conn, f"Call {row.get('prospect_name') or 'prospect'} (post-call follow-up)",
                        "Day 6 of the follow-up. A call plus a voicemail beats another text. "
                        "Their blueprint is already sent. Ask what's holding them back.")
                if num == TOUCHES[-1][0]:
                    await conn.execute("UPDATE post_call_followups SET stopped_at = now(), stop_reason = 'completed' WHERE id = $1", fid)
            break


async def status_for_appointments(conn, appointment_ids: list[int]) -> dict:
    if not appointment_ids:
        return {}
    rows = await conn.fetch("SELECT * FROM post_call_followups WHERE appointment_id = ANY($1)", appointment_ids)
    out = {}
    for r in rows:
        sent = _json(r["sent"])
        out[r["appointment_id"]] = {
            "active": r["stopped_at"] is None,
            "stop_reason": r["stop_reason"],
            "touches_sent": sum(1 for k in sent if k.isdigit()),
            "touches_total": len(TOUCHES),
        }
    return out
