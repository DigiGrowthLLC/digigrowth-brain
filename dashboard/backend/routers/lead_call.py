"""Clinic lead calling (lead_call_bridge.py).

Public, no /api prefix. Clinic side: /portal-api/lc/{t}/... (scoped signed link texted to the clinic)
and the same actions under the portal token (/portal-api/{token}/lead-calls/...). Twilio webhooks: id + token.
"""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

import lead_call_bridge as lc
import self_call

router = APIRouter()
_HANGUP = '<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>'


def _xml(b: str) -> Response:
    return Response(content=b, media_type="application/xml")


def _cid(t: str) -> int:
    cid = lc.parse_token(t)
    if not cid:
        raise HTTPException(status_code=401, detail="This link has expired. Open your portal for a fresh one.")
    return cid


async def _portal_cid(token: str) -> int:
    from routers.client_portal import get_client_from_token
    return (await get_client_from_token(token))["id"]


async def _start(cid: int, contact_id: str):
    try:
        return await lc.start_call(cid, contact_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


async def _outcome(cid: int, contact_id: str, body: dict):
    if not await self_call.refine_last_attempt(cid, contact_id, (body or {}).get("outcome") or ""):
        raise HTTPException(status_code=400, detail="Couldn't update that call")
    return {"ok": True}


async def _session(cid: int, sid: int):
    s = await lc.session_view(cid, sid)
    if not s:
        raise HTTPException(status_code=404)
    return s


# scoped link
@router.get("/portal-api/lc/{t}/lead-calls")
async def lc_list(t: str):
    return await self_call.summary(_cid(t))


@router.post("/portal-api/lc/{t}/lead-calls/{contact_id}/called")
async def lc_called(t: str, contact_id: str, body: dict):
    if not await self_call.mark_called(_cid(t), contact_id, (body or {}).get("outcome") or ""):
        raise HTTPException(status_code=400, detail="Couldn't record that call")
    return {"ok": True}


@router.post("/portal-api/lc/{t}/lead-calls/{contact_id}/call")
async def lc_call(t: str, contact_id: str):
    return await _start(_cid(t), contact_id)


@router.post("/portal-api/lc/{t}/lead-calls/{contact_id}/outcome")
async def lc_outcome(t: str, contact_id: str, body: dict):
    return await _outcome(_cid(t), contact_id, body)


@router.get("/portal-api/lc/{t}/call-sessions/{sid}")
async def lc_session(t: str, sid: int):
    return await _session(_cid(t), sid)


@router.get("/portal-api/lc/{t}/caller-id")
async def lc_cid(t: str):
    return await lc.check_caller_id_verify(_cid(t))


@router.post("/portal-api/lc/{t}/caller-id/verify")
async def lc_cid_verify(t: str):
    try:
        return await lc.start_caller_id_verify(_cid(t))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# portal token (inside the portal)
@router.post("/portal-api/{token}/lead-calls/{contact_id}/call")
async def p_call(token: str, contact_id: str):
    return await _start(await _portal_cid(token), contact_id)


@router.post("/portal-api/{token}/lead-calls/{contact_id}/outcome")
async def p_outcome(token: str, contact_id: str, body: dict):
    return await _outcome(await _portal_cid(token), contact_id, body)


@router.get("/portal-api/{token}/call-sessions/{sid}")
async def p_session(token: str, sid: int):
    return await _session(await _portal_cid(token), sid)


@router.get("/portal-api/{token}/caller-id")
async def p_cid(token: str):
    return await lc.check_caller_id_verify(await _portal_cid(token))


@router.post("/portal-api/{token}/caller-id/verify")
async def p_cid_verify(token: str):
    try:
        return await lc.start_caller_id_verify(await _portal_cid(token))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/portal-api/{token}/lead-call-link")
async def p_link(token: str):
    return {"url": lc.call_page_url(await _portal_cid(token))}


# Twilio webhooks
@router.post("/webhooks/lead-call/clinic-answered", include_in_schema=False)
async def clinic_answered(id: int, t: str):
    row = await lc.get_session(id, t)
    return _xml(await lc.clinic_answered_twiml(row) if row else _HANGUP)


@router.post("/webhooks/lead-call/done", include_in_schema=False)
async def done(id: int, t: str, request: Request):
    row = await lc.get_session(id, t)
    if not row:
        return _xml(_HANGUP)
    f = await request.form()
    try:
        dur = int(f.get("DialCallDuration") or 0)
    except ValueError:
        dur = 0
    return _xml(await lc.dial_done(row, f.get("DialCallStatus") or "failed", dur))


@router.post("/webhooks/lead-call/status", include_in_schema=False)
async def status_cb(id: int, t: str, request: Request):
    row = await lc.get_session(id, t)
    if row:
        f = await request.form()
        await lc.leg1_status(row, f.get("CallStatus") or "")
    return Response(status_code=204)
