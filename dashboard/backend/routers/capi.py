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
