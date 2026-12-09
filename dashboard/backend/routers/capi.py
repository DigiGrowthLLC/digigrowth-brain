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
                SELECT ad_id, max(ad_name) AS ad_name, right(regexp_replace(phone, '\D', '', 'g'), 10) AS p10
                FROM contacts WHERE client_id = $1 AND ad_id IS NOT NULL AND {_not_test('phone')}
                GROUP BY ad_id, right(regexp_replace(phone, '\D', '', 'g'), 10)
            ), bk AS (
                SELECT right(regexp_replace(phone, '\D', '', 'g'), 10) AS p10,
                       bool_or(paid_at IS NOT NULL AND refunded_at IS NULL) AS paid
                FROM bookings WHERE client_id = $1 AND status = 'confirmed' AND NOT excluded AND {_not_test('phone')}
                GROUP BY 1
            )
            SELECT l.ad_id, max(l.ad_name) AS ad_name, count(*) AS leads,
                   count(bk.p10) AS booked, count(*) FILTER (WHERE bk.paid) AS paid
            FROM leads l LEFT JOIN bk ON bk.p10 = l.p10
            GROUP BY l.ad_id ORDER BY leads DESC
            """, client_id)
    return {"client_id": client_id, "ads": [dict(r) for r in rows]}
