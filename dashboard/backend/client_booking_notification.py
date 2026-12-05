"""Client "you just got a booking" notification — one-shot SMS to the
CLIENT (business owner, e.g. "Brandon" at a PT practice) the moment a NEW
appointment is booked for one of their leads, via internal CRM or the
client portal's self-booking (both funnel through
routers/appointments.py's create_appointment(), the single insert point
for appointment_reminders — see that module's docstring).

Unrelated to reminder_engine.py's 24h/6h/1h reminder sequence, which texts
the LEAD/prospect before their appointment — this fires once, to the
CLIENT, the moment the booking happens. Do not confuse the two.

Fires synchronously (awaited, try/except-wrapped, never raises) from the
bottom of create_appointment() — same one-shot-at-mutation shape as
reminder_engine.send_reschedule_confirmation(). No scheduler/poller.

Editable from Business Resources -> Outreach Templates -> "Client Booking
Alert" (dialer_settings-backed, same pattern as every other automated
message here — see routers/dialer.py's GET/PUT /dialer/client-booking-template).
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from db import get_pool
from merge_fields import first_name_from_owner
from timezone_lookup import clinic_timezone

_DEFAULT_SMS = (
    "Hey {client_first_name}, we just booked you an appointment with "
    "{lead_name} for {when}."
)

TEMPLATE_DEFAULTS = {
    "client_booking_notification_sms": _DEFAULT_SMS,
}


async def _get_templates() -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(TEMPLATE_DEFAULTS.keys()),
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    return {key: values.get(key, default) for key, default in TEMPLATE_DEFAULTS.items()}


def _format_when(appointment_at: datetime, tz_name: str) -> str:
    """"2:00 PM on Thursday, September 4th" — a heads-up to the client in
    their own head, not a countdown they need to double check the timezone
    on, so no timezone abbreviation (unlike reminder_engine's lead-facing
    reminder copy)."""
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("America/New_York")
    local = appointment_at.astimezone(tz)
    day = local.day
    suffix = "th" if 11 <= day % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return local.strftime(f"%-I:%M %p on %A, %B {day}{suffix}")


def alert_first_name(client: dict) -> str:
    """Who the alert greets: booking_notification_name when set (the person
    who actually takes these bookings), else the owner's first name."""
    override = (client.get("booking_notification_name") or "").strip()
    return override.split()[0] if override else first_name_from_owner(client.get("contact_name"))


def _fill(template: str, client_first_name: str, lead_name: str, when: str) -> str:
    return (
        template
        .replace("{client_first_name}", client_first_name)
        .replace("{lead_name}", lead_name)
        .replace("{when}", when)
    )


async def _resolve_client(conn, contact_id) -> dict | None:
    """contact_id -> contacts.client_id -> clients row, preferring
    clients.phone and falling back to the anchor contact's own phone if
    clients.phone is empty. Returns None (never raises) if no client can
    be resolved at all — callers treat that as a silent no-op, same
    pattern as onboarding_sequence._portal_link_for_appointment()."""
    if not contact_id:
        return None
    row = await conn.fetchrow(
        """
        SELECT cl.id, cl.contact_name, cl.phone AS client_phone,
               cl.booking_notification_enabled, cl.booking_notification_name,
               anchor.phone AS anchor_phone
        FROM contacts c
        JOIN clients cl ON cl.id = c.client_id
        LEFT JOIN contacts anchor ON anchor.client_id = cl.id AND anchor.is_client_anchor
        WHERE c.id = $1 AND NOT c.is_client_anchor
        """,
        contact_id,
    )
    return dict(row) if row else None


