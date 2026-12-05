"""Client prospect follow-up — a CLIENT's own 4-touch "gone quiet" nudge.

Client-portal port of dm_followup_sequence.py (Dylan's own DM Reach
follow-up), for a client's own leads: sends from the client's own Twilio
number (client_sms.py), reads the client's own SMS log (client_sms_messages),
and uses the client's own copy (client_sequence_steps, sequence_key
'prospect_followup' — an SMS + email pair per touch, step_order 0-1 = Touch 1,
2-3 = Touch 2, 4-5 = Touch 3, 6-7 = Touch 4, same pairing as the no-show/cancellation drips;
editable from the Clients admin panel, previewed on the portal's Sequences
tab). Only the SMS step sends: DigiGrowth stopped offering client email
(2026-10-28).
Never touches sms_conversations/sms_messages or Dylan's own templates.

State lives on the lead's contacts row (client_followup_* columns) since
client leads have no sms_conversations row.

Enrollment (client_followup_enrolled_at):
  - automatically, the moment the client's response AI texts the lead (the
    Meta lead opener or any AI reply) or the client replies manually from
    the portal inbox — see client_sms.send_client_sms's maybe_enroll() call.
    Same idea as Dylan's sequence auto-enrolling on an AI setter reply.
  - manually, from the portal Sequences tab's "View Active Prospects" queue
    (add()), and un-enrolled from the same queue (remove()).
  Neither path enrolls a lead who has booked (see _BOOKED_SQL).

Each poll, the stop/restart behavior is derived from live message
timestamps, exactly like dm_followup_sequence.py:
  1. Booked (any appointment on file, or the AI marked the conversation
     'booked'): hard-clear the enrollment and the whole cycle. Booked leads
     are handed to the reminder/no-show/cancellation sequences instead, and
     can't be re-enrolled.
  2. Ball in the client's court (last inbound text from the lead >= last
     outbound text): clear the anchor and touch columns. This is "stops the moment they reply" — the
     response AI (or the client) answers them, and nothing sends until
     another outbound message goes unanswered.
  3. Ball in the prospect's court: if the last outbound is newer than the
     anchor and every touch already sent, it's a genuinely new silence cycle
     (a real message, not one of this sequence's own touches) — re-anchor
     on it and clear the touch columns.
  4. Send whichever touch is next due: Touch 1 3h after the anchor, Touch 2
     24h after Touch 1's actual send, Touch 3 3 days after Touch 2's, Touch 4
     7 days after Touch 3's —
     chained off real sends so a stale anchor can never fire a burst (see
     dm_followup_sequence.py's docstring for the full reasoning). A touch
     that comes due during quiet hours (9pm-8am in the lead's timezone, see
     lead_flags.py) waits for the morning.

Leads tagged Unqualified (lead_flags.py) are dropped from the sequence and
can't be enrolled, same as booked leads. A lead whose last touch goes out
with no reply is tagged "Database Reactivation".

Not ported: Dylan's dialer escalation (flip to 'dialer-lead' 24h after Touch
2) — clients have no dialer queue, only a per-lead Call button — and the
"Not Interested" stop, since the portal has no disposition control; a client
stops a prospect by removing them from the queue instead.

Templates support {first_name}, {business} (the client's name), and {link}
(the client's Calendly booking link, blank if none is connected). When the
client's response AI is on, each SMS touch is rewritten from the thread by
response_ai.write_followup_text (template = its brief, and the fallback).
"""

from datetime import datetime, timedelta, timezone as dt_timezone

import lead_flags
from db import get_pool
from merge_fields import first_name_from_owner
from timezone_lookup import clinic_timezone

SEQUENCE_KEY = "prospect_followup"

# (touch number, sent-at column, reference column — None means the anchor,
# otherwise the previous touch's own sent-at column — and delay)
_TOUCHES = [
    (1, "client_followup_touch1_sent_at", None, timedelta(hours=3)),
    (2, "client_followup_touch2_sent_at", "client_followup_touch1_sent_at", timedelta(hours=24)),
    (3, "client_followup_touch3_sent_at", "client_followup_touch2_sent_at", timedelta(days=3)),
    (4, "client_followup_touch4_sent_at", "client_followup_touch3_sent_at", timedelta(days=7)),
]

# Once the lead has replied at least once, a gone-quiet thread gets a
# lighter touch: one nudge the next day, then a closing text 3 days later,
# instead of the full 3h/24h/3d/7d cycle meant for leads who never answered
# the opener (a CrosaCore lead got 4 "no rush" texts in 2 days mid-
# conversation, 2026-10-10). Touch 4's column/template is the closing one.
_TOUCHES_REPLIED = [
    (1, "client_followup_touch1_sent_at", None, timedelta(hours=20)),
    (4, "client_followup_touch4_sent_at", "client_followup_touch1_sent_at", timedelta(days=3)),
]

