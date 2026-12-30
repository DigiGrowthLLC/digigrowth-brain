"""Appointment reminders — manual booking capture (rep enters date/time/timezone
when dispositioning a call "Appointment Booked") + status list for the
Upcoming Appointments panel. Actual reminder sends are handled by
reminder_engine.send_due_reminders(), scheduled from main.py.

The PATCH handler below also drives the No Show outreach sequence: marking
an appointment's outcome_show = 'no_show' stamps outcome_show_at, resets its
touch/stop columns, and sends Touch 1 immediately — no_show_sequence.
send_due_touches() (also scheduled from main.py) picks up Touches 2-4 on
their normal schedule from there.

The /cancel endpoint below drives the same shape of sequence for
cancellations — cancel_sequence.py, see that module's docstring.

Marking an appointment's outcome_close = 'closed' (won) stamps
outcome_close_at, auto-creates the client + portal (linked to the contact),
and fires the onboarding welcome email immediately; the portal email + SMS
follows the next morning at 8am ET — onboarding_sequence.py.
POST /appointment-reminders/{id}/onboarding/send-followup sends that portal
email + SMS right away instead.

GET  /appointment-reminders/sequence/{sequence} and the /add, /remove
sub-routes below (sequence in "no_show"/"cancel"/"reminder") back the
Outreach Templates tab's "View Active Prospects" queue for each of the three
sequence types — list who's currently mid-sequence with their progress, pull
someone out early, or manually (re-)enroll a specific appointment row. These
reuse the exact same columns/engines above; they don't introduce a new send
path, just manual control over the existing one.
"""

import os
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Query

from db import get_pool
from timezone_lookup import guess_timezone, prospect_timezone, US_TIMEZONES
import calendly_integration
import client_autosetup
import cancel_sequence
import client_appointment_sequence
import client_booking_notification
import no_show_sequence
import post_call_followup
import onboarding_sequence
import reminder_engine
import sales_tracking

router = APIRouter()

# appointment_reminders.call_type — which of Dylan's Calendly links a
# booking came through (see db.py). Only 'discovery' is a sales call.
CALL_TYPES = ("discovery", "onboarding", "launch")


def follow_up_appointment_sql(alias: str = "ar") -> str:
    """SQL predicate: TRUE when appointment row `alias` is a follow-up call
    (e.g. the 2nd call of a two-call close) rather than a fresh booking —
    the same contact already had an earlier, non-canceled appointment whose
    start time had already passed when this one was booked. Follow-ups are
    excluded from booking/show analytics (Dylan, 2026-10-02) so a two-call
    close doesn't count as two appointments booked.

    A prior appointment marked no_show doesn't qualify — rebooking someone
    who never showed is a genuinely new booking attempt, and excluding it
    would also drop that rebook's show from the show rate. Canceled priors
    don't qualify either (no call happened; Calendly reschedules land as
    cancel + new booking)."""
    return f"""EXISTS (
        SELECT 1 FROM appointment_reminders prior_ar
        WHERE prior_ar.contact_id = {alias}.contact_id
          AND prior_ar.id != {alias}.id
          AND prior_ar.call_type = 'discovery'
          AND prior_ar.status != 'canceled'
          AND prior_ar.outcome_show IS DISTINCT FROM 'no_show'
          AND prior_ar.appointment_at <= {alias}.created_at
    )"""


# sequence key -> engine module + the columns that track its 3-touch drip,
# shared by the /sequence/{sequence} list/add/remove endpoints below. The
# "reminder" sequence isn't in here — it's a fixed 3-window (24h/6h/1h)
# countdown to appointment_at rather than a drip from an anchor event, so
# it's handled separately in the endpoints below.
#
# Touch 2 (the old 3h, SMS-only "same-day follow-up") was removed by
# request from both no_show_sequence.py and cancel_sequence.py — touch_cols/
# touch_delays below only list touches 1/3/4 to match, so the "Active
# Prospects" progress display doesn't sit forever "waiting" on a touch that
# will never send. See either sequence module's docstring for why the
# numbering gap (1, then 3, then 4) is kept instead of renumbered.
_SEQUENCE_CONFIG = {
    "no_show": {
        "module": no_show_sequence,
        "active_where": "ar.outcome_show = 'no_show' AND ar.no_show_sequence_stopped_at IS NULL",
        "anchor_col": "outcome_show_at",
        "touch_cols": [
            "no_show_touch1_sent_at", "no_show_touch3_sent_at", "no_show_touch4_sent_at",
        ],
        "touch_delays": [timedelta(hours=0), timedelta(hours=24), timedelta(hours=72)],
        "stopped_col": "no_show_sequence_stopped_at",
    },
    "cancel": {
        "module": cancel_sequence,
        "active_where": "ar.status = 'canceled' AND ar.cancel_sequence_stopped_at IS NULL",
        "anchor_col": "canceled_at",
        "touch_cols": [
            "cancel_touch1_sent_at", "cancel_touch3_sent_at", "cancel_touch4_sent_at",
        ],
        "touch_delays": [timedelta(hours=0), timedelta(hours=24), timedelta(hours=72)],
        "stopped_col": "cancel_sequence_stopped_at",
    },
}


def _touch_progress(row: dict, cfg: dict) -> dict:
    """3-touch-drip progress (no_show/cancel) — how many touches have gone
    out and when the next one is due, for display in the queue list."""
    anchor = row.get(cfg["anchor_col"])
    sent_count = sum(1 for c in cfg["touch_cols"] if row.get(c) is not None)
    total = len(cfg["touch_cols"])
    next_due = anchor + cfg["touch_delays"][sent_count] if anchor and sent_count < total else None
    return {
        "touches_sent": sent_count,
        "touches_total": total,
        "step_label": f"Touch {sent_count} of {total} sent" if sent_count else "Touch 1 pending",
        "next_touch_due_at": next_due,
    }


