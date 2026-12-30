"""Clinic calls its own new leads (Dylan, 2026-12-30). Spec: docs/systems.md.

The rule the clinic agrees to at intake: every new lead gets a first call within 24 hours,
and at least 3 call attempts (all within 7 days of the lead arriving), whether or not they pick up.
The sequence is done when 3 attempts are logged (reaching them counts as an attempt).

At first portal login a client that ticked the AI booking agent picks how new leads
are called: the AI voice agent (default), or "I'll call every new lead myself within
24 hours". Picking self-call turns the AI first-call agent off for that client
(client_voice_agent._ready reads clients.lead_call_mode) and the portal lists every
new lead with a 24h deadline. The clinic marks each lead called (spoke / voicemail /
no answer each log one attempt). A lead whose first attempt is later than 24h, or that is
still short of 3 attempts after 7 days, forfeits the guarantee for the client (clients.guarantee_forfeited_at) and lands on
Dylan's To-Do; he clears it from the OS if he decides to honor it anyway.

"New lead" = a Meta form or funnel lead (contacts.lead_source) that arrived after the
client switched to self-call, with a phone, not tagged Unqualified / Do Not Contact.
The log is self-reported (the clinic's own phone isn't visible to us).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone, date

from db import get_pool
import lead_flags
from tracking_exclusion import TEST_PHONE_DIGITS

_TEST_DIGITS = ",".join(f"'{d}'" for d in TEST_PHONE_DIGITS)

DEADLINE = timedelta(hours=24)      # first call
SEQUENCE_DEADLINE = timedelta(days=7)  # all attempts
MIN_ATTEMPTS = 3
ATTEMPT_2_AFTER = timedelta(hours=30)  # spread the 3 calls over the 7 days: day 1, day 2-3, day 4+
ATTEMPT_3_AFTER = timedelta(hours=96)
WARN_AT = timedelta(hours=20)  # To-Do for Dylan when 4h are left
SOURCES = ("meta_form", "funnel")
OUTCOMES = ("spoke", "voicemail", "no_answer")
SELF_ANSWER_PREFIX = "I'll make the calls"  # first words of client_services.LEAD_CALL_SELF

_LEADS_SQL = f"""
    SELECT c.id, c.owner, c.phone, c.created_at, c.first_called_at, c.first_call_outcome, c.self_call_warned_at, c.forfeit_counted_at,
           c.call_attempts, c.call_spoke_at
    FROM contacts c
    WHERE c.client_id = $1 AND NOT c.is_client_anchor AND c.lead_source = ANY($2::text[])
      AND c.created_at >= $3 AND coalesce(c.phone, '') <> ''
      AND NOT {lead_flags.UNQUALIFIED_SQL}
      AND right(regexp_replace(c.phone, '\\D', '', 'g'), 10) NOT IN ({_TEST_DIGITS})
      AND NOT EXISTS (SELECT 1 FROM unnest(coalesce(c.tags, '{{}}')) dt
                      WHERE lower(regexp_replace(dt, '[^A-Za-z]', '', 'g')) IN ('dontcontact', 'donotcontact', 'dnc', 'test'))
"""


def is_self_answer(answer: str | None) -> bool:
    return (answer or "").strip().startswith(SELF_ANSWER_PREFIX)


async def apply_intake_choice(conn, client_id: int, answer: str | None, had_voice: bool) -> str:
    """Set clients.lead_call_mode from the intake answer. Returns the mode. A submit that
    doesn't carry the answer (question hidden, or an old client) never changes it."""
    if answer is None:
        if not had_voice:  # AI call agent un-ticked: the "who calls" choice no longer applies
            await conn.execute("UPDATE clients SET lead_call_mode = 'ai', lead_call_mode_since = NULL WHERE id = $1", client_id)
            return "ai"
        return await conn.fetchval("SELECT lead_call_mode FROM clients WHERE id = $1", client_id) or "ai"
    mode = "self" if (had_voice and is_self_answer(answer)) else "ai"
    await conn.execute(
        """UPDATE clients SET lead_call_mode = $2,
               lead_call_mode_since = CASE WHEN $2 = 'self' AND lead_call_mode <> 'self' THEN now()
                                           WHEN $2 = 'ai' THEN NULL ELSE lead_call_mode_since END
           WHERE id = $1""", client_id, mode)
    return mode


