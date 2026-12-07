"""Pay in person (Dylan, 2026-12-06). A patient on a paid visit asks "can I pay
at the clinic?". The AI can't decide that: it files a request here, tells the
patient it's checking, and the client answers in their portal.
  approve -> the requested slot is booked with no online payment (confirmation
             text goes out as usual; the booking is flagged pay_in_person)
  manual  -> the clinic texts the patient themselves; the AI stays paused on the
             thread (no automatic message goes out).
  decline -> the patient is texted the fixed "needs to be prepaid" message asking
             if they still want the link; the AI picks the thread back up.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from db import get_pool


async def create_request(client_id: int, phone: str, name: str | None, date_str: str, time_str: str,
                         message: str | None) -> dict:
    """Validates the slot is open, files the request, alerts the client. Raises
    booking_engine.BookingError if the slot isn't bookable."""
    import booking_conversion
    import booking_engine as be
    found = await booking_conversion._ai_event(client_id)
    if not found:
        raise be.BookingError("Pay in person isn't set up for this clinic.")
    s, ev = found
    pool = await get_pool()
    async with pool.acquire() as conn:
        tz_name = await be.client_timezone(conn, client_id, s)
    try:
        local = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(tz_name))
    except ValueError:
        raise be.BookingError("Use date YYYY-MM-DD and time HH:MM (24h).")
    start = local.astimezone(timezone.utc)
    await be._assert_slot_open(client_id, ev, start, agent=True)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO pay_in_person_requests (client_id, phone, name, start_at, message)
               VALUES ($1,$2,$3,$4,$5) RETURNING id""",
            client_id, phone, name, start, (message or "")[:500] or None)
        await conn.execute(
            "UPDATE client_lead_conversations SET status = 'escalated', escalation_reason = $3, escalated_at = now() "
            "WHERE client_id = $1 AND phone = $2",
            client_id, phone, "Asked to pay in person: waiting on the clinic's answer in the portal")
    await _notify_client(client_id, row["id"], name, phone, local)
    return {"id": row["id"], "tz": tz_name}


def decline_message(name: str | None) -> str:
    """The exact text a patient gets when the clinic declines (Dylan, 2026-12-06).
    Shown to the client before they tap Decline so they don't text it themselves."""
    first = (name or "").strip().split()[0] if (name or "").strip() else ""
    greet = f"Thanks for waiting, {first}." if first else "Thanks for waiting."
    return (f"{greet} Unfortunately, to book this appointment it does need to be prepaid. This is a "
            "limited-time offer and spots are few, so we have to make sure everyone shows up on time and "
            "that it's fair to everybody else. Still want me to send over the link so you can grab your spot?")


def _when(local: datetime) -> str:
    return f"{local:%A, %B} {local.day} at {local:%I:%M %p}".replace(" 0", " ").replace("at 0", "at")


async def _notify_client(client_id: int, req_id: int, name: str | None, phone: str, local: datetime) -> None:
    """To-Do for Dylan + a text to the clinic's alert number: this one needs an
    answer, so it's the exception to "don't text clients"."""
    import client_sms
    import portal_links
    who = (name or "").strip() or phone
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT cmc.call_forward_number, cl.name AS client_name FROM clients cl "
                "LEFT JOIN client_marketing_config cmc ON cmc.client_id = cl.id WHERE cl.id = $1", client_id)
            link = await portal_links.link_for_client(conn, client_id)
            text = f"{row['client_name'] if row else 'Client'}: {who} wants to pay in person"
            if not await conn.fetchval("SELECT 1 FROM todos WHERE NOT done AND text = $1", text):
                await conn.execute(
                    "INSERT INTO todos (text, description, due_date) VALUES ($1, $2, $3)",
                    text, f"{who} ({phone}) asked to pay in person for {_when(local)}. The client approves or "
                          f"declines in their portal (Dashboard banner). Request #{req_id}.",
                    datetime.now(ZoneInfo("America/New_York")).date())
        forward = ((row["call_forward_number"] or "") if row else "").strip()
        if not forward:
            print(f"[pay_in_person] no call_forward_number to alert for client={client_id}", flush=True)
            return
        await client_sms.send_client_sms(
            client_id, forward,
            f"{who} asked if they can pay in person for {_when(local)}. Approve or decline in your portal: {link} "
            "If you approve, they're booked for that time and pay at the clinic. "
            "If you decline, we text them automatically (you'll see the message in your portal), so please don't message them yourself.",
            stage="escalation_alert")
    except Exception as e:
        print(f"[pay_in_person] alert failed for client={client_id}: {e}", flush=True)


