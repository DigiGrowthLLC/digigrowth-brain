"""Care stage: where each of a CLIENT's contacts is in their relationship with
the clinic (Dylan, 2026-12-05). One field, `contacts.care_stage`, that every
automated sender checks so marketing never reaches someone already in care.

  lead        never came in (form, funnel, DM, imported inquiry)
  booked      has an upcoming appointment
  active      came in within ACTIVE_DAYS, so they are mid-care. When the last visit
              slips past ACTIVE_DAYS they STAY active (no marketing) while the
              weekly/final report asks the clinic "are they still in care?"
              (pending_checks / answer_check); only "care ended" makes them inactive.
              Last visit older than CONFIRM_DAYS = inactive without asking.
  inactive    came in before but has gone quiet, or an imported past patient
  reactivated replied to / booked from a check-in, not seen in the chair yet

Automatic by default (refresh_stages(), every 2 minutes) from appointments
and reactivation enrollments. A person can override it from the OS or the
client portal (set_stage); an override sticks (care_stage_manual) until
someone picks "Automatic" again.

Who may be messaged, by stage (see blocks_marketing / lead_flags.STAGE_BLOCK_SQL):
  lead      everything (follow-ups, offers, last call)
  inactive  the 90-day check-in only, never an offer
  booked / active / reactivated   no marketing: reminders, replies to their own
            texts and review asks still go out
"""

from db import get_pool

STAGES = ("lead", "booked", "active", "inactive", "reactivated")
STAGE_LABELS = {
    "lead": "Lead",
    "booked": "Booked",
    "active": "Active patient",
    "inactive": "Inactive patient",
    "reactivated": "Reactivated",
}
ACTIVE_DAYS = 60       # a visit this recent = still in care
REACTIVATED_DAYS = 60  # how long a replied/booked check-in counts as reactivated

# send_client_sms stage names that are marketing (outreach the lead didn't ask
# for), by prefix. Anything else (reminders, AI replies to their own text,
# review asks, the opener that answers a form they just filled in) is allowed.
_MARKETING_PREFIXES = ("prospect_followup", "booking_abandon_followup", "reactivation_touch")
# Reactivation check-ins to Inactive patients are the one marketing send they get.
_INACTIVE_OK_PREFIXES = ("reactivation_touch",)


def blocks_marketing(send_stage: str | None, care_stage: str | None) -> bool:
    """True when an automated text with this send stage must not go to someone
    at this care stage."""
    if not send_stage or not send_stage.startswith(_MARKETING_PREFIXES):
        return False
    if care_stage in ("booked", "active", "reactivated"):
        return True
    if care_stage == "inactive":
        return not send_stage.startswith(_INACTIVE_OK_PREFIXES)
    return False


_PHONE = ("right(regexp_replace(coalesce({a}, ''), '\\D', '', 'g'), 10) = "
          "right(regexp_replace(coalesce({b}, ''), '\\D', '', 'g'), 10)")
_APPT = f"""(a.contact_id = c.id OR (coalesce(c.phone, '') != '' AND {_PHONE.format(a="a.prospect_phone", b="c.phone")}))"""

CONFIRM_DAYS = 120  # an unconfirmed end of care is asked about for this long after the last visit

# Stage + "needs confirming" from one pass over the facts (see refresh_stages).
# `x` carries: last_visit (latest attended visit), upcoming, react, lead_source,
# care_end_answer / care_end_answered_at (the clinic's answer to "are they still in care?").
_OLDER = f"x.last_visit IS NOT NULL AND x.last_visit <= now() - interval '{ACTIVE_DAYS} days'"
_ANS_ENDED = "x.care_end_answer = 'ended' AND x.care_end_answered_at >= x.last_visit"
# "Still in care until <date>"; with no date, 60 days from the answer.
_ANS_IN_CARE = (f"x.care_end_answer = 'still_in_care' AND "
                f"coalesce(x.care_end_date, (x.care_end_answered_at + interval '{ACTIVE_DAYS} days')::date) >= current_date")
# "Care ended on <date>" with a date still ahead: they are in care until then.
_ENDS_LATER = "x.care_end_answer = 'ended' AND x.care_end_date > current_date"
_UNCONFIRMED = (f"({_OLDER}) AND NOT x.upcoming AND NOT x.react AND NOT ({_ANS_ENDED}) AND NOT ({_ANS_IN_CARE}) "
                f"AND x.last_visit > now() - interval '{CONFIRM_DAYS} days'")

