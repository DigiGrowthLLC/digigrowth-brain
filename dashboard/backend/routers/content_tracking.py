"""Unified view-tracking for prospect-facing video content:

  1. The website VSL (Vimeo-embedded, on digigrowth-website's /contact page)
  2. Outreach ("loom") videos — personalized cold-outreach clips self-hosted
     via routers/watch.py's /watch/{slug} pages

Both report into one table (content_view_events) via one public endpoint
below, so "is anyone engaging with what I send them" has a single answer
instead of two disconnected systems. The two GET endpoints below back the
internal Analytics tab's VSL funnel and Loom Outreach funnel cards.

POST /track/view-event is intentionally public/unauthenticated (mounted
with no dependencies, same as watch.router) — it's hit via
navigator.sendBeacon() from a fully public marketing site with no
DigiGrowth auth of its own, and from the public /watch/{slug} pages.

POST /content-analytics/exclude-my-ip (authenticated) lets Dylan exclude
his own IP from ever counting toward these stats — call it from your own
browser/device so checking a client's live funnel doesn't inflate their
real traffic numbers.
"""

import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request
from db import get_pool
import tracking_exclusion
from routers.campaigns import resolve_send_campaign

router = APIRouter()          # public — mounted with no auth
admin_router = APIRouter()    # authenticated — mounted under /api

_VALID_SOURCES = {"vsl", "outreach_video", "landing_page", "client_website", "previsit_video"}
_VALID_EVENTS = {"view", "play", "progress_25", "progress_50", "progress_75", "complete", "conversion", "book_click"}

_EXCLUDED_IPS_KEY = "tracking_excluded_ips"