_CLEAR_CYCLE = (
    "client_followup_anchor_at = NULL, client_followup_touch1_sent_at = NULL, "
    "client_followup_touch2_sent_at = NULL, client_followup_touch3_sent_at = NULL, "
    "client_followup_touch4_sent_at = NULL"
)

# A lead counts as booked if their status is 'appointment-booked' (what
# routers/appointments.py stamps on a booking) or 'client' (already
# converted), they carry a tag like "Appointment Booked"/"Booked" (any case
# or separator — clients make their own tags in the portal), any appointment
# is on file for them (matched by contact, phone, or email — a Calendly
# booking may carry only some of these, same matching as
# response_ai._upcoming_booking), or the response AI marked their
# conversation booked. `c` must be the contacts alias.
_BOOKED_SQL = r"""(
    c.status IN ('appointment-booked', 'client')
    OR EXISTS (
        SELECT 1 FROM unnest(coalesce(c.tags, '{}')) t
        WHERE lower(regexp_replace(t, '[^A-Za-z]', '', 'g')) IN ('appointmentbooked', 'booked')
    )
    OR EXISTS (
        SELECT 1 FROM appointment_reminders a
        WHERE a.contact_id = c.id
           OR (coalesce(c.phone, '') != '' AND right(regexp_replace(coalesce(a.prospect_phone, ''), '\D', '', 'g'), 10)
               = right(regexp_replace(c.phone, '\D', '', 'g'), 10))
           OR (coalesce(c.email, '') != '' AND lower(a.prospect_email) = lower(c.email))
    )
    OR EXISTS (
        SELECT 1 FROM client_lead_conversations clc
        WHERE clc.client_id = c.client_id AND clc.status = 'booked'
          AND right(regexp_replace(clc.phone, '\D', '', 'g'), 10) = right(regexp_replace(coalesce(c.phone, ''), '\D', '', 'g'), 10)
    )
)"""

# The response AI closed this thread (not interested) or handed it to a
# human (escalated): no automated nudges. A human reply or the lead
# texting back reopens a closed thread (response_ai.handle_inbound_sms); an
# escalated one stays with the human until they hand it back in the portal.
_PAUSED_SQL = r"""EXISTS (
    SELECT 1 FROM client_lead_conversations clc
    WHERE clc.client_id = c.client_id AND clc.status IN ('closed', 'escalated')
      AND right(regexp_replace(clc.phone, '\D', '', 'g'), 10) = right(regexp_replace(coalesce(c.phone, ''), '\D', '', 'g'), 10)
)"""

# The lead is in an open database-reactivation round (check-in / last call):
# that campaign sends its own touches and owns the lead until it ends, so
# no "gone quiet" nudges on top (Advantage's last-call leads got one 3h
# after the reactivation text, 2026-11-17). If they reply, the round ends
# as 'replied' and the AI conversation's follow-ups work as normal.
_IN_REACTIVATION_SQL = """EXISTS (
    SELECT 1 FROM reactivation_enrollments re
    WHERE re.contact_id = c.id AND re.status IN ('queued', 'active')
)"""

# client_sms_messages rows for contact `c`'s phone on its own client's number.
_THREAD_SQL = r"""
    FROM client_sms_messages m
    WHERE m.client_id = c.client_id AND m.direction = '{direction}'
      AND right(regexp_replace(CASE WHEN m.direction = 'outbound' THEN m.to_number ELSE m.from_number END, '\D', '', 'g'), 10)
          = right(regexp_replace(c.phone, '\D', '', 'g'), 10)
"""


def _fill(template: str, row: dict) -> str:
    text = (
        (template or "")
        .replace("{first_name}", first_name_from_owner(row.get("owner")))
        .replace("{business}", row.get("client_name") or "")
        .replace("{link}", row.get("booking_link") or "")
    )
    # No calendar connected: don't leave "...whenever you're free: " dangling.
    return text.rstrip(" :")