_STAGE_SQL = f"""CASE
    WHEN x.upcoming THEN 'booked'
    WHEN {_ENDS_LATER} THEN 'active'
    WHEN x.last_visit > now() - interval '{ACTIVE_DAYS} days' THEN 'active'
    WHEN x.react THEN 'reactivated'
    WHEN {_OLDER} AND ({_ANS_ENDED}) THEN 'inactive'
    WHEN {_OLDER} AND ({_ANS_IN_CARE}) THEN 'active'
    -- Plan looks finished but the clinic hasn't confirmed: stay protected (no
    -- marketing) until they say so in the report.
    WHEN {_UNCONFIRMED} THEN 'active'
    WHEN x.last_visit IS NOT NULL THEN 'inactive'
    WHEN x.lead_source = 'past_patient' THEN 'inactive'
    ELSE 'lead'
END"""

_FACTS_SQL = f"""SELECT c.id, c.lead_source, c.care_end_answer, c.care_end_answered_at, c.care_end_date,
    (SELECT max(a.appointment_at) FROM appointment_reminders a
      WHERE {_APPT} AND a.status != 'canceled' AND coalesce(a.outcome_show, '') != 'no_show'
        AND a.appointment_at <= now()) AS last_visit,
    EXISTS (SELECT 1 FROM appointment_reminders a
      WHERE {_APPT} AND a.status != 'canceled' AND a.appointment_at > now()) AS upcoming,
    EXISTS (SELECT 1 FROM reactivation_enrollments re
      JOIN reactivation_campaigns rc ON rc.id = re.campaign_id
      WHERE re.contact_id = c.id AND rc.playbook IN ('checkin', 'social')
        AND re.status IN ('replied', 'booked')
        AND re.ended_at > now() - interval '{REACTIVATED_DAYS} days') AS react
  FROM contacts c WHERE c.client_id IS NOT NULL AND NOT c.is_client_anchor AND NOT c.care_stage_manual"""


async def stage_for_phone(client_id: int, phone: str | None) -> str | None:
    """Stored care stage of this client's contact with that phone. Never raises
    (None on a miss or failure, so a DB hiccup can't swallow a legit send)."""
    if not phone:
        return None
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            return await conn.fetchval(
                r"""SELECT care_stage FROM contacts
                    WHERE client_id = $1 AND NOT is_client_anchor AND coalesce(phone, '') != ''
                      AND right(regexp_replace(phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                    ORDER BY (care_stage IS NOT NULL) DESC LIMIT 1""",
                client_id, phone,
            )
    except Exception as e:
        print(f"[care_stage] lookup failed for client={client_id}: {e}")
        return None