def _complete(row) -> bool:
    return (row["call_attempts"] or 0) >= MIN_ATTEMPTS


def _state(row, now: datetime) -> dict:
    due = row["created_at"] + DEADLINE
    seq_due = row["created_at"] + SEQUENCE_DEADLINE
    attempts = row["call_attempts"] or 0
    if _complete(row):
        status = "called" if (row["first_called_at"] or now) <= due else "late"
    elif not row["first_called_at"]:
        status = "overdue" if now > due else "pending"
    else:
        status = "incomplete" if now > seq_due else "in_progress"
    return {"id": row["id"], "name": row["owner"] or row["phone"], "phone": row["phone"],
            "arrived_at": row["created_at"].isoformat(), "due_at": due.isoformat(),
            "sequence_due_at": seq_due.isoformat(), "status": status, "attempts": attempts,
            "spoke": bool(row["call_spoke_at"]),
            "due_now": (not _complete(row)) and (attempts == 0 or (attempts == 1 and now - row["created_at"] >= ATTEMPT_2_AFTER)
                                                 or (attempts == 2 and now - row["created_at"] >= ATTEMPT_3_AFTER)),
            "called_at": row["first_called_at"].isoformat() if row["first_called_at"] else None,
            "outcome": row["first_call_outcome"],
            "hours_left": round(((seq_due if row["first_called_at"] else due) - now).total_seconds() / 3600, 1)
                          if not _complete(row) else None}


async def summary(client_id: int) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        cl = await conn.fetchrow(
            "SELECT lead_call_mode, lead_call_mode_since, guarantee_forfeited_at, guarantee_forfeit_reason "
            "FROM clients WHERE id = $1", client_id)
        if not cl or cl["lead_call_mode"] != "self" or not cl["lead_call_mode_since"]:
            return {"mode": "ai", "leads": []}
        # Unfinished leads first (oldest first, nearest the deadline), so a long history never hides one.
        rows = await conn.fetch(_LEADS_SQL + " ORDER BY (coalesce(c.call_attempts, 0) < 3) DESC, "
                                "CASE WHEN coalesce(c.call_attempts, 0) < 3 THEN c.created_at END ASC, "
                                "c.created_at DESC LIMIT 100",
                                client_id, list(SOURCES), cl["lead_call_mode_since"])
    now = datetime.now(timezone.utc)
    leads = [_state(r, now) for r in rows]
    leads.sort(key=lambda x: ({"overdue": 0, "incomplete": 0, "pending": 1, "in_progress": 1}.get(x["status"], 2), x["due_at"]))
    return {"mode": "self", "leads": leads,
            "guarantee_forfeited_at": cl["guarantee_forfeited_at"].isoformat() if cl["guarantee_forfeited_at"] else None,
            "guarantee_forfeit_reason": cl["guarantee_forfeit_reason"]}


async def mark_called(client_id: int, contact_id: str, outcome: str, *, auto: bool = False,
                      session_id: int | None = None, duration_s: int | None = None) -> bool:
    """Log one call attempt. every outcome (spoke / voicemail / no_answer) is one attempt toward the 3."""
    if outcome not in OUTCOMES:
        return False
    pool = await get_pool()
    async with pool.acquire() as conn:
        if not auto and await conn.fetchval(  # a self-reported tap can't stack attempts: one every 2h at most
                "SELECT 1 FROM lead_call_attempts WHERE client_id = $1 AND contact_id = $2 AND called_at > now() - interval '2 hours'",
                client_id, contact_id):
            return False
        async with conn.transaction():
            got = await conn.fetchval(
                """UPDATE contacts SET first_called_at = coalesce(first_called_at, now()),
                       first_call_outcome = coalesce(first_call_outcome, $3),
                       call_attempts = coalesce(call_attempts, 0) + 1,
                       call_spoke_at = CASE WHEN $3 = 'spoke' THEN coalesce(call_spoke_at, now()) ELSE call_spoke_at END
                   WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor AND lead_source = ANY($4::text[])
                     AND EXISTS (SELECT 1 FROM clients cl WHERE cl.id = $2 AND cl.lead_call_mode = 'self')
                   RETURNING id""",
                contact_id, client_id, outcome, list(SOURCES))
            if got:
                await conn.execute(
                    "INSERT INTO lead_call_attempts (client_id, contact_id, outcome, session_id, duration_s, auto) "
                    "VALUES ($1, $2, $3, $4, $5, $6)",
                    client_id, contact_id, outcome, session_id, duration_s, auto)
    return got is not None


