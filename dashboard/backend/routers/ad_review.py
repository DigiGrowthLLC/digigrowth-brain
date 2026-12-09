"""Ad kill check endpoints (ad_kill_check.py). Mounted with require_auth.
GET only reads. POST /pause is the one write and is only called after Dylan approves."""
import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import ad_kill_check

router = APIRouter()


class PauseBody(BaseModel):
    ad_id: str


@router.get("/clients/{client_id}/ad-review")
async def ad_review(client_id: int):
    if client_id not in ad_kill_check.CLIENTS:
        raise HTTPException(404, "ad check isn't set up for this client")
    try:
        return await ad_kill_check.review_client(client_id)
    except (httpx.HTTPError, RuntimeError) as e:
        raise HTTPException(502, f"Meta read failed: {type(e).__name__}")


@router.post("/clients/{client_id}/ad-review/pause")
async def ad_review_pause(client_id: int, body: PauseBody):
    if client_id not in ad_kill_check.CLIENTS:
        raise HTTPException(404, "ad check isn't set up for this client")
    try:
        return await ad_kill_check.pause_ad(client_id, body.ad_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except (httpx.HTTPError, RuntimeError) as e:
        raise HTTPException(502, f"Meta pause failed (nothing changed): {type(e).__name__}")