def _reminder_progress(row: dict) -> dict:
    """24h/6h/1h reminder-window progress, mirroring reminder_engine.py's
    own lead-time logic so the displayed 'next due' matches what will
    actually fire."""
    windows = [(label, col, hours) for label, col, hours, _ in reminder_engine.windows_for(row["call_type"])]
    sent_labels = [label for label, col, _ in windows if row.get(col) is not None]
    appt_at = row["appointment_at"]
    lead_time = appt_at - row["reminders_armed_at"]
    next_due = None
    for _label, col, hours in windows:
        if row.get(col) is not None or lead_time < timedelta(hours=hours):
            continue
        next_due = appt_at - timedelta(hours=hours)
        break
    return {
        "touches_sent": len(sent_labels),
        "touches_total": len(windows),
        "step_label": f"Sent: {', '.join(sent_labels)}" if sent_labels else "None sent yet",
        "next_touch_due_at": next_due,
    }


@router.get("/appointment-reminders/timezones")
async def list_timezones():
    """Static list for the booking form's timezone dropdown."""
    return US_TIMEZONES


@router.get("/appointment-reminders/guess-timezone")
async def guess_timezone_for_phone(phone: str = Query(...), city: str | None = None, state: str | None = None):
    """The contact card's city/state when given (or found by phone), else
    the area code."""
    if city or state:
        return {"timezone": guess_timezone(phone, city, state)}
    pool = await get_pool()
    async with pool.acquire() as conn:
        return {"timezone": await prospect_timezone(conn, phone)}


async def create_appointment_row(payload: dict) -> dict:
    """Create a booking — the single insert point for appointment_reminders,
    shared by the manual-entry form's route below AND response_ai.py's
    propose_appointment tool (an AI-driven booking is just another caller of
    this same function, not a separate code path). Raises ValueError on bad
    input rather than HTTPException so it's usable outside a request
    context. Expects: contact_id (optional), prospect_name, prospect_phone,
    prospect_email, date ("YYYY-MM-DD"), time ("HH:MM", 24h), timezone
    (IANA name), calendly_event_uri (optional -- set only by
    routers/calendly_webhooks.py, lets a later invitee.canceled webhook find
    and cancel this row automatically). Returns the full inserted row."""
    date_str = (payload.get("date") or "").strip()
    time_str = (payload.get("time") or "").strip()
    tz_name  = (payload.get("timezone") or "").strip()

    if not date_str or not time_str or not tz_name:
        raise ValueError("date, time, and timezone are required")

    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        raise ValueError(f"Unknown timezone: {tz_name}")

    try:
        local_dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    except ValueError:
        raise ValueError("date must be YYYY-MM-DD and time must be HH:MM")

    call_type = payload.get("call_type") or "discovery"
    if call_type not in CALL_TYPES:
        raise ValueError(f"call_type must be one of {', '.join(CALL_TYPES)}")

    # sales_campaign_id: Dylan's own discovery calls count toward whichever
    # sales campaign is running when they're booked (sales_tracking.py,
    # Analytics -> Campaigns -> Sales). A client's patient never does.
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"""
            INSERT INTO appointment_reminders
                (contact_id, prospect_name, prospect_phone, prospect_email, appointment_at, prospect_timezone, calendly_event_uri, call_type,
                 sales_campaign_id)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8,
                CASE WHEN $8 = 'discovery'
                      AND COALESCE($7, '') NOT LIKE 'dgbook:%'
                      AND NOT EXISTS (SELECT 1 FROM contacts WHERE id = $1 AND client_id IS NOT NULL AND NOT is_client_anchor)
                     THEN {sales_tracking.ACTIVE_SALES_CAMPAIGN_SQL} END)
            RETURNING *
            """,
            payload.get("contact_id"),
            payload.get("prospect_name"),
            payload.get("prospect_phone"),
            payload.get("prospect_email"),
            local_dt,
            tz_name,
            payload.get("calendly_event_uri"),
            call_type,
        )

    # Notify the CLIENT (business owner) that a new appointment just landed
    # for one of their leads — a one-shot SMS, unrelated to the LEAD-facing
    # 24h/6h/1h reminder sequence below/elsewhere. See
    # client_booking_notification.py's docstring. Never allowed to block
    # the booking itself. Skipped for an appointment already in the past
    # (a backfill, e.g. recreating a dropped Calendly booking so its
    # cancellation drip can run): "new booking" for a past date is noise.
    try:
        if local_dt > datetime.now(tz):
            await client_booking_notification.send_booking_notification(dict(row))
    except Exception as e:
        print(f"[appointments] client booking notification failed for appointment {row['id']}: {e}")

    # Mark the win: flip contacts.status to 'appointment-booked' and, if the
    # booking was made from a specific channel's thread (the Inbox passes
    # `channel: "sms"|"email"` — see InboxPanel.jsx's replyChannel), tag
    # *that* channel's conversation with disposition='booked'. This is what
    # Analytics' Booked counts (sms_conversations.disposition /
    # email_conversations.disposition) and the Pipeline by-grade Booked
    # count (contacts.status) actually read — without it, a booking made
    # from the Inbox or CRM never showed up anywhere in Analytics.
    #
    # Deliberately channel-scoped rather than tagging both threads: a
    # contact can have an active SMS conversation and an active email
    # conversation at once, but a single booking only ever happened through
    # one of them (or neither, e.g. a Dialer/CRM booking with no channel
    # context) — tagging both as 'booked' double-counts the win on a
    # channel that had nothing to do with it. Swallow errors so a DB hiccup
    # here never blocks the booking itself from having saved.
    #
    # Deliberately does NOT set status='closed' — booking an appointment
    # should not close the conversation thread in the Inbox; the prospect
    # may still reply and the thread should stay open for that.
    #
    # Skipped entirely for a follow-up call (see follow_up_appointment_sql):
    # the prospect's booking was already credited on their first call, and
    # re-running this would hand a channel booked credit it never earned
    # and could knock contacts.status back to 'appointment-booked'.
    # Onboarding/launch calls are client calls, not a prospect booking —
    # no booked credit, same as a follow-up below.
    contact_id = payload.get("contact_id")
    channel = payload.get("channel")
    if contact_id and call_type == "discovery":
        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                is_follow_up = await conn.fetchval(
                    f"SELECT {follow_up_appointment_sql('ar')} FROM appointment_reminders ar WHERE ar.id = $1",
                    row["id"],
                )
                if is_follow_up:
                    return dict(row)
                # A client's own lead: only its own status flips (their
                # portal's follow-up sequence reads it). Dylan's Inbox
                # threads and campaign booked credit are never touched.
                is_client_lead = await conn.fetchval(
                    "SELECT client_id IS NOT NULL AND NOT is_client_anchor FROM contacts WHERE id = $1",
                    contact_id,
                )
                if is_client_lead:
                    await conn.execute(
                        "UPDATE contacts SET status = 'appointment-booked', updated_at = now() WHERE id = $1",
                        contact_id,
                    )
                    return dict(row)
                # Credit is keyed off the contact's own campaign tag, not a
                # guess about which channel "actually" drove the booking.
                # Self-service Calendly bookings (routers/calendly_webhooks.py)
                # never pass `channel` at all, and even an explicit channel
                # from the Inbox doesn't tell us whether the OTHER channel's
                # thread should also get credit. Three narrower attempts at
                # this (2026-09-14/16/17/19: inferring channel only when
                # "unambiguous", requiring the thread not already be closed)
                # each left real, campaign-tagged bookings uncounted — a
                # contact with threads on both channels was left uncredited
                # entirely, and a thread already closed (e.g. no-showed then
                # dispositioned) never got stamped even when unambiguous.
                # Caught live 2026-09-22 (third time): V.1.4's Analytics
                # count was two appointments short.
                #
                # The actual rule the campaign stats need: any conversation
                # (sms or email) that already carries a campaign_id for this
                # contact gets booked_at stamped, independent of the other
                # channel's state and independent of that thread's current
                # status — a closed thread's booking still really happened.
                # If an explicit `channel` was passed (Inbox reply), that
                # channel is credited even without a campaign_id, same as
                # before. This can credit both channels when both are
                # campaign-tagged, which is correct: a prospect run through
                # both an SMS and an email campaign who then books did get
                # touched by both.
                #
                # Every disposition='booked' write also hard-clears any live
                # DM Follow-Up enrollment — dm_followup_sequence.py's poller
                # already excludes rows with disposition set, but a booked
                # prospect should never sit around "enrolled" either (see
                # that module's docstring and
                # POST /inbox/contact/{id}/dm-followup's refusal to
                # re-enroll a dispositioned contact).
                _clear_dm_followup = (
                    "dm_followup_enrolled_at = NULL, dm_followup_anchor_at = NULL, "
                    "dm_followup_touch1_sent_at = NULL, dm_followup_touch2_sent_at = NULL, "
                    "dm_followup_touch3_sent_at = NULL, "
                )
                if channel == "sms":
                    await conn.execute(
                        "UPDATE sms_conversations SET disposition = 'booked', booked_at = COALESCE(booked_at, now()), "
                        + _clear_dm_followup +
                        "updated_at = now() WHERE contact_id = $1",
                        contact_id,
                    )
                elif channel == "email":
                    await conn.execute(
                        "UPDATE email_conversations SET disposition = 'booked', booked_at = COALESCE(booked_at, now()), updated_at = now() "
                        "WHERE contact_id = $1",
                        contact_id,
                    )
                else:
                    await conn.execute(
                        "UPDATE sms_conversations SET disposition = 'booked', booked_at = COALESCE(booked_at, now()), "
                        + _clear_dm_followup +
                        "updated_at = now() WHERE contact_id = $1 AND campaign_id IS NOT NULL",
                        contact_id,
                    )
                    await conn.execute(
                        "UPDATE email_conversations SET disposition = 'booked', booked_at = COALESCE(booked_at, now()), updated_at = now() "
                        "WHERE contact_id = $1 AND campaign_id IS NOT NULL",
                        contact_id,
                    )
                await conn.execute(
                    "UPDATE contacts SET status = 'appointment-booked', updated_at = now() WHERE id = $1",
                    contact_id,
                )
        except Exception as e:
            print(f"[appointments] booked-disposition update failed for appointment {row['id']}: {e}")

    return dict(row)


