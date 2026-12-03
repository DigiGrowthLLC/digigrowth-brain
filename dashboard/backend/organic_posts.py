"""Organic posts the OS schedules itself (Dylan, 2026-12-03: replaces scheduling
by hand in Business Suite Planner).

The approved creatives from build-campaign-plan are queued at the end of that
skill (media-buying-agent/tools/queue_organic_posts.py uploads each file to R2
and POSTs /api/clients/{id}/organic-posts). Default cadence = the organic
step's: one every 3 days for 30 days, mid-morning clinic time, Facebook +
Instagram together.

process_due() (every 10 min) posts what's due through the Graph API with the
Page token from DigiGrowth's system user:
- Facebook: /{page}/photos (url) or /{page}/videos (file_url).
- Instagram: /{ig}/media (image_url, or media_type=REELS + video_url) then
  /{ig}/media_publish once the container is FINISHED (videos take a while,
  so a row can sit in 'ig_processing' across runs).
Media is served from R2 through a fresh presigned URL at posting time, so a
post scheduled 30 days out never has an expired link.
A failed post puts one To-Do on Dylan; the rest of the queue keeps going.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from db import get_pool

GRAPH = "https://graph.facebook.com/v21.0"
EVERY_DAYS = 3
POST_TIME = dtime(10, 30)


async def ensure_schema(conn) -> None:
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS organic_posts (
            id              SERIAL PRIMARY KEY,
            client_id       INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
            r2_key          TEXT NOT NULL,
            media_type      TEXT NOT NULL DEFAULT 'image',
            caption         TEXT NOT NULL DEFAULT '',
            label           TEXT,
            scheduled_at    TIMESTAMPTZ NOT NULL,
            platforms       TEXT[] NOT NULL DEFAULT '{facebook,instagram}',
            status          TEXT NOT NULL DEFAULT 'queued',
            fb_post_id      TEXT,
            ig_container_id TEXT,
            ig_media_id     TEXT,
            error           TEXT,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            posted_at       TIMESTAMPTZ
        );
        CREATE INDEX IF NOT EXISTS idx_organic_posts_due ON organic_posts(status, scheduled_at);
    """)


async def _tz(conn, client_id: int) -> ZoneInfo:
    import timezone_lookup
    try:
        return ZoneInfo(await timezone_lookup.clinic_timezone(conn, client_id))
    except Exception:
        return ZoneInfo("America/New_York")


async def queue(client_id: int, posts: list[dict], start: str | None = None) -> list[dict]:
    """posts: [{r2_key, media_type: image|video, caption, label?, at? (ISO)}].
    Posts without 'at' go one every 3 days from `start` (YYYY-MM-DD, default
    tomorrow, or the day after the last queued post), 10:30 clinic time."""
    pool = await get_pool()
    out = []
    async with pool.acquire() as conn:
        tz = await _tz(conn, client_id)
        last = await conn.fetchval(
            "SELECT max(scheduled_at) FROM organic_posts WHERE client_id = $1 AND status IN ('queued','posted')", client_id)
        if start:
            day = datetime.fromisoformat(start).date()
        elif last and last > datetime.now(timezone.utc):
            day = last.astimezone(tz).date() + timedelta(days=EVERY_DAYS)
        else:
            day = datetime.now(tz).date() + timedelta(days=1)
        for p in posts:
            if p.get("at"):
                when = datetime.fromisoformat(p["at"])
                when = when if when.tzinfo else when.replace(tzinfo=tz)
            else:
                when = datetime.combine(day, POST_TIME, tzinfo=tz)
                day += timedelta(days=EVERY_DAYS)
            mt = "video" if (p.get("media_type") or "").startswith("video") else "image"
            row = await conn.fetchrow(
                "INSERT INTO organic_posts (client_id, r2_key, media_type, caption, label, scheduled_at, platforms) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING *",
                client_id, p["r2_key"], mt, (p.get("caption") or "").strip(), p.get("label"), when,
                p.get("platforms") or ["facebook", "instagram"])
            out.append(_row(row))
    return out


def _row(r) -> dict:
    d = dict(r)
    for k in ("scheduled_at", "created_at", "posted_at"):
        if d.get(k):
            d[k] = d[k].isoformat()
    return d


async def list_for(client_id: int) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT * FROM organic_posts WHERE client_id = $1 ORDER BY scheduled_at", client_id)
    return [_row(r) for r in rows]


