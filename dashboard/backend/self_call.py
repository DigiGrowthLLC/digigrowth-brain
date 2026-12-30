"""Clinic calls its own new leads (Dylan, 2026-12-30). Spec: docs/systems.md.

At first portal login a client that ticked the AI booking agent picks how new leads
are called: the AI voice agent (default), or "I'll call every new lead myself within
24 hours". Picking self-call turns the AI first-call agent off for that client
(client_voice_agent._ready reads clients.lead_call_mode) and the portal lists every
new lead with a 24h deadline. The clinic marks each lead called (spoke / voicemail /
no answer all count as a call placed). A lead not marked within 24h of arriving
forfeits the guarantee for the client (clients.guarantee_forfeited_at) and lands on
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

DEADLINE = timedelta(hours=24)
WARN_AT = timedelta(hours=20)  # To-Do for Dylan when 4h are left
SOURCES = ("meta_form", "funnel")
OUTCOMES = ("spoke", "voicemail", "no_answer")
SELF_ANSWER_PREFIX = "I'll call"  # first words of client_services.LEAD_CALL_SELF

_LEADS_SQL = f"""
    SELECT c.id, c.owner, c.phone, c.created_at, c.first_called_at, c.first_call_outcome, c.self_call_warned_at, c.forfeit_counted_at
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
        return await conn.fetchval("SELECT lead_call_mode FROM clients WHERE id = $1", client_id) or "ai"
    mode = "self" if (had_voice and is_self_answer(answer)) else "ai"
    await conn.execute(
        """UPDATE clients SET lead_call_mode = $2,
               lead_call_mode_since = CASE WHEN $2 = 'self' AND lead_call_mode <> 'self' THEN now()
                                           WHEN $2 = 'ai' THEN NULL ELSE lead_call_mode_since END
           WHERE id = $1""", client_id, mode)
    return mode


def _state(row, now: datetime) -> dict:
    due = row["created_at"] + DEADLINE
    if row["first_called_at"]:
        status = "called" if row["first_called_at"] <= due else "late"
    else:
        status = "overdue" if now > due else "pending"
    return {"id": row["id"], "name": row["owner"] or row["phone"], "phone": row["phone"],
            "arrived_at": row["created_at"].isoformat(), "due_at": due.isoformat(), "status": status,
            "called_at": row["first_called_at"].isoformat() if row["first_called_at"] else None,
            "outcome": row["first_call_outcome"],
            "hours_left": round((due - now).total_seconds() / 3600, 1) if not row["first_called_at"] else None}


async def summary(client_id: int) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        cl = await conn.fetchrow(
            "SELECT lead_call_mode, lead_call_mode_since, guarantee_forfeited_at, guarantee_forfeit_reason "
            "FROM clients WHERE id = $1", client_id)
        if not cl or cl["lead_call_mode"] != "self" or not cl["lead_call_mode_since"]:
            return {"mode": "ai", "leads": []}
        # Uncalled leads first (oldest first, nearest the deadline), so a long history never hides one.
        rows = await conn.fetch(_LEADS_SQL + " ORDER BY (c.first_called_at IS NULL) DESC, "
                                "CASE WHEN c.first_called_at IS NULL THEN c.created_at END ASC, c.created_at DESC LIMIT 100",
                                client_id, list(SOURCES), cl["lead_call_mode_since"])
    now = datetime.now(timezone.utc)
    leads = [_state(r, now) for r in rows]
    leads.sort(key=lambda x: ({"overdue": 0, "pending": 1}.get(x["status"], 2), x["due_at"]))
    return {"mode": "self", "leads": leads,
            "guarantee_forfeited_at": cl["guarantee_forfeited_at"].isoformat() if cl["guarantee_forfeited_at"] else None,
            "guarantee_forfeit_reason": cl["guarantee_forfeit_reason"]}


async def mark_called(client_id: int, contact_id: int, outcome: str) -> bool:
    if outcome not in OUTCOMES:
        return False
    pool = await get_pool()
    async with pool.acquire() as conn:
        got = await conn.fetchval(
            """UPDATE contacts SET first_called_at = coalesce(first_called_at, now()),
                   first_call_outcome = coalesce(first_call_outcome, $3)
               WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor AND lead_source = ANY($4::text[])
                 AND EXISTS (SELECT 1 FROM clients cl WHERE cl.id = $2 AND cl.lead_call_mode = 'self')
               RETURNING id""",
            contact_id, client_id, outcome, list(SOURCES))
    return got is not None


async def _todo(conn, title: str, body: str) -> None:
    if not await conn.fetchval("SELECT 1 FROM todos WHERE NOT done AND text = $1", title):
        await conn.execute("INSERT INTO todos (text, description, due_date) VALUES ($1, $2, $3)",
                           title, body, date.today())


async def process_due() -> None:
    """Scheduler (every 15 min): warn Dylan 4h before a deadline; a lead not called within
    24h (or called after it) forfeits the guarantee, once per lead (contacts.forfeit_counted_at),
    so Dylan clearing a forfeit sticks. Never raises."""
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
                late = [r for r in rows if (r["first_called_at"] or now) - r["created_at"] > DEADLINE]
                if late:
                    r = min(late, key=lambda x: x["created_at"])
                    try:
                        tz = ZoneInfo(await clinic_timezone(conn, cl["id"], r["phone"]))
                    except Exception:
                        tz = timezone.utc
                    at = r["created_at"].astimezone(tz)
                    how = ("was called late" if r["first_called_at"] else "wasn't called within 24 hours")
                    reason = f"{r['owner'] or r['phone']} ({r['phone']}) arrived {at:%b} {at.day} {at:%I:%M %p %Z} and {how}"
                    await conn.execute("UPDATE contacts SET forfeit_counted_at = now() WHERE id = ANY($1::int[])",
                                       [x["id"] for x in late])
                    newly = await conn.fetchval(
                        "UPDATE clients SET guarantee_forfeited_at = now(), guarantee_forfeit_reason = $2 "
                        "WHERE id = $1 AND guarantee_forfeited_at IS NULL RETURNING id", cl["id"], reason)
                    if newly:
                        await _todo(conn, f"{cl['name']} missed the 24h lead call: guarantee forfeited",
                                    reason + ".\nThey chose to call leads themselves. Clear it in the OS if you decide to honor the guarantee anyway.")
                for r in rows:
                    age = now - r["created_at"]
                    if not r["first_called_at"] and WARN_AT < age <= DEADLINE and not r["self_call_warned_at"]:
                        await conn.execute("UPDATE contacts SET self_call_warned_at = now() WHERE id = $1", r["id"])
                        await _todo(conn, f"{cl['name']}: lead {r['owner'] or r['phone']} not called yet, under 4h left",
                                    f"{r['owner'] or r['phone']} ({r['phone']}) must be called within 24h of arriving or {cl['name']} "
                                    "forfeits the guarantee. Nudge the clinic if needed.")
    except Exception as e:
        print(f"[self_call] process_due failed: {e}", flush=True)