async def send_booking_notification(row: dict):
    """One-shot SMS to the client the moment a new appointment is booked
    for one of their leads. `row` is the freshly-inserted
    appointment_reminders row (contact_id, prospect_name, prospect_phone,
    appointment_at, prospect_timezone, id). Always stamps
    client_booking_notification_sent_at, even on skip, so a permanently
    unresolvable client (e.g. manual booking with no contact_id) is never
    retried. Never raises — callers must not let a notification bug block
    the booking itself."""
    from routers import sms as sms_router

    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await _resolve_client(conn, row.get("contact_id"))

        if not client:
            print(f"[client_booking_notification] no client resolvable for appointment {row.get('id')} — skipping")
        elif not client["booking_notification_enabled"]:
            print(f"[client_booking_notification] client {client['id']} has notifications disabled — skipping")
        else:
            phone = (client["client_phone"] or client["anchor_phone"] or "").strip()
            if not phone:
                print(f"[client_booking_notification] client {client['id']} has no phone on file (own or anchor contact) — skipping")
            else:
                templates = await _get_templates()
                sms_template = templates["client_booking_notification_sms"]
                if sms_template.strip():
                    try:
                        client_first_name = alert_first_name(client)
                        lead_name = (row.get("prospect_name") or "").strip() or "your lead"
                        when = _format_when(row["appointment_at"], await clinic_timezone(
                            conn, client["id"], row.get("prospect_phone"),
                        ))
                        text = _fill(sms_template, client_first_name, lead_name, when)
                        sms_router._send_twilio(phone, text)
                        # Logged to the owner's chat thread (Dylan wanted it visible,
                        # 2026-12-05). is_automated=True keeps it out of outreach
                        # analytics, same as the milestone texts (csm_extras._log_to_chat).
                        try:
                            await sms_router._get_or_create_conversation(conn, phone)
                            await sms_router._store_message(
                                conn, phone, "assistant", text,
                                stage="client_booking_alert", is_automated=True)
                        except Exception as e:
                            print(f"[client_booking_notification] chat-log write failed for client {client['id']}: {e}")
                    except Exception as e:
                        print(f"[client_booking_notification] SMS failed for client {client['id']} ({phone}): {e}")

        await conn.execute(
            "UPDATE appointment_reminders SET client_booking_notification_sent_at = now() WHERE id = $1",
            row["id"],
        )


# Clients whose past booking alerts get logged to their chat thread (Dylan, 2026-12-05):
# Boulder Body Solutions (Aaron) and Pinnacle Physical Therapy (Brian).
_BACKFILL_CLIENT_IDS = (5, 6)


async def backfill_chat_logs(client_ids=_BACKFILL_CLIENT_IDS) -> None:
    """Idempotent. Logs booking alerts sent before they were logged, dated when they were
    sent. The text is rebuilt from the current template (the sent text wasn't stored).
    Only appointments the alert was really sent for (client enabled, phone on file)."""
    from routers import sms as sms_router

    templates = await _get_templates()
    sms_template = templates["client_booking_notification_sms"]
    if not sms_template.strip():
        return
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT ar.id, ar.contact_id, ar.prospect_name, ar.prospect_phone, ar.appointment_at,
                      ar.client_booking_notification_sent_at AS sent_at
               FROM appointment_reminders ar JOIN contacts c ON c.id = ar.contact_id
               WHERE c.client_id = ANY($1::int[]) AND NOT c.is_client_anchor
                 AND ar.client_booking_notification_sent_at IS NOT NULL
               ORDER BY ar.client_booking_notification_sent_at""", list(client_ids))
        for r in rows:
            try:
                client = await _resolve_client(conn, r["contact_id"])
                if not client or not client["booking_notification_enabled"]:
                    continue
                phone = (client["client_phone"] or client["anchor_phone"] or "").strip()
                if not phone:
                    continue
                exists = await conn.fetchval(
                    f"SELECT 1 FROM sms_messages WHERE stage = 'client_booking_alert' AND direction = 'outbound' "
                    f"AND {sms_router._phone_match('phone', '$1')} AND body LIKE $2 "
                    f"AND abs(extract(epoch FROM sent_at - $3)) < 3600 LIMIT 1",
                    phone, f"%{(r['prospect_name'] or '').strip() or 'your lead'}%", r["sent_at"])
                if exists:
                    continue
                when = _format_when(r["appointment_at"], await clinic_timezone(
                    conn, client["id"], r["prospect_phone"]))
                text = _fill(sms_template, alert_first_name(client),
                             (r["prospect_name"] or "").strip() or "your lead", when)
                await sms_router._get_or_create_conversation(conn, phone)
                await sms_router._store_message(conn, phone, "assistant", text, stage="client_booking_alert",
                                                is_automated=True, sent_at=r["sent_at"])
                print(f"[client_booking_notification] backfilled alert for appointment {r['id']}")
            except Exception as e:
                print(f"[client_booking_notification] backfill failed for appointment {r['id']}: {e}")
