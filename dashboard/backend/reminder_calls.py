"""Reminder system v2: confirm-or-call (Dylan, 2026-12-30). Spec: docs/systems.md.

A booked patient is "confirmed" when they reply C / yes to the 24h reminder text
(response_ai.handle_inbound_sms -> try_confirm_by_text) or confirm on the AI
reminder call (confirm_visit). An appointment that is still unconfirmed 20h to 3h
before the visit gets ONE queued call sequence from the third Retell agent kind
'remind' (client_voice_agent): attempt 1 now, attempt 2 about 6h before the visit
if nobody picked up. Anyone still unconfirmed 3h before the visit, or who said
they can't make it, lands on Dylan's To-Do as an at-risk visit.

Gates: the client's remind_voice_enabled switch; call consent (Meta consent line,
the booking page's call box, or remind_call_without_consent); calling hours 8am to
7:45pm clinic time; Do Not Call tags; appointments with id % 5 == 0 are the 20%
holdout (texts only, same holdout as the pre-visit video) so call vs text-only show
rate can be compared. Nothing here ever texts the patient except the one-line
acknowledgement of a text confirm.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import client_voice_agent as va
import lead_flags
from db import get_pool
from timezone_lookup import clinic_timezone

CALL_FROM = timedelta(hours=20)     # start calling once the visit is this close...
CALL_UNTIL = timedelta(hours=3)     # ...and stop queueing new sequences inside this
STOP_WITHIN = timedelta(minutes=45)  # never dial this close to the visit
SECOND_CALL_BEFORE = timedelta(hours=6)
RISK_WITHIN = timedelta(hours=3)    # Dylan 2026-12-31: flag at 3h (was 2h)
MIN_AGE = timedelta(hours=3)        # a booking made minutes ago doesn't need a call
HOLDOUT_MOD = 5                     # same 20% holdout as previsit_video

CONFIRM_LINE = "Reply C to confirm."

_CONFIRM_RE = re.compile(
    r"^\s*(c|yes|y|yep|yup|yeah|ya|confirm|confirmed|i confirm|ok(ay)?|sure|"
    r"(yes|yeah|yep)?[ ,.!]*(i'?ll|i will|we'?ll|we will) (be there|see you( there| then)?)|"
    r"(yes|yeah|yep)?[ ,.!]*see you (then|there|soon)|(yes|yeah|yep)?[ ,.!]*(sounds|looks) good|"
    r"(yes|yeah|yep)?[ ,.!]*(i'?m|we'?re) (coming|on my way|all set)|(yes|yeah|yep)?[ ,.!]*that works)\W*$",
    re.I,
)


ASKED_RE = re.compile(r"reply\s+\w+\s+to\s+confirm|confirm.{0,40}reply", re.I)


def is_confirm_text(body: str | None) -> bool:
    return bool(body and _CONFIRM_RE.match(body.strip()))


def in_holdout(appointment_id: int) -> bool:
    return appointment_id % HOLDOUT_MOD == 0


# ── Text confirmation ────────────────────────────────────────────────────────

async def try_confirm_by_text(conn, client_id: int, phone: str, body: str) -> bool:
    """True = this inbound text was a confirmation of an upcoming visit (stamped,
    acknowledged); the caller then skips the AI reply. Only counts when our last
    outbound text to them was an appointment reminder, so a bare "yes" to some
    other question is never read as a confirmation."""
    if not is_confirm_text(body):
        return False
    import response_ai
    booking = await response_ai._upcoming_booking(conn, phone, None, client_id)
    if not booking or booking["missed"] or booking["appointment_at"] > datetime.now(timezone.utc) + timedelta(days=4):
        return False
    d10 = re.sub(r"\D", "", phone)[-10:]
    last_out = await conn.fetchrow(
        r"""SELECT stage, body FROM client_sms_messages
            WHERE client_id = $1 AND direction = 'outbound'
              AND right(regexp_replace(to_number, '\D', '', 'g'), 10) = $2
            ORDER BY created_at DESC LIMIT 1""", client_id, d10)
    # Only when the last text we sent was a reminder that actually asked them to
    # confirm ("Reply C to confirm"), so a bare "ok" to anything else isn't one.
    if not last_out or not (last_out["stage"] or "").startswith("appointment_reminder") \
            or not ASKED_RE.search(last_out["body"] or ""):
        return False
    stamped = await conn.fetchval(
        """UPDATE appointment_reminders SET confirmed_at = coalesce(confirmed_at, now()),
               confirm_source = coalesce(confirm_source, 'text')
           WHERE id = $1 AND confirmed_at IS NULL RETURNING id""", booking["id"])
    if stamped:
        tz = await clinic_timezone(conn, client_id, phone)
        when = response_ai._format_booking(booking, tz)
        import client_sms
        try:
            await client_sms.send_client_sms(client_id, phone, f"Thanks, you're confirmed for {when}. See you then!",
                                             stage="appointment_confirmed_ack")
        except Exception as e:
            print(f"[reminder_calls] ack text failed client={client_id}: {e}", flush=True)
    return True


# ── Live-call functions ──────────────────────────────────────────────────────

async def confirm_from_call(row) -> str:
    if row["source"] == "test" or not row["appointment_id"]:
        return "(Test call: nothing recorded.) Say one short line that you'll see them then, and end the call."
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE appointment_reminders SET confirmed_at = coalesce(confirmed_at, now()), "
            "confirm_source = coalesce(confirm_source, 'call') WHERE id = $1", row["appointment_id"])
    return "Confirmed. Say one short line like 'Great, we'll see you then.' and end the call."


async def cannot_make_it(row, args: dict) -> str:
    reason = (args.get("reason") or "").strip()[:200] or "said they can't make it"
    if row["source"] == "test" or not row["appointment_id"]:
        return "(Test call: nothing recorded.) Say someone from the clinic will reach out, and end the call."
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _flag_at_risk(conn, row["appointment_id"], f"Told the reminder call: {reason}")
    return "Noted. Say 'No problem, thanks for letting us know. Someone from the clinic will reach out.' and end the call."


async def _flag_at_risk(conn, appointment_id: int, note: str) -> None:
    got = await conn.fetchrow(
        """UPDATE appointment_reminders ar SET at_risk_at = now(), at_risk_note = $2
           FROM contacts c WHERE ar.id = $1 AND c.id = ar.contact_id AND ar.at_risk_at IS NULL
           RETURNING ar.appointment_at, ar.prospect_name, ar.prospect_phone, c.client_id, c.owner""",
        appointment_id, note)
    if not got:
        return
    client = await conn.fetchval("SELECT name FROM clients WHERE id = $1", got["client_id"])
    tz = await clinic_timezone(conn, got["client_id"], got["prospect_phone"])
    try:
        from zoneinfo import ZoneInfo
        local = got["appointment_at"].astimezone(ZoneInfo(tz))
    except Exception:
        local = got["appointment_at"]
    who = got["prospect_name"] or got["owner"] or got["prospect_phone"] or "a patient"
    await conn.execute(
        "INSERT INTO todos (text, description, due_date) VALUES ($1, $2, $3)",
        f"At-risk visit: {who} ({client}) {local:%a %-I:%M %p}",
        f"{note}. Visit {local:%A %B %-d at %-I:%M %p}, phone {got['prospect_phone'] or 'unknown'}. "
        "Have the clinic call them personally, or fill the slot.",
        datetime.now(timezone.utc).date())


# ── Stop rules + retry ───────────────────────────────────────────────────────

async def stop_reason(conn, row) -> str | None:
    if row["source"] == "test":
        return None
    ar = await conn.fetchrow(
        "SELECT status, appointment_at, confirmed_at, reminders_stopped_at, reschedule_requested_at "
        "FROM appointment_reminders WHERE id = $1", row["appointment_id"])
    if not ar or ar["status"] != "scheduled":
        return "visit no longer scheduled"
    if ar["confirmed_at"]:
        return "confirmed"
    if ar["reminders_stopped_at"]:
        return "reminders stopped"
    if ar["reschedule_requested_at"]:
        return "asked to move it"
    if row["lead_since"] and abs((ar["appointment_at"] - row["lead_since"]).total_seconds()) > 60:
        return "visit moved"  # lead_since holds the time this call was queued for
    if ar["appointment_at"] - datetime.now(timezone.utc) < STOP_WITHIN:
        return "too close to the visit"
    d10 = va._digits10(row["phone"])
    seq_start = await conn.fetchval("SELECT created_at FROM client_voice_calls WHERE id = $1", row["seq_id"]) or row["created_at"]
    if await conn.fetchval(
        """SELECT 1 FROM client_sms_messages WHERE client_id = $1 AND direction = 'inbound' AND created_at > $2
             AND right(regexp_replace(from_number, '\\D', '', 'g'), 10) = $3""",
        row["client_id"], seq_start, d10,
    ):
        return "texted back"
    tags = await conn.fetchval(
        """SELECT array_agg(lower(regexp_replace(t, '[^A-Za-z]', '', 'g'))) FROM contacts c, unnest(coalesce(c.tags, '{}')) t
           WHERE c.client_id = $1 AND right(regexp_replace(c.phone, '\\D', '', 'g'), 10) = $2""",
        row["client_id"], d10) or []
    if any(t in tags for t in ("dontcontact", "donotcontact", "dnc", "donotcall", "smsoptedout", "unqualified")):
        return "do not call"
    return None


async def after_attempt(row, outcome: str) -> None:
    """No answer / voicemail on attempt 1 -> one more try about 6h out (in calling
    hours). Nothing is texted from here: the regular reminder texts already carry on."""
    if row["source"] == "test" or outcome not in ("no_answer", "voicemail") or row["attempt"] != 1:
        return
    pool = await get_pool()
    async with pool.acquire() as conn:
        ar = await conn.fetchrow("SELECT appointment_at FROM appointment_reminders WHERE id = $1", row["appointment_id"])
        if not ar:
            return
        tz = await va._tz(row["client_id"], row["phone"])
        now = datetime.now(timezone.utc)
        cand = max(now + timedelta(minutes=90), ar["appointment_at"] - SECOND_CALL_BEFORE)
        # Walk back into calling hours (a 7am visit's 6h-before is 1am).
        local = cand.astimezone(tz)
        for _ in range(24):
            if va._in_window(local) or cand <= now + timedelta(minutes=30):
                break
            cand -= timedelta(minutes=30)
            local = cand.astimezone(tz)
        if cand <= now + timedelta(minutes=30) or not va._in_window(local) \
                or ar["appointment_at"] - cand < STOP_WITHIN + timedelta(minutes=30):
            return
        await va._insert_attempt(
            conn, client_id=row["client_id"], phone=row["phone"], run_at=cand, source=row["source"], attempt=2,
            seq_id=row["seq_id"], lead_name=row["lead_name"], lead_email=row["lead_email"], note=None, lead_since=row["lead_since"],
            agent_kind="remind", appointment_id=row["appointment_id"], texted_first=True)


# ── Scheduler job (every 5 minutes, main.py) ─────────────────────────────────

async def _consent(conn, cfg, client_id: int, phone: str, appointment_row) -> bool:
    if cfg["remind_call_without_consent"]:
        return True
    since = cfg["voice_consent_meta_since"]
    # The lead's own consent: a Meta form lead who arrived after the consent line went live,
    # or the booking page's call-consent box. Manual / imported / Calendly contacts don't count.
    if since and await conn.fetchval(
        r"""SELECT 1 FROM contacts WHERE client_id = $1 AND lead_source = 'meta_form' AND created_at >= $3
            AND right(regexp_replace(phone, '\D', '', 'g'), 10) = $2 LIMIT 1""",
        client_id, va._digits10(phone), since):
        return True
    return bool(await conn.fetchval(
        r"""SELECT 1 FROM booking_partials WHERE client_id = $1 AND call_consent IS TRUE
              AND right(regexp_replace(phone, '\D', '', 'g'), 10) = $2 LIMIT 1""",
        client_id, va._digits10(phone)))


async def process_due() -> None:
    """Queue confirm-call sequences and flag at-risk visits. Never raises."""
    try:
        pool = await get_pool()
        now = datetime.now(timezone.utc)
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                f"""SELECT ar.id, ar.appointment_at, ar.prospect_name, ar.prospect_phone, ar.prospect_email,
                           c.client_id, c.phone AS contact_phone, c.owner
                    FROM appointment_reminders ar
                    JOIN contacts c ON c.id = ar.contact_id
                    JOIN client_marketing_config cmc ON cmc.client_id = c.client_id
                    WHERE ar.status = 'scheduled' AND ar.reminders_stopped_at IS NULL
                      AND ar.reschedule_requested_at IS NULL AND ar.confirmed_at IS NULL
                      AND ar.confirm_call_queued_at IS NULL
                      AND ar.appointment_at BETWEEN $1 AND $2
                      AND ar.reminders_armed_at <= $3
                      AND c.client_id IS NOT NULL AND NOT c.is_client_anchor
                      AND ar.id % {HOLDOUT_MOD} <> 0
                      AND cmc.remind_voice_enabled
                      AND NOT {lead_flags.UNQUALIFIED_SQL}""",
                now + CALL_UNTIL, now + CALL_FROM, now - MIN_AGE)
            for r in rows:
                cfg = await va._config(conn, r["client_id"])
                phone = va.e164(r["prospect_phone"] or r["contact_phone"])
                if not phone or va._ready(cfg, "remind"):
                    continue
                if not await _consent(conn, cfg, r["client_id"], phone, r):
                    await conn.execute("UPDATE appointment_reminders SET confirm_call_queued_at = now() WHERE id = $1", r["id"])
                    continue  # no call consent: the texts carry on (marked so it isn't re-checked every 5 min)
                await conn.execute("UPDATE appointment_reminders SET confirm_call_queued_at = now() WHERE id = $1", r["id"])
                await va._insert_attempt(
                    conn, client_id=r["client_id"], phone=phone, run_at=now, source="reminder", attempt=1,
                    lead_name=r["prospect_name"] or r["owner"], lead_email=r["prospect_email"], note=None,
                    lead_since=r["appointment_at"], agent_kind="remind", appointment_id=r["id"], texted_first=True)
            risky = await conn.fetch(
                f"""SELECT ar.id FROM appointment_reminders ar JOIN contacts c ON c.id = ar.contact_id
                    WHERE ar.status = 'scheduled' AND ar.reminders_stopped_at IS NULL AND ar.confirmed_at IS NULL
                      AND ar.at_risk_at IS NULL AND ar.appointment_at BETWEEN $1 AND $2
                      AND ar.reminders_armed_at <= $3 AND c.client_id IS NOT NULL AND NOT c.is_client_anchor
                      AND ar.id % {HOLDOUT_MOD} <> 0
                      AND NOT {lead_flags.UNQUALIFIED_SQL}
                      AND EXISTS (SELECT 1 FROM client_marketing_config m WHERE m.client_id = c.client_id AND m.remind_voice_enabled)""",
                now, now + RISK_WITHIN, now - MIN_AGE)
            for r in risky:
                called = await conn.fetchval(
                    "SELECT 1 FROM client_voice_calls WHERE appointment_id = $1 AND agent_kind = 'remind' "
                    "AND status IN ('done', 'ringing', 'in_progress') LIMIT 1", r["id"])
                await _flag_at_risk(conn, r["id"], "Still unconfirmed 3 hours before the visit"
                                    + (" after the confirm call" if called else " (no call was made)"))
    except Exception as e:
        print(f"[reminder_calls] process_due failed: {e}", flush=True)
