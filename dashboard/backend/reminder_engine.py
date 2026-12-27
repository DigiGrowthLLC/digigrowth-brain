"""Appointment reminder sender — scheduled from main.py's APScheduler job.

Sends SMS (via routers/sms.py's Twilio helper) + email (via integrations.gmail_send)
at 72h/24h/6h/1h before each scheduled appointment, in the prospect's own timezone,
plus a reschedule notice (send_reschedule_confirmation(), called from
routers/appointments.py's edit endpoint). There is no immediate booking-confirmation
send — booking a call only schedules the 24h/6h/1h reminders.

Each message instance (24h, 6h, 1h, reschedule) has its own SMS text, email
subject, and email body — independently editable from Business Resources →
Outreach Templates (stored in dialer_settings, same store as
the "Send Info" templates — see routers/dialer.py's GET/PUT /dialer/reminder-template).
SMS Sequence templates moved to their own sms_sequences table, see
routers/sms_sequences.py. Falls back to the DEFAULT_* constants below if a key
has never been saved. Templates support {first_name}, {when}, and
{Meeting_Link} placeholders — the last one is resolved fresh at send time via
integrations.find_appointment_meeting_link() (looks up the real Calendly-
generated join link from Dylan's synced Google Calendar; falls back to the
generic Calendly URL if no matching calendar event/link is found).
"""

import asyncio
from datetime import datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from db import get_pool
from merge_fields import first_name_from_owner
from routers import sms as sms_router
import integrations

# (window label, sent-at column, hours before appointment, template instance key)
_WINDOWS = [
    ("72h", "reminder_72h_sent_at", 72, "72h"),  # 3-day reminder (Dylan, 2026-12-27)
    ("24h", "reminder_24h_sent_at", 24, "24h"),
    ("6h",  "reminder_6h_sent_at", 6,  "6h"),
    ("1h",  "reminder_1h_sent_at", 1,  "1h"),
]
# Onboarding/launch calls: the 1h window only, with the client copy.
_CLIENT_WINDOWS = [
    ("1h",  "reminder_1h_sent_at", 1,  "client_1h"),
]


def windows_for(call_type: str) -> list:
    return _WINDOWS if call_type == "discovery" else _CLIENT_WINDOWS

_72H_SMS_DEFAULT = "Hey {first_name}, quick reminder, your call with DigiGrowth is coming up on {when}. Talk soon!"
_24H_SMS_DEFAULT = "Hey {first_name}, quick reminder — your call with DigiGrowth is tomorrow ({when}). Talk soon!"
_6H_SMS_DEFAULT  = "Hey {first_name}, quick reminder — your call with DigiGrowth is in a few hours ({when}). Talk soon!"
_1H_SMS_DEFAULT  = "Hey {first_name}, quick reminder — your call with DigiGrowth is in about an hour ({when}). Talk soon!"
_REMINDER_SUBJECT_DEFAULT = "Reminder: your upcoming call with DigiGrowth"

# Onboarding/launch calls with clients get this one reminder and nothing else
# (Dylan, 2026-10-29): 1h out, carrying the meeting link. Its own instance so
# the discovery 1h copy (a sales reminder) never reaches a client.
_CLIENT_1H_SMS_DEFAULT = "Hey {first_name}, our call starts in about an hour ({when}). Here's the meeting link: {Meeting_Link}"
_CLIENT_1H_SUBJECT_DEFAULT = "Meeting link for our call in 1 hour"

_RESCHEDULE_SMS_DEFAULT = "Hey {first_name}, heads up — your call with DigiGrowth has been rescheduled to {when}. See you then!"
_RESCHEDULE_EMAIL_BODY_DEFAULT = _RESCHEDULE_SMS_DEFAULT
_RESCHEDULE_SUBJECT_DEFAULT = "Your visit has been rescheduled — DigiGrowth"

# Each of the 5 message instances gets its own sms/email_subject/email_body —
# key prefix -> (sms default, email subject default, email body default).
# dialer.py's GET/PUT /dialer/reminder-template iterate this dict generically,
# so adding/renaming an instance here is the only change needed on the backend.
TEMPLATE_INSTANCES = {
    "72h":          (_72H_SMS_DEFAULT, _REMINDER_SUBJECT_DEFAULT, _72H_SMS_DEFAULT),
    "24h":          (_24H_SMS_DEFAULT, _REMINDER_SUBJECT_DEFAULT, _24H_SMS_DEFAULT),
    "6h":           (_6H_SMS_DEFAULT, _REMINDER_SUBJECT_DEFAULT, _6H_SMS_DEFAULT),
    "1h":           (_1H_SMS_DEFAULT, _REMINDER_SUBJECT_DEFAULT, _1H_SMS_DEFAULT),
    "client_1h":    (_CLIENT_1H_SMS_DEFAULT, _CLIENT_1H_SUBJECT_DEFAULT, _CLIENT_1H_SMS_DEFAULT),
    "reschedule":   (_RESCHEDULE_SMS_DEFAULT, _RESCHEDULE_SUBJECT_DEFAULT, _RESCHEDULE_EMAIL_BODY_DEFAULT),
}