async def refresh_stages() -> int:
    """Recompute the stage of every non-overridden client contact. Returns how
    many changed. Never raises (a scheduled job)."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            # Hand-set Active patients whose "in care until" date has passed
            # become Inactive (care ended on that date; check-ins wait 60 days).
            await conn.execute(
                """UPDATE contacts SET care_stage = 'inactive', care_end_answer = 'ended',
                          care_end_answered_at = now(), care_stage_at = now(),
                          care_stage_by = 'care-end date'
                   WHERE care_stage_manual AND care_stage = 'active' AND care_end_answer = 'still_in_care'
                     AND care_end_date < current_date AND client_id IS NOT NULL""")
            res = await conn.execute(
                f"""
                UPDATE contacts t SET care_stage = s.stage, care_end_pending = s.pending,
                       care_end_last_visit = s.last_visit,
                       care_stage_at = CASE WHEN t.care_stage IS DISTINCT FROM s.stage THEN now() ELSE t.care_stage_at END
                FROM (SELECT x.id, x.last_visit, {_STAGE_SQL} AS stage, ({_UNCONFIRMED}) AS pending
                      FROM ({_FACTS_SQL}) x) s
                WHERE t.id = s.id AND (t.care_stage IS DISTINCT FROM s.stage
                      OR t.care_end_pending IS DISTINCT FROM s.pending
                      OR t.care_end_last_visit IS DISTINCT FROM s.last_visit)
                """
            )
            return int(res.split()[-1])
    except Exception as e:
        print(f"[care_stage] refresh failed: {e}")
        return 0


def parse_until(until) -> "datetime.date | None":
    """Validates the 'in care until' date given with a manual Active patient."""
    import datetime
    if not until:
        return None
    try:
        when = datetime.date.fromisoformat(str(until)[:10])
    except ValueError:
        raise ValueError("date must look like 2026-12-05")
    today = datetime.date.today()
    if when < today:
        raise ValueError("the end of care date can't be in the past")
    if when > today + datetime.timedelta(days=366):
        raise ValueError("that date is more than a year away")
    return when


async def set_stage(conn, client_id: int | None, contact_id: str, stage: str | None, by: str,
                    until=None) -> dict | None:
    """Set a contact's stage by hand (stage in STAGES), or hand it back to
    automatic (stage None/'auto'). client_id scopes the portal; None = the OS
    (any client's contact). Returns the updated row, or None if not found."""
    if stage in (None, "", "auto"):
        manual, value = False, None
    elif stage in STAGES:
        manual, value = True, stage
    else:
        raise ValueError(f"unknown stage {stage!r}")
    # Manual Active patient + "in care until": when the date passes the sweep
    # (expire_manual_active) flips them to Inactive and the check-ins clock starts.
    when = parse_until(until) if value == "active" else None
    row = await conn.fetchrow(
        """UPDATE contacts SET care_stage = coalesce($3, care_stage), care_stage_manual = $4,
                  care_end_pending = CASE WHEN $4 THEN false ELSE care_end_pending END,
                  care_end_answer = CASE WHEN $6::date IS NOT NULL THEN 'still_in_care' ELSE care_end_answer END,
                  care_end_answered_at = CASE WHEN $6::date IS NOT NULL THEN now() ELSE care_end_answered_at END,
                  care_end_date = CASE WHEN $6::date IS NOT NULL THEN $6::date ELSE care_end_date END,
                  care_stage_at = now(), care_stage_by = $5, updated_at = now()
           WHERE id = $1 AND client_id IS NOT NULL AND NOT is_client_anchor AND ($2::int IS NULL OR client_id = $2)
           RETURNING *""",
        contact_id, client_id, value, manual, by, when,
    )
    if row and not manual:
        # Back to automatic: recompute right away rather than waiting for the sweep.
        await refresh_stages()
        row = await conn.fetchrow("SELECT * FROM contacts WHERE id = $1", contact_id)
    return dict(row) if row else None


async def pending_checks(conn, client_id: int) -> list[dict]:
    """Patients whose care looks finished (last visit 60-120 days ago, no
    upcoming visit) and that the clinic hasn't confirmed yet. Asked in the
    weekly / final report so a patient the clinic quietly rebooked is never
    marketed to."""
    rows = await conn.fetch(
        """SELECT id, owner, business, care_end_last_visit FROM contacts
           WHERE client_id = $1 AND NOT is_client_anchor AND care_end_pending AND NOT care_stage_manual
           ORDER BY care_end_last_visit DESC LIMIT 60""",
        client_id)
    return [{"id": r["id"], "name": (r["owner"] or r["business"] or "").strip() or "Patient",
             "last_visit": r["care_end_last_visit"]} for r in rows]


async def answer_check(conn, client_id: int, contact_id: str, answer: str, on: str | None = None) -> bool:
    """The clinic's answer: 'ended' (care is over, `on` = the date it ended, or
    will end) or 'still_in_care' (`on` = until when). The date keeps the
    check-in timing honest: a check-in waits ACTIVE_DAYS after the end date."""
    import datetime
    if answer not in ("ended", "still_in_care"):
        raise ValueError("answer must be 'ended' or 'still_in_care'")
    when = None
    if on:
        try:
            when = datetime.date.fromisoformat(str(on)[:10])
        except ValueError:
            raise ValueError("date must look like 2026-12-05")
        today = datetime.date.today()
        if when < today - datetime.timedelta(days=366) or when > today + datetime.timedelta(days=366):
            raise ValueError("that date is more than a year away")
    ok = await conn.fetchval(
        """UPDATE contacts SET care_end_answer = $3, care_end_answered_at = now(), care_end_date = $4,
                  care_end_pending = false
           WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor RETURNING true""",
        contact_id, client_id, answer, when)
    if ok:
        await refresh_stages()
    return bool(ok)