@router.post("/appointment-reminders")
async def create_appointment(payload: dict):
    """Thin HTTP wrapper — see create_appointment_row() for the actual logic."""
    try:
        row = await create_appointment_row(payload)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "id": row["id"]}


@router.get("/appointment-reminders")
async def list_appointments(status: str = Query("scheduled"), contact_id: Optional[str] = Query(None)):
    """Powers the internal OS's own Appointments tab — DigiGrowth's own
    sales-pipeline meetings only (a prospective new-business contact with no
    client_id yet, or a client's anchor contact — the "this business became
    our client" sales contact). Excludes a client's own patient/lead
    appointments (client_id set AND NOT is_client_anchor) — those are booked
    through that client's own portal (portal_book_appointment(), which
    reuses create_appointment() below so the reminder pipeline picks them up
    identically) and belong in THEIR portal's Appointments tab, never
    Dylan's own internal one. Caught live 2026-09-14: a client-portal test
    booking was showing up here with no separation at all."""
    conditions = ["(c.client_id IS NULL OR c.is_client_anchor)"]
    params = []
    if status != "all":
        params.append(status)
        conditions.append(f"ar.status = ${len(params)}")
    if contact_id:
        params.append(contact_id)
        conditions.append(f"ar.contact_id = ${len(params)}")
    where = f"WHERE {' AND '.join(conditions)}"

    pool = await get_pool()
    async with pool.acquire() as conn:
        # blueprint_*: the two-call-close blueprint from an earlier call with
        # this prospect, shown on this (their next) appointment;
        # own_blueprint_*: the one this appointment's own outcome queued.
        rows = await conn.fetch(
            f"""
            SELECT ar.*, c.business, c.owner, {sales_tracking.BLUEPRINT_SELECT_SQL}
            FROM appointment_reminders ar
            LEFT JOIN contacts c ON c.id = ar.contact_id
            {sales_tracking.BLUEPRINT_LATERAL_SQL}
            {where}
            ORDER BY ar.appointment_at ASC
            """,
            *params,
        )
        followups = await post_call_followup.status_for_appointments(conn, [r["id"] for r in rows])
    return [{**dict(r), "followup": followups.get(r["id"])} for r in rows]


