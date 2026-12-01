"""
One shared, A2P-registered texting number for every client (Dylan, 2026-11-30).

New clients no longer get their own Twilio number + A2P registration: they go
onto the number Pinnacle runs on (+12202262781, Advantage Therapy's verified
brand + Low Volume Mixed campaign, in its Twilio subaccount). Cheaper, no weeks
of A2P review, same steps every time.

Several clients on one number means a number no longer identifies a client, so
every inbound text or call to a shared number is routed by WHO sent it:
the client whose lead that phone is (latest text or AI call between them, then
the client the contact belongs to, then an open conversation). Each client keeps
its own agent, context, sequences, inbox and opt-outs; only the sending number
is shared. Webhook URLs still carry a client_id (whichever client provisioned
last), used only when the sender is nobody's lead yet.

Known limits: Twilio's own STOP block is per number, so a lead who texts STOP
to one clinic is blocked from every clinic on the number (harmless: different
cities). The A2P brand on the number is still Advantage Therapy's.
"""
import os

from db import get_pool

DEFAULT_SHARED_NUMBER = "+12202262781"


def shared_number() -> str | None:
    """The number new clients go onto. SHARED_CLIENT_NUMBER overrides; set it
    to "off" to go back to buying a number per client."""
    raw = (os.environ.get("SHARED_CLIENT_NUMBER") or DEFAULT_SHARED_NUMBER).strip()
    return None if raw.lower() in ("", "off", "none") else raw


def ten(phone: str | None) -> str:
    return "".join(c for c in (phone or "") if c.isdigit())[-10:]


def is_shared(number: str | None) -> bool:
    s = shared_number()
    return bool(s and number and ten(number) == ten(s))


async def clients_on(conn, number: str) -> list[int]:
    rows = await conn.fetch(
        r"""SELECT client_id FROM client_marketing_config
            WHERE right(regexp_replace(coalesce(twilio_number, ''), '\D', '', 'g'), 10) = $1
            ORDER BY client_id""",
        ten(number))
    return [r["client_id"] for r in rows]


async def resolve_client(conn, to_number: str, from_number: str, url_client_id: int) -> int:
    """Which client an inbound text/call to `to_number` from `from_number` is for."""
    candidates = await clients_on(conn, to_number)
    if len(candidates) <= 1:
        return candidates[0] if candidates else url_client_id
    lead = ten(from_number)
    if lead:
        hit = await conn.fetchval(
            r"""
            SELECT client_id FROM (
                SELECT client_id, created_at AS ts FROM client_sms_messages
                 WHERE client_id = ANY($1::int[])
                   AND (right(regexp_replace(from_number, '\D', '', 'g'), 10) = $2
                        OR right(regexp_replace(to_number, '\D', '', 'g'), 10) = $2)
                UNION ALL
                SELECT client_id, created_at FROM client_voice_calls
                 WHERE client_id = ANY($1::int[])
                   AND right(regexp_replace(phone, '\D', '', 'g'), 10) = $2
            ) t ORDER BY ts DESC LIMIT 1
            """,
            candidates, lead)
        if hit:
            return hit
        hit = await conn.fetchval(
            r"""SELECT client_id FROM contacts
                WHERE client_id = ANY($1::int[]) AND right(regexp_replace(phone, '\D', '', 'g'), 10) = $2
                LIMIT 1""",
            candidates, lead)
        if hit:
            return hit
        hit = await conn.fetchval(
            r"""SELECT client_id FROM client_lead_conversations
                WHERE client_id = ANY($1::int[]) AND right(regexp_replace(phone, '\D', '', 'g'), 10) = $2
                ORDER BY coalesce(last_message_at, created_at) DESC LIMIT 1""",
            candidates, lead)
        if hit:
            return hit
    # Nobody's lead yet: the client most actively texting from this number
    # (the one running ads now), not whoever provisioned the webhooks last.
    busiest = await conn.fetchval(
        r"""SELECT client_id FROM client_sms_messages
            WHERE client_id = ANY($1::int[]) AND direction = 'outbound'
              AND right(regexp_replace(from_number, '\D', '', 'g'), 10) = $2
            ORDER BY created_at DESC LIMIT 1""",
        candidates, ten(to_number))
    pick = busiest or (url_client_id if url_client_id in candidates else candidates[0])
    print(f"[shared_number] {from_number} -> {to_number}: no client owns this lead, using client {pick}")
    return pick


async def join(client_id: int, number: str | None = None) -> dict:
    """Put a client on the shared number (keeps it on every other client too),
    then provision: this client's own voice keys + TwiML app in that
    subaccount, and the number's webhooks re-applied."""
    import client_sms

    number = number or shared_number()
    if not number:
        raise ValueError("No shared number is configured (SHARED_CLIENT_NUMBER is off)")
    pool = await get_pool()
    async with pool.acquire() as conn:
        src = await conn.fetchrow(
            r"""SELECT twilio_subaccount_sid FROM client_marketing_config
                WHERE right(regexp_replace(coalesce(twilio_number, ''), '\D', '', 'g'), 10) = $1
                  AND twilio_subaccount_sid IS NOT NULL AND client_id != $2
                LIMIT 1""",
            ten(number), client_id)
        if not src:
            raise ValueError(f"No client is on {number} yet, so its Twilio subaccount is unknown")
        await conn.execute(
            """INSERT INTO client_marketing_config (client_id, twilio_subaccount_sid, twilio_number, updated_at)
               VALUES ($1, $2, $3, now())
               ON CONFLICT (client_id) DO UPDATE
                  SET twilio_subaccount_sid = EXCLUDED.twilio_subaccount_sid,
                      twilio_number = EXCLUDED.twilio_number, updated_at = now()""",
            client_id, src["twilio_subaccount_sid"], number)
    return await client_sms.provision_client_number(client_id)