async def _todo(conn, title: str, body: str) -> None:
    if not await conn.fetchval("SELECT 1 FROM todos WHERE NOT done AND text = $1", title):
        await conn.execute("INSERT INTO todos (text, description, due_date) VALUES ($1, $2, $3)",
                           title, body, date.today())


async def process_due() -> None:
    """Scheduler (every 15 min): warn Dylan 4h before the first-call deadline. A lead whose first call
    came after 24h, or that is still short of 3 attempts after 7 days, forfeits the
    guarantee, once per lead (contacts.forfeit_counted_at) so Dylan clearing a forfeit sticks. Never raises."""
    try:
        from zoneinfo import ZoneInfo
        from timezone_lookup import clinic_timezone
        pool = await get_pool()
        now = datetime.now(timezone.utc)
        async with pool.acquire() as conn:
            clients = await conn.fetch(
                "SELECT id, name, lead_call_mode_since FROM clients "
                "WHERE lead_call_mode = 'self' AND lead_call_mode_since IS NOT NULL")
            for cl in clients:
                rows = await conn.fetch(_LEADS_SQL + " AND c.forfeit_counted_at IS NULL",
                                        cl["id"], list(SOURCES), cl["lead_call_mode_since"])
                missed = []  # (row, why)
                for r in rows:
                    first = r["first_called_at"]
                    if (first or now) - r["created_at"] > DEADLINE:
                        missed.append((r, "was called late (after 24 hours)" if first else "wasn't called within 24 hours"))
                    elif not _complete(r) and now - r["created_at"] > SEQUENCE_DEADLINE:
                        missed.append((r, f"only got {r['call_attempts'] or 0} of {MIN_ATTEMPTS} call attempts within 7 days"))
                if missed:
                    r, why = min(missed, key=lambda x: x[0]["created_at"])
                    try:
                        tz = ZoneInfo(await clinic_timezone(conn, cl["id"], r["phone"]))
                    except Exception:
                        tz = timezone.utc
                    at = r["created_at"].astimezone(tz)
                    reason = f"{r['owner'] or r['phone']} ({r['phone']}) arrived {at:%b} {at.day} {at:%I:%M %p %Z} and {why}"
                    await conn.execute("UPDATE contacts SET forfeit_counted_at = now() WHERE id = ANY($1::text[])",
                                       [x[0]["id"] for x in missed])
                    newly = await conn.fetchval(
                        "UPDATE clients SET guarantee_forfeited_at = now(), guarantee_forfeit_reason = $2 "
                        "WHERE id = $1 AND guarantee_forfeited_at IS NULL RETURNING id", cl["id"], reason)
                    if newly:
                        await _todo(conn, f"{cl['name']} missed the lead call rule: guarantee forfeited",
                                    reason + ".\nThey chose to make the lead calls themselves (24h first call, 3 attempts in 7 days). "
                                    "Clear it in the OS if you decide to honor the guarantee anyway.")
                for r in rows:
                    age = now - r["created_at"]
                    if not r["first_called_at"] and WARN_AT < age <= DEADLINE and not r["self_call_warned_at"]:
                        await conn.execute("UPDATE contacts SET self_call_warned_at = now() WHERE id = $1", r["id"])
                        await _todo(conn, f"{cl['name']}: lead {r['owner'] or r['phone']} not called yet, under 4h left",
                                    f"{r['owner'] or r['phone']} ({r['phone']}) must get a first call within 24h of arriving "
                                    f"(then 3 attempts in 7 days) or {cl['name']} forfeits the guarantee. Nudge the clinic if needed.")
    except Exception as e:
        print(f"[self_call] process_due failed: {e}", flush=True)