# dialer_settings key -> hardcoded fallback, for GET /dialer/reminder-template
# and the templated sends below to share one source of truth.
TEMPLATE_DEFAULTS = {}
for _instance, (_sms, _subject, _body) in TEMPLATE_INSTANCES.items():
    TEMPLATE_DEFAULTS[f"reminder_{_instance}_sms"] = _sms
    TEMPLATE_DEFAULTS[f"reminder_{_instance}_email_subject"] = _subject
    TEMPLATE_DEFAULTS[f"reminder_{_instance}_email_body"] = _body


async def _get_templates() -> dict:
    """Fresh read of every editable reminder template, falling back to
    TEMPLATE_DEFAULTS for any key never saved — same pattern as
    routers/sms.py send_info_message()."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(TEMPLATE_DEFAULTS.keys()),
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    return {key: values.get(key, default) for key, default in TEMPLATE_DEFAULTS.items()}


def _format_local(appointment_at: datetime, tz_name: str) -> str:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("America/New_York")
    local = appointment_at.astimezone(tz)
    return local.strftime("%A, %B %-d at %-I:%M %p %Z")


def _fill(template: str, row: dict, meeting_link: str) -> str:
    first_name = first_name_from_owner(row.get("prospect_name"))
    when = _format_local(row["appointment_at"], row["prospect_timezone"])
    return (
        template
        .replace("{first_name}", first_name)
        .replace("{when}", when)
        .replace("{Meeting_Link}", meeting_link)
    )


async def _send_instance(row: dict, instance: str, templates: dict, stage: str) -> bool:
    """Send one template instance (24h/6h/1h/reschedule) — SMS uses
    its own text, email uses its own subject + body, independently editable.

    Returns True if at least one channel genuinely reached the prospect (or
    there was nothing to attempt), so the caller marks the window sent.
    Returns False only when every attempted channel failed — then nothing
    went out and the next poll can safely retry. Never retry a partial
    success: the window is tracked once for both channels, so retrying
    would resend the channel that already worked on every 5-min poll.
    Caught live 2026-10-20 — Twilio was suspended (401), every SMS failed,
    and Kylie Dugan + Natalia Martinez each got the 24h email ~every 10 min.
    A failure logging the message into sms_conversations AFTER Twilio
    already accepted it doesn't count as a send failure either — the text
    still reached the recipient, it just won't show up in the inbox UI."""
    # Blocking Google API call, hence to_thread — same pattern as gmail_send
    # below. Looked up once per send rather than once per template field.
    meeting_link = await asyncio.to_thread(
        integrations.find_appointment_meeting_link, row["appointment_at"], row.get("prospect_email"),
    )
    if not meeting_link:
        # The Calendly booking URL is not a join link; a client who's told
        # "here's the meeting link" needs to be pointed at their invite instead.
        if instance == "client_1h":
            print(f"[reminder_engine] no meeting link found for appointment {row.get('id')}, pointing client to their invite")
            meeting_link = "the link in your calendar invite"
        else:
            meeting_link = integrations.CALENDLY_URL

    sms_text    = _fill(templates[f"reminder_{instance}_sms"], row, meeting_link)
    subject     = _fill(templates[f"reminder_{instance}_email_subject"], row, meeting_link)
    email_body  = _fill(templates[f"reminder_{instance}_email_body"], row, meeting_link)

    attempted = 0
    delivered = 0

    phone = (row.get("prospect_phone") or "").strip()
    if phone:
        attempted += 1
        try:
            sms_router._send_twilio(phone, sms_text)
        except Exception as e:
            print(f"[reminder_engine] SMS SEND FAILED for {phone}: {e}")
        else:
            delivered += 1
            try:
                pool = await get_pool()
                async with pool.acquire() as conn:
                    await sms_router._get_or_create_conversation(conn, phone)
                    await sms_router._store_message(conn, phone, "assistant", sms_text, stage=stage, is_automated=True)
            except Exception as e:
                # The text already went out — this is a logging/inbox-visibility
                # failure only, not a reason to resend it on the next poll.
                print(f"[reminder_engine] SMS to {phone} sent but failed to log to inbox: {e}")

    email = (row.get("prospect_email") or "").strip()
    if email:
        attempted += 1
        try:
            result = await asyncio.to_thread(integrations.gmail_send, email, subject, email_body, is_automated=True, urgent=True)
            if result.startswith("Sent email"):
                delivered += 1
            else:
                print(f"[reminder_engine] email SEND FAILED for {email}: {result}")
        except Exception as e:
            print(f"[reminder_engine] email SEND FAILED for {email}: {e}")

    if attempted and not delivered:
        print(f"[reminder_engine] {instance} reminder for appointment {row.get('id')}: every channel failed, will retry next poll")
        return False
    return True


