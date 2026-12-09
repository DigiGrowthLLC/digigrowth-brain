"""Meta Conversions API (CAPI): tells each client's pixel/dataset what happened
after the lead (booked a visit, paid), so Meta can optimize toward real outcomes.

Safety (one-way door, so gated):
  META_CAPI_MODE = off | test | live   (default "test")
  - test: events carry META_CAPI_TEST_CODE and show only under Events Manager →
    Test events; they never reach optimization. With no test code set, nothing is sent.
  - live: real events. Flip only after the test events look right.
Every attempt is logged in capi_events (also the dedup guard: one row per event_id).
Never raises into the caller: a booking must not fail because Meta is down.
"""
import hashlib
import os
import re
import time

import httpx

from db import get_pool

_GRAPH = "https://graph.facebook.com/v21.0"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS capi_events (
    event_id   TEXT PRIMARY KEY,
    client_id  INTEGER,
    pixel_id   TEXT,
    event_name TEXT NOT NULL,
    mode       TEXT NOT NULL,
    status     TEXT NOT NULL,      -- sent | skipped | error
    detail     TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


async def ensure_schema(conn) -> None:
    await conn.execute(_SCHEMA)
    await conn.execute("ALTER TABLE contacts ADD COLUMN IF NOT EXISTS meta_lead_id TEXT")


def _h(value: str | None) -> str | None:
    v = (value or "").strip().lower()
    return hashlib.sha256(v.encode()).hexdigest() if v else None


def _phone(value: str | None) -> str | None:
    d = re.sub(r"\D", "", value or "")
    if len(d) == 10:
        d = "1" + d
    return d or None


def mode() -> str:
    m = os.environ.get("META_CAPI_MODE", "test").strip().lower()
    return m if m in ("off", "test", "live") else "test"


def client_disabled(client_id: int) -> bool:
    """META_CAPI_DISABLED_CLIENTS="5,9": clients whose events are never sent (e.g. Meta health-data restrictions)."""
    ids = {x.strip() for x in os.environ.get("META_CAPI_DISABLED_CLIENTS", "").split(",") if x.strip()}
    return str(client_id) in ids


def build_user_data(*, name: str | None, phone: str | None, email: str | None, meta_lead_id: str | None = None) -> dict:
    first, _, last = (name or "").strip().partition(" ")
    ud = {
        "ph": [_h(_phone(phone))], "em": [_h(email)],
        "fn": [_h(first)], "ln": [_h(last.split()[-1] if last else None)],
        "country": [_h("us")],
    }
    ud = {k: [x for x in v if x] for k, v in ud.items()}
    ud = {k: v for k, v in ud.items() if v}
    if meta_lead_id and str(meta_lead_id).isdigit():
        ud["lead_id"] = int(meta_lead_id)  # ties the event back to the Instant Form lead
    return ud


async def send_event(*, client_id: int, event_name: str, event_id: str, user_data: dict,
                     value: float | None = None, event_time: int | None = None, force_test: bool = False) -> str:
    """Returns sent | skipped | error. event_id also dedups (same id is never re-sent).
    force_test=True always uses test mode (the admin test button never goes live)."""
    m = "test" if force_test else mode()
    pool = await get_pool()
    pixel_id = None
    status, detail = "skipped", ""
    try:
        async with pool.acquire() as conn:
            pixel_id = await conn.fetchval("SELECT meta_pixel_id FROM client_marketing_config WHERE client_id = $1", client_id)
            claimed = await conn.fetchval(
                "INSERT INTO capi_events (event_id, client_id, pixel_id, event_name, mode, status) "
                "VALUES ($1,$2,$3,$4,$5,'skipped') ON CONFLICT DO NOTHING RETURNING event_id",
                event_id, client_id, pixel_id, event_name, m)
        if not claimed:
            return "skipped"  # already handled
        pixel = "".join(c for c in (pixel_id or "") if c.isdigit())
        token = os.environ.get("META_SYSTEM_USER_TOKEN")
        test_code = os.environ.get("META_CAPI_TEST_CODE", "").strip()
        if client_disabled(client_id):
            detail = "CAPI disabled for this client (META_CAPI_DISABLED_CLIENTS)"
        elif m == "off":
            detail = "mode off"
        elif not pixel:
            detail = "client has no pixel/dataset id"
        elif not token:
            detail = "META_SYSTEM_USER_TOKEN not set"
        elif m == "test" and not test_code:
            detail = "test mode but META_CAPI_TEST_CODE not set"
        else:
            ev = {"event_name": event_name, "event_time": event_time or int(time.time()), "event_id": event_id,
                  "action_source": "system_generated", "user_data": user_data}
            if value is not None:
                ev["custom_data"] = {"value": value, "currency": "USD"}
            body = {"data": [ev], "access_token": token}
            if m == "test":
                body["test_event_code"] = test_code
            async with httpx.AsyncClient(timeout=20) as http:
                r = await http.post(f"{_GRAPH}/{pixel}/events", json=body)
            if r.status_code == 200:
                status, detail = "sent", f"events_received={r.json().get('events_received')}"
            else:
                status, detail = "error", r.text[:400]
    except Exception as e:  # never break the caller
        status, detail = "error", str(e)[:400]
    try:
        async with pool.acquire() as conn:
            await conn.execute("UPDATE capi_events SET status=$2, detail=$3 WHERE event_id=$1", event_id, status, detail)
    except Exception:
        pass
    print(f"[capi] {event_name} client={client_id} {status} {detail}", flush=True)
    return status


async def send_for_booking(booking_id: int, force_test: bool = False, suffix: str = "") -> list:
    """Schedule when a visit is booked; Purchase too when it was paid online."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            b = await conn.fetchrow("SELECT * FROM bookings WHERE id = $1", booking_id)
            if not b:
                return []
            lead_id = await conn.fetchval(
                "SELECT meta_lead_id FROM contacts WHERE client_id = $1 AND phone = $2", b["client_id"], b["phone"])
        ud = build_user_data(name=b["name"], phone=b["phone"], email=b["email"], meta_lead_id=lead_id)
        for key, col in (("fbc", "fbc"), ("fbp", "fbp"), ("client_ip_address", "client_ip"), ("client_user_agent", "client_ua")):
            if b.get(col):  # not hashed: Meta wants these raw
                ud[key] = b[col]
        ts = int(b["created_at"].timestamp())
        out = [await send_event(client_id=b["client_id"], event_name="Schedule", event_id=f"booking-{booking_id}-schedule{suffix}",
                                user_data=ud, event_time=ts, force_test=force_test)]
        if b["paid_at"] and b["price_cents"]:
            out.append(await send_event(client_id=b["client_id"], event_name="Purchase", event_id=f"booking-{booking_id}-purchase{suffix}",
                                        user_data=ud, value=b["price_cents"] / 100, event_time=int(b["paid_at"].timestamp()),
                                        force_test=force_test))
        return out
    except Exception as e:
        print(f"[capi] booking {booking_id} failed: {e}", flush=True)
        return []
