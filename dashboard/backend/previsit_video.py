"""Pre-visit video (Dylan, 2026-12-09; pilot: Boulder).

One short video per client, linked from the patient's Booking Confirmation text
and again from the 24h reminder if they haven't played it. The link is the
patient's own booking page + /video (booking.digigrowthllc.com/booking/<token>/video),
so each play is tied to a contact. Never on the /watch Loom domain (outreach only).

Template variable: {video_line} in client_appointment_reminders._fill().
It expands to one sentence + link, or "" when:
  - the client has no video attached (previsit_videos row), so every other
    client's texts are unchanged;
  - the appointment has no DigiGrowth Booking token (Calendly/GHL bookings);
  - the appointment is in the holdout group (1 in HOLDOUT_EVERY, by appointment
    id, so show rate can be compared with vs without the video);
  - kind == "reminder" and the patient already played the video.

Events: source 'previsit_video', content_key 'client-<id>', event_type
view/play/progress_*/complete, lead = contact id (routers/content_tracking.py,
which also applies the self-view exclusion).

All text is GSM-7 (no em dash, curly quotes, emoji): tests/test_previsit_video.py.
"""
import html
import json

import booking_engine as be

HOLDOUT_EVERY = 5  # appointment ids divisible by this get no video line (20%)

CONFIRM_LINE = "Watch this short video before your visit: {url}"
REMINDER_LINE = "If you haven't yet, here's a short video on what to expect at your visit: {url}"


def is_holdout(appointment_id: int) -> bool:
    return appointment_id % HOLDOUT_EVERY == 0


def video_url(token: str, booking_slug: str | None = None) -> str:
    """On the client's own booking host (book.<their domain>) once that host is
    live (booking_engine._LIVE_DOMAINS), else ours. The host's Vercel proxy
    forwards /booking/* (onboarding-agent/scripts/deploy_client_funnels.py)."""
    host = be._LIVE_DOMAINS.get(booking_slug or "")
    if host:
        return f"https://{host}/booking/{token}/video"
    if booking_slug in be._FUNNEL_BOOKING:  # funnel host: /lp/<slug>/booking/<token>/video
        return f"{be._FUNNEL_BOOKING[booking_slug]}/booking/{token}/video"
    return f"{be.BOOKING_BASE}/booking/{token}/video"


async def _played(conn, contact_id) -> bool:
    if not contact_id:
        return False
    return bool(await conn.fetchval(
        "SELECT 1 FROM content_view_events WHERE source = 'previsit_video' AND contact_id = $1 "
        "AND event_type IN ('play','progress_25','progress_50','progress_75','complete') LIMIT 1",
        contact_id))


async def video_line(conn, row: dict, kind: str) -> str:
    """kind = 'confirm' | 'reminder'. `row` is an appointment_reminders row
    joined with lead_client_id (see client_appointment_reminders.py)."""
    client_id, appt_id = row.get("lead_client_id"), row.get("id")
    if not client_id or not appt_id:
        return ""
    if not await conn.fetchval("SELECT 1 FROM previsit_videos WHERE client_id = $1", client_id):
        return ""
    if is_holdout(appt_id):
        return ""
    token = await conn.fetchval(
        "SELECT manage_token FROM bookings WHERE appointment_id = $1 AND status NOT IN ('cancelled','canceled') "
        "ORDER BY id DESC LIMIT 1", appt_id)
    if not token:
        return ""
    if kind == "reminder" and await _played(conn, row.get("contact_id")):
        return ""
    slug = await conn.fetchval("SELECT booking_slug FROM booking_settings WHERE client_id = $1", client_id)
    return (REMINDER_LINE if kind == "reminder" else CONFIRM_LINE).format(url=video_url(token, slug))


async def page_context(conn, token: str) -> dict | None:
    """Everything the video page needs for a booking token, or None."""
    b = await conn.fetchrow(
        "SELECT b.client_id, b.appointment_id, ar.contact_id, pv.r2_key, pv.title, c.name AS clinic "
        "FROM bookings b JOIN previsit_videos pv ON pv.client_id = b.client_id "
        "JOIN clients c ON c.id = b.client_id "
        "LEFT JOIN appointment_reminders ar ON ar.id = b.appointment_id "
        "WHERE b.manage_token = $1", token)
    return dict(b) if b else None


def render_page(ctx: dict, token: str, file_url: str | None = None) -> str:
    title = html.escape(ctx.get("title") or "Before your visit")
    clinic = html.escape(ctx.get("clinic") or "")
    file_url = file_url or f"/booking/{token}/video/file"
    manage_url = be.manage_url(token)  # always our own host: the manage page is not proxied on client hosts
    payload_base = {"source": "previsit_video", "content_key": f"client-{ctx['client_id']}",
                    "lead": ctx.get("contact_id") or ""}
    base_js = json.dumps(payload_base).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{title}</title>
<style>
  html,body{{margin:0;background:#090f26;min-height:100%}}
  body{{display:flex;flex-direction:column;align-items:center;gap:16px;padding:24px 16px;box-sizing:border-box;
       min-height:100vh;font-family:-apple-system,'Segoe UI',Roboto,sans-serif;color:#f0f4ff}}
  h1{{font-size:clamp(20px,5vw,28px);font-weight:600;margin:8px 0 0;text-align:center}}
  p{{margin:0;color:#aab6d8;text-align:center}}
  video{{width:100%;max-width:720px;max-height:75vh;border-radius:12px;background:#000}}
  a.btn{{display:inline-block;margin-top:6px;padding:12px 22px;border-radius:10px;background:#3a7bd5;color:#fff;text-decoration:none;font-weight:600}}
</style></head><body>
<h1>{title}</h1>
{f'<p>{clinic}</p>' if clinic else ''}
<video id="v" src="{file_url}" controls playsinline preload="metadata"></video>
<a class="btn" href="{manage_url}">View or change my visit</a>
<script>
(function(){{
  var base={base_js}, fired={{}}, v=document.getElementById('v');
  function track(t){{
    if(fired[t])return; fired[t]=true;
    var p=Object.assign({{event_type:t}},base);
    navigator.sendBeacon('/track/view-event',new Blob([JSON.stringify(p)],{{type:'application/json'}}));
  }}
  track('view');
  v.addEventListener('play',function(){{track('play')}});
  v.addEventListener('timeupdate',function(){{
    if(!v.duration)return; var r=v.currentTime/v.duration;
    if(r>=0.75)track('progress_75'); else if(r>=0.5)track('progress_50'); else if(r>=0.25)track('progress_25');
  }});
  v.addEventListener('ended',function(){{track('complete')}});
}})();
</script></body></html>"""