async def cancel_queued_reminder_emails(conn, email: str | None) -> int:
    """Pull this prospect's not-yet-sent reminder emails out of email_outbox.
    Reminders are queued (gmail_send), not sent, and the outbox only lets one
    out every 10 min — so stopping/canceling/rescheduling an appointment must
    also clear what's already queued, or the backlog keeps draining for
    hours. Caught live 2026-10-20: 22 duplicate 24h reminders were still
    queued for Kylie Dugan + Natalia Martinez after their reminders were
    stopped. priority 0 = urgent=True, which only this module's sends use."""
    email = (email or "").strip()
    if not email:
        return 0
    result = await conn.execute(
        "UPDATE email_outbox SET status = 'canceled', result = 'canceled: appointment reminders stopped' "
        "WHERE status = 'queued' AND priority = 0 AND lower(to_email) = lower($1)",
        email,
    )
    return int(result.split()[-1])


async def send_reschedule_confirmation(row: dict):
    """Immediate notice sent when routers/appointments.py's edit endpoint
    changes an appointment's date/time/timezone. Doesn't touch sent-at
    columns itself — the caller already reset the 24h/6h/1h flags."""
    templates = await _get_templates()
    await _send_instance(row, "reschedule", templates, "reschedule_confirmation")


async def send_due_reminders():
    """Poll for scheduled appointments that have crossed a 24h/6h/1h window
    without that window's reminder having gone out yet, and send it.

    A window is only sent if there was ever genuine lead time for it —
    measured from reminders_armed_at (booking time, or the moment it was
    last rescheduled — see routers/appointments.py's update_appointment)
    to appointment_at. Without this check, booking (or rescheduling) an
    appointment for e.g. 4 hours out would fire the 24h AND 6h reminders
    immediately on the very next poll, since "now" is already past both of
    those thresholds — instead, a window whose lead time was never actually
    available is permanently skipped, and only windows that still make
    sense (e.g. just the 1h one, in that example) go out on schedule."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            # Dylan's own sales-pipeline appointments ONLY (no contact, no
            # client_id, or the client's anchor contact) — same exclusion as
            # call_reminders.py/appointments.py's list_appointments(). A
            # client's own lead (client_id set AND NOT is_client_anchor) must
            # NEVER reach this path: it sends via DigiGrowth's own shared
            # Twilio/Gmail with copy hardcoded to say "your call with
            # DigiGrowth" (see DEFAULT_* below), which is wrong on every
            # count for a client's real patient. Caught live 2026-09-14 —
            # this ran unfiltered against every appointment_reminders row
            # since portal_book_appointment() started writing real client
            # bookings into the same shared table. A client lead's actual
            # reminder is client_appointment_sequence.py's job (their own
            # Twilio/Gmail + their own client_sequence_steps copy) — not yet
            # wired for the scheduled 24h/6h/1h windows (only one-shot no
            # show/cancellation touches so far), so client leads currently
            # get NO reminder at all rather than the wrong one. Flag to
            # Dylan as a follow-up build, not silently left as-is.
            # Discovery calls get the full 24h/6h/1h set; onboarding/launch
            # calls with clients get only the 1h meeting-link reminder
            # (Dylan, 2026-10-29; see windows_for()).
            """
            SELECT ar.* FROM appointment_reminders ar
            LEFT JOIN contacts c ON c.id = ar.contact_id
            WHERE ar.status = 'scheduled' AND ar.appointment_at > now()
            AND ar.reminders_stopped_at IS NULL
            AND (c.id IS NULL OR c.client_id IS NULL OR c.is_client_anchor)
            -- a clinic patient's DigiGrowth Booking is never Dylan's pipeline
            AND coalesce(ar.calendly_event_uri, '') NOT LIKE 'dgbook:%'
            """
        )
    if not rows:
        return

    templates = await _get_templates()
    now = datetime.now(dt_timezone.utc)
    for record in rows:
        row = dict(record)
        lead_time = row["appointment_at"] - row["reminders_armed_at"]
        for window_label, sent_col, hours_before, instance in windows_for(row["call_type"]):
            if row[sent_col] is not None:
                continue
            if lead_time < timedelta(hours=hours_before):
                continue
            if hours_before >= 72 and row["appointment_at"] - now <= timedelta(hours=60):
                continue  # the 3-day text is at most 12h late; never sent once the call is inside ~2.5 days
            if now >= row["appointment_at"] - timedelta(hours=hours_before):
                sent_ok = await _send_instance(row, instance, templates, f"reminder_{window_label}")
                if not sent_ok:
                    continue  # leave {sent_col} NULL so this window retries on the next poll
                pool = await get_pool()
                async with pool.acquire() as conn:
                    await conn.execute(
                        f"UPDATE appointment_reminders SET {sent_col} = now() WHERE id = $1", row["id"],
                    )