def _since(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


def _client_ip(request: Request) -> str:
    """Real caller IP behind Railway/Cloudflare/the Vercel funnel proxy —
    see tracking_exclusion.client_ip."""
    return tracking_exclusion.client_ip(request)


async def _excluded_ips(conn) -> list:
    row = await conn.fetchrow("SELECT value FROM dialer_settings WHERE key = $1", _EXCLUDED_IPS_KEY)
    return json.loads(row["value"]) if row and row["value"] else []


async def _save_excluded_ips(conn, ips: list) -> None:
    await conn.execute(
        "INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now()) "
        "ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()",
        _EXCLUDED_IPS_KEY, json.dumps(ips),
    )


@router.post("/track/view-event")
async def track_view_event(request: Request):
    """Fire-and-forget — always returns quickly, never raises. Malformed
    payloads are silently dropped rather than erroring, since the caller
    (sendBeacon) never reads the response anyway.

    Parses the raw body manually instead of declaring a `dict` parameter:
    FastAPI's automatic body-to-dict validation requires a
    `Content-Type: application/json` header, but `navigator.sendBeacon(url,
    aJsonString)` — as originally called from both digigrowth-website's
    tracking.js and watch.py's inline script — sends `text/plain` by
    default, which made every one of those calls fail with a 422 and
    silently drop the event server-side (confirmed live 2026-09-11: real
    beacons from the production contact page were 422ing). Both call sites
    were fixed to wrap the payload in a `Blob({type: 'application/json'})`,
    but parsing content-type-agnostically here is the actual fix — it holds
    even if a future call site (or a stale cached bundle) gets this wrong
    again."""
    try:
        body = json.loads(await request.body())
    except Exception:
        return {"ok": True}
    if not isinstance(body, dict):
        return {"ok": True}

    source = (body.get("source") or "").strip()
    event_type = (body.get("event_type") or "").strip()
    content_key = (body.get("content_key") or "").strip()
    if source not in _VALID_SOURCES or event_type not in _VALID_EVENTS or not content_key:
        return {"ok": True}

    lead = (body.get("lead") or "").strip() or None
    session_id = (body.get("session_id") or "").strip() or None
    # Only 'client_website' senders currently set this (fbclid param or a
    # facebook.com/instagram.com document.referrer, detected client-side —
    # see design-agent's funnel tracking snippet). Left NULL for every
    # other source/caller rather than defaulting to False, so "unknown" is
    # distinguishable from "confirmed not Meta" if that ever matters.
    from_meta = body.get("from_meta")
    from_meta = bool(from_meta) if isinstance(from_meta, bool) else None

    ip = _client_ip(request)

    pool = await get_pool()
    async with pool.acquire() as conn:
        # Self-view exclusion (routers/content_tracking.py's exclude_my_ip) —
        # checking your own funnel/VSL page from your own network otherwise
        # inflates a client's real traffic stats. Checked before anything
        # else so an excluded IP never even resolves a contact lookup.
        # Manual list + IPs auto-recorded from Dylan's OS logins.
        if tracking_exclusion.is_preview(request) or (ip and ip in await tracking_exclusion.excluded_ips(conn)):
            return {"ok": True}

        contact_id = None
        if lead:
            row = await conn.fetchrow("SELECT id FROM contacts WHERE id = $1", lead)
            if row:
                contact_id = row["id"]
        # Only the VSL has a live "campaign" concept tied to view time — see
        # routers/campaigns.py's module docstring. Loom outreach videos are
        # tagged on watch_videos instead, at publish time (routers/watch.py),
        # since that's this content's real "first touch"; re-stamping the
        # view here too would let a late view of an old video get miscounted
        # into whatever VSL/loom campaign happens to be active today.
        campaign_id = None
        if source == "vsl":
            try:
                campaign_id = await resolve_send_campaign(conn, "vsl", None)
            except Exception:
                campaign_id = None
        try:
            await conn.execute(
                "INSERT INTO content_view_events (source, content_key, contact_id, session_id, event_type, from_meta, campaign_id) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7)",
                source, content_key, contact_id, session_id, event_type, from_meta, campaign_id,
            )
        except Exception as e:
            print(f"[content_tracking] failed to log view event: {e}")

    return {"ok": True}


@admin_router.get("/content-analytics/excluded-ips")
async def list_excluded_ips():
    pool = await get_pool()
    async with pool.acquire() as conn:
        return {"ips": await _excluded_ips(conn), "auto_ips": await tracking_exclusion.auto_list()}


@admin_router.post("/content-analytics/exclude-my-ip")
async def exclude_my_ip(request: Request):
    """Adds the CALLER's own resolved IP to the tracking exclusion list —
    call this from your own browser/device, never from a server-side
    script or a different network, since it excludes whatever IP actually
    made THIS request. Safe to call again later if your IP changes; it's
    a no-op if that IP's already excluded."""
    ip = _client_ip(request)
    if not ip:
        raise HTTPException(400, "Could not determine caller IP")
    pool = await get_pool()
    async with pool.acquire() as conn:
        ips = await _excluded_ips(conn)
        if ip not in ips:
            ips.append(ip)
            await _save_excluded_ips(conn, ips)
            tracking_exclusion._cache = (0.0, set())
    return {"ok": True, "ip": ip, "excluded_ips": ips}


@admin_router.delete("/content-analytics/excluded-ips/{ip}")
async def remove_excluded_ip(ip: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        ips = [x for x in await _excluded_ips(conn) if x != ip]
        await _save_excluded_ips(conn, ips)
        tracking_exclusion._cache = (0.0, set())
    return {"ok": True, "excluded_ips": ips}


@admin_router.delete("/content-analytics/vsl")
async def reset_vsl_stats():
    """Wipe VSL view history (source='vsl' rows only — never touches
    outreach_video rows, which are a separate real campaign history).
    Added 2026-09-11 to clear out test-generated events from verifying the
    /track/view-event content-type fix before real traffic starts counting
    against the newly-swapped contact-page VSL."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        deleted = await conn.fetchval(
            "WITH d AS (DELETE FROM content_view_events WHERE source = 'vsl' RETURNING 1) SELECT count(*) FROM d"
        )
    return {"deleted": deleted}


def _resolve_window(days, date, since_override, until_override):
    """[since, until) for the funnels: an explicit override (campaign view)
    wins, then a picked Eastern day, then the Today/7D/30D toggle."""
    if since_override is not None or until_override is not None:
        return since_override, until_override
    from routers.analytics import _day_window
    window = _day_window(date)
    if window:
        return window
    return (_since(days) if days else None), None


async def _vsl_funnel(days: int = 0, campaign_id: int | None = None, since_override=None,
                     date: str | None = None, until_override=None):
    """VSL funnel — deliberately NOT scoped to "who's a known lead" (that
    turned out to be more attribution than needed): counts every viewer,
    identified or anonymous, keyed by contact_id when a ?lead= link
    resolved one, else the anonymous session_id (see digigrowth-website's
    src/lib/tracking.js). Viewed -> Watched 50%+ -> Completed -> Booked,
    where Booked can only ever count identified viewers (an anonymous
    session has no contacts row to check appointment status against) —
    so booking_rate is a floor, not exact, by nature of anonymous traffic
    existing at all. `days=0` means all-time.

    `campaign_id`, when given, narrows to views stamped with that VSL
    campaign (see track_view_event — a view is tagged with whichever "vsl"
    campaign was active the moment it was logged, since a new VSL upload
    has no other "first touch" to hang a campaign off of).

    `since_override`, when given, is used in place of `days` — for the
    Analytics tab's per-campaign detail view (analytics.py::campaign_analytics),
    which already computed an exact `since` datetime from its own `days`
    toggle and would otherwise lose precision round-tripping through days."""
    effective_since, effective_until = _resolve_window(days, date, since_override, until_override)
    since = since_e = ""
    params = []
    if effective_since:
        params.append(effective_since)
        since = f"AND occurred_at >= ${len(params)}"
        since_e = f"AND e.occurred_at >= ${len(params)}"
    if effective_until:
        params.append(effective_until)
        since += f" AND occurred_at < ${len(params)}"
        since_e += f" AND e.occurred_at < ${len(params)}"
    camp = ""
    if campaign_id is not None:
        params.append(campaign_id)
        camp = f"AND campaign_id = ${len(params)}"
    camp_e = camp.replace("campaign_id", "e.campaign_id") if camp else ""

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"""
            WITH viewed AS (
                SELECT DISTINCT COALESCE(contact_id::text, session_id) AS viewer
                FROM content_view_events
                WHERE source = 'vsl' AND event_type = 'view' {since} {camp}
            ),
            half AS (
                SELECT DISTINCT COALESCE(contact_id::text, session_id) AS viewer
                FROM content_view_events
                WHERE source = 'vsl' AND event_type IN ('progress_50', 'progress_75', 'complete') {since} {camp}
            ),
            done AS (
                SELECT DISTINCT COALESCE(contact_id::text, session_id) AS viewer
                FROM content_view_events
                WHERE source = 'vsl' AND event_type = 'complete' {since} {camp}
            ),
            booked AS (
                SELECT DISTINCT c.id FROM contacts c
                JOIN content_view_events e ON e.contact_id = c.id
                WHERE e.source = 'vsl' AND e.event_type = 'view' {since_e} {camp_e}
                AND c.status = 'appointment-booked'
            )
            SELECT
                (SELECT count(*) FROM viewed) AS viewed,
                (SELECT count(*) FROM half) AS watched_half,
                (SELECT count(*) FROM done) AS completed,
                (SELECT count(*) FROM booked) AS booked
            """,
            *params,
        )

    def _pct(num, denom):
        return round(num / denom * 100, 1) if denom else 0.0

    d = dict(row)
    d["booking_rate"] = _pct(d["booked"], d["viewed"])
    return d


async def _loom_outreach_funnel(days: int = 0, campaign_id: int | None = None, since_override=None,
                               date: str | None = None, until_override=None):
    """Loom outreach funnel, cohort = ONLY contacts who were actually sent
    an outreach video (watch_videos.contact_id IS NOT NULL) — this card is
    deliberately hinged on that; a contact never sent a video never
    appears here at all, regardless of anything else they've done.
    Sent -> Viewed -> Completed -> Engaged -> Interested -> Booked.
    Completed reuses the same 'complete' event the video's own inline
    player script already fires (routers/watch.py's watch_page()) — no
    new tracking needed, just a new stage reading an event type that was
    already being logged. Engaged/Interested reuse the existing manual
    stage_engaged/stage_interested checkboxes already tracked on
    sms_conversations (routers/sms.py) rather than inventing a new stage
    concept.

    `campaign_id`, when given, narrows the cohort to videos published while
    that "loom" campaign was active (watch_videos.campaign_id, stamped at
    publish time in routers/watch.py) — every downstream stage still joins
    through contact_id as usual, so a video's later views/engagement stay
    attributed to the campaign it was sent under even if a newer campaign
    has since gone active.

    `since_override` mirrors vsl_funnel's — see that docstring."""
    effective_since, effective_until = _resolve_window(days, date, since_override, until_override)
    sent_since = ""
    params = []
    if effective_since:
        params.append(effective_since)
        sent_since = f"AND wv.created_at >= ${len(params)}"
    if effective_until:
        params.append(effective_until)
        sent_since += f" AND wv.created_at < ${len(params)}"
    camp = ""
    if campaign_id is not None:
        params.append(campaign_id)
        camp = f"AND wv.campaign_id = ${len(params)}"

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"""
            WITH cohort AS (
                SELECT DISTINCT contact_id FROM watch_videos wv
                WHERE contact_id IS NOT NULL {sent_since} {camp}
                  -- test-status contacts (e.g. Dylan's own) never count
                  AND contact_id NOT IN (SELECT id FROM contacts WHERE status = 'test')
            ),
            viewed AS (
                SELECT DISTINCT contact_id FROM content_view_events
                WHERE source = 'outreach_video' AND event_type = 'view'
                AND contact_id IN (SELECT contact_id FROM cohort)
            ),
            completed AS (
                SELECT DISTINCT contact_id FROM content_view_events
                WHERE source = 'outreach_video' AND event_type = 'complete'
                AND contact_id IN (SELECT contact_id FROM cohort)
            ),
            -- SMS or Email stage ticks (email_contact_stages) — Email Handoff
            -- prospects are marked on the email channel, not SMS.
            engaged AS (
                SELECT contact_id FROM sms_conversations
                WHERE contact_id IN (SELECT contact_id FROM cohort) AND stage_engaged
                UNION
                SELECT contact_id FROM email_contact_stages
                WHERE contact_id IN (SELECT contact_id FROM cohort) AND stage_engaged
            ),
            interested AS (
                SELECT contact_id FROM sms_conversations
                WHERE contact_id IN (SELECT contact_id FROM cohort) AND stage_interested
                UNION
                SELECT contact_id FROM email_contact_stages
                WHERE contact_id IN (SELECT contact_id FROM cohort) AND stage_interested
            ),
            booked AS (
                SELECT id FROM contacts
                WHERE id IN (SELECT contact_id FROM cohort) AND status = 'appointment-booked'
            )
            SELECT
                (SELECT count(*) FROM cohort) AS sent,
                (SELECT count(*) FROM viewed) AS viewed,
                (SELECT count(*) FROM completed) AS completed,
                (SELECT count(*) FROM engaged) AS engaged,
                (SELECT count(*) FROM interested) AS interested,
                (SELECT count(*) FROM booked) AS booked
            """,
            *params,
        )
    return dict(row)


# HTTP handlers take only the public params; the *_override args stay internal
# (analytics.py's per-campaign view calls the _ functions directly).
@admin_router.get("/content-analytics/vsl")
async def vsl_funnel(days: int = 0, campaign_id: int | None = None, date: str | None = None):
    return await _vsl_funnel(days=days, campaign_id=campaign_id, date=date)


@admin_router.get("/content-analytics/loom-outreach")
async def loom_outreach_funnel(days: int = 0, campaign_id: int | None = None, date: str | None = None):
    return await _loom_outreach_funnel(days=days, campaign_id=campaign_id, date=date)