async def pending(client_id: int) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, phone, name, start_at, message, created_at FROM pay_in_person_requests "
            "WHERE client_id = $1 AND status = 'pending' AND start_at > now() ORDER BY created_at", client_id)
        import booking_engine as be
        s = await conn.fetchrow("SELECT * FROM booking_settings WHERE client_id = $1", client_id)
        tz = ZoneInfo(await be.client_timezone(conn, client_id, dict(s))) if s else ZoneInfo("UTC")
    return [{**dict(r), "when": _when(r["start_at"].astimezone(tz)), "decline_text": decline_message(r["name"])}
            for r in rows]


async def _claim(conn, client_id: int, req_id: int, status: str):
    return await conn.fetchrow(
        "UPDATE pay_in_person_requests SET status = $3, resolved_at = now() "
        "WHERE id = $1 AND client_id = $2 AND status = 'pending' RETURNING *", req_id, client_id, status)


async def _hand_back(conn, client_id: int, phone: str, status: str) -> None:
    await conn.execute(
        "UPDATE client_lead_conversations SET status = $3, escalation_reason = NULL, escalated_at = NULL "
        "WHERE client_id = $1 AND phone = $2", client_id, phone, status)


async def approve(client_id: int, req_id: int) -> dict:
    """Books the requested slot with no online payment. Raises BookingError
    (request stays pending) if the time was taken meanwhile."""
    import booking_engine as be
    pool = await get_pool()
    async with pool.acquire() as conn:
        r = await conn.fetchrow(
            "SELECT * FROM pay_in_person_requests WHERE id = $1 AND client_id = $2 AND status = 'pending'",
            req_id, client_id)
        if not r:
            raise be.BookingError("This request was already answered.")
        ev = await conn.fetchrow(
            "SELECT id FROM booking_event_types WHERE client_id = $1 AND active ORDER BY sort_order, id LIMIT 1",
            client_id)
        s = await conn.fetchrow("SELECT booking_slug FROM booking_settings WHERE client_id = $1", client_id)
        # Drop any unpaid hold this patient had so it doesn't block the slot.
        await conn.execute(
            "UPDATE bookings SET status = 'expired' WHERE client_id = $1 AND status = 'pending_payment' "
            "AND right(regexp_replace(coalesce(phone, ''), '\\D', '', 'g'), 10) = right(regexp_replace($2, '\\D', '', 'g'), 10)",
            client_id, r["phone"])
    be._busy_cache.clear()
    start_iso = r["start_at"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    try:
        await be.reserve(client_id, ev["id"], start_iso, r["name"] or "Patient", r["phone"], None, None, None, None,
                         be.public_base(), agent=True, pay_in_person=True)
    except be.BookingError:
        raise
    async with pool.acquire() as conn:
        await _claim(conn, client_id, req_id, "approved")
        await _hand_back(conn, client_id, r["phone"], "booked")
    return {"ok": True}


async def decline(client_id: int, req_id: int) -> dict:
    """Texts the patient the normal pay link for the requested slot and hands
    the thread back to the AI."""
    import booking_conversion
    import booking_engine as be
    pool = await get_pool()
    async with pool.acquire() as conn:
        r = await _claim(conn, client_id, req_id, "declined")
    if not r:
        raise be.BookingError("This request was already answered.")
    async with pool.acquire() as conn:
        s = await conn.fetchrow("SELECT * FROM booking_settings WHERE client_id = $1", client_id)
        tz_name = await be.client_timezone(conn, client_id, dict(s))
        await _hand_back(conn, client_id, r["phone"], "ai_active")
    local = r["start_at"].astimezone(ZoneInfo(tz_name))
    # The link goes out when they say yes (AI picks the thread back up).
    text = decline_message(r["name"])
    await be._text_patient(client_id, r["phone"], text, "ai_reply")
    return {"ok": True}


async def manual(client_id: int, req_id: int) -> dict:
    """The clinic will answer the patient themselves: close the request, keep the
    AI paused on the thread, send nothing automatically."""
    import booking_engine as be
    pool = await get_pool()
    async with pool.acquire() as conn:
        r = await _claim(conn, client_id, req_id, "manual")
        if not r:
            raise be.BookingError("This request was already answered.")
        await conn.execute(
            "UPDATE client_lead_conversations SET status = 'escalated', escalation_reason = $3, escalated_at = now() "
            "WHERE client_id = $1 AND phone = $2",
            client_id, r["phone"], "Pay in person: the clinic is replying themselves (AI paused)")
    return {"ok": True, "phone": r["phone"], "name": r["name"]}