@router.post("/appointment-reminders/{appointment_id}/stop-followup")
async def stop_post_call_followup(appointment_id: int):
    """Dylan pressed Stop on the post-call follow-up."""
    await post_call_followup.stop_for_appointment(appointment_id, "manual")
    return {"ok": True}


@router.patch("/appointment-reminders/{appointment_id}")
async def update_appointment(appointment_id: int, payload: dict):
    """Edit prospect details and/or reschedule (date/time/timezone). Rescheduling
    resets the 24h/6h/1h reminder flags (so the new time gets fresh reminders) and
    sends an immediate "you've been rescheduled" notice."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM appointment_reminders WHERE id = $1", appointment_id)
    if not row:
        raise HTTPException(404, "appointment not found")
    row = dict(row)

    updates: dict = {}
    time_changed = False

    date_str = (payload.get("date") or "").strip()
    time_str = (payload.get("time") or "").strip()
    tz_name  = (payload.get("timezone") or "").strip()
    if date_str or time_str or tz_name:
        tz_name = tz_name or row["prospect_timezone"]
        try:
            tz = ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            raise HTTPException(400, f"Unknown timezone: {tz_name}")

        existing_local = row["appointment_at"].astimezone(tz)
        date_str = date_str or existing_local.strftime("%Y-%m-%d")
        time_str = time_str or existing_local.strftime("%H:%M")
        try:
            new_dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M").replace(tzinfo=tz)
        except ValueError:
            raise HTTPException(400, "date must be YYYY-MM-DD and time must be HH:MM")

        if new_dt != row["appointment_at"] or tz_name != row["prospect_timezone"]:
            time_changed = True
        updates["appointment_at"] = new_dt
        updates["prospect_timezone"] = tz_name

    for field in ("prospect_name", "prospect_phone", "prospect_email"):
        if field in payload:
            updates[field] = payload[field]

    # Outcome tracking — independent of the reminder/reschedule pipeline
    # above, so setting these never touches status/appointment_at or fires
    # a reschedule notice. Plain nullable TEXT (send null to clear), same
    # free-text-disposition convention as call_logs.disposition etc.
    if "exclude_from_analytics" in payload:
        updates["exclude_from_analytics"] = bool(payload["exclude_from_analytics"])

    if "outcome_show" in payload:
        value = payload["outcome_show"]
        if value not in (None, "show", "no_show"):
            raise HTTPException(400, "outcome_show must be 'show', 'no_show', or null")
        updates["outcome_show"] = value
    if "outcome_close" in payload:
        value = payload["outcome_close"]
        # 'two_call': didn't close yet, a second call is booked (two-call
        # close). Queues the prospect's blueprint (sales_tracking.py).
        if value not in (None, "closed", "not_closed", "two_call"):
            raise HTTPException(400, "outcome_close must be 'closed', 'not_closed', 'two_call', or null")
        updates["outcome_close"] = value
    if "not_closed_reason" in payload:
        value = payload["not_closed_reason"]
        if value not in (None, *post_call_followup.REASONS):
            raise HTTPException(400, "not_closed_reason must be one of " + ", ".join(post_call_followup.REASONS))
        updates["not_closed_reason"] = value
    # A reason only means something on a Not closed call.
    if "outcome_close" in payload and payload["outcome_close"] != "not_closed":
        updates["not_closed_reason"] = None
    if "outcome_notes" in payload:
        updates["outcome_notes"] = (payload["outcome_notes"] or "").strip() or None
    # The outcome card sends its whole state on every save, so re-saving
    # (e.g. to add call length or pricing) resent an unchanged 'closed'/
    # 'no_show' — which re-fired the onboarding welcome email / no-show
    # touch 1 and re-dated the outcome (Brian Murphy got the welcome email
    # twice, 2026-10-21). Only an actual change is a new outcome.
    for field in ("outcome_show", "outcome_close", "not_closed_reason"):
        if field in updates and updates[field] == row[field]:
            del updates[field]
    # Agency-level sales KPIs (Dylan's own pipeline only) -- see
    # routers/analytics.py for how these feed the OS-native sales stats,
    # replacing the Google-Sheet-sourced sales_stats.json fields.
    if "pricing" in payload:
        value = payload["pricing"]
        if value is not None:
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise HTTPException(400, "pricing must be a number or null")
            if value < 0:
                raise HTTPException(400, "pricing must be non-negative")
        updates["pricing"] = value
    if "call_length" in payload:
        updates["call_length"] = (payload["call_length"] or "").strip() or None
    if "call_recording_url" in payload:
        updates["call_recording_url"] = (payload["call_recording_url"] or "").strip() or None
    if "question_form_url" in payload:
        updates["question_form_url"] = (payload["question_form_url"] or "").strip() or None
    if "call_type" in payload:
        if payload["call_type"] not in CALL_TYPES:
            raise HTTPException(400, f"call_type must be one of {', '.join(CALL_TYPES)}")
        updates["call_type"] = payload["call_type"]

    # Mark specific reminder windows as already done so reminder_engine
    # never sends them — e.g. re-enrolling the day before a call to get only
    # the 1h touch, since a fresh re-arm still has lead time for the 6h one.
    skip_reminders = payload.get("skip_reminders") or []
    if any(w not in ("72h", "24h", "6h", "1h") for w in skip_reminders):
        raise HTTPException(400, "skip_reminders entries must be '72h', '24h', '6h' or '1h'")

    if not updates and not skip_reminders:
        return {"ok": True, "id": appointment_id}

    set_clauses = [f"{k} = ${i}" for i, k in enumerate(updates, start=1)]
    params = list(updates.values())
    if not time_changed:
        set_clauses += [f"reminder_{w}_sent_at = now()" for w in dict.fromkeys(skip_reminders)]
    if time_changed:
        set_clauses += [
            "reminder_72h_sent_at = NULL", "reminder_24h_sent_at = NULL", "reminder_6h_sent_at = NULL", "reminder_1h_sent_at = NULL",
            "status = 'scheduled'",
            # Re-arm at reschedule time — reminder_engine.send_due_reminders()
            # uses this to skip any window (24h/6h) there's no longer
            # genuine lead time for, instead of firing it immediately on the
            # next poll just because "now" is already past that threshold.
            "reminders_armed_at = now()",
            "reschedule_requested_at = NULL",
            "confirmed_at = NULL, confirm_source = NULL, confirm_call_queued_at = NULL, at_risk_at = NULL, at_risk_note = NULL",
        ]
    # No Show sequence bookkeeping: entering 'no_show' stamps outcome_show_at
    # (the clock no_show_sequence.py's 3-touch drip counts its 0h/24h/72h
    # delays from) and resets every touch/stop column so re-marking a
    # previously-cleared no-show restarts the sequence from touch 1. Leaving
    # 'no_show' (cleared, or flipped to 'show') clears outcome_show_at, which
    # is what the poller's WHERE clause actually keys off to stop sending.
    if updates.get("outcome_show") == "no_show":
        set_clauses += [
            "outcome_show_at = now()",
            "no_show_touch1_sent_at = NULL", "no_show_touch2_sent_at = NULL",
            "no_show_touch3_sent_at = NULL", "no_show_touch4_sent_at = NULL",
            "no_show_sequence_stopped_at = NULL",
        ]
    elif updates.get("outcome_show") == "show":
        # Also stamps outcome_show_at (not just the no_show branch above) —
        # analytics._os_sales_stats() counts a show by outcome_show_at, so a
        # "Showed" click that left this NULL would never appear in the stats.
        set_clauses += ["outcome_show_at = now()"]
    elif "outcome_show" in updates:
        set_clauses += ["outcome_show_at = NULL"]
    # Entering 'closed' (won) stamps outcome_close_at; leaving it clears it.
    # The onboarding_*_sent_at stamps are deliberately never cleared: a
    # prospect gets the onboarding sequence once, ever — re-closing (here or
    # on a later appointment) doesn't resend it (see onboarding_sequence.py).
    if updates.get("outcome_close") == "closed":
        set_clauses += ["outcome_close_at = now()"]
    elif "outcome_close" in updates:
        set_clauses += ["outcome_close_at = NULL"]
    params.append(appointment_id)

    pool = await get_pool()
    async with pool.acquire() as conn:
        updated = await conn.fetchrow(
            f"UPDATE appointment_reminders SET {', '.join(set_clauses)} WHERE id = ${len(params)} RETURNING *",
            *params,
        )

    if time_changed:
        try:
            # Any reminder still queued quotes the OLD time.
            pool = await get_pool()
            async with pool.acquire() as conn:
                await reminder_engine.cancel_queued_reminder_emails(conn, updated["prospect_email"])
        except Exception as e:
            print(f"[appointments] clearing queued reminders failed for {appointment_id}: {e}")
        try:
            # No reminders of any kind on onboarding/launch calls.
            if updated["call_type"] == "discovery":
                await reminder_engine.send_reschedule_confirmation(dict(updated))
        except Exception as e:
            print(f"[appointments] reschedule confirmation failed for {appointment_id}: {e}")

    if updates.get("outcome_show") == "no_show":
        try:
            # A client's own lead gets that client's own branded copy
            # (client_appointment_sequence.py) from their own Twilio/Gmail —
            # never Dylan's own signed no_show_sequence.py drip, which is
            # only for Dylan's own sales-pipeline appointments.
            if await client_appointment_sequence.resolve_client_lead(updated["contact_id"]):
                await client_appointment_sequence.send_first_touch(dict(updated), "no_show")
            elif (updated["calendly_event_uri"] or "").startswith("dgbook:"):
                print(f"[appointments] booking appointment {appointment_id} has no client lead; no-show drip skipped")
            else:
                await no_show_sequence.send_first_touch(dict(updated))
        except Exception as e:
            print(f"[appointments] no-show touch 1 failed for {appointment_id}: {e}")

    blueprint = None
    if updates.get("outcome_close") == "two_call" and updated["call_type"] == "discovery":
        try:
            job = await sales_tracking.queue_blueprint(dict(updated))
            if job:
                blueprint = {"id": job["id"], "status": job["status"], "url": job.get("url")}
        except Exception as e:
            print(f"[appointments] blueprint queue failed for {appointment_id}: {e}")

    followup = None
    if "outcome_close" in updates or "not_closed_reason" in updates:
        try:
            if updated["outcome_close"] == "not_closed" and updated["not_closed_reason"] in post_call_followup.FOLLOWUP_REASONS:
                f = await post_call_followup.start_for_appointment(dict(updated))
                followup = {"active": True} if f else None
            else:
                await post_call_followup.stop_for_appointment(appointment_id, "outcome_changed")
        except Exception as e:
            print(f"[appointments] post-call follow-up failed for {appointment_id}: {e}")

    portal_url = None
    if updates.get("outcome_close") == "closed":
        # Build the client + portal right away so the next-morning portal
        # email/SMS always has a link to send (and Dylan sees it today).
        try:
            portal_url = await onboarding_sequence.ensure_client_portal(dict(updated)) or None
        except Exception as e:
            print(f"[appointments] client portal creation failed for {appointment_id}: {e}")
        # Then the rest of Marketing Setup (landing page, number, Response
        # AI, automation copy, email subdomain) runs in the background —
        # client_autosetup.py. Progress shows on the client's Marketing Setup tab.
        if portal_url:
            try:
                await client_autosetup.kick_off_for_contact(updated["contact_id"])
            except Exception as e:
                print(f"[appointments] marketing auto-setup failed to start for {appointment_id}: {e}")
        try:
            await onboarding_sequence.send_kickoff(dict(updated))
        except Exception as e:
            print(f"[appointments] onboarding kickoff failed for {appointment_id}: {e}")

    return {"ok": True, "id": appointment_id, "portal_url": portal_url, "blueprint": blueprint, "followup": followup}


@router.post("/appointment-reminders/{appointment_id}/onboarding/send-followup")
async def send_onboarding_followup(appointment_id: int):
    """Send (or resend) the portal email + SMS for a closed appointment now,
    instead of waiting for the 8am batch — creates the portal if needed."""
    portal_url = await onboarding_sequence.send_followup_now(appointment_id)
    if not portal_url:
        raise HTTPException(400, "appointment isn't closed or has no contact to build a portal for")
    return {"ok": True, "portal_url": portal_url}


@router.post("/appointment-reminders/{appointment_id}/cancel")
async def cancel_appointment(appointment_id: int, notify: bool = False, cancel_calendly: bool = False):
    """Marks the appointment canceled, and only kicks off the cancellation-
    recovery drip (cancel_sequence.py) when notify=True — stamps canceled_at,
    the clock that sequence's 3-touch drip counts its 0h/24h/72h delays from,
    and fires Touch 1 immediately (same synchronous-send-then-poller-picks-
    up-the-rest pattern as no_show_sequence.send_first_touch, see
    routers/appointments.py's PATCH handler above).

    notify defaults to False (silent) because this endpoint/function is the
    shared path for every STAFF-initiated cancel — a rep canceling here in
    the internal OS, or a client canceling from their own portal
    (client_portal.py's portal_cancel_appointment). The recovery drip is
    meant to win back a lead who canceled on THEIR OWN, so staff canceling
    on the lead's behalf (or tidying up a booking that was already resolved
    elsewhere, e.g. by phone) must never re-contact them about it. Only
    routers/calendly_webhooks.py's _handle_invitee_canceled passes
    notify=True, and only when Calendly reports the invitee (not the host)
    as who actually canceled it.

    cancel_calendly=True (the internal Appointments tab's opt-in checkbox)
    also cancels the linked Calendly event on Dylan's own account, so
    Calendly stops sending its own reminders. Calendly emails the invitee a
    cancellation notice for that and the API can't suppress it; our own
    sequences still stay silent. Runs after the local cancel, so the
    invitee.canceled webhook it triggers finds the row already resolved. A
    Calendly failure doesn't undo the local cancel; it comes back as
    calendly_error for the UI to show."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            # Also halts any active No Show drip (no_show_sequence.py's poller
            # requires no_show_sequence_stopped_at IS NULL to send) so a
            # canceled appointment stops getting no-show touches. Stops the
            # cancel drip up front too — only re-armed below when notify=True
            # actually sends Touch 1, so a silent cancel can never have a
            # later touch fire off canceled_at by some other path.
            "UPDATE appointment_reminders SET status = 'canceled', canceled_at = now(), "
            "no_show_sequence_stopped_at = COALESCE(no_show_sequence_stopped_at, now()), "
            "cancel_sequence_stopped_at = COALESCE(cancel_sequence_stopped_at, now()) "
            "WHERE id = $1 AND status = 'scheduled' RETURNING *",
            appointment_id,
        )
        if row is not None:
            await reminder_engine.cancel_queued_reminder_emails(conn, row["prospect_email"])
        # No longer booked once their last scheduled appointment is
        # canceled: drop the 'booked' disposition so the thread can go back
        # into sequences like DM Follow-Up (Dylan, 2026-10-16). booked_at
        # stays — Analytics' Booked count reads that, and the booking did
        # happen. A rebooking re-stamps 'booked' via create_appointment_row.
        # Dylan's own contacts only — a client's lead never has its
        # cancellation touch Dylan's Inbox threads.
        is_dylan_contact = row is not None and row["contact_id"] and await conn.fetchval(
            "SELECT client_id IS NULL OR is_client_anchor FROM contacts WHERE id = $1", row["contact_id"],
        )
        if is_dylan_contact:
            await conn.execute(
                """
                UPDATE sms_conversations SET disposition = NULL, updated_at = now()
                WHERE contact_id = $1 AND disposition = 'booked'
                  AND NOT EXISTS (SELECT 1 FROM appointment_reminders
                                  WHERE contact_id = $1 AND status = 'scheduled')
                """,
                row["contact_id"],
            )
            await conn.execute(
                """
                UPDATE email_conversations SET disposition = NULL, updated_at = now()
                WHERE contact_id = $1 AND disposition = 'booked'
                  AND NOT EXISTS (SELECT 1 FROM appointment_reminders
                                  WHERE contact_id = $1 AND status = 'scheduled')
                """,
                row["contact_id"],
            )
            # The CRM status follows: appointment-booked -> MANUAL F/U.
            # Dylan's own contacts only — a client's lead keeps its status,
            # which client_followup_sequence reads.
            await conn.execute(
                """
                UPDATE contacts SET status = 'manual-followup', updated_at = now()
                WHERE id = $1 AND status = 'appointment-booked'
                  AND (client_id IS NULL OR is_client_anchor)
                  AND NOT EXISTS (SELECT 1 FROM appointment_reminders
                                  WHERE contact_id = $1 AND status = 'scheduled')
                """,
                row["contact_id"],
            )
    if row is None:
        raise HTTPException(404, "appointment not found or already resolved")

    # Booked through DigiGrowth Booking: take it off the clinic's calendar
    # and free the slot too (booking_engine.cancel_booking calls back in
    # here with touch_appointment=False, so no loop).
    if (row["calendly_event_uri"] or "").startswith("dgbook:"):
        try:
            import booking_engine
            await booking_engine.on_appointment_cancelled(appointment_id)
        except Exception as e:
            print(f"[appointments] booking cancel mirror failed for {appointment_id}: {e}")
    elif (row["calendly_event_uri"] or "").startswith("dgme:"):
        # Dylan's own booking page (personal_booking.py): same mirror.
        try:
            import personal_booking
            await personal_booking.on_appointment_cancelled(appointment_id)
        except Exception as e:
            print(f"[appointments] personal booking cancel mirror failed for {appointment_id}: {e}")

    # A client's own lead is tagged "Cancelled Appointment" whether or not a
    # recovery text goes out (no-op for Dylan's own contacts).
    await client_appointment_sequence.tag_outcome(row["contact_id"], "cancellation")

    if notify:
        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                # Re-open the drip this row was just stopped on above —
                # send_first_touch below fires Touch 1 immediately, and
                # cancel_sequence.py's poller needs cancel_sequence_stopped_at
                # NULL again to pick up Touches 2-4 on schedule.
                await conn.execute(
                    "UPDATE appointment_reminders SET cancel_sequence_stopped_at = NULL WHERE id = $1",
                    appointment_id,
                )
            # Same client-lead branch as the no-show handler above.
            if await client_appointment_sequence.resolve_client_lead(row["contact_id"]):
                await client_appointment_sequence.send_first_touch(dict(row), "cancellation")
            elif (row["calendly_event_uri"] or "").startswith("dgbook:"):
                # A clinic patient's booking never gets Dylan's DigiGrowth drip.
                print(f"[appointments] booking appointment {appointment_id} has no client lead; cancel drip skipped")
            else:
                await cancel_sequence.send_first_touch(dict(row))
        except Exception as e:
            print(f"[appointments] cancel touch 1 failed for {appointment_id}: {e}")

    result = {"ok": True}
    if cancel_calendly:
        result["calendly_canceled"] = False
        try:
            if not row["calendly_event_uri"]:
                raise RuntimeError("this appointment has no linked Calendly event")
            pool = await get_pool()
            async with pool.acquire() as conn:
                token = await conn.fetchval(
                    "SELECT value FROM dialer_settings WHERE key = 'dylan_calendly_api_token'",
                ) or os.environ.get("DYLAN_CALENDLY_API_TOKEN")
            if not token:
                raise RuntimeError("no Calendly token saved for Dylan's account")
            await calendly_integration.cancel_event(token, row["calendly_event_uri"])
            result["calendly_canceled"] = True
        except Exception as e:
            print(f"[appointments] Calendly cancel failed for {appointment_id}: {e}")
            result["calendly_error"] = str(e)

    return result


def _validate_sequence(sequence: str):
    if sequence not in ("no_show", "cancel", "reminder"):
        raise HTTPException(400, "sequence must be 'no_show', 'cancel', or 'reminder'")


@router.get("/appointment-reminders/contact/{contact_id}/sequences")
async def contact_sequences(contact_id: str):
    """Every long-running, multi-touch sequence one contact is (or has
    been) in, across every appointment they've ever had here — backs the
    Inbox's per-contact SEQUENCES view so a rep can see and manually
    add/remove someone without hunting through the separate Outreach
    Templates 'Active Prospects' queues one sequence at a time. Reuses
    the exact same columns/progress helpers as list_sequence_active()
    above; this is just contact-scoped instead of sequence-scoped.

    A sequence only appears here once its trigger condition has actually
    happened (e.g. no_show only appears after an appointment was marked
    a no-show) — there's no such thing as "not yet enrolled" for these,
    since each one is a consequence of an appointment outcome, not a
    freely-assignable tag. DM follow-up is the one exception (a plain
    stage_dm_reached checkbox, already toggleable from the Inbox's STAGE
    menu) and onboarding is read-only here (a one-time two-touch pair,
    not an ongoing drip with anything to add/remove)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        appts = await conn.fetch(
            "SELECT * FROM appointment_reminders WHERE contact_id = $1 ORDER BY appointment_at DESC",
            contact_id,
        )
        dm = await conn.fetchrow(
            "SELECT stage_dm_reached, dm_followup_enrolled_at, dm_followup_anchor_at, "
            "dm_followup_touch1_sent_at, dm_followup_touch2_sent_at, dm_followup_touch3_sent_at "
            "FROM sms_conversations WHERE contact_id = $1",
            contact_id,
        )

    drips = []
    onboarding = []
    for r in appts:
        row = dict(r)
        base = {"appointment_id": row["id"], "appointment_at": row["appointment_at"]}
        if row.get("outcome_show") == "no_show":
            drips.append({
                **base, "sequence": "no_show", "active": row["no_show_sequence_stopped_at"] is None,
                **_touch_progress(row, _SEQUENCE_CONFIG["no_show"]),
            })
        if row.get("status") == "canceled":
            drips.append({
                **base, "sequence": "cancel", "active": row["cancel_sequence_stopped_at"] is None,
                **_touch_progress(row, _SEQUENCE_CONFIG["cancel"]),
            })
        if row.get("status") == "scheduled":
            drips.append({
                **base, "sequence": "reminder", "active": row["reminders_stopped_at"] is None,
                **_reminder_progress(row),
            })
        if row.get("outcome_close") == "closed":
            onboarding.append({
                **base,
                "kickoff_sent_at": row["onboarding_kickoff_sent_at"],
                "followup_sent_at": row["onboarding_followup_sent_at"],
            })

    return {
        "drip_sequences": drips,
        "onboarding": onboarding,
        "dm_followup": dict(dm) if dm else None,
    }


@router.get("/appointment-reminders/sequence/{sequence}")
async def list_sequence_active(sequence: str):
    """Everyone currently mid-sequence for the given type, with computed
    touch/window progress — backs the Outreach Templates tab's 'View Active
    Prospects' queue for No Show / Cancellation / Reminders. Dylan's own
    sales-pipeline prospects only — same exclusion as list_appointments()
    above, since these sequences (no_show_sequence.py/cancel_sequence.py/
    reminder_engine.py) run on DigiGrowth's own shared Twilio/Gmail and must
    never touch a client's own lead."""
    _validate_sequence(sequence)
    where = (
        "ar.status = 'scheduled' AND ar.appointment_at > now() AND ar.reminders_stopped_at IS NULL"
        if sequence == "reminder" else _SEQUENCE_CONFIG[sequence]["active_where"]
    )

    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT ar.*, c.business, c.owner FROM appointment_reminders ar
            LEFT JOIN contacts c ON c.id = ar.contact_id
            WHERE {where}
            AND (c.id IS NULL OR c.client_id IS NULL OR c.is_client_anchor)
            ORDER BY ar.appointment_at ASC
            """
        )

    results = []
    for r in rows:
        row = dict(r)
        progress = _reminder_progress(row) if sequence == "reminder" else _touch_progress(row, _SEQUENCE_CONFIG[sequence])
        results.append({**row, **progress})
    return results


@router.post("/appointment-reminders/{appointment_id}/sequence/{sequence}/remove")
async def remove_from_sequence(appointment_id: int, sequence: str):
    """Pull one prospect out of an active sequence early — same effect as a
    reply triggering stop_sequence_for_reply(), just manual."""
    _validate_sequence(sequence)
    stopped_col = "reminders_stopped_at" if sequence == "reminder" else _SEQUENCE_CONFIG[sequence]["stopped_col"]

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"UPDATE appointment_reminders SET {stopped_col} = now() "
            f"WHERE id = $1 AND {stopped_col} IS NULL RETURNING id, prospect_email",
            appointment_id,
        )
        if row is not None and sequence == "reminder":
            await reminder_engine.cancel_queued_reminder_emails(conn, row["prospect_email"])
    if row is None:
        raise HTTPException(404, "appointment not found or not currently active in that sequence")
    return {"ok": True}


@router.post("/appointment-reminders/{appointment_id}/not-sales-call")
async def mark_not_sales_call(appointment_id: int, undo: bool = False):
    """"Not a sales call" button (e.g. a chat with a fellow agency owner): the
    appointment stays on the calendar but is left out of every sales/booking
    stat (exclude_from_analytics), its reminders stop and queued reminder
    emails are canceled, and any no-show / cancel drip on this contact's
    appointments is stopped. undo=true only puts it back in the stats and
    re-arms its reminders (the drips stay stopped)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        if undo:
            row = await conn.fetchrow(
                "UPDATE appointment_reminders SET exclude_from_analytics = false, reminders_stopped_at = NULL "
                "WHERE id = $1 RETURNING *", appointment_id)
            if row is None:
                raise HTTPException(404, "appointment not found")
            return dict(row)
        row = await conn.fetchrow(
            "UPDATE appointment_reminders SET exclude_from_analytics = true, "
            "reminders_stopped_at = COALESCE(reminders_stopped_at, now()), "
            "no_show_sequence_stopped_at = COALESCE(no_show_sequence_stopped_at, now()), "
            "cancel_sequence_stopped_at = COALESCE(cancel_sequence_stopped_at, now()) "
            "WHERE id = $1 RETURNING *", appointment_id)
        if row is None:
            raise HTTPException(404, "appointment not found")
        if row["contact_id"]:
            await conn.execute(
                "UPDATE appointment_reminders SET "
                "no_show_sequence_stopped_at = COALESCE(no_show_sequence_stopped_at, now()), "
                "cancel_sequence_stopped_at = COALESCE(cancel_sequence_stopped_at, now()) "
                "WHERE contact_id = $1 AND id != $2", row["contact_id"], appointment_id)
        if row["prospect_email"]:
            await reminder_engine.cancel_queued_reminder_emails(conn, row["prospect_email"])
    return dict(row)


@router.post("/appointment-reminders/{appointment_id}/sequence/{sequence}/add")
async def add_to_sequence(appointment_id: int, sequence: str):
    """Manually (re-)enroll an existing appointment row into a sequence —
    resets its touch/window columns and, for no_show/cancel, fires Touch 1
    immediately, same as the PATCH/cancel handlers above do when a rep
    triggers it from the Appointments tab."""
    _validate_sequence(sequence)

    pool = await get_pool()
    async with pool.acquire() as conn:
        existing = await conn.fetchrow("SELECT * FROM appointment_reminders WHERE id = $1", appointment_id)
    if not existing:
        raise HTTPException(404, "appointment not found")
    existing = dict(existing)

    if sequence == "reminder":
        if existing["appointment_at"] <= datetime.now(dt_timezone.utc):
            raise HTTPException(400, "cannot enroll reminders for an appointment already in the past")
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE appointment_reminders SET status = 'scheduled', reminders_armed_at = now(), "
                "reminder_72h_sent_at = NULL, reminder_24h_sent_at = NULL, reminder_6h_sent_at = NULL, reminder_1h_sent_at = NULL, "
                "reminders_stopped_at = NULL WHERE id = $1",
                appointment_id,
            )
        return {"ok": True}

    cfg = _SEQUENCE_CONFIG[sequence]
    touch_resets = ", ".join(f"{c} = NULL" for c in cfg["touch_cols"])
    extra = ", status = 'canceled'" if sequence == "cancel" else ", outcome_show = 'no_show'"

    pool = await get_pool()
    async with pool.acquire() as conn:
        updated = await conn.fetchrow(
            f"UPDATE appointment_reminders SET {cfg['anchor_col']} = now(), {touch_resets}, "
            f"{cfg['stopped_col']} = NULL{extra} WHERE id = $1 RETURNING *",
            appointment_id,
        )

    try:
        client_seq_key = "no_show" if sequence == "no_show" else "cancellation"
        if await client_appointment_sequence.resolve_client_lead(updated["contact_id"]):
            await client_appointment_sequence.send_first_touch(dict(updated), client_seq_key)
        else:
            await cfg["module"].send_first_touch(dict(updated))
    except Exception as e:
        print(f"[appointments] manual re-enroll ({sequence}) touch 1 failed for {appointment_id}: {e}")

    return {"ok": True}
