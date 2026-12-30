"""Funnel VSL (Dylan, 2026-12-30): a short AI-narrated video in the hero of a client's funnel page.

Built like the pre-visit video (onboarding-agent/previsit-video/, `compose_vsl.py`, Kate narration, real
photos and reviews only; skill `funnel-vsl`). One human gate before it is live: Dylan watches the render,
then `attach` turns it on. `detach` removes it instantly. Nothing here is on until attached.

Serving: routers/landing_pages.landing_page() calls `inject(html, slug, client_id)`, which puts the player
right after the first </h1> (the hero headline); no hero heading = right after <body>. Autoplay is muted
with controls (tap for sound); the page's own book buttons stay where they are. Plays are logged with
source landing_page, content_key "<slug>:vsl" (play / progress_25/50/75 / complete).
"""
from __future__ import annotations

import html as _html
import re

import r2_storage
from db import get_pool


async def get(client_id: int) -> dict | None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        r = await conn.fetchrow("SELECT client_id, r2_key, enabled, attached_at FROM funnel_vsls WHERE client_id = $1", client_id)
    return dict(r) if r else None


async def attach(client_id: int, r2_key: str) -> None:
    if not r2_key.startswith(f"clients/{client_id}/"):
        raise ValueError("r2_key must be a clients/<id>/ upload")
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO funnel_vsls (client_id, r2_key, enabled, attached_at) VALUES ($1, $2, true, now()) "
            "ON CONFLICT (client_id) DO UPDATE SET r2_key = $2, enabled = true, attached_at = now()", client_id, r2_key)


async def detach(client_id: int) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE funnel_vsls SET enabled = false WHERE client_id = $1", client_id)


def file_url(slug: str) -> str:
    return f"/lp/{slug}/vsl.mp4"


def player_html(slug: str) -> str:
    key = _html.escape(f"{slug}:vsl", quote=True)
    return f"""
<div id="dg-vsl" style="max-width:420px;margin:20px auto;padding:0 16px">
  <video id="dg-vsl-v" src="{file_url(slug)}" muted autoplay playsinline controls preload="auto"
         style="width:100%;aspect-ratio:9/16;border-radius:18px;background:#000;display:block"></video>
</div>
<script>
(function () {{
  var v = document.getElementById("dg-vsl-v"); if (!v) return;
  var sent = {{}};
  function beacon(e) {{
    if (sent[e]) return; sent[e] = 1;
    try {{ navigator.sendBeacon("/track/view-event", new Blob([JSON.stringify({{source: "landing_page", content_key: "{key}", event_type: e}})], {{type: "application/json"}})); }} catch (x) {{}}
  }}
  v.addEventListener("play", function () {{ beacon("play"); }});
  v.addEventListener("timeupdate", function () {{
    if (!v.duration) return;
    var p = v.currentTime / v.duration;
    if (p >= 0.25) beacon("progress_25"); if (p >= 0.5) beacon("progress_50"); if (p >= 0.75) beacon("progress_75");
  }});
  v.addEventListener("ended", function () {{ beacon("complete"); }});
  v.addEventListener("volumechange", function () {{ if (!v.muted && v.paused) v.play(); }});
}})();
</script>
"""


def inject_block(page_html: str, block: str) -> str:
    """After the first </h1> (the hero headline); else right after <body ...>; else unchanged."""
    if "dg-vsl" in page_html:
        return page_html
    if "</h1>" in page_html:
        return page_html.replace("</h1>", "</h1>" + block, 1)
    m = re.search(r"<body[^>]*>", page_html)
    return page_html[:m.end()] + block + page_html[m.end():] if m else page_html


async def inject(page_html: str, slug: str, client_id: int | None) -> str:
    if not client_id:
        return page_html
    row = await get(client_id)
    if not row or not row["enabled"]:
        return page_html
    return inject_block(page_html, player_html(slug))


async def video_redirect_url(slug: str) -> str | None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        key = await conn.fetchval(
            "SELECT v.r2_key FROM landing_pages lp JOIN funnel_vsls v ON v.client_id = lp.client_id AND v.enabled "
            "WHERE lp.slug = $1", slug)
    return r2_storage.presign_get(key) if key else None
