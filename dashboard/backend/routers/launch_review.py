"""Setup autopilot + launch review routes (setup_autopilot.py, 2026-12-03).

Public (unguessable slug, noindex; internal page for Dylan, never a client):
  GET  /launch-review/{slug}            the launch review (launch_review_html.py)
  POST /launch-review/{slug}/approve    Approve launch
  POST /launch-review/{slug}/changes    {notes} -> a To-Do

Admin (/api, HTTPBasic):
  POST /clients/{id}/autopilot/start | /stop | /run
  GET  /clients/{id}/autopilot
  POST /clients/{id}/autopilot/retry     {what: browser job kind | test | review | campaign_goal | meta}
  POST /clients/{id}/autopilot/approve   {notes?, force?}
  POST /clients/{id}/autopilot/campaign  {campaign_id}  (build-campaign-plan's upload step)
  GET/POST /clients/{id}/organic-posts, DELETE /clients/{id}/organic-posts/{post_id}
  GET  /setup-autopilot/browser-jobs/worker/next          (Dylan's PC worker)
  POST /setup-autopilot/browser-jobs/{job_id}/worker/result {status, result, error}
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

import setup_autopilot as sa
from db import get_pool

router = APIRouter()
admin_router = APIRouter()


async def _client_for_slug(slug: str) -> int:
    pool = await get_pool()
    async with pool.acquire() as conn:
        cid = await conn.fetchval("SELECT client_id FROM client_marketing_config WHERE launch_review_slug = $1", slug)
    if not cid:
        raise HTTPException(404, "Not found")
    return cid


async def gather(client_id: int) -> dict:
    """Everything launch_review_html.render() shows, read live."""
    import booking_engine
    import meta_setup
    import organic_posts
    import portal_links
    import setup_steps

    pool = await get_pool()
    async with pool.acquire() as conn:
        client = dict(await conn.fetchrow("SELECT * FROM clients WHERE id = $1", client_id))
        cfg = dict(await conn.fetchrow("SELECT * FROM client_marketing_config WHERE client_id = $1", client_id))
        bs = await conn.fetchrow("SELECT * FROM booking_settings WHERE client_id = $1", client_id)
        bs = dict(bs) if bs else {}
        events = [dict(r) for r in await conn.fetch(
            "SELECT * FROM booking_event_types WHERE client_id = $1 AND active ORDER BY sort_order, id", client_id)]
        hours = [dict(r) for r in await conn.fetch(
            "SELECT weekday, start_time, end_time FROM booking_hours WHERE client_id = $1 ORDER BY weekday, start_time", client_id)]
        messages = [dict(r) for r in await conn.fetch(
            "SELECT sequence_key, step_order, label, channel, body FROM client_sequence_steps WHERE client_id = $1 "
            "ORDER BY sequence_key, step_order, id", client_id)]
        lp = await conn.fetchval("SELECT slug FROM landing_pages WHERE client_id = $1 ORDER BY created_at DESC LIMIT 1", client_id)
        react = await conn.fetchval(
            "SELECT count(*) FROM contacts WHERE client_id = $1 AND NOT is_client_anchor "
            "AND (lead_source IN ('past_patient','old_inquiry','import') OR 'Previous Patient' = ANY(tags))", client_id)
        cap = await conn.fetchrow("SELECT * FROM ad_spend_caps WHERE client_id = $1", client_id)
        portal = await portal_links.link_for_client(conn, client_id)
        ctx = sa.Ctx(client_id)
        await ctx.load(conn)
        mail = await sa.go_live_email(conn, ctx)
        ap_raw = await sa._load_ap(conn, client_id)
        voice = await _voice(conn, client_id)
        form_shots = await _form_shots(conn, client_id, cfg.get("meta_form_id"))
        react = {"count": react, **await _reactivation(conn, client_id, client["name"])}
    state = await sa.get_state(client_id)
    state["data"] = ap_raw.get("data") or {}
    setup = await setup_steps.status(client_id)
    client["logo_url"] = bs.get("logo_url")
    reviews = bs.get("reviews") or []
    if isinstance(reviews, str):
        import json
        reviews = json.loads(reviews or "[]")

    async def _safe(coro):
        try:
            return await coro
        except Exception as e:
            return {"error": str(e)[:300]}

    page_id, account = cfg.get("meta_page_id"), cfg.get("meta_ad_account_id")
    camp_id, form_id = cfg.get("meta_campaign_id"), cfg.get("meta_form_id")
    page, acct, camp, form = await asyncio.gather(
        _safe(meta_setup.page_check(page_id)) if page_id else asyncio.sleep(0, None),
        _safe(meta_setup.ad_account_check(account)) if account else asyncio.sleep(0, None),
        _safe(meta_setup.campaign_summary(camp_id)) if camp_id else asyncio.sleep(0, None),
        _safe(meta_setup.form_summary(form_id, page_id)) if form_id and page_id else asyncio.sleep(0, None),
    )
    ready_why = meta_setup.campaign_ready(camp)[1] if camp and not camp.get("error") else None
    if camp and not camp.get("error") and camp.get("ads"):
        # Meta's own rendering of each ad (Facebook + Instagram feed), shown on the page.
        previews = await asyncio.gather(*[_safe(meta_setup.ad_previews(a["id"])) for a in camp["ads"]])
        for a, pv in zip(camp["ads"], previews):
            a["previews"] = pv if isinstance(pv, dict) and not pv.get("error") else {}
    base = booking_engine.public_base()
    return {
        "client": client, "cfg": cfg, "booking": bs, "event_types": events, "hours": hours, "messages": messages,
        "setup": setup, "autopilot": state, "ai_review": state["data"].get("ai_review"),
        "funnel_url": f"{base}/lp/{lp}" if lp else None,
        "funnel_domain_url": f"https://{cfg['funnel_domain']}" if cfg.get("funnel_domain") else None,
        "booking_url": booking_engine.booking_page_url(bs["booking_slug"]) if bs.get("booking_slug") else None,
        "portal_url": portal, "review_count": len(reviews), "react_contacts": react["count"], "reactivation": react,
        "voice": voice, "dm": _dm(), "form_shots": form_shots,
        "cap": {"cap": cap["cap"]} if cap else {}, "meta_page": page if page and not page.get("error") else page,
        "meta_ad_account": acct, "campaign": camp, "campaign_ready_why": ready_why,
        "form": form if form and not form.get("error") else {},
        "organic": await _with_media(await organic_posts.list_for(client_id)), "go_live_email": mail,
    }


# ---------------------------------------------------------------- public

# Instant Form screenshots (setup_autopilot._queue_form_shots): the PC browser
# job opens this page and uploads each screen of Meta's form preview here.
SHOT_LABELS = [("intro", "Intro screen"), ("questions", "Questions"), ("questions_2", "More questions (if any)"),
               ("review", "Review / privacy screen"), ("thank_you", "Thank-you screen")]


async def _shot_job(token: str):
    if not token or len(token) < 16:
        raise HTTPException(404, "Not found")
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT id, client_id, status, payload FROM setup_browser_jobs WHERE kind = 'form_screenshots' "
                                  "AND payload->>'token' = $1 ORDER BY id DESC LIMIT 1", token)
    if not row or row["status"] not in ("queued", "running"):
        raise HTTPException(404, "Not found or already finished")
    return row


@router.get("/setup-shots/{token}", response_class=HTMLResponse, include_in_schema=False)
async def shots_page(token: str):
    await _shot_job(token)
    inputs = "".join(
        f'<div class="r"><label for="{k}">{label}</label><input type="file" id="{k}" accept="image/*" data-k="{k}">'
        f'<span id="s-{k}"></span></div>' for k, label in SHOT_LABELS)
    return HTMLResponse(
        "<!doctype html><html><head><meta charset=utf-8><meta name=robots content=noindex><title>Form screenshots</title>"
        "<style>body{font:16px system-ui;margin:40px;max-width:640px}.r{padding:14px 0;border-top:1px solid #ddd}"
        "label{display:block;font-weight:600;margin-bottom:6px}span{margin-left:10px;color:#047857;font-weight:600}</style></head>"
        f"<body><h2>Instant Form screenshots</h2><p>Upload one screenshot per screen.</p>{inputs}"
        "<script>document.querySelectorAll('input[type=file]').forEach(function(i){i.onchange=function(){var f=i.files[0];if(!f)return;"
        "var s=document.getElementById('s-'+i.dataset.k);s.textContent='Uploading...';"
        "fetch(location.pathname+'/'+i.dataset.k,{method:'POST',headers:{'Content-Type':f.type||'image/png'},body:f})"
        ".then(function(r){s.textContent=r.ok?'Saved':'Failed ('+r.status+')'}).catch(function(){s.textContent='Failed'})}});</script>"
        "</body></html>", headers={"X-Robots-Tag": "noindex", "Cache-Control": "no-store"})


@router.post("/setup-shots/{token}/{label}", include_in_schema=False)
async def shots_upload(token: str, label: str, request: Request):
    import json as _json
    import os
    import tempfile
    import time
    import r2_storage
    if label not in dict(SHOT_LABELS):
        raise HTTPException(400, "Unknown screen")
    job = await _shot_job(token)
    data = await request.body()
    if not data or len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "Empty or too big (10 MB max)")
    ctype = (request.headers.get("content-type") or "image/png").split(";")[0]
    if not ctype.startswith("image/"):
        raise HTTPException(400, "Images only")
    ext = {"image/jpeg": "jpg", "image/webp": "webp"}.get(ctype, "png")
    key = f"launch-review/{job['client_id']}/form-{job['id']}-{label}-{int(time.time())}.{ext}"
    fd, path = tempfile.mkstemp(suffix="." + ext)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        await asyncio.to_thread(r2_storage.upload_file, path, key, ctype)
    finally:
        os.unlink(path)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE setup_browser_jobs SET payload = jsonb_set(payload, '{shots}', "
            "coalesce(payload->'shots', '{}'::jsonb) || $2::jsonb) WHERE id = $1",
            job["id"], _json.dumps({label: key}))
    return {"ok": True}


async def _form_shots(conn, client_id: int, form_id: str | None) -> list[dict]:
    """[{label, url}] from the latest screenshot job for this form, in screen order."""
    if not form_id:
        return []
    row = await conn.fetchrow("SELECT payload FROM setup_browser_jobs WHERE client_id = $1 AND kind = 'form_screenshots' "
                              "AND payload->>'form_id' = $2 AND payload ? 'shots' ORDER BY id DESC LIMIT 1", client_id, form_id)
    if not row:
        return []
    import json as _json
    import r2_storage
    pl = row["payload"] if isinstance(row["payload"], dict) else _json.loads(row["payload"] or "{}")
    shots = pl.get("shots") or {}
    out = []
    for k, label in SHOT_LABELS:
        if shots.get(k):
            try:
                out.append({"label": label.replace(" (if any)", ""), "url": await asyncio.to_thread(r2_storage.presign_get, shots[k])})
            except Exception:
                pass
    return out

@router.get("/launch-review/{slug}", response_class=HTMLResponse)
async def launch_review_page(slug: str, view: str = "internal"):
    """?view=client hides everything internal (for the launch call with the client)."""
    import launch_review_html
    cid = await _client_for_slug(slug)
    return HTMLResponse(launch_review_html.render(await gather(cid), view="client" if view == "client" else "internal"),
                        headers={"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"})


@router.post("/launch-review/{slug}/approve")
async def launch_review_approve(slug: str, body: dict | None = None):
    cid = await _client_for_slug(slug)
    try:
        return await sa.approve(cid, notes=(body or {}).get("notes"))
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/launch-review/{slug}/changes")
async def launch_review_changes(slug: str, body: dict):
    cid = await _client_for_slug(slug)
    notes = (body.get("notes") or "").strip()
    if not notes:
        raise HTTPException(400, "Write what should change")
    await sa.request_changes(cid, notes[:4000])
    return {"ok": True}


# ---------------------------------------------------------------- admin

@admin_router.post("/clients/{client_id}/autopilot/start")
async def autopilot_start(client_id: int):
    await sa.start(client_id)
    return await sa.get_state(client_id)


@admin_router.post("/clients/{client_id}/autopilot/stop")
async def autopilot_stop(client_id: int):
    await sa.stop(client_id)
    return await sa.get_state(client_id)


@admin_router.post("/clients/{client_id}/autopilot/run")
async def autopilot_run(client_id: int):
    await sa.run(client_id)
    return await sa.get_state(client_id)


@admin_router.get("/clients/{client_id}/autopilot")
async def autopilot_state(client_id: int):
    return await sa.get_state(client_id)


@admin_router.post("/clients/{client_id}/autopilot/retry")
async def autopilot_retry(client_id: int, body: dict):
    what = (body.get("what") or "").strip()
    if not what:
        raise HTTPException(400, "what is required")
    try:
        await sa.retry(client_id, what)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await sa.get_state(client_id)


@admin_router.post("/clients/{client_id}/autopilot/approve")
async def autopilot_approve(client_id: int, body: dict | None = None):
    body = body or {}
    try:
        return await sa.approve(client_id, notes=body.get("notes"), force=bool(body.get("force")))
    except ValueError as e:
        raise HTTPException(409, str(e))


@admin_router.post("/clients/{client_id}/autopilot/campaign")
async def autopilot_campaign(client_id: int, body: dict):
    """The Meta campaign build-campaign-plan uploaded (paused) for this client."""
    cid = str(body.get("campaign_id") or "").strip()
    if not cid.isdigit():
        raise HTTPException(400, "campaign_id must be the numeric Meta campaign ID")
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE client_marketing_config SET meta_campaign_id = $2 WHERE client_id = $1", client_id, cid)
    sa.kick(client_id, delay=2)
    return {"ok": True}


@admin_router.get("/clients/{client_id}/organic-posts")
async def organic_list(client_id: int):
    import organic_posts
    return {"posts": await organic_posts.list_for(client_id)}


@admin_router.post("/clients/{client_id}/organic-posts")
async def organic_queue(client_id: int, body: dict):
    """{posts: [{r2_key, media_type, caption, label?, at?}], start?: YYYY-MM-DD}"""
    import organic_posts
    posts = body.get("posts") or []
    if not posts or any(not p.get("r2_key") for p in posts):
        raise HTTPException(400, "posts with r2_key are required")
    out = await organic_posts.queue(client_id, posts, body.get("start"))
    sa.kick(client_id, delay=2)
    return {"posts": out}


@admin_router.delete("/clients/{client_id}/organic-posts/{post_id}")
async def organic_cancel(client_id: int, post_id: int):
    import organic_posts
    await organic_posts.cancel(client_id, post_id)
    return {"ok": True}


@admin_router.get("/setup-autopilot/browser-jobs/worker/next")
async def browser_job_next():
    return {"job": await sa.next_browser_job()}


@admin_router.post("/setup-autopilot/browser-jobs/{job_id}/worker/result")
async def browser_job_result(job_id: int, body: dict):
    try:
        row = await sa.finish_browser_job(job_id, body.get("status") or "failed", body.get("result"), body.get("error"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "status": row["status"]}


@admin_router.get("/setup-autopilot/browser-jobs")
async def browser_jobs_list(status: str | None = None):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT j.*, c.name AS client_name FROM setup_browser_jobs j JOIN clients c ON c.id = j.client_id "
            + ("WHERE j.status = $1 " if status else "") + "ORDER BY j.id DESC LIMIT 100", *([status] if status else []))
    return {"jobs": [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(r).items()} for r in rows]}


# ---------------------------------------------------------------- messaging previews
# What the launch review shows for each channel (Dylan, 2026-12-03: "all the
# messaging on display for me to approve"). Read-only: never calls a model.

async def _voice(conn, client_id: int) -> dict:
    import client_voice_agent as cva
    cfg = await cva._config(conn, client_id)
    if not cfg:
        return {}
    visit = await cva._visit_info(client_id)
    return {"agent_name": cva.agent_name(cfg), "voice_id": cfg["voice_id"] or cva.DEFAULT_VOICE_ID,
            "offer": (visit or {}).get("name") or "",
            "paid": bool((visit or {}).get("price_cents")), "price_cents": (visit or {}).get("price_cents"),
            "edited": bool((cfg["voice_script_ads"] or "").strip()),
            "script": cva.script_for(cfg, "ads"), "react_script": cva.script_for(cfg, "react")}


async def _reactivation(conn, client_id: int, client_name: str) -> dict:
    """The reactivation texts as a patient would read them (first name "Sarah")."""
    import client_reactivation as cr
    names = await cr.sender_names(conn, client_id)
    sender = names["agent"] or "the team"
    if names["agent"] and names["owner"] and names["agent"].lower() != names["owner"].lower():
        sender = f"{names['agent']}, {names['owner']}'s assistant"
    row = await conn.fetchrow("SELECT reactivation_offer_name FROM client_marketing_config WHERE client_id = $1", client_id)
    offer = (row and (row["reactivation_offer_name"] or "").strip()) or (
        await conn.fetchval("SELECT name FROM booking_event_types WHERE client_id = $1 AND active ORDER BY sort_order, id LIMIT 1",
                            client_id)) or "special"
    ctx = {"sender": sender, "business": client_name, "offer": offer, "end_day": "Friday"}
    sample = {"owner": "Sarah", "tags": []}
    camps = {r["playbook"]: dict(r) for r in await conn.fetch(
        "SELECT playbook, status, touches FROM reactivation_campaigns WHERE client_id = $1 ORDER BY id", client_id)}
    out = []
    for key, pb in cr.PLAYBOOKS.items():
        if key == "social":
            continue
        camp = camps.get(key)
        touches = cr.touches_of(camp) if camp and cr.touches_of(camp) else pb["touches"]
        texts = [{"day": t.get("day", 0), "call": bool(t.get("call")), "body": cr.fill(t["body"], sample, ctx)} for t in touches]
        if key in cr.CYCLES:
            later = (cr.OFFER_UPDATE_TOUCHES["same"] if key == "last_call" else None)
            if later:
                texts.append({"day": None, "call": False, "repeat": f"every {cr.CYCLES[key].days} days until they book",
                              "body": cr.fill(later, sample, ctx)})
        out.append({"key": key, "label": pb["label"], "description": pb["description"],
                    "status": (camp or {}).get("status"), "cycle_days": cr.CYCLES.get(key).days if key in cr.CYCLES else None,
                    "texts": texts})
    return {"playbooks": out, "offer": offer, "sender": sender}


def _dm() -> dict:
    import client_dm_agent as dm
    return {"rules": dm._DM_CHANNEL_ADDITION.replace("{platform}", "Instagram / Facebook").strip(),
            "nudge_hours": dm._NUDGE_AFTER.total_seconds() / 3600, "last_hours": dm._LAST_CALL_AT.total_seconds() / 3600,
            "handoff_hours": dm._HANDOFF_AFTER.total_seconds() / 3600}


async def _with_media(posts: list[dict]) -> list[dict]:
    """Adds a short-lived preview URL to each organic post (R2 presign)."""
    try:
        import r2_storage
    except Exception:
        return posts
    for p in posts:
        if p.get("r2_key"):
            try:
                p["preview_url"] = await asyncio.to_thread(r2_storage.presign_get, p["r2_key"])
            except Exception:
                pass
    return posts