async def cancel(client_id: int, post_id: int) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE organic_posts SET status = 'cancelled' WHERE id = $1 AND client_id = $2 "
                           "AND status = 'queued'", post_id, client_id)


async def _g(http, method, path, token, **params) -> dict:
    params["access_token"] = token
    r = await (http.get(f"{GRAPH}/{path}", params=params, timeout=120) if method == "GET"
               else http.post(f"{GRAPH}/{path}", data=params, timeout=120))
    data = r.json() if r.content else {}
    if r.status_code >= 400 or data.get("error"):
        e = data.get("error") or {}
        raise RuntimeError(e.get("error_user_msg") or e.get("message") or f"HTTP {r.status_code}")
    return data


async def _post_one(row: dict, page_id: str, ig_id: str | None) -> dict:
    """Returns the fields to update on the row."""
    import r2_storage
    from client_dm_agent import _page_token
    token = await _page_token(page_id)
    url = await asyncio.to_thread(r2_storage.presign_get, row["r2_key"])
    upd: dict = {}
    async with httpx.AsyncClient() as http:
        if "facebook" in row["platforms"] and not row["fb_post_id"]:
            if row["media_type"] == "video":
                res = await _g(http, "POST", f"{page_id}/videos", token, file_url=url, description=row["caption"])
            else:
                res = await _g(http, "POST", f"{page_id}/photos", token, url=url, caption=row["caption"])
            upd["fb_post_id"] = res.get("post_id") or res.get("id")
        if "instagram" in row["platforms"] and ig_id and not row["ig_media_id"]:
            container = row["ig_container_id"]
            if not container:
                if row["media_type"] == "video":
                    res = await _g(http, "POST", f"{ig_id}/media", token, media_type="REELS", video_url=url,
                                   caption=row["caption"], share_to_feed="true")
                else:
                    res = await _g(http, "POST", f"{ig_id}/media", token, image_url=url, caption=row["caption"])
                container = upd["ig_container_id"] = res["id"]
            st = await _g(http, "GET", container, token, fields="status_code")
            code = st.get("status_code")
            if code == "ERROR":
                raise RuntimeError("Instagram couldn't process the media")
            if code in (None, "FINISHED"):
                pub = await _g(http, "POST", f"{ig_id}/media_publish", token, creation_id=container)
                upd["ig_media_id"] = pub["id"]
            else:
                upd["status"] = "ig_processing"
    return upd


async def process_due() -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT p.*, cmc.meta_page_id, cmc.instagram_account_id, c.name AS client_name
               FROM organic_posts p JOIN client_marketing_config cmc ON cmc.client_id = p.client_id
               JOIN clients c ON c.id = p.client_id
               WHERE p.status IN ('queued', 'ig_processing') AND p.scheduled_at <= now()
               ORDER BY p.scheduled_at LIMIT 20""")
    for r in rows:
        row = dict(r)
        if not row["meta_page_id"]:
            continue
        try:
            upd = await _post_one(row, row["meta_page_id"], row["instagram_account_id"])
            merged = {**row, **upd}
            fb_ok = "facebook" not in row["platforms"] or merged.get("fb_post_id")
            ig_ok = "instagram" not in row["platforms"] or not row["instagram_account_id"] or merged.get("ig_media_id")
            status = "posted" if fb_ok and ig_ok else upd.get("status", "ig_processing")
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE organic_posts SET fb_post_id = $2, ig_container_id = $3, ig_media_id = $4, status = $5, "
                    "error = NULL, posted_at = CASE WHEN $5 = 'posted' THEN now() ELSE posted_at END WHERE id = $1",
                    row["id"], merged.get("fb_post_id"), merged.get("ig_container_id"), merged.get("ig_media_id"), status)
        except Exception as e:
            err = str(e)[:400]
            print(f"[organic] post {row['id']} ({row['client_name']}) failed: {err}", flush=True)
            async with pool.acquire() as conn:
                await conn.execute("UPDATE organic_posts SET status = 'failed', error = $2 WHERE id = $1", row["id"], err)
                text = f"{row['client_name']}: an organic post failed"
                if not await conn.fetchval("SELECT 1 FROM todos WHERE NOT done AND text = $1", text):
                    await conn.execute("INSERT INTO todos (text, description, due_date) VALUES ($1, $2, CURRENT_DATE)",
                                       text, f"Post \"{row.get('label') or row['id']}\": {err}\n"
                                             "Fix it, then requeue it from the client's Setup tab (Organic posts).")