async def refine_last_attempt(client_id: int, contact_id: str, outcome: str) -> bool:
    """After a bridge call the clinic says how it really went. A changed outcome stops counting as
    verified (auto=false): it is the clinic's word now, not the phone log."""
    if outcome not in OUTCOMES:
        return False
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            got = await conn.fetchval(
                """UPDATE lead_call_attempts SET auto = (auto AND outcome = $3), outcome = $3 WHERE id = (
                       SELECT id FROM lead_call_attempts WHERE client_id = $1 AND contact_id = $2
                       ORDER BY called_at DESC LIMIT 1) RETURNING id""", client_id, contact_id, outcome)
            if got:
                await conn.execute(
                    """UPDATE contacts SET
                           call_spoke_at = (SELECT min(called_at) FROM lead_call_attempts
                                            WHERE client_id = $2 AND contact_id = $1 AND outcome = 'spoke'),
                           first_call_outcome = (SELECT outcome FROM lead_call_attempts
                                                 WHERE client_id = $2 AND contact_id = $1 ORDER BY called_at ASC LIMIT 1)
                       WHERE id = $1 AND client_id = $2""", contact_id, client_id)
    return got is not None


async def board() -> list[dict]:
    """Dylan's OS view: every client that calls its own leads, with how well they're keeping the rule."""
    pool = await get_pool()
    now = datetime.now(timezone.utc)
    out = []
    async with pool.acquire() as conn:
        clients = await conn.fetch(
            "SELECT id, name, lead_call_mode_since, guarantee_forfeited_at, guarantee_forfeit_reason FROM clients "
            "WHERE lead_call_mode = 'self' AND lead_call_mode_since IS NOT NULL ORDER BY name")
        for cl in clients:
            rows = await conn.fetch(_LEADS_SQL, cl["id"], list(SOURCES), cl["lead_call_mode_since"])
            att = await conn.fetch(
                "SELECT auto, count(*) AS n FROM lead_call_attempts WHERE client_id = $1 AND called_at >= $2 GROUP BY auto",
                cl["id"], cl["lead_call_mode_since"])
            states = [_state(r, now) for r in rows]
            called = [r for r in rows if r["first_called_at"]]
            on_time = [r for r in called if r["first_called_at"] <= r["created_at"] + DEADLINE]
            hours = [(r["first_called_at"] - r["created_at"]).total_seconds() / 3600 for r in called]
            bad = [s for s in states if s["status"] in ("overdue", "incomplete")]
            warn = [s for s in states if s["status"] in ("pending", "in_progress") and s["hours_left"] is not None and s["hours_left"] <= 6]
            n = {bool(a["auto"]): a["n"] for a in att}
            out.append({
                "client_id": cl["id"], "name": cl["name"], "since": cl["lead_call_mode_since"].isoformat(),
                "leads": len(rows), "first_called": len(called), "on_time": len(on_time),
                "on_time_pct": round(100 * len(on_time) / len(called)) if called else None,
                "avg_hours_to_first_call": round(sum(hours) / len(hours), 1) if hours else None,
                "complete": sum(1 for r in rows if _complete(r)),
                "attempts_verified": n.get(True, 0), "attempts_self_reported": n.get(False, 0),
                "overdue": [{"id": s["id"], "name": s["name"], "status": s["status"], "attempts": s["attempts"]} for s in bad],
                "at_risk": [{"id": s["id"], "name": s["name"], "hours_left": s["hours_left"]} for s in warn],
                "health": "red" if cl["guarantee_forfeited_at"] or bad else ("amber" if warn else "green"),
                "guarantee_forfeited_at": cl["guarantee_forfeited_at"].isoformat() if cl["guarantee_forfeited_at"] else None,
                "guarantee_forfeit_reason": cl["guarantee_forfeit_reason"]})
    return out