async def maybe_enroll(client_id: int, phone: str) -> None:
    """Called from client_sms.send_client_sms after a conversational send (a
    response AI text or a manual portal reply). Enrolls the matching lead if
    they aren't already enrolled and haven't booked. Never raises — a
    failure here must never fail the send it's attached to."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                rf"""
                UPDATE contacts c SET client_followup_enrolled_at = now()
                WHERE c.client_id = $1 AND NOT c.is_client_anchor
                  AND c.client_followup_enrolled_at IS NULL
                  AND coalesce(c.phone, '') != ''
                  AND right(regexp_replace(c.phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                  AND NOT {_BOOKED_SQL} AND NOT {lead_flags.UNQUALIFIED_SQL} AND NOT {_PAUSED_SQL}
                  AND NOT {lead_flags.STAGE_BLOCK_SQL} AND coalesce(c.care_stage, '') != 'inactive'
                  AND NOT {_IN_REACTIVATION_SQL}
                """,
                client_id, phone,
            )
    except Exception as e:
        print(f"[client_followup_sequence] enroll failed for client={client_id} phone={phone}: {e}")


async def _send_checkin(row: dict) -> None:
    """The check-in a lead asked for. Written from the thread by the
    response AI; skipped (not templated) if the agent is off or fails, since
    there's no template for "you asked me to text you now"."""
    import client_sms
    import response_ai

    text = await response_ai.write_followup_text(
        row["client_id"], row["phone"], "", checkin_note=row.get("client_followup_snooze_note") or "",
    )
    if not text:
        print(f"[client_followup_sequence] no check-in text for client={row['client_id']} phone={row['phone']}")
        return
    try:
        await client_sms.send_client_sms(row["client_id"], row["phone"], text, stage=f"{SEQUENCE_KEY}_checkin")
    except Exception as e:
        print(f"[client_followup_sequence] check-in failed for client={row['client_id']} phone={row['phone']}: {e}")


async def _send_touch(row: dict, touch_num: int, sms_step: dict) -> None:
    """One touch = the touch's SMS step, best-effort."""
    import client_sms
    import response_ai

    text = _fill((sms_step or {}).get("body"), row)
    if text.strip():
        # With the client's response AI on, the agent rewrites the touch from
        # the thread itself (the lead's pain, the times already offered);
        # the template is the brief and the fallback.
        text = await response_ai.write_followup_text(
            row["client_id"], row["phone"], text, final=touch_num == len(_TOUCHES),
        ) or text
        try:
            await client_sms.send_client_sms(row["client_id"], row["phone"], text, stage=f"{SEQUENCE_KEY}_touch{touch_num}")
        except Exception as e:
            print(f"[client_followup_sequence] SMS failed for client={row['client_id']} phone={row['phone']}: {e}")


async def _send_unenrolled_checkins(conn, now: datetime) -> None:
    """A check-in the lead asked for (schedule_followup) from someone who
    isn't in this sequence: anyone with an appointment on file (a cancel, a
    no-show, a past patient answering a reactivation check-in) can't enroll,
    but "text me next week" still has to happen. Skipped, and cleared, if
    they've since booked something upcoming, opted out, been marked
    Unqualified / Don't contact, or the thread is closed or with a human."""
    rows = await conn.fetch(
        rf"""
        SELECT c.*, cl.name AS client_name,
               (EXISTS (
                   SELECT 1 FROM appointment_reminders a
                   WHERE (a.contact_id = c.id OR right(regexp_replace(coalesce(a.prospect_phone, ''), '\D', '', 'g'), 10)
                          = right(regexp_replace(c.phone, '\D', '', 'g'), 10))
                     AND a.status != 'canceled' AND a.appointment_at > now()
               ) OR {lead_flags.UNQUALIFIED_SQL} OR {lead_flags.OPTED_OUT_SQL} OR {lead_flags.DONT_CONTACT_SQL}
                 OR {lead_flags.STAGE_BLOCK_SQL} OR c.care_stage = 'inactive'
                 OR {_PAUSED_SQL}) AS drop_it
        FROM contacts c
        JOIN clients cl ON cl.id = c.client_id
        JOIN client_marketing_config cmc ON cmc.client_id = c.client_id
        WHERE c.client_followup_snooze_until IS NOT NULL AND c.client_followup_snooze_until <= now()
          AND c.client_followup_enrolled_at IS NULL
          AND c.client_id IS NOT NULL AND NOT c.is_client_anchor AND coalesce(c.phone, '') != ''
          AND coalesce(cmc.twilio_number, '') != ''
        """
    )
    for record in rows:
        row = dict(record)
        if not row["drop_it"] and lead_flags.in_quiet_hours(await clinic_timezone(conn, row["client_id"], row["phone"]), now):
            continue
        await conn.execute(
            "UPDATE contacts SET client_followup_snooze_until = NULL, client_followup_snooze_note = NULL WHERE id = $1",
            row["id"],
        )
        if not row["drop_it"]:
            await _send_checkin(row)


async def send_due_touches():
    """Poll enrolled client leads and, per lead, either clear (booked / they
    replied), start a new silence cycle, or send whichever touch is next due
    — at most one touch per lead per poll. See module docstring."""
    pool = await get_pool()
    now = datetime.now(dt_timezone.utc)
    async with pool.acquire() as conn:
        # Booked and Unqualified leads leave the sequence for good; closed
        # and escalated threads, and leads in an open reactivation round,
        # leave until something re-enrolls them.
        await conn.execute(
            f"UPDATE contacts c SET client_followup_enrolled_at = NULL, {_CLEAR_CYCLE}, "
            "client_followup_snooze_until = NULL, client_followup_snooze_note = NULL "
            f"WHERE c.client_followup_enrolled_at IS NOT NULL "
            f"AND ({_BOOKED_SQL} OR {lead_flags.UNQUALIFIED_SQL} OR {_PAUSED_SQL} OR {_IN_REACTIVATION_SQL}"
            f" OR {lead_flags.STAGE_BLOCK_SQL} OR c.care_stage = 'inactive')"
        )
        await _send_unenrolled_checkins(conn, now)
        rows = await conn.fetch(
            f"""
            SELECT c.*, cl.name AS client_name,
                   coalesce(nullif(cmc.calendly_event_type_url, ''), cl.calendly_url) AS booking_link,
                   (SELECT bs.booking_slug FROM booking_settings bs
                     WHERE bs.client_id = c.client_id AND bs.enabled) AS dg_booking_slug,
                   (SELECT MAX(m.created_at) {_THREAD_SQL.format(direction='outbound')}) AS last_outbound_at,
                   (SELECT MAX(m.created_at) {_THREAD_SQL.format(direction='inbound')}) AS last_inbound_at
            FROM contacts c
            JOIN clients cl ON cl.id = c.client_id
            JOIN client_marketing_config cmc ON cmc.client_id = c.client_id
            WHERE c.client_followup_enrolled_at IS NOT NULL
              AND c.client_id IS NOT NULL AND NOT c.is_client_anchor
              AND coalesce(c.phone, '') != ''
              AND coalesce(cmc.twilio_number, '') != ''
            """
        )
        if not rows:
            return

        step_rows = await conn.fetch(
            "SELECT client_id, step_order, channel, subject, body FROM client_sequence_steps "
            "WHERE sequence_key = $1 AND client_id = ANY($2) AND enabled AND channel = 'sms'",
            SEQUENCE_KEY, list({r["client_id"] for r in rows}),
        )
        steps = {(s["client_id"], s["step_order"], s["channel"]): dict(s) for s in step_rows}

        for record in rows:
            row = dict(record)
            # DigiGrowth Booking wins over a leftover Calendly link when it's on.
            if row.get("dg_booking_slug"):
                import booking_engine
                row["booking_link"] = booking_engine.booking_page_url(row["dg_booking_slug"])
            last_outbound_at = row["last_outbound_at"]
            last_inbound_at = row["last_inbound_at"]
            if last_outbound_at is None:
                continue

            if last_inbound_at is not None and last_inbound_at >= last_outbound_at:
                # Ball in the client's court — they just replied.
                if row["client_followup_anchor_at"] is not None:
                    await conn.execute(f"UPDATE contacts SET {_CLEAR_CYCLE} WHERE id = $1", row["id"])
                continue

            snooze_until = row.get("client_followup_snooze_until")
            if snooze_until is not None:
                # They asked to be texted at a set time (schedule_followup):
                # nothing goes out before it, then one check-in from the
                # thread. That check-in is a new outbound, so the normal
                # cycle re-anchors on it if they don't answer.
                if now < snooze_until or lead_flags.in_quiet_hours(await clinic_timezone(conn, row["client_id"], row["phone"]), now):
                    continue
                await conn.execute(
                    "UPDATE contacts SET client_followup_snooze_until = NULL, client_followup_snooze_note = NULL "
                    "WHERE id = $1", row["id"],
                )
                await _send_checkin(row)
                continue

            known_times = [t for t in (
                row["client_followup_anchor_at"], row["client_followup_touch1_sent_at"],
                row["client_followup_touch2_sent_at"], row["client_followup_touch3_sent_at"],
                row["client_followup_touch4_sent_at"],
            ) if t is not None]
            if not known_times or last_outbound_at > max(known_times):
                await conn.execute(
                    "UPDATE contacts SET client_followup_anchor_at = $1, client_followup_touch1_sent_at = NULL, "
                    "client_followup_touch2_sent_at = NULL, client_followup_touch3_sent_at = NULL, "
                    "client_followup_touch4_sent_at = NULL WHERE id = $2",
                    last_outbound_at, row["id"],
                )
                row["client_followup_anchor_at"] = last_outbound_at
                row["client_followup_touch1_sent_at"] = None
                row["client_followup_touch2_sent_at"] = None
                row["client_followup_touch3_sent_at"] = None
                row["client_followup_touch4_sent_at"] = None

            anchor = row["client_followup_anchor_at"]
            touches = _TOUCHES_REPLIED if last_inbound_at is not None else _TOUCHES
            for touch_num, sent_col, ref_col, delay in touches:
                if row[sent_col] is not None:
                    continue
                reference = anchor if ref_col is None else row[ref_col]
                if reference is not None and now >= reference + delay:
                    if lead_flags.in_quiet_hours(await clinic_timezone(conn, row["client_id"], row["phone"]), now):
                        break  # due, but it's night where they are — send at 8am
                    sms_step = steps.get((row["client_id"], (touch_num - 1) * 2, "sms"))
                    if sms_step:
                        await _send_touch(row, touch_num, sms_step)
                    # Stamped even when the client has no copy for this
                    # touch, so a blanked-out touch is skipped rather than
                    # stalling the rest of the sequence.
                    await conn.execute(f"UPDATE contacts SET {sent_col} = now() WHERE id = $1", row["id"])
                    if touch_num == len(_TOUCHES):
                        await lead_flags.add_tag(row["id"], lead_flags.REACTIVATION_TAG)
                break


def _progress(row: dict) -> dict:
    total = len(_TOUCHES)
    sent = sum(1 for _, col, _, _ in _TOUCHES if row.get(col) is not None)
    next_due = None
    if row.get("client_followup_anchor_at") and sent < total:
        _, _, ref_col, delay = _TOUCHES[sent]
        reference = row["client_followup_anchor_at"] if ref_col is None else row.get(ref_col)
        next_due = reference + delay if reference else None
    if row.get("client_followup_anchor_at") is None:
        # Either they replied last, or they were just enrolled and the next
        # poll hasn't anchored the cycle yet — same state either way.
        label = "Waiting for an unanswered text"
    elif sent == total:
        label = f"All {total} touches sent"
    elif sent:
        label = f"Touch {sent} of {total} sent"
    else:
        label = "Touch 1 pending"
    return {"touches_sent": sent, "touches_total": total, "step_label": label, "next_touch_due_at": next_due}


async def list_active(client_id: int) -> list[dict]:
    """Everyone enrolled for this client — backs the portal Sequences tab's
    'View Active Prospects' queue."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, owner, business, phone, client_followup_enrolled_at, client_followup_anchor_at,
                   client_followup_touch1_sent_at, client_followup_touch2_sent_at, client_followup_touch3_sent_at,
                   client_followup_touch4_sent_at
            FROM contacts
            WHERE client_id = $1 AND NOT is_client_anchor AND client_followup_enrolled_at IS NOT NULL
            ORDER BY client_followup_enrolled_at ASC
            """,
            client_id,
        )
    return [
        {
            "id": r["id"], "prospect_name": r["owner"] or r["business"] or r["phone"], "phone": r["phone"],
            **_progress(dict(r)),
        }
        for r in rows
    ]


async def add(client_id: int, contact_id: str) -> str | None:
    """Manually enroll one of this client's leads. Returns None on success,
    or an error message. The cycle starts from their thread's last outbound
    message on the next poll, same as an automatic enrollment."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"SELECT c.id, c.phone, {_BOOKED_SQL} AS booked, {lead_flags.UNQUALIFIED_SQL} AS unqualified FROM contacts c "
            "WHERE c.id = $1 AND c.client_id = $2 AND NOT c.is_client_anchor",
            contact_id, client_id,
        )
        if not row:
            return "Lead not found"
        if not (row["phone"] or "").strip():
            return "This lead has no phone number on file"
        if row["booked"]:
            return "This lead has already booked, so they get appointment reminders instead"
        if row["unqualified"]:
            return "This lead is tagged Unqualified, so they get no automated messages. Remove the tag first"
        await conn.execute(
            f"UPDATE contacts SET client_followup_enrolled_at = now(), {_CLEAR_CYCLE} WHERE id = $1",
            contact_id,
        )
    return None


async def remove(client_id: int, contact_id: str) -> bool:
    """Take one lead out of the sequence. They're re-enrolled automatically
    the next time the AI or the client texts them, same as a fresh lead."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"UPDATE contacts SET client_followup_enrolled_at = NULL, {_CLEAR_CYCLE} "
            "WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor AND client_followup_enrolled_at IS NOT NULL "
            "RETURNING id",
            contact_id, client_id,
        )
    return row is not None
