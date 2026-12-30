"""Bridge calls for clinics that call their own leads (Dylan, 2026-12-30). Spec: docs/systems.md.

The clinic taps Call on a lead. Twilio rings the CLINIC's phone first (from the client's own
number); when they pick up, it says who it's connecting and dials the lead, showing the clinic's
own number as caller ID when it is verified (else the client's Twilio number). When the lead leg
ends the attempt is logged by itself (auto=True = verified, vs. a self-reported button tap).
A clinic leg nobody answers is not an attempt.

Links texted to the clinic carry a scoped, expiring signed token (never the permanent portal token).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from xml.sax.saxutils import escape

from db import get_pool
import self_call

LINK_TTL_S = 14 * 86400
SPOKE_MIN_S = 30  # a connected call shorter than this was a voicemail greeting or a hangup


def _secret() -> bytes:
    s = os.environ.get("LEAD_CALL_SECRET") or ""  # dedicated: never reuse the OS password as a signing key
    if not s:
        raise RuntimeError("LEAD_CALL_SECRET is not set")
    return s.encode()


def _sig(client_id: int, exp: int) -> str:
    return hmac.new(_secret(), f"lc:{client_id}:{exp}".encode(), hashlib.sha256).hexdigest()[:32]


def make_token(client_id: int, ttl: int = LINK_TTL_S) -> str:
    exp = int(time.time()) + ttl
    return f"{client_id}.{exp}.{_sig(client_id, exp)}"


def parse_token(t: str) -> int | None:
    try:
        cid, exp, sig = t.split(".")
        cid, exp = int(cid), int(exp)
        good = _sig(cid, exp)
    except Exception:  # malformed token, or LEAD_CALL_SECRET missing (make_token still raises loudly)
        return None
    if exp < time.time() or not hmac.compare_digest(sig.encode(), good.encode()):
        return None
    return cid


def call_page_url(client_id: int) -> str:
    import portal_links
    return f"{portal_links.PORTAL_BASE}/call/{make_token(client_id)}"


def _base() -> str:
    return os.environ.get("DASHBOARD_URL", "").rstrip("/")


def digits(p: str | None) -> str:
    return "".join(ch for ch in (p or "") if ch.isdigit())


def e164(p: str | None) -> str | None:
    d = digits(p)
    if len(d) == 10:
        return "+1" + d
    if len(d) == 11 and d.startswith("1"):
        return "+" + d
    return None


def outcome_for(dial_status: str, duration_s: int) -> str:
    if dial_status == "completed":
        return "spoke" if duration_s >= SPOKE_MIN_S else "voicemail"
    return "no_answer"


async def _cfg(conn, client_id: int):
    return await conn.fetchrow(
        """SELECT cmc.twilio_number, cmc.twilio_subaccount_sid, cmc.call_forward_number, cmc.caller_id_number,
                  cmc.caller_id_verified_at, c.phone AS client_phone, c.name AS client_name, c.lead_call_mode
           FROM clients c LEFT JOIN client_marketing_config cmc ON cmc.client_id = c.id WHERE c.id = $1""", client_id)


def clinic_phone(cfg) -> str | None:
    return e164(cfg["call_forward_number"]) or e164(cfg["client_phone"])


def lead_caller_id(cfg) -> str | None:
    if cfg["caller_id_number"] and cfg["caller_id_verified_at"]:
        return e164(cfg["caller_id_number"])
    return e164(cfg["twilio_number"])


async def start_call(client_id: int, contact_id: str) -> dict:
    """Place leg 1 (to the clinic). Raises ValueError with a message the portal can show."""
    import client_voice_agent as va
    pool = await get_pool()
    async with pool.acquire() as conn:
        cfg = await _cfg(conn, client_id)
        if not cfg or cfg["lead_call_mode"] != "self":
            raise ValueError("Calling from the portal is only on for clinics that call their own leads")
        if not (cfg["twilio_number"] and cfg["twilio_subaccount_sid"]):
            raise ValueError("No calling number set up yet. Dylan will fix this.")
        clinic = clinic_phone(cfg)
        if not clinic:
            raise ValueError("No clinic phone on file")
        since = await conn.fetchval("SELECT lead_call_mode_since FROM clients WHERE id = $1", client_id)
        # Same predicates as the portal list: only a tracked lead (not DNC / Unqualified / test / older than self mode).
        lead = (await conn.fetch(self_call._LEADS_SQL + " AND c.id = $4", client_id, list(self_call.SOURCES), since, contact_id) or [None])[0]
        lead_phone = e164(lead["phone"]) if lead else None
        if not lead_phone:
            raise ValueError("That lead has no callable phone")
        busy = await conn.fetchval(
            "SELECT id FROM lead_call_sessions WHERE client_id = $1 AND status IN ('ringing_clinic','dialing_lead') "
            "AND created_at > now() - interval '3 minutes'", client_id)
        if busy:
            raise ValueError("A call is already in progress")
        token = secrets.token_urlsafe(24)
        sid = await conn.fetchval(
            """INSERT INTO lead_call_sessions (client_id, contact_id, lead_phone, clinic_phone, caller_id, token)
               VALUES ($1,$2,$3,$4,$5,$6) RETURNING id""",
            client_id, contact_id, lead_phone, clinic, lead_caller_id(cfg), token)
    base = _base()
    q = f"id={sid}&t={token}"
    try:
        call = va._twilio_for(cfg["twilio_subaccount_sid"]).calls.create(
            to=clinic, from_=cfg["twilio_number"], url=f"{base}/webhooks/lead-call/clinic-answered?{q}",
            status_callback=f"{base}/webhooks/lead-call/status?{q}",
            status_callback_event=["completed"], timeout=30)
        async with pool.acquire() as conn:
            await conn.execute("UPDATE lead_call_sessions SET twilio_sid = $2 WHERE id = $1", sid, call.sid)
    except Exception as e:
        async with pool.acquire() as conn:
            await conn.execute("UPDATE lead_call_sessions SET status = 'failed', updated_at = now() WHERE id = $1", sid)
        print(f"[lead_call_bridge] dial failed for client {client_id}: {e}")
        raise ValueError("Couldn't start the call. Try again.")
    return {"session_id": sid, "status": "ringing_clinic", "to": clinic}


async def get_session(sid: int, token: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM lead_call_sessions WHERE id = $1", sid)
    if row and hmac.compare_digest(row["token"].encode(), (token or "").encode()):
        return row
    return None


async def clinic_answered_twiml(row) -> str:
    pool = await get_pool()
    async with pool.acquire() as conn:
        name = await conn.fetchval("SELECT owner FROM contacts WHERE id = $1", row["contact_id"])
        await conn.execute("UPDATE lead_call_sessions SET status = 'dialing_lead', updated_at = now() WHERE id = $1", row["id"])
    first = escape(((name or "").split() or ["your new lead"])[0])
    base = _base()
    cid = f' callerId="{escape(row["caller_id"])}"' if row["caller_id"] else ""
    return ('<?xml version="1.0" encoding="UTF-8"?><Response>'
            f'<Say>Connecting you to {first}.</Say>'
            f'<Dial{cid} timeout="25" answerOnBridge="true" '
            f'action="{base}/webhooks/lead-call/done?id={row["id"]}&amp;t={row["token"]}">'
            f'<Number>{escape(row["lead_phone"])}</Number></Dial></Response>')


async def dial_done(row, dial_status: str, duration_s: int) -> str:
    """The lead leg ended: log the attempt (once)."""
    pool = await get_pool()
    if dial_status in ("canceled", "failed"):
        # The clinic hung up while it rang, or the number was bad: no real attempt was made.
        async with pool.acquire() as conn:
            await conn.execute("UPDATE lead_call_sessions SET status = 'ended', updated_at = now() "
                               "WHERE id = $1 AND status = 'dialing_lead'", row["id"])
        return '<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>'
    outcome = outcome_for(dial_status, duration_s)
    async with pool.acquire() as conn:
        # Only a session whose clinic leg really answered (dialing_lead) can finish: a forged callback can't log a call.
        claimed = await conn.fetchval(
            "UPDATE lead_call_sessions SET status = 'done', outcome = $2, duration_s = $3, updated_at = now() "
            "WHERE id = $1 AND status = 'dialing_lead' AND twilio_sid IS NOT NULL RETURNING id", row["id"], outcome, duration_s)
    if claimed:
        await self_call.mark_called(row["client_id"], row["contact_id"], outcome, auto=True,
                                    session_id=row["id"], duration_s=duration_s)
    return '<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>'


async def leg1_status(row, call_status: str) -> None:
    """Final status of the call to the clinic. Anything but completed means they never picked up."""
    if call_status in ("no-answer", "busy", "failed", "canceled"):
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute("UPDATE lead_call_sessions SET status = 'clinic_missed', updated_at = now() "
                               "WHERE id = $1 AND status = 'ringing_clinic'", row["id"])
    elif call_status == "completed":
        # Leave dialing_lead alone: the Dial action webhook (dial_done) may arrive after this one and must still log the call.
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute("UPDATE lead_call_sessions SET status = 'ended', updated_at = now() "
                               "WHERE id = $1 AND status = 'ringing_clinic'", row["id"])


async def session_view(client_id: int, sid: int) -> dict | None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        r = await conn.fetchrow("SELECT id, status, outcome, duration_s, contact_id FROM lead_call_sessions "
                                "WHERE id = $1 AND client_id = $2", sid, client_id)
    return dict(r) if r else None


# Caller ID verification: Twilio phones the clinic and reads a 6-digit code to type.
async def caller_id_status(client_id: int) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        cfg = await _cfg(conn, client_id)
    if not cfg:
        return {}
    return {"number": cfg["caller_id_number"] or clinic_phone(cfg),
            "verified": bool(cfg["caller_id_verified_at"] and cfg["caller_id_number"]),
            "shown_to_leads": lead_caller_id(cfg)}


async def start_caller_id_verify(client_id: int) -> dict:
    import client_voice_agent as va
    pool = await get_pool()
    async with pool.acquire() as conn:
        cfg = await _cfg(conn, client_id)
        phone = clinic_phone(cfg) if cfg else None
        if not (phone and cfg["twilio_subaccount_sid"]):
            raise ValueError("No clinic phone on file")
        try:
            v = va._twilio_for(cfg["twilio_subaccount_sid"]).validation_requests.create(
                phone_number=phone, friendly_name=(cfg["client_name"] or "Clinic")[:60])
        except Exception as e:
            print(f"[lead_call_bridge] caller id verify failed {client_id}: {e}")
            raise ValueError("Couldn't start verification")
        await conn.execute(
            "UPDATE client_marketing_config SET caller_id_verified_at = CASE WHEN caller_id_number = $2 THEN caller_id_verified_at END, "
            "caller_id_number = $2 WHERE client_id = $1", client_id, phone)
    return {"code": v.validation_code, "number": phone}


async def check_caller_id_verify(client_id: int) -> dict:
    import client_voice_agent as va
    pool = await get_pool()
    async with pool.acquire() as conn:
        cfg = await _cfg(conn, client_id)
        num = cfg["caller_id_number"] if cfg else None
        if num and cfg["twilio_subaccount_sid"]:
            try:
                ok = bool(va._twilio_for(cfg["twilio_subaccount_sid"]).outgoing_caller_ids.list(phone_number=num, limit=1))
            except Exception:
                ok = False
            if ok:
                await conn.execute("UPDATE client_marketing_config SET caller_id_verified_at = coalesce(caller_id_verified_at, now()) "
                                   "WHERE client_id = $1", client_id)
    return await caller_id_status(client_id)
