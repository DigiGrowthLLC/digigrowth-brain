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

from fastapi import APIRouter, HTTPException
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
    base = booking_engine.public_base()
    return {
        "client": client, "cfg": cfg, "booking": bs, "event_types": events, "hours": hours, "messages": messages,
        "setup": setup, "autopilot": state, "ai_review": state["data"].get("ai_review"),
        "funnel_url": f"{base}/lp/{lp}" if lp else None,
        "funnel_domain_url": f"https://{cfg['funnel_domain']}" if cfg.get("funnel_domain") else None,
        "booking_url": booking_engine.booking_page_url(bs["booking_slug"]) if bs.get("booking_slug") else None,
        "portal_url": portal, "review_count": len(reviews), "react_contacts": react,
        "cap": {"cap": cap["cap"]} if cap else {}, "meta_page": page if page and not page.get("error") else page,
        "meta_ad_account": acct, "campaign": camp, "campaign_ready_why": ready_why,
        "form": form if form and not form.get("error") else {},
        "organic": await organic_posts.list_for(client_id), "go_live_email": mail,
    }


# ---------------------------------------------------------------- public

@router.get("/launch-review/{slug}", response_class=HTMLResponse)
async def launch_review_page(slug: str):
    import launch_review_html
    cid = await _client_for_slug(slug)
    return HTMLResponse(launch_review_html.render(await gather(cid)),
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
