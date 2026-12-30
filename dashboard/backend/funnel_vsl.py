"""Funnel VSL (Dylan, 2026-12-30): a short AI-narrated video in the hero of a client's funnel page.

Built like the pre-visit video (onboarding-agent/previsit-video/, `compose_vsl.py`, Kate narration, real
photos and reviews only; skill `funnel-vsl`). One human gate before it is live: Dylan watches the render,
then `attach` turns it on. `detach` removes it instantly. Nothing here is on until attached.

Serving: routers/landing_pages.landing_page() calls `inject(html, slug, client_id)`: the video REPLACES the hero photo
(`<div class="pic">` of the generated funnels, 9:16 capped at 340px wide); no hero photo = a standalone player after the
hero headline, else the top of the body. Autoplay is muted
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


_CSS = """<style>
.dg-vsl-pic{aspect-ratio:9/16!important;width:100%;max-width:340px;max-height:620px;margin:0 auto;background:#000}
.dg-vsl-pic video{width:100%;height:100%;object-fit:cover;display:block}
.dg-vsl-pic .badge,.dg-vsl-pic .badge2{display:none!important}
@media(max-width:899px){.dg-vsl-pic{max-width:300px;max-height:533px;margin:4px auto 10px}}
#dg-vsl{max-width:340px;margin:18px auto}
#dg-vsl video{width:100%;aspect-ratio:9/16;max-height:620px;border-radius:18px;background:#000;display:block}
</style>"""


def _video_tag(slug: str) -> str:
    return (f'<video id="dg-vsl-v" src="{file_url(slug)}" muted autoplay playsinline controls preload="auto"></video>')


def _script(slug: str) -> str:
    key = _html.escape(f"{slug}:vsl", quote=True)
    return f"""<script>
(function () {{
  var v = document.getElementById("dg-vsl-v"); if (!v) return;
  var sent = {{}};
  function beacon(e) {{
    if (sent[e]) return; sent[e] = 1;
    try {{ navigator.sendBeacon("/track/view-event", new Blob([JSON.stringify({{source: "landing_page", content_key: "{key}", event_type: e}})], {{type: "application/json"}})); }} catch (x) {{}}
  }}
  // Phones: the video goes right under the headline (before the sub-heading and the book button); desktop keeps the photo's column.
  var pic = v.closest ? v.closest(".pic") : null, h1 = document.querySelector(".hero h1");
  if (pic && h1 && window.matchMedia) {{
    var home = pic.parentNode, mq = window.matchMedia("(max-width: 899px)");
    var place = function () {{
      if (mq.matches) {{ if (h1.nextElementSibling !== pic) h1.insertAdjacentElement("afterend", pic); }}
      else if (pic.parentNode !== home) home.appendChild(pic);
      var pr = v.play(); if (pr && pr.catch) pr.catch(function () {{}});
    }};
    place();
    if (mq.addEventListener) mq.addEventListener("change", place);
  }}
  v.addEventListener("play", function () {{ beacon("play"); }});
  v.addEventListener("timeupdate", function () {{
    if (!v.duration) return;
    var p = v.currentTime / v.duration;
    if (p >= 0.25) beacon("progress_25"); if (p >= 0.5) beacon("progress_50"); if (p >= 0.75) beacon("progress_75");
  }});
  v.addEventListener("ended", function () {{ beacon("complete"); }});
}})();
</script>"""


def player_html(slug: str) -> str:
    """Standalone block (used when the page has no hero photo to replace)."""
    return f'<div id="dg-vsl">{_video_tag(slug)}</div>'


_PIC_RE = re.compile(r'<div class="pic">\s*<img[^>]*>')


def inject_page(page_html: str, slug: str) -> str:
    """The video REPLACES the hero photo (the `.pic` block of the generated funnels, rating badges hidden so
    nothing covers the video). A page with no `.pic` gets a standalone player after the hero headline (else the
    top of the body)."""
    if "dg-vsl-v" in page_html:
        return page_html
    if _PIC_RE.search(page_html):
        page_html = _PIC_RE.sub(lambda m: f'<div class="pic dg-vsl-pic">{_video_tag(slug)}', page_html, count=1)
        block = _CSS + _script(slug)
    else:
        page_html = inject_block(page_html, player_html(slug))
        block = _CSS + _script(slug)
    if "</body>" in page_html:
        return page_html.replace("</body>", block + "</body>", 1)
    return page_html + block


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
    return inject_page(page_html, slug)


async def video_redirect_url(slug: str) -> str | None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        key = await conn.fetchval(
            "SELECT v.r2_key FROM landing_pages lp JOIN funnel_vsls v ON v.client_id = lp.client_id AND v.enabled "
            "WHERE lp.slug = $1", slug)
    return r2_storage.presign_get(key) if key else None
