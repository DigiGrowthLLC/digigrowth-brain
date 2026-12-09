"""Admin tools for the Meta Conversions API (meta_capi.py). Mounted with require_auth.
The test endpoint ALWAYS uses Meta's test mode, so it can never reach ad optimization."""
import time

from fastapi import APIRouter, HTTPException

import meta_capi
from db import get_pool

router = APIRouter()


@router.post("/capi/test")
async def capi_test(client_id: int):
    """Sends one test-coded Schedule event for this client's pixel and returns the logged result."""
    ud = meta_capi.build_user_data(name="Test Lead", phone="+17542485326", email=None)
    event_id = f"admin-test-{client_id}-{int(time.time())}"
    status = await meta_capi.send_event(client_id=client_id, event_name="Schedule", event_id=event_id,
                                        user_data=ud, force_test=True)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT event_id, pixel_id, mode, status, detail FROM capi_events WHERE event_id = $1", event_id)
    return {"result": status, "log": dict(row) if row else None}


@router.get("/capi/events")
async def capi_events(client_id: int | None = None, limit: int = 25):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT event_id, client_id, pixel_id, event_name, mode, status, detail, created_at FROM capi_events "
            "WHERE ($1::int IS NULL OR client_id = $1) ORDER BY created_at DESC LIMIT $2",
            client_id, min(max(limit, 1), 100))
    return {"mode": meta_capi.mode(), "events": [dict(r) for r in rows]}


@router.get("/clients/{client_id}/ads-by-booking")
async def ads_by_booking(client_id: int):
    """Per Meta ad: leads from that ad, how many booked a visit, how many paid.
    Leads carry ad_id from the Make relay; a booking is matched to its lead by the
    last 10 phone digits. Join with Meta spend to get cost per booking per ad."""
    from client_funnel import _not_test
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            rf"""
            WITH leads AS (
                SELECT ad_id, max(ad_name) AS ad_name, right(regexp_replace(phone, '\D', '', 'g'), 10) AS p10,
                       min(created_at) AS lead_at
                FROM contacts WHERE client_id = $1 AND ad_id IS NOT NULL AND {_not_test('phone')}
                GROUP BY ad_id, right(regexp_replace(phone, '\D', '', 'g'), 10)
            ), bk AS (
                SELECT right(regexp_replace(phone, '\D', '', 'g'), 10) AS p10,
                       bool_or(paid_at IS NOT NULL AND refunded_at IS NULL) AS paid
                FROM bookings WHERE client_id = $1 AND status = 'confirmed' AND NOT excluded AND {_not_test('phone')}
                GROUP BY 1
            )
            SELECT l.ad_id, max(l.ad_name) AS ad_name, count(*) AS leads,
                   count(bk.p10) AS booked, count(*) FILTER (WHERE bk.paid) AS paid,
                   count(*) FILTER (WHERE l.lead_at < now() - interval '7 days') AS mature_leads,
                   count(bk.p10) FILTER (WHERE l.lead_at < now() - interval '7 days') AS mature_booked
            FROM leads l LEFT JOIN bk ON bk.p10 = l.p10
            GROUP BY l.ad_id ORDER BY leads DESC
            """, client_id)
    return {"client_id": client_id, "ads": [dict(r) for r in rows]}


@router.post("/capi/test-booking")
async def capi_test_booking(client_id: int):
    """Replays the real booking -> Conversions API path on an EXISTING booking, forced to test mode.
    Prefers a booking made with the test phone number; nothing is created or messaged."""
    import time
    from client_funnel import TEST_PHONE_DIGITS
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, phone FROM bookings WHERE client_id = $1 AND status = 'confirmed' AND NOT excluded "
            "ORDER BY created_at DESC LIMIT 50", client_id)
    if not rows:
        raise HTTPException(404, "no confirmed booking for this client")
    import re
    test = [r for r in rows if re.sub(r"\D", "", r["phone"] or "")[-10:] in TEST_PHONE_DIGITS]
    pick = (test or rows)[0]
    res = await meta_capi.send_for_booking(pick["id"], force_test=True, suffix=f"-replay{int(time.time())}")
    return {"booking_id": pick["id"], "used_test_phone": bool(test), "results": res}
