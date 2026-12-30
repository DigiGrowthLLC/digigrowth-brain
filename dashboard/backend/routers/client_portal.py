"""
Public, client-facing portal endpoints — no HTTPBasic auth. Every route takes
an unguessable `token` path param that resolves to a client_id via
get_client_from_token(); no endpoint ever accepts client_id directly from the
request, so one client can never address another client's data. Same
"separate unauthenticated router + DB-scoped filter" shape as public_sops.py,
just with a per-request resolved scope instead of a static visibility column.

Stats are intentionally basic for now — real SMS/email totals scoped by
client_id, and an empty Facebook/Meta ads array (see meta_ads.py for the
integration that will eventually populate ad_campaign_stats). Not reusing
analytics.py's _sms_metrics/_email_metrics here: those functions are tuned
for the internal Analytics tab's campaign/stage funnel with a lot of
carefully-commented edge-case handling, and bolting a third scope dimension
onto them risked breaking that. This is a simpler, self-contained rollup
purpose-built for the portal's basic infrastructure pass.
"""
import asyncio
import json
import re
import uuid
from datetime import datetime as _dt, timezone as _tz
from typing import Optional
from zoneinfo import ZoneInfo as _ZoneInfo

import asyncpg
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse

from db import get_pool
from models import (
    OnboardingSectionSave, ONBOARDING_SECTIONS, ActionItemComplete, TagAssign,
    ClientRequestCreate, UploadPresignRequest, UploadRecordCreate, SequenceEnabledSet,
    BookingAlertNameSet,
)
import client_appointment_reminders
import client_services
import client_appointment_sequence
import client_followup_sequence
import client_dialer
import client_sms
import lead_flags
import meta_ads
import patient_intake
import r2_storage
from routers import appointments as appointments_router
from routers import sms as sms_router
from timezone_lookup import US_TIMEZONES

router = APIRouter(prefix="/portal-api")

# Shared "All Time / Month / Week / Today" bucket vocabulary — same string
# values across the period selector (portal_stats) and the inbox time
# filter (portal_inbox_list), mirroring the internal OS's two closest
# equivalents (AnalyticsPanel's numeric-days PeriodToggle and InboxPanel's
# string-bucket `since` filter) but unified into one scheme here since the
# client portal only needs one. "all" means no filter — not a key below.
_PERIOD_INTERVAL = {"today": "1 day", "week": "7 days", "month": "30 days"}


def _decode_response_row(r) -> dict:
    """asyncpg has no JSONB codec registered on this pool (matches the rest
    of the codebase, e.g. sms.py/agents.py — see their json.loads(row[...])
    calls), so a JSONB column comes back as a raw JSON string, not a dict."""
    d = dict(r)
    d["answers"] = json.loads(d["answers"]) if isinstance(d["answers"], str) else d["answers"]
    return d


def _pct(num, denom) -> float:
    if not denom:
        return 0.0
    return round(num / denom * 100, 1)


async def get_client_from_token(token: str) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM clients WHERE portal_token = $1 AND token_revoked_at IS NULL",
            token,
        )
    if not row:
        raise HTTPException(status_code=404, detail="Invalid or revoked portal link")
    return dict(row)


def _require_test_client(client: dict) -> None:
    """Hard gate on every endpoint that touches DigiGrowth's own shared
    Twilio/Gmail credentials (real calling, real SMS/email send) — those
    must never be reachable from a real client's portal, only the one
    client explicitly flagged is_test (see db.py's clients.is_test
    migration). Checked server-side, not just hidden in the frontend,
    since these routes are public/unauthenticated and reachable directly
    by anyone holding a real client's own portal token."""
    if not client.get("is_test"):
        raise HTTPException(status_code=403, detail="Not available for this client")


@router.get("/{token}")
async def portal_home(token: str):
    client = await get_client_from_token(token)
    return {
        "id": client["id"], "name": client["name"], "status": client["status"],
        # The actual person's name at this business (set on the client
        # record — see ClientCreate.contact_name), distinct from `name` (the
        # business/practice name) — used for the portal's "Welcome back,
        # {contact_name}" greeting so it reads as a person, not a company.
        "contact_name": client.get("contact_name"),
        # NULL for every real client until they connect their own Calendly
        # (see db.py's calendly_url migration note) — the portal's booking
        # UI shows "not connected" in place of the iframe when this is null.
        # DigiGrowth Booking (booking_engine.py) replaces it once turned on.
        "calendly_url": await _booking_or_calendly_url(client),
        # New clients answer the intake (services + a few questions) before
        # the rest of the portal shows (client_services.py).
        "intake_pending": client_services.intake_pending(client),
        "services": client_services.effective(client),
        # "ai" (our voice agent makes the first call) or "self" (the clinic calls every new lead within 24h).
        "lead_call_mode": client.get("lead_call_mode") or "ai",
        # Get Started questionnaire sections that don't apply to them.
        "hidden_sections": [k for k, need in client_services.SECTION_SERVICES.items()
                            if not client_services.applies(need, client_services.effective(client))],
    }


@router.get("/{token}/intake")
async def portal_intake_form(token: str):
    client = await get_client_from_token(token)
    chosen = client_services._decode(client.get("services"))
    return {
        "services": client_services.SERVICES,
        "questions": client_services.INTAKE_QUESTIONS,
        "selected": client_services.to_choices(chosen) if isinstance(chosen, list) else [],
        "answers": client_services._decode(client.get("portal_intake")) or {},
        "contact_name": client.get("contact_name"),
        "name": client["name"],
    }


@router.post("/{token}/intake")
async def portal_intake_submit(token: str, body: dict):
    client = await get_client_from_token(token)
    choices = [c["id"] for c in client_services.CHOICES if c["id"] in (body.get("services") or [])]
    if not choices:
        raise HTTPException(status_code=400, detail="Check at least one service")
    services = client_services.expand(choices)
    answers = client_services.clean_answers(services, body.get("answers") or {})
    missing = [q["label"] for q in client_services.INTAKE_QUESTIONS
               if client_services.applies(q["services"], services) and not q.get("optional")
               and not q.get("show_if") and q["key"] not in answers]
    if missing:
        raise HTTPException(status_code=400, detail=f"Please answer: {missing[0]}")
    for q in client_services.INTAKE_QUESTIONS:
        need = q.get("min_chars")
        if need and q["key"] in answers and len(answers[q["key"]]) < need:
            raise HTTPException(status_code=400, detail=f"Please add more detail to: {q['label']} (at least a few sentences)")
    pool = await get_pool()
    async with pool.acquire() as conn:
        first_time = not client.get("intake_completed_at")
        await conn.execute(
            """UPDATE clients SET services = $2::jsonb, portal_intake = $3::jsonb,
                   intake_completed_at = now(), updated_at = now() WHERE id = $1""",
            client["id"], json.dumps(services), json.dumps(answers),
        )
        import self_call
        mode = await self_call.apply_intake_choice(conn, client["id"], answers.get("lead_calls"), "ai_voice" in services)
        import vsl_build  # queues the funnel VSL script draft from their answers (a script for Dylan to read; nothing publishes)
        vsl_draft_queued = await vsl_build.maybe_auto_draft(client["id"])
        # Dylan hears about it on his To-Do list (never a text to him or the client).
        lines = [f"Services: {', '.join(client_services.labels(choices))}"]
        if mode == "self":
            lines.append("They will call every new lead themselves within 24h (AI first call is OFF for them; "
                         "a missed 24h window forfeits the guarantee).")
        if vsl_draft_queued:
            lines.append("Funnel VSL: script draft queued on your PC from their answers. Review it in Marketing Setup, Funnel VSL.")
        by_key = {q["key"]: q["label"] for q in client_services.INTAKE_QUESTIONS}
        for k, v in answers.items():
            lines.append(f"{by_key.get(k, k)} {', '.join(v) if isinstance(v, list) else v}")
        title = f"{client['name']} {'finished' if first_time else 'updated'} their portal intake"
        if not await conn.fetchval("SELECT 1 FROM todos WHERE NOT done AND text = $1", title):
            await conn.execute(
                "INSERT INTO todos (text, description, due_date) VALUES ($1, $2, $3)",
                title, "\n".join(lines) + "\n\nMarketing Setup now shows only the steps for these services.",
                _dt.now(_ZoneInfo("America/New_York")).date(),
            )
    return {"ok": True, "services": services}


# New leads the clinic calls itself (self_call.py): list with 24h deadlines, mark a lead called.
@router.get("/{token}/lead-calls")
async def portal_lead_calls(token: str):
    import self_call
    client = await get_client_from_token(token)
    return await self_call.summary(client["id"])


@router.post("/{token}/lead-calls/{contact_id}/called")
async def portal_lead_called(token: str, contact_id: str, body: dict):
    import self_call
    client = await get_client_from_token(token)
    if not await self_call.mark_called(client["id"], contact_id, body.get("outcome") or ""):
        raise HTTPException(status_code=400, detail="Couldn't record that call")
    return {"ok": True}


# Team access (portal_links.py): the clinic sees who can log in and adds or
# removes teammates itself. The client + main contact emails can't be removed
# here. Removing someone stops new logins; a browser that is already logged
# in keeps the portal token until Dylan resets the portal link.
@router.get("/{token}/team")
async def portal_team(token: str):
    import portal_links
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        s = await portal_links.login_summary(conn, client["id"])
    return {"logins": s["logins"], "domains": s["domains"]}


@router.post("/{token}/team")
async def portal_team_add(token: str, body: dict):
    import portal_links
    client = await get_client_from_token(token)
    email = portal_links.norm_email(body.get("email"))
    if not email:
        raise HTTPException(status_code=400, detail="Enter a valid email address")
    pool = await get_pool()
    async with pool.acquire() as conn:
        await portal_links.add_login(conn, client["id"], email)
        # Their own pending ask (if they tried before being added) is settled.
        req_ids = await conn.fetch(
            "UPDATE client_portal_access_requests SET status = 'allowed', decided_at = now() "
            "WHERE client_id = $1 AND email = $2 AND status = 'pending' RETURNING id", client["id"], email)
        for r in req_ids:
            await conn.execute("DELETE FROM todos WHERE portal_access_request_id = $1", r["id"])
        s = await portal_links.login_summary(conn, client["id"])
    return {"logins": s["logins"], "domains": s["domains"]}


@router.delete("/{token}/team/{email}")
async def portal_team_remove(token: str, email: str):
    import portal_links
    client = await get_client_from_token(token)
    email = portal_links.norm_email(email)
    pool = await get_pool()
    async with pool.acquire() as conn:
        s = await portal_links.login_summary(conn, client["id"])
        if any(l["email"] == email and l["fixed"] for l in s["logins"]):
            raise HTTPException(status_code=400, detail="This is your main login. Ask DigiGrowth to change it.")
        await portal_links.remove_login(conn, client["id"], email)
        s = await portal_links.login_summary(conn, client["id"])
    return {"logins": s["logins"], "domains": s["domains"]}


async def _booking_or_calendly_url(client: dict) -> str | None:
    import booking_engine
    pool = await get_pool()
    async with pool.acquire() as conn:
        slug = await conn.fetchval(
            "SELECT booking_slug FROM booking_settings WHERE client_id = $1 AND enabled", client["id"],
        )
    return booking_engine.booking_page_url(slug) if slug else client.get("calendly_url")


@router.get("/{token}/onboarding")
async def get_onboarding(token: str):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM client_onboarding_responses WHERE client_id = $1", client["id"]
        )
    by_section = {r["section"]: _decode_response_row(r) for r in rows}
    return {
        "sections": ONBOARDING_SECTIONS,
        "responses": by_section,
        "progress": f"{len(by_section)}/{len(ONBOARDING_SECTIONS)}",
    }


@router.put("/{token}/onboarding/{section}")
async def save_onboarding_section(token: str, section: str, body: OnboardingSectionSave):
    if section not in ONBOARDING_SECTIONS:
        raise HTTPException(status_code=400, detail="Unknown onboarding section")
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO client_onboarding_responses (client_id, section, answers, completed_at)
            VALUES ($1, $2, $3, CASE WHEN $4 THEN now() ELSE NULL END)
            ON CONFLICT (client_id, section) DO UPDATE SET
                answers = EXCLUDED.answers,
                completed_at = CASE WHEN $4 THEN now() ELSE client_onboarding_responses.completed_at END,
                updated_at = now()
            RETURNING *
            """,
            client["id"], section, json.dumps(body.answers), body.completed,
        )
        # Ops' "where should calls forward?" answer: a phone number in it
        # becomes the client's call_forward_number, unless DigiGrowth already
        # set one. "Text only" leaves forwarding as it is.
        if section == "ops":
            digits = "".join(c for c in str(body.answers.get("call_handling") or "") if c.isdigit())
            if len(digits) == 11 and digits.startswith("1"):
                digits = digits[1:]
            if len(digits) == 10:
                await conn.execute(
                    """INSERT INTO client_marketing_config (client_id, call_forward_number) VALUES ($1, $2)
                       ON CONFLICT (client_id) DO UPDATE SET call_forward_number = EXCLUDED.call_forward_number,
                           updated_at = now()
                       WHERE coalesce(client_marketing_config.call_forward_number, '') = ''""",
                    client["id"], f"+1{digits}",
                )
    return _decode_response_row(row)


@router.get("/{token}/videos")
async def portal_videos(token: str):
    await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, title, description, embed_url, sort_order, video_r2_key, thumbnail_r2_key "
            "FROM onboarding_videos WHERE active ORDER BY sort_order, id"
        )
    out = []
    for r in rows:
        d = dict(r)
        # Self-hosted (R2) video: point at the redirect route below rather
        # than a signed URL, which would expire (10 min) while the tab sits open.
        base = f"{router.prefix}/{token}/videos/{d['id']}"
        d["video_url"] = f"{base}/file" if d.pop("video_r2_key") else None
        d["thumbnail_url"] = f"{base}/thumbnail" if d.pop("thumbnail_r2_key") else None
        out.append(d)
    return out


@router.get("/{token}/videos/{video_id}/{kind}")
async def portal_video_file(token: str, video_id: int, kind: str):
    """302 to a freshly signed R2 link on every request (the video element's
    range requests included), same pattern as landing_pages' hero image."""
    column = {"file": "video_r2_key", "thumbnail": "thumbnail_r2_key"}.get(kind)
    if not column:
        raise HTTPException(404, "Not found")
    await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        key = await conn.fetchval(f"SELECT {column} FROM onboarding_videos WHERE id = $1 AND active", video_id)
    if not key:
        raise HTTPException(404, "Not found")
    return RedirectResponse(r2_storage.presign_get(key), status_code=302)


@router.get("/{token}/websites")
async def portal_websites(token: str):
    """Websites/funnels built for this client (admin-managed via
    clients.py's client_websites CRUD) — stats come from
    content_view_events (source='client_website', content_key=website id
    as text), the same tracking pipeline the VSL/outreach-video funnels
    already use, populated by a beacon snippet baked into each generated
    page (see design-agent's funnel-building skill)."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM client_websites WHERE client_id = $1 ORDER BY sort_order, id", client["id"]
        )
        import funnel_urls
        own = await funnel_urls.own_funnel_domain(conn, client["id"])
        out = []
        for r in rows:
            d = dict(r)
            d["url"] = funnel_urls.on_own_domain(d.get("url"), own)
            stats = await conn.fetchrow(
                """
                SELECT
                    COALESCE(SUM((event_type = 'view')::int), 0) AS views,
                    COALESCE(SUM((event_type = 'view' AND from_meta)::int), 0) AS views_from_meta,
                    COALESCE(SUM((event_type = 'conversion')::int), 0) AS conversions,
                    COALESCE(SUM((event_type = 'conversion' AND from_meta)::int), 0) AS conversions_from_meta
                FROM content_view_events
                WHERE source = 'client_website' AND content_key = $1
                """,
                str(d["id"]),
            )
            d["views"] = stats["views"]
            d["views_from_meta"] = stats["views_from_meta"]
            d["conversions"] = stats["conversions"]
            d["conversions_from_meta"] = stats["conversions_from_meta"]
            d["conversion_rate"] = round(stats["conversions"] / stats["views"] * 100, 1) if stats["views"] else 0.0
            out.append(d)
    return out


@router.put("/{token}/websites/{website_id}/stats")
async def portal_set_website_stats(token: str, website_id: int, body: dict):
    """Manual override for a website's view/consultation-request counts —
    same shape as clients.py's admin-side set_client_website_stats(), just
    reachable from inside the portal itself (mirrors the Meta Ads Sync Now
    button above). Gated to the one is_test client for the same reason:
    this rewrites real tracked data, not something a real client should be
    able to do to their own numbers."""
    client = await get_client_from_token(token)
    _require_test_client(client)
    views = int(body.get("views", 0))
    conversions = int(body.get("conversions", 0))
    if views < 0 or conversions < 0:
        raise HTTPException(400, "views and conversions must be >= 0")

    pool = await get_pool()
    async with pool.acquire() as conn:
        site = await conn.fetchrow(
            "SELECT id FROM client_websites WHERE id = $1 AND client_id = $2", website_id, client["id"],
        )
        if not site:
            raise HTTPException(404, "Website not found")
        async with conn.transaction():
            await conn.execute(
                "DELETE FROM content_view_events WHERE source = 'client_website' AND content_key = $1",
                str(website_id),
            )
            if views:
                await conn.execute(
                    "INSERT INTO content_view_events (source, content_key, event_type) "
                    "SELECT 'client_website', $1, 'view' FROM generate_series(1, $2)",
                    str(website_id), views,
                )
            if conversions:
                await conn.execute(
                    "INSERT INTO content_view_events (source, content_key, event_type) "
                    "SELECT 'client_website', $1, 'conversion' FROM generate_series(1, $2)",
                    str(website_id), conversions,
                )
    return {"ok": True, "views": views, "conversions": conversions}


@router.get("/{token}/action-items")
async def portal_action_items(token: str):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT ai.id, ai.title, ai.description, ai.link_tab, ai.link_url, ai.sort_order, ai.services,
                   c.completed_at
            FROM onboarding_action_items ai
            LEFT JOIN client_action_item_completions c
                ON c.action_item_id = ai.id AND c.client_id = $1
            WHERE ai.active
            ORDER BY ai.sort_order, ai.id
            """,
            client["id"],
        )
        stripe = await conn.fetchrow(
            """SELECT s.stripe_charges_enabled,
                      EXISTS (SELECT 1 FROM booking_event_types e WHERE e.client_id = s.client_id
                              AND e.active AND e.price_cents > 0) AS has_paid
               FROM booking_settings s WHERE s.client_id = $1""",
            client["id"],
        )
    out = []
    have = client_services.effective(client)
    for r in rows:
        d = dict(r)
        if not client_services.applies(d.pop("services"), have):
            continue
        if d["title"] == STRIPE_ITEM_TITLE:
            # Only clinics with a paid visit need Stripe; it ticks itself
            # once Stripe says they can take payments.
            if not (stripe and stripe["has_paid"]):
                continue
            import booking_engine as be
            if not await be.stripe_usable_for(client["id"]):
                d["completed_at"] = None  # a sandbox account (or a hand tick) isn't "connected"
            elif stripe["stripe_charges_enabled"] and not d["completed_at"]:
                d["completed_at"] = _dt.now(_tz.utc)
        # "{portal_api}" in a link becomes this client's own portal API path
        # (per-client actions like Connect Stripe).
        if d.get("link_url") and "{portal_api}" in d["link_url"]:
            d["link_url"] = d["link_url"].replace("{portal_api}", f"/portal-api/{token}")
        out.append(d)
    return out


STRIPE_ITEM_TITLE = "Connect Stripe to Get Paid"


@router.get("/{token}/stripe/connect", include_in_schema=False)
async def portal_stripe_connect(token: str):
    """The clinic's Connect Stripe button: a fresh Stripe onboarding link
    every click (Stripe's links are single-use and expire in minutes), for
    their own Standard account. Payouts go to their bank; DigiGrowth takes
    no cut (booking_engine.py)."""
    import booking_engine as be
    from fastapi.responses import HTMLResponse, RedirectResponse
    client = await get_client_from_token(token)
    base = be.public_base()
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            has = await conn.fetchval("SELECT 1 FROM booking_settings WHERE client_id = $1", client["id"])
            if not has:
                raise be.BookingError("Your booking page isn't set up yet. DigiGrowth will let you know when it's ready.")
        url = await be.stripe_onboarding_link(
            client["id"], return_url=f"{base}/portal-api/{token}/stripe/return",
            refresh_url=f"{base}/portal-api/{token}/stripe/connect",
        )
    except be.BookingError as e:
        return HTMLResponse(
            "<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<body style='font-family:system-ui;max-width:520px;margin:80px auto;padding:0 20px'>"
            f"<h2>Stripe isn't ready to connect yet</h2><p>{str(e)}</p><p>Text or email DigiGrowth and we'll sort it out.</p>",
            status_code=400,
        )
    return RedirectResponse(url, status_code=302)


@router.get("/{token}/stripe/return", include_in_schema=False)
async def portal_stripe_return(token: str):
    """Back from Stripe: check the account and send them to their portal."""
    import booking_engine as be
    from fastapi.responses import RedirectResponse
    client = await get_client_from_token(token)
    try:
        await be.stripe_refresh_status(client["id"])
    except Exception as e:
        print(f"[portal] stripe status refresh failed for client {client['id']}: {e}")
    import portal_links
    pool = await get_pool()
    async with pool.acquire() as conn:
        link = await portal_links.link_for_client(conn, client["id"])
    return RedirectResponse(link, status_code=302)


@router.put("/{token}/action-items/{item_id}")
async def portal_set_action_item_complete(token: str, item_id: int, body: ActionItemComplete):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        item = await conn.fetchrow("SELECT id FROM onboarding_action_items WHERE id = $1", item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Action item not found")
        if body.completed:
            row = await conn.fetchrow(
                """
                INSERT INTO client_action_item_completions (client_id, action_item_id)
                VALUES ($1, $2)
                ON CONFLICT (client_id, action_item_id) DO UPDATE SET completed_at = client_action_item_completions.completed_at
                RETURNING completed_at
                """,
                client["id"], item_id,
            )
            completed_at = row["completed_at"]
        else:
            await conn.execute(
                "DELETE FROM client_action_item_completions WHERE client_id = $1 AND action_item_id = $2",
                client["id"], item_id,
            )
            completed_at = None
    return {"id": item_id, "completed_at": completed_at}


@router.get("/{token}/todo")
async def portal_todo(token: str):
    """The agency's own launch-readiness checklist (separate from
    /action-items above, which is the onboarding steps the CLIENT completes)
    — read-only here since DigiGrowth staff check these off from the admin
    Clients panel, not the client. The client's portal just watches
    progress toward launch."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT li.id, li.title, li.description, li.phase, li.sort_order, li.services, s.completed_at
            FROM launch_checklist_items li
            LEFT JOIN client_launch_checklist_status s
                ON s.item_id = li.id AND s.client_id = $1
            WHERE li.active
            ORDER BY li.phase, li.sort_order, li.id
            """,
            client["id"],
        )
    have = client_services.effective(client)
    out = []
    for r in rows:
        d = dict(r)
        if client_services.applies(d.pop("services"), have):
            out.append(d)
    return out


@router.post("/{token}/lead-quality/{appointment_id}")
async def portal_rate_patient(token: str, appointment_id: int, body: dict):
    import csm_extras
    client = await get_client_from_token(token)
    try:
        ok = await csm_extras.rate_patient(client["id"], appointment_id, body.get("rating"), body.get("note") or "")
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not ok:
        raise HTTPException(404, "Appointment not found")
    return {"ok": True}


# ---------------- Google review campaign (review_campaign.py) ----------------

@router.post("/{token}/review-request/{appointment_id}")
async def portal_save_review_request(token: str, appointment_id: int, body: dict):
    """Outcome card: visits + plan-of-care length, and whether to schedule
    the Google review text for when the plan ends."""
    import review_campaign
    client = await get_client_from_token(token)
    try:
        row = await review_campaign.save_request(client["id"], appointment_id, body or {})
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not row:
        raise HTTPException(404, "Appointment not found")
    return row


@router.get("/{token}/review-campaign")
async def portal_review_campaign(token: str):
    """Your Messaging tab: on/off, reminder on/off, review link, the two
    texts (filled for an example patient) and who's lined up."""
    import review_campaign as rc
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        s = await rc.settings(conn, client["id"])
    link = s["link"] or "[your Google review link]"
    s["messages"] = [
        {"key": "ask", "title": "Review request", "timing": "The day their plan of care ends",
         "body": rc.fill(rc.MESSAGES["ask"], "Sarah", client["name"], link)},
        {"key": "reminder", "title": "Reminder", "timing": f"{rc.REMINDER_DAYS} days later",
         "body": rc.fill(rc.MESSAGES["reminder"], "Sarah", client["name"], link), "enabled": s["reminder_enabled"]},
    ]
    s["patients"] = await rc.listing(client["id"])
    return s


@router.put("/{token}/review-campaign")
async def portal_update_review_campaign(token: str, body: dict):
    client = await get_client_from_token(token)
    sets, params = [], [client["id"]]
    for key, col in (("enabled", "review_campaign_enabled"), ("reminder_enabled", "review_reminder_enabled")):
        if key in body:
            params.append(bool(body[key])); sets.append(f"{col} = ${len(params)}")
    if "custom_link" in body:
        link = (body["custom_link"] or "").strip()
        if link and not link.lower().startswith(("http://", "https://")):
            raise HTTPException(400, "The review link should start with https://")
        params.append(link or None); sets.append(f"review_link = ${len(params)}")
    if sets:
        pool = await get_pool()
        async with pool.acquire() as conn:
            r = await conn.execute(f"UPDATE client_marketing_config SET {', '.join(sets)} WHERE client_id = $1", *params)
            if r == "UPDATE 0":
                await conn.execute("INSERT INTO client_marketing_config (client_id) VALUES ($1) ON CONFLICT DO NOTHING",
                                   client["id"])
                await conn.execute(f"UPDATE client_marketing_config SET {', '.join(sets)} WHERE client_id = $1", *params)
    return await portal_review_campaign(token)


@router.post("/{token}/review-requests/{request_id}/cancel")
async def portal_cancel_review_request(token: str, request_id: int):
    import review_campaign
    client = await get_client_from_token(token)
    if not await review_campaign.cancel(client["id"], request_id):
        raise HTTPException(404, "Nothing scheduled to cancel")
    return {"ok": True}


@router.get("/{token}/reports")
async def portal_reports(token: str):
    """This client's campaign reports (weekly + final) from the AI client
    success manager (client_success.py), newest first, sent ones only."""
    import client_success
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT kind, week_number, period_start, period_end, slug, analysis->>'headline' AS headline, created_at "
            "FROM client_reports WHERE client_id = $1 AND sent_at IS NOT NULL ORDER BY created_at DESC LIMIT 30",
            client["id"],
        )
    return [{**dict(r), "url": client_success.report_url(r["slug"])} for r in rows]


@router.get("/{token}/sequences")
async def portal_sequences(token: str):
    """This client's sequence copy (edited by DigiGrowth staff from the
    Clients admin panel) with each message's on/off state — the client can
    switch a message or a whole sequence off below; copy stays read-only."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, sequence_key, step_order, label, channel, subject, body, enabled "
            "FROM client_sequence_steps WHERE client_id = $1 AND channel = 'sms' "
            "ORDER BY sequence_key, CASE WHEN step_order = 20 THEN -1 ELSE step_order END, id",
            client["id"],
        )
    return [dict(r) for r in rows]


@router.get("/{token}/reactivation-messages")
async def portal_reactivation_messages(token: str):
    """The database reactivation texts for the Your Messaging tab, read-only:
    each playbook this client runs (or the two every client gets: check-in
    and last call), its texts filled in for an example patient, and when
    each goes out. The AI personalizes every real text from the lead's file."""
    import client_reactivation as cr

    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        campaigns = await conn.fetch(
            "SELECT * FROM reactivation_campaigns WHERE client_id = $1 ORDER BY id", client["id"])
        by_playbook: dict[str, dict] = {}
        for c in campaigns:
            by_playbook.setdefault(cr.playbook_of(dict(c)), dict(c))
        for pb in ("checkin", "last_call"):
            if pb not in by_playbook:
                by_playbook[pb] = {"playbook": pb, "touches": cr.PLAYBOOKS[pb]["touches"], "ends_on": None}
        sections = []
        for pb in ("checkin", "social", "last_call"):
            c = by_playbook.get(pb)
            if not c:
                continue
            ctx = await cr._campaign_context(conn, {**c, "client_id": client["id"], "client_name": client["name"]})
            sample = {"owner": "Sarah", "tags": ["Shoulder"]}
            touches = cr.touches_of(c)
            messages = []
            for i, t in enumerate(touches):
                gap = int(t.get("day") or 0) - (int(touches[i - 1].get("day") or 0) if i else 0)
                if i == 0:
                    timing = {"checkin": "When your ads go live", "last_call": "When your ad budget is spent",
                              "social": "First message"}[pb]
                else:
                    later = "24 hours later" if gap == 1 else f"{gap} days later"
                    timing = f"{later}, if no reply" + (": a call first, this text if no answer" if t.get("call") else "")
                messages.append({"title": f"Text {i + 1}", "timing": timing, "body": cr.fill(t["body"], sample, ctx)})
            if pb == "last_call":
                messages += [
                    {"title": "Every 30 days", "timing": "Same offer, until they book",
                     "body": cr.fill(cr.OFFER_UPDATE_TOUCHES["same"], sample, ctx)},
                    # The example's "new" offer is a placeholder: the one they missed is the current one.
                    {"title": "Every 30 days", "timing": "New offer, until they book",
                     "body": cr.fill(cr.OFFER_UPDATE_TOUCHES["new"], {**sample, "offer_sent": ctx.get("offer")},
                                     {**ctx, "offer": "X offer"})},
                ]
            if pb == "checkin":
                messages.append({
                    "title": "Every 90 days", "timing": "Until they book",
                    "body": "A fresh check-in that picks up from your last conversation with them (\"How's that "
                            "shoulder been since we last talked?\"). Stops if they book, say no, or ask us to stop.",
                })
            summary = {
                "checkin": f"Your past patients and old inquiries, texted from you{' (' + ctx['sender'] + ')' if ctx.get('sender') else ''} "
                           "as a friendly check-in. Only offers a visit if something's bothering them. Texts only, never calls.",
                "social": "People who messaged you on Instagram or Facebook and went quiet. Same relaxed check-in.",
                "last_call": "Ad leads who never came in (never booked, canceled or no-showed): a heads-up when "
                             "the promotion wraps up, then an update on your current offer every 30 days until they book.",
            }[pb]
            sections.append({
                "playbook": pb, "title": "Database Reactivation: " + cr.PLAYBOOKS[pb]["label"],
                "summary": summary, "messages": messages,
            })
    return {"sections": sections, "example": "Shown for an example patient, Sarah, with a shoulder issue. Each real "
                                             "text is personalized from that person's file."}


@router.get("/{token}/reactivation-queue")
async def portal_reactivation_queue(token: str):
    """Who's lined up for a reactivation text or call and when (the same
    queue DigiGrowth sees), read-only for the client."""
    import client_reactivation as cr

    client = await get_client_from_token(token)
    items = await cr.queue(client["id"])
    keep = ("kind", "playbook", "contact_id", "name", "phone", "what", "campaign", "due", "when_label", "estimated", "paused")
    return {"paused": cr.REACTIVATION_PAUSED, "items": [{k: i.get(k) for k in keep} for i in items]}


@router.put("/{token}/sequence-steps/{step_id}/enabled")
async def portal_set_step_enabled(token: str, step_id: int, body: SequenceEnabledSet):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE client_sequence_steps SET enabled = $3, updated_at = now() "
            "WHERE id = $1 AND client_id = $2 RETURNING id, enabled",
            step_id, client["id"], body.enabled,
        )
    if not row:
        raise HTTPException(status_code=404, detail="Message not found")
    return dict(row)


@router.put("/{token}/sequence-keys/{sequence_key}/enabled")
async def portal_set_sequence_enabled(token: str, sequence_key: str, body: SequenceEnabledSet):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE client_sequence_steps SET enabled = $3, updated_at = now() "
            "WHERE client_id = $1 AND sequence_key = $2",
            client["id"], sequence_key, body.enabled,
        )
    if result == "UPDATE 0":
        raise HTTPException(status_code=404, detail="Sequence not found")
    return {"ok": True, "enabled": body.enabled}


@router.get("/{token}/booking-alert")
async def portal_booking_alert(token: str):
    """The "you just got a booking" text this client gets on every new
    appointment (client_booking_notification.py), with its on/off state.
    Copy is shared across clients (Outreach Templates), so it's shown with
    the client's own first name and placeholders for the lead and time."""
    import client_booking_notification
    client = await get_client_from_token(token)
    template = (await client_booking_notification._get_templates())["client_booking_notification_sms"]
    name = client_booking_notification.alert_first_name(client)
    body = client_booking_notification._fill(template, name, "[patient name]", "[time and date]")
    return {"enabled": bool(client.get("booking_notification_enabled")), "body": body,
            "name": name, "phone": client.get("phone") or ""}


@router.put("/{token}/booking-alert/name")
async def portal_set_booking_alert_name(token: str, body: BookingAlertNameSet):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE clients SET booking_notification_name = $2 WHERE id = $1",
            client["id"], body.name.strip() or None,
        )
    return await portal_booking_alert(token)


@router.put("/{token}/booking-alert/enabled")
async def portal_set_booking_alert(token: str, body: SequenceEnabledSet):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE clients SET booking_notification_enabled = $2 WHERE id = $1",
            client["id"], body.enabled,
        )
    return {"ok": True, "enabled": body.enabled}


# ---------------- Client requests ("something I want fixed/done") ----------------

@router.get("/{token}/requests")
async def portal_list_requests(token: str):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM client_requests WHERE client_id = $1 ORDER BY created_at DESC",
            client["id"],
        )
    return [dict(r) for r in rows]


@router.post("/{token}/requests")
async def portal_create_request(token: str, body: ClientRequestCreate):
    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message required")
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO client_requests (client_id, message) VALUES ($1, $2) RETURNING *",
            client["id"], message,
        )
    return dict(row)


# ---------------- Client uploads (files -> Cloudflare R2, metadata only here) ----------------
#
# The browser uploads the file bytes directly to R2 using a presigned URL
# from /uploads/presign below — this backend never sees the file content,
# only the metadata recorded by the follow-up POST /uploads call once the
# direct-to-R2 upload succeeds. Keeps client-uploaded photos/documents
# completely off Railway's own storage, however much volume there is.

@router.get("/{token}/uploads")
async def portal_list_uploads(token: str):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, file_name, file_type, file_size, notes, uploaded_at "
            "FROM client_uploads WHERE client_id = $1 ORDER BY uploaded_at DESC",
            client["id"],
        )
    return [dict(r) for r in rows]


@router.get("/{token}/uploads/status")
async def portal_upload_storage_status(token: str):
    """Lets the Upload tab show a friendly "not connected yet" state
    instead of a broken upload button when Cloudflare R2 hasn't been set
    up yet (see r2_storage.py's module docstring)."""
    await get_client_from_token(token)
    return {"configured": r2_storage.is_configured()}


@router.post("/{token}/uploads/presign")
async def portal_presign_upload(token: str, body: UploadPresignRequest):
    client = await get_client_from_token(token)
    if not r2_storage.is_configured():
        raise HTTPException(status_code=503, detail="File storage isn't connected yet — check back soon.")
    file_name = body.file_name.strip()
    if not file_name:
        raise HTTPException(status_code=400, detail="file_name required")
    key = r2_storage.make_key(client["id"], file_name)
    url = r2_storage.presign_put(key, body.file_type or "application/octet-stream")
    return {"upload_url": url, "r2_key": key}


@router.post("/{token}/uploads")
async def portal_record_upload(token: str, body: UploadRecordCreate):
    """Called once the browser's direct-to-R2 PUT (using the presigned URL
    from /uploads/presign above) has succeeded, to record the file's
    metadata. r2_key must be one this token's own presign call issued —
    scoped by prefix (clients/{client_id}/...) so one client can never
    record metadata pointing at another client's key."""
    client = await get_client_from_token(token)
    if not body.r2_key.startswith(f"clients/{client['id']}/"):
        raise HTTPException(status_code=403, detail="Invalid upload key")
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO client_uploads (client_id, file_name, file_type, file_size, r2_key, notes) "
            "VALUES ($1, $2, $3, $4, $5, $6) RETURNING id, file_name, file_type, file_size, notes, uploaded_at",
            client["id"], body.file_name.strip(), body.file_type, body.file_size, body.r2_key,
            (body.notes or "").strip() or None,
        )
    return dict(row)


@router.get("/{token}/stats")
async def portal_stats(token: str, period: str = "all"):
    """period: "all" (default) | "today" | "week" | "month" — same bucket
    vocabulary as portal_inbox_list's `since` param. Scopes sms/email
    sent+replies to messages sent in that window, and leads to contacts
    created in that window. Appointments are real (all-time, not scoped to
    `period`) for every client, computed live from appointment_reminders.
    outcome_show/outcome_close — read-only, so unlike portal_appointments()
    below this isn't gated to the is_test client."""
    if period != "all" and period not in _PERIOD_INTERVAL:
        raise HTTPException(status_code=400, detail="period must be 'all', 'today', 'week', or 'month'")
    interval = _PERIOD_INTERVAL.get(period)
    sms_since_clause   = f"AND sm.sent_at >= now() - interval '{interval}'" if interval else ""
    leads_since_clause = f"AND created_at >= now() - interval '{interval}'" if interval else ""

    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        # Scoped via contacts.client_id (joined through contact_id), not
        # sms_conversations.client_id/email_conversations.client_id directly
        # — those two columns exist but nothing actually stamps them today;
        # the real, populated link is contacts.client_id, set by the admin
        # "link contact to client" action. Same fix applied to the inbox
        # list/thread endpoints below after this was caught live: a real
        # linked contact's SMS/email history was invisible in stats/inbox
        # list despite being reachable directly via the thread endpoint,
        # which already scoped correctly through contacts.
        #
        # `AND NOT c.is_client_anchor` everywhere below: the anchor contact
        # is Dylan's own internal sales-pipeline contact for this business
        # (the prospect who became this client) — its SMS/email history is
        # DigiGrowth's own cold-outreach conversation with them, not the
        # client's own patient-facing activity. Without this exclusion a
        # client's portal showed Dylan's personal outreach thread with them
        # back as if it were their own channel activity — confirmed live on
        # Brandon Crosdale's portal (11 sent/19 replies that were entirely
        # Dylan <-> Brandon's sales conversation, not anything Brandon's own
        # business had done). See clients.py's _linked_contact_summary for
        # the same anchor-vs-lead distinction on the admin side.
        sms_row = await conn.fetchrow(
            f"""
            SELECT
                COUNT(DISTINCT sc.id) AS conversations,
                COALESCE(SUM((sm.direction = 'outbound')::int), 0) AS sent,
                COALESCE(SUM((sm.direction = 'inbound')::int), 0) AS replies
            FROM sms_conversations sc
            JOIN contacts c ON c.id = sc.contact_id
            LEFT JOIN sms_messages sm ON sm.contact_id = sc.contact_id {sms_since_clause}
            WHERE c.client_id = $1 AND NOT c.is_client_anchor
            """,
            client["id"],
        )
        ad_rows = await conn.fetch(
            "SELECT * FROM ad_campaign_stats WHERE client_id = $1 AND platform = 'meta' "
            "ORDER BY stat_date DESC LIMIT 30",
            client["id"],
        )
        # This client's OWN provisioned Twilio number
        # (client_marketing.py/client_sms.py) — deliberately
        # a separate rollup from sms_row above, which is
        # DigiGrowth's own outreach system's table. Never merged into the
        # same counters so "sent" here can never be confused with DigiGrowth
        # cold-outreach volume.
        campaign_sms_row = await conn.fetchrow(
            f"""
            SELECT
                COALESCE(SUM((direction = 'outbound')::int), 0) AS sent,
                COALESCE(SUM((direction = 'inbound')::int), 0) AS received,
                COUNT(DISTINCT CASE WHEN direction = 'inbound' THEN from_number ELSE to_number END) AS conversations
            FROM client_sms_messages
            WHERE client_id = $1 {sms_since_clause.replace('sm.sent_at', 'created_at')}
            """,
            client["id"],
        )
        # Per Dylan's explicit call (2026-09-14): every outreach figure caps
        # at 1 per prospect — "SMS Sent" means how many distinct leads got at
        # least one SMS, not a raw message count, and same for replies/the
        # totals. Gathers every (contact, channel, direction) touch from
        # BOTH systems (DigiGrowth's own agency-outreach tables and the
        # client's own Twilio activity) into one set, then counts
        # distinct contacts per bucket — this is also what "Active
        # Conversations" (any activity, either direction/channel) reduces to.
        sms_client_since = sms_since_clause.replace("sm.sent_at", "csm.created_at")
        outreach_row = await conn.fetchrow(
            f"""
            WITH csm AS ({_client_sms_counterparty_sql('$1')}),
            activity AS (
                SELECT c.id AS contact_id, 'sms' AS channel, sm.direction AS direction
                FROM sms_conversations sc
                JOIN contacts c ON c.id = sc.contact_id
                JOIN sms_messages sm ON sm.contact_id = sc.contact_id
                WHERE c.client_id = $1 AND NOT c.is_client_anchor {sms_since_clause}
                UNION ALL
                SELECT c.id, 'sms', csm.direction
                FROM contacts c
                JOIN csm ON {sms_router._phone_match('csm.counterparty', 'c.phone')}
                WHERE c.client_id = $1 AND NOT c.is_client_anchor
                    AND c.phone IS NOT NULL AND trim(c.phone) != '' {sms_client_since}
            )
            SELECT
                COUNT(DISTINCT CASE WHEN channel = 'sms' AND direction = 'outbound' THEN contact_id END) AS sms_sent,
                COUNT(DISTINCT CASE WHEN channel = 'sms' AND direction = 'inbound' THEN contact_id END) AS sms_replies,
                COUNT(DISTINCT CASE WHEN direction = 'outbound' THEN contact_id END) AS total_sent,
                COUNT(DISTINCT CASE WHEN direction = 'inbound' THEN contact_id END) AS total_replies,
                COUNT(DISTINCT contact_id) AS active_conversations
            FROM activity
            """,
            client["id"],
        )
        active_conversations = outreach_row["active_conversations"]
        leads_total = await conn.fetchval(
            f"SELECT count(*) FROM contacts WHERE client_id = $1 AND NOT is_client_anchor {leads_since_clause}",
            client["id"],
        )
        # appointment_reminders rows for this client's OWN LEADS (never the
        # anchor contact — see portal_appointments()'s docstring below for
        # why that's not a lead in their portal at all), excluding canceled
        # appointments from every count below — a canceled appointment never
        # happened, so it shouldn't count toward "total" or any outcome.
        #
        # Computed live for every client, not just is_test — this is a
        # read-only rollup of whatever DigiGrowth staff have already booked/
        # dispositioned internally for this client's leads (routers/
        # appointments.py, never gated), so it's real data regardless of
        # whether the client can self-book/self-disposition yet. The
        # The self-service WRITE endpoints below (portal_appointments(),
        # portal_book_appointment(), portal_update_appointment_outcome(),
        # portal_cancel_appointment()) are open to every real client too as
        # of 2026-09-14 — see the module note above portal_appointments().
        appt_row = await conn.fetchrow(
            """
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM((ar.status = 'scheduled' AND ar.appointment_at > now())::int), 0) AS upcoming,
                COALESCE(SUM((ar.outcome_show = 'show')::int), 0) AS shows,
                COALESCE(SUM((ar.outcome_show = 'no_show')::int), 0) AS no_shows,
                COALESCE(SUM((ar.outcome_close = 'closed')::int), 0) AS closed,
                COALESCE(SUM((ar.outcome_close = 'not_closed')::int), 0) AS not_closed
            FROM appointment_reminders ar
            JOIN contacts c ON c.id = ar.contact_id
            WHERE c.client_id = $1 AND NOT c.is_client_anchor AND ar.status != 'canceled'
            """,
            client["id"],
        )
    if appt_row:
        shows, no_shows = appt_row["shows"], appt_row["no_shows"]
        closed, not_closed = appt_row["closed"], appt_row["not_closed"]
        appointments_out = {
            "total": appt_row["total"], "upcoming": appt_row["upcoming"],
            "shows": shows, "no_shows": no_shows,
            "show_rate": _pct(shows, shows + no_shows),
            "closed": closed, "not_closed": not_closed,
            # Divides by shows, not total appointments — matches
            # analytics.py's /analytics/sales close_rate convention (a deal
            # can only close among people who actually showed up).
            "close_rate": _pct(closed, shows),
        }
    else:
        appointments_out = {
            "total": 0, "upcoming": 0, "shows": 0, "no_shows": 0,
            "show_rate": 0.0, "closed": 0, "not_closed": 0, "close_rate": 0.0,
        }
    return {
        "sms": dict(sms_row),
        "campaign_sms": dict(campaign_sms_row),
        "ads": {
            "platform": "meta",
            # Not consumed by the frontend (it derives connected-ness from
            # whether `days` is non-empty) — kept as an honest reflection of
            # that same check for anyone inspecting the API directly. Used to
            # be hardcoded "coming_soon" even once meta_ads.py had real rows.
            "status": "connected" if ad_rows else "coming_soon",
            "days": [dict(r) for r in ad_rows],
        },
        "leads": {"total": leads_total},
        "appointments": appointments_out,
        "active_conversations": active_conversations,
        # Every figure here is a distinct-prospect count (capped at 1 per
        # lead), not a raw message count — see the `activity` CTE above.
        "outreach": {
            "sms_sent": outreach_row["sms_sent"],
            "sms_replies": outreach_row["sms_replies"],
            "total_sent": outreach_row["total_sent"],
            "total_replies": outreach_row["total_replies"],
        },
    }


@router.get("/{token}/funnel")
async def portal_funnel(token: str, period: str = "month"):
    """Analytics tab: impressions → clicks → funnel → booking → show →
    patient, with step conversion/drop-off and cost KPIs (client_funnel.py)."""
    import client_funnel
    client = await get_client_from_token(token)
    try:
        return await client_funnel.build_funnel(client["id"], period)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{token}/sync-meta-ads")
async def portal_sync_meta_ads(token: str):
    """Manual trigger for the Analytics tab's Paid Acquisition section, so
    whoever's looking at the portal (currently just Dylan, via the one
    is_test client — see _require_test_client) can pull ad_campaign_stats
    immediately instead of waiting on the daily cron, same idea as
    routers/client_marketing.py's admin-side .../sync-meta-ads but reachable
    from inside the portal itself. Gated to the test client because this
    hits Meta's live Graph API and surfaces its raw error text — not
    something a real client should be able to trigger or see."""
    client = await get_client_from_token(token)
    _require_test_client(client)
    try:
        days_synced = await meta_ads.sync_one_client_now(client["id"])
    except Exception as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "days_synced": days_synced}


# ---------------- Campaign SMS (the client's OWN Twilio number — client_sms.py)
# Read-only raw log, newest first, so the portal can show "who's texted in"
# at a glance. The per-lead, reply-capable view is the Inbox below.

@router.get("/{token}/campaign-sms")
async def portal_campaign_sms(token: str):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT * FROM client_sms_messages
            WHERE client_id = $1
            ORDER BY created_at DESC
            LIMIT 200
            """,
            client["id"],
        )
    return [dict(r) for r in rows]



# ---------------- Appointments ----------------
#
# appointment_reminders originally held ONLY DigiGrowth's own sales-pipeline
# meetings (the discovery call before a business signed) — every row was a
# meeting between Dylan and the anchor contact, not a new-patient
# appointment the client's own campaign generated for them. Surfacing that
# table to a REAL client read as "Dylan's own appointment with himself" on
# their portal — confirmed live on Brandon Crosdale's portal.
#
# Since portal_book_appointment() below now lets a client book an
# appointment for one of their OWN LEADS (never the anchor contact — that's
# not a lead in their portal at all, it's DigiGrowth's own sales contact),
# appointment_reminders can hold real client-facing data now, scoped by
# `AND NOT c.is_client_anchor` everywhere below. contacts.client_id is also
# set in bulk by clients.py's link-all-unassigned admin action (built to
# give the test client's portal sample data), which is exactly why the
# anchor still has to be excluded — that action swept the anchor's own old
# test bookings in under this client's id too.
#
# Opened up for real clients 2026-09-14 (Dylan's explicit call, superseding
# the 2026-09-01 is_test-only restriction noted above) — the dialer/calling
# endpoints below stay is_test-gated (they route through DigiGrowth's own
# shared Twilio account, not a client's own), but booking/outcome/cancel
# never touch shared credentials and are safe to open for every real client.

@router.get("/{token}/appointments")
async def portal_appointments(token: str, status: str = "scheduled"):
    client = await get_client_from_token(token)
    conditions = ["c.client_id = $1", "NOT c.is_client_anchor"]
    params = [client["id"]]
    if status != "all":
        params.append(status)
        conditions.append(f"ar.status = ${len(params)}")
    where = f"WHERE {' AND '.join(conditions)}"

    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT ar.*, c.owner, c.notes, q.rating AS fit_rating, q.note AS fit_note,
                   rr.visits AS care_visits, rr.plan_length AS care_plan_length, rr.plan_unit AS care_plan_unit,
                   rr.visits_per_week AS care_visits_per_week, rr.payment_type AS care_payment_type,
                   rr.visit_rate::float AS care_visit_rate, rr.package_price::float AS care_package_price,
                   rr.plan_value::float AS care_plan_value, rr.not_started_reason AS care_not_started_reason,
                   rr.status AS review_status, rr.send_on AS review_send_on, rr.sent_at AS review_sent_at,
                   COALESCE(cmc.review_campaign_enabled, true) AS review_campaign_on
            FROM appointment_reminders ar
            JOIN contacts c ON c.id = ar.contact_id
            LEFT JOIN lead_quality_ratings q ON q.appointment_id = ar.id
            LEFT JOIN client_review_requests rr ON rr.appointment_id = ar.id
            LEFT JOIN client_marketing_config cmc ON cmc.client_id = c.client_id
            {where}
            ORDER BY ar.appointment_at ASC
            """,
            *params,
        )
    return [dict(r) for r in rows]


@router.get("/{token}/appointments/timezones")
async def portal_appointment_timezones(token: str):
    """Static list for the portal booking form's timezone dropdown — same
    US_TIMEZONES the internal OS's BookingForm.jsx uses. Not sensitive data,
    so no is_test gate; harmless for any client's portal to fetch."""
    await get_client_from_token(token)
    return US_TIMEZONES


@router.post("/{token}/leads/{contact_id}/book")
async def portal_book_appointment(token: str, contact_id: str, body: dict):
    """Client-facing appointment booking for one of the client's OWN LEADS
    (never the anchor contact — see module note above). Reuses
    routers/appointments.py's create_appointment() so the reminder
    pipeline (24h/6h/1h sends) picks this up exactly like an internally
    booked appointment. Open to every real client as of 2026-09-14 — see
    module note above."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        contact = await conn.fetchrow(
            "SELECT id, business, owner, phone, email FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor",
            contact_id, client["id"],
        )
    if not contact:
        raise HTTPException(status_code=404, detail="Lead not found")

    return await appointments_router.create_appointment({
        "contact_id": contact_id,
        "prospect_name": contact["owner"] or contact["business"],
        "prospect_phone": contact["phone"],
        "prospect_email": contact["email"],
        "date": body.get("date"),
        "time": body.get("time"),
        "timezone": body.get("timezone"),
    })


@router.patch("/{token}/appointments/{appointment_id}")
async def portal_update_appointment_outcome(token: str, appointment_id: int, body: dict):
    """Client-facing outcome marking only (outcome_show/outcome_close/
    outcome_notes) — no reschedule/cancel from the portal. Mirrors the
    outcome-only branch of routers/appointments.py's PATCH handler,
    including its side effects (No Show sequence touch 1, onboarding
    kickoff on Closed), scoped to appointments that actually belong to
    this client. Open to every real client as of 2026-09-14 — see module
    note above."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT ar.* FROM appointment_reminders ar
            JOIN contacts c ON c.id = ar.contact_id
            WHERE ar.id = $1 AND c.client_id = $2 AND NOT c.is_client_anchor
            """,
            appointment_id, client["id"],
        )
    if not row:
        raise HTTPException(status_code=404, detail="Appointment not found")

    updates: dict = {}
    if "outcome_show" in body:
        value = body["outcome_show"]
        if value not in (None, "show", "no_show"):
            raise HTTPException(status_code=400, detail="outcome_show must be 'show', 'no_show', or null")
        updates["outcome_show"] = value
    if "outcome_close" in body:
        value = body["outcome_close"]
        if value not in (None, "closed", "not_closed"):
            raise HTTPException(status_code=400, detail="outcome_close must be 'closed', 'not_closed', or null")
        updates["outcome_close"] = value
    if "outcome_notes" in body:
        updates["outcome_notes"] = (body["outcome_notes"] or "").strip() or None
    # Re-saving an outcome that didn't change isn't a new no-show/close —
    # dropping it here keeps its touches/kickoff from firing again.
    for field in ("outcome_show", "outcome_close"):
        if field in updates and updates[field] == row[field]:
            del updates[field]
    if not updates:
        return dict(row)

    set_clauses = [f"{k} = ${i+2}" for i, k in enumerate(updates)]
    params = [appointment_id, *updates.values()]
    if updates.get("outcome_show") == "no_show":
        set_clauses += [
            "outcome_show_at = now()",
            "no_show_touch1_sent_at = NULL", "no_show_touch2_sent_at = NULL",
            "no_show_touch3_sent_at = NULL", "no_show_touch4_sent_at = NULL",
            "no_show_sequence_stopped_at = NULL",
        ]
    elif "outcome_show" in updates:
        set_clauses += ["outcome_show_at = NULL"]
    # The onboarding stamps are never cleared: a prospect gets the
    # onboarding sequence once, ever (see onboarding_sequence.py).
    if updates.get("outcome_close") == "closed":
        set_clauses += ["outcome_close_at = now()"]
    elif "outcome_close" in updates:
        set_clauses += ["outcome_close_at = NULL"]

    pool = await get_pool()
    async with pool.acquire() as conn:
        updated = await conn.fetchrow(
            f"UPDATE appointment_reminders SET {', '.join(set_clauses)} WHERE id = $1 RETURNING *",
            *params,
        )

    if (updated["outcome_show"] != "show" or updated["outcome_close"] != "closed") and (
            "outcome_show" in updates or "outcome_close" in updates):
        import review_campaign
        await review_campaign.cancel_for_appointment(appointment_id)

    if updates.get("outcome_show") == "no_show":
        try:
            # Same client-lead branch as routers/appointments.py's PATCH
            # handler — this row always belongs to a real client's own lead
            # here (portal-scoped), so this always routes through
            # client_appointment_sequence.py, never Dylan's own drip.
            # Never falls back to Dylan's own no_show_sequence.py — the
            # portal's appointments are always the client's.
            if await client_appointment_sequence.resolve_client_lead(updated["contact_id"]):
                await client_appointment_sequence.send_first_touch(dict(updated), "no_show")
        except Exception as e:
            print(f"[client_portal] no-show touch 1 failed for {appointment_id}: {e}")
    # No onboarding kickoff here: a client closing one of their own
    # patients is their sale, not DigiGrowth's — it used to email the
    # patient "Welcome to DigiGrowth" (removed 2026-10-21).

    return dict(updated)


@router.post("/{token}/appointments/{appointment_id}/cancel")
async def portal_cancel_appointment(token: str, appointment_id: int):
    """Client-facing cancellation — reuses routers/appointments.py's
    cancel_appointment() so the appointment is marked canceled exactly like
    an internal cancel, and immediately excluded from portal_stats()'s
    analytics (every count there already filters ar.status != 'canceled').
    Deliberately silent (notify defaults to False) — the CLIENT is canceling
    on their patient's behalf here, not the patient canceling on their own,
    so the cancellation-recovery drip (which is meant to win back someone
    who backed out themselves) must never fire and re-contact them. Open to
    every real client as of 2026-09-14 — see module note above."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT ar.id FROM appointment_reminders ar
            JOIN contacts c ON c.id = ar.contact_id
            WHERE ar.id = $1 AND c.client_id = $2 AND NOT c.is_client_anchor
            """,
            appointment_id, client["id"],
        )
    if not row:
        raise HTTPException(status_code=404, detail="Appointment not found")
    return await appointments_router.cancel_appointment(appointment_id)


@router.post("/{token}/appointments/{appointment_id}/stop-reminders")
async def portal_stop_reminders(token: str, appointment_id: int):
    """Client-facing 'stop the 24h/6h/1h reminders without canceling the
    appointment itself' — same scoping pattern as portal_cancel_appointment
    above, reusing routers/appointments.py's generic remove_from_sequence()
    so this is the exact same stop mechanism the internal OS's Inbox
    SEQUENCES panel already uses, just token-scoped to this client's own
    lead."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT ar.id FROM appointment_reminders ar
            JOIN contacts c ON c.id = ar.contact_id
            WHERE ar.id = $1 AND c.client_id = $2 AND NOT c.is_client_anchor
            """,
            appointment_id, client["id"],
        )
    if not row:
        raise HTTPException(status_code=404, detail="Appointment not found")
    return await appointments_router.remove_from_sequence(appointment_id, "reminder")


# sequence in "reminder" | "no_show" | "cancel" — same three keys
# SequenceQueueModal.jsx already uses for the internal Outreach Templates
# tab's queue, here dispatched to the client-branded engines instead of
# reminder_engine.py/no_show_sequence.py/cancel_sequence.py.
_CLIENT_SEQUENCE_MODULES = {
    "reminder": client_appointment_reminders,
    "no_show": client_appointment_sequence,
    "cancel": client_appointment_sequence,
}
_CLIENT_SEQUENCE_KEY = {"no_show": "no_show", "cancel": "cancellation"}


# Prospect follow-up (client_followup_sequence.py) — its own routes rather
# than a fourth _CLIENT_SEQUENCE_MODULES key, since it's keyed by lead
# (contact_id), not by appointment. Registered before the
# /sequences/{sequence}/{appointment_id}/... routes below so "followup"
# is never parsed as a sequence name.

@router.get("/{token}/followup/active")
async def portal_list_followup_active(token: str):
    client = await get_client_from_token(token)
    return await client_followup_sequence.list_active(client["id"])


@router.post("/{token}/followup/{contact_id}/add")
async def portal_add_to_followup(token: str, contact_id: str):
    client = await get_client_from_token(token)
    error = await client_followup_sequence.add(client["id"], contact_id)
    if error:
        raise HTTPException(status_code=400, detail=error)
    return {"ok": True}


@router.post("/{token}/followup/{contact_id}/remove")
async def portal_remove_from_followup(token: str, contact_id: str):
    client = await get_client_from_token(token)
    if not await client_followup_sequence.remove(client["id"], contact_id):
        raise HTTPException(status_code=404, detail="Lead not found or not currently in the follow-up sequence")
    return {"ok": True}


def _validate_client_sequence(sequence: str):
    if sequence not in _CLIENT_SEQUENCE_MODULES:
        raise HTTPException(status_code=400, detail="sequence must be 'reminder', 'no_show', or 'cancel'")


@router.get("/{token}/sequences/{sequence}/active")
async def portal_list_sequence_active(token: str, sequence: str):
    """Backs the Messaging tab's 'View Active Prospects' queue — same shape
    as routers/appointments.py's list_sequence_active(), scoped to this
    client's own leads via the client-branded engines."""
    _validate_client_sequence(sequence)
    client = await get_client_from_token(token)
    module = _CLIENT_SEQUENCE_MODULES[sequence]
    if sequence == "reminder":
        return await module.list_active(client["id"])
    return await module.list_active(client["id"], _CLIENT_SEQUENCE_KEY[sequence])


@router.post("/{token}/sequences/{sequence}/{appointment_id}/remove")
async def portal_remove_from_sequence(token: str, sequence: str, appointment_id: int):
    _validate_client_sequence(sequence)
    client = await get_client_from_token(token)
    module = _CLIENT_SEQUENCE_MODULES[sequence]
    if sequence == "reminder":
        ok = await module.remove(client["id"], appointment_id)
    else:
        ok = await module.remove(client["id"], appointment_id, _CLIENT_SEQUENCE_KEY[sequence])
    if not ok:
        raise HTTPException(status_code=404, detail="appointment not found or not currently active in that sequence")
    return {"ok": True}


@router.post("/{token}/sequences/{sequence}/{appointment_id}/add")
async def portal_add_to_sequence(token: str, sequence: str, appointment_id: int):
    _validate_client_sequence(sequence)
    client = await get_client_from_token(token)
    module = _CLIENT_SEQUENCE_MODULES[sequence]
    if sequence == "reminder":
        ok = await module.add(client["id"], appointment_id)
    else:
        ok = await module.add(client["id"], appointment_id, _CLIENT_SEQUENCE_KEY[sequence])
    if not ok:
        raise HTTPException(status_code=404, detail="appointment not found, or (reminders) already in the past")
    return {"ok": True}


# ---------------- Leads / CRM (scoped via contacts.client_id) ----------------

_LEAD_FIELDS = ("business", "owner", "phone", "email", "website", "city", "state", "notes")


@router.get("/{token}/leads")
async def portal_list_leads(token: str, tag: Optional[str] = None, stage: Optional[str] = None):
    """Excludes the anchor contact (is_client_anchor) — that's Dylan's own
    internal sales-pipeline contact for this business (see portal_stats()'s
    comment), not a lead the client's own business generated. Without this
    exclusion a client's own business showed up as "1 lead" in their own
    Leads tab. `tag` mirrors the internal CRM's GET /contacts?tag= filter
    (see routers/crm.py) — same ANY(tags) match."""
    client = await get_client_from_token(token)
    conditions = ["client_id = $1", "NOT is_client_anchor"]
    params = [client["id"]]
    if tag:
        params.append(tag)
        conditions.append(f"${len(params)} = ANY(tags)")
    if stage:
        params.append(stage)
        conditions.append(f"coalesce(care_stage, 'lead') = ${len(params)}")
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"SELECT * FROM contacts WHERE {' AND '.join(conditions)} ORDER BY created_at DESC",
            *params,
        )
    return [dict(r) for r in rows]


# Contact card from anywhere a lead's name shows up in the portal
# (appointments, inbox, reports...): resolve by phone/email when there's no
# contact id, then load the one lead. Same scoping as every lead route: this
# client's own leads only, never the anchor. resolve is registered before
# /leads/{contact_id} so it isn't read as an id.

@router.get("/{token}/leads/resolve")
async def portal_resolve_lead(token: str, phone: Optional[str] = None, email: Optional[str] = None):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = None
        if phone and len(re.sub(r"\D", "", phone)) >= 10:
            row = await conn.fetchrow(
                r"""SELECT id FROM contacts WHERE client_id = $1 AND NOT is_client_anchor
                    AND right(regexp_replace(phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                    ORDER BY created_at DESC LIMIT 1""", client["id"], phone)
        if not row and email:
            row = await conn.fetchrow(
                "SELECT id FROM contacts WHERE client_id = $1 AND NOT is_client_anchor AND lower(email) = lower($2) "
                "ORDER BY created_at DESC LIMIT 1", client["id"], email.strip())
    if not row:
        raise HTTPException(status_code=404, detail="Lead not found")
    return {"id": row["id"]}


@router.get("/{token}/leads/{contact_id}")
async def portal_get_lead(token: str, contact_id: str):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor", contact_id, client["id"])
    if not row:
        raise HTTPException(status_code=404, detail="Lead not found")
    return dict(row)


async def _own_lead(token: str, contact_id: str) -> int:
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        ok = await conn.fetchval(
            "SELECT 1 FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor", contact_id, client["id"])
    if not ok:
        raise HTTPException(status_code=404, detail="Lead not found")
    return client["id"]


@router.get("/{token}/leads/{contact_id}/intake")
async def portal_get_intake(token: str, contact_id: str):
    await _own_lead(token, contact_id)
    return await patient_intake.get(contact_id)


@router.put("/{token}/leads/{contact_id}/intake")
async def portal_save_intake(token: str, contact_id: str, body: dict):
    client_id = await _own_lead(token, contact_id)
    return await patient_intake.save_manual(contact_id, client_id, body or {})


@router.post("/{token}/leads/{contact_id}/intake/refresh")
async def portal_refresh_intake(token: str, contact_id: str):
    await _own_lead(token, contact_id)
    return await patient_intake.refresh(contact_id)


# Tags that exist in the shared catalog purely for DigiGrowth's own
# internal CRM automation (e.g. crm.py's NEWSLETTER_TAG, auto-applied on
# certain dispositions to Dylan's own contacts) and have no meaning for a
# client managing their own leads — hidden from every client-facing tag
# endpoint below, without touching the shared `tags` table itself.
_INTERNAL_ONLY_TAGS = {"Newsletter"}


@router.get("/{token}/tags")
async def portal_list_tags(token: str):
    """Read-only view of the shared global tag catalog (same `tags` table
    the internal CRM uses — see routers/tags.py) so a client's tag picker
    offers the same names/colors Dylan already uses internally. Tags
    themselves aren't client-scoped (there's no per-client tag catalog),
    only which contacts a given tag is applied to is."""
    await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT * FROM tags ORDER BY name")
    return [dict(r) for r in rows if r["name"] not in _INTERNAL_ONLY_TAGS]


@router.post("/{token}/tags")
async def portal_create_tag(token: str, body: dict):
    """Lets a client create their own custom tag (e.g. for segmenting an
    imported patient list) — mirrors routers/tags.py::create_tag. Tags are
    a shared global catalog, same as portal_list_tags above, so this just
    adds to it rather than creating a client-scoped concept."""
    await get_client_from_token(token)
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name required")
    if name in _INTERNAL_ONLY_TAGS:
        raise HTTPException(status_code=400, detail="That tag name is reserved")
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO tags (name, color) VALUES ($1, $2) "
            "ON CONFLICT (name) DO UPDATE SET color = tags.color RETURNING *",
            name, body.get("color") or "#3a7bd5",
        )
    return dict(row)


@router.get("/{token}/pay-in-person")
async def portal_pay_in_person_pending(token: str):
    """Patients waiting on this clinic's yes/no to paying in person."""
    import pay_in_person
    client = await get_client_from_token(token)
    return await pay_in_person.pending(client["id"])


@router.post("/{token}/pay-in-person/{req_id}/{action}")
async def portal_pay_in_person_answer(token: str, req_id: int, action: str):
    """approve: book the requested slot, pay at the visit. decline: patient
    gets the pay link. See pay_in_person.py."""
    import booking_engine
    import pay_in_person
    if action not in ("approve", "decline", "manual"):
        raise HTTPException(status_code=404, detail="Unknown action")
    client = await get_client_from_token(token)
    try:
        if action == "approve":
            return await pay_in_person.approve(client["id"], req_id)
        if action == "manual":
            return await pay_in_person.manual(client["id"], req_id)
        return await pay_in_person.decline(client["id"], req_id)
    except booking_engine.BookingError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.put("/{token}/leads/{contact_id}/stage")
async def portal_set_lead_stage(token: str, contact_id: str, body: dict):
    """Set a lead's care stage by hand (lead / booked / active / inactive /
    reactivated), or "auto" to hand it back to the automatic stage. See
    care_stage.py."""
    import care_stage
    client = await get_client_from_token(token)
    pool = await get_pool()
    try:
        async with pool.acquire() as conn:
            if body.get("stage") == "active" and not body.get("until"):
                raise ValueError("Enter the date this patient's care runs until.")
            row = await care_stage.set_stage(conn, client["id"], contact_id, body.get("stage"), "client",
                                             until=body.get("until"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not row:
        raise HTTPException(status_code=404, detail="Lead not found")
    return row


@router.post("/{token}/leads/bulk-stage")
async def portal_bulk_set_stage(token: str, body: dict):
    """Same as the single route for a list of lead ids (body: ids, stage)."""
    import care_stage
    client = await get_client_from_token(token)
    ids = [str(i) for i in (body.get("ids") or [])][:500]
    pool = await get_pool()
    n = 0
    try:
        if body.get("stage") == "active" and not body.get("until"):
            raise ValueError("Enter the date this patient's care runs until.")
        async with pool.acquire() as conn:
            for cid in ids:
                if await care_stage.set_stage(conn, client["id"], cid, body.get("stage"), "client",
                                              until=body.get("until")):
                    n += 1
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"updated": n}


@router.post("/{token}/leads/bulk-tag")
async def portal_bulk_add_tag(token: str, body: dict):
    """{"ids": [...], "tag": "..."} — add one tag to many of this client's own leads."""
    tag = str(body.get("tag") or "").strip()
    if not tag:
        raise HTTPException(status_code=400, detail="tag required")
    client = await get_client_from_token(token)
    ids = [str(i) for i in (body.get("ids") or [])][:500]
    pool = await get_pool()
    async with pool.acquire() as conn:
        res = await conn.execute(
            "UPDATE contacts SET tags = array_append(tags, $3), updated_at = now() "
            "WHERE id = ANY($1::text[]) AND client_id = $2 AND NOT is_client_anchor AND NOT ($3 = ANY(tags))",
            ids, client["id"], tag,
        )
    return {"updated": int(res.split()[-1])}


@router.post("/{token}/leads/{contact_id}/tags")
async def portal_add_lead_tag(token: str, contact_id: str, body: TagAssign):
    """Mirrors POST /contacts/{id}/tags (routers/crm.py) but scoped to this
    client's own leads — never the anchor contact, never another client's."""
    tag = body.tag.strip()
    if not tag:
        raise HTTPException(status_code=400, detail="tag required")
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE contacts SET tags = array_append(tags, $3), updated_at = now() "
            "WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor AND NOT ($3 = ANY(tags)) "
            "RETURNING *",
            contact_id, client["id"], tag,
        )
        if not row:
            row = await conn.fetchrow(
                "SELECT * FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor",
                contact_id, client["id"],
            )
    if not row:
        raise HTTPException(status_code=404, detail="Lead not found")
    return dict(row)


@router.delete("/{token}/leads/{contact_id}/tags/{tag}")
async def portal_remove_lead_tag(token: str, contact_id: str, tag: str):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE contacts SET tags = array_remove(tags, $3), updated_at = now() "
            "WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor RETURNING *",
            contact_id, client["id"], tag,
        )
    if not row:
        raise HTTPException(status_code=404, detail="Lead not found")
    return dict(row)


@router.post("/{token}/leads/bulk-delete")
async def portal_bulk_delete_leads(token: str, body: dict):
    """{"ids": [...]} — the Leads table's checkboxes. Same scoping as the
    single delete below; ids that aren't this client's own leads are
    silently left alone. Returns how many were actually deleted."""
    client = await get_client_from_token(token)
    ids = [str(i) for i in (body.get("ids") or []) if i]
    if not ids:
        raise HTTPException(status_code=400, detail="ids required")
    if len(ids) > 5000:
        raise HTTPException(status_code=400, detail="Too many leads at once (max 5000)")
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM contacts WHERE id = ANY($1::text[]) AND client_id = $2 AND NOT is_client_anchor",
            ids, client["id"],
        )
    return {"ok": True, "deleted": int(result.split()[-1])}


@router.delete("/{token}/leads/{contact_id}")
async def portal_delete_lead(token: str, contact_id: str):
    """A client deletes one of their own leads (same guard as the tag
    endpoints: never the anchor contact, never another client's). Rows
    hanging off the contact (sequence/reactivation enrollments, reminders,
    etc.) cascade or null out via their foreign keys."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor",
            contact_id, client["id"],
        )
    if result == "DELETE 0":
        raise HTTPException(status_code=404, detail="Lead not found")
    return {"ok": True}


@router.patch("/{token}/leads/{contact_id}")
async def portal_update_lead(token: str, contact_id: str, body: dict):
    """Edit a lead's own fields — mirrors PATCH /contacts/{id} (routers/crm.py)
    but restricted to _LEAD_FIELDS (no status/grade/campaign-assignment/etc.,
    which are DigiGrowth-internal sales-pipeline concepts, not something a
    client editing their own lead's contact info should touch) and scoped to
    this client's own leads only — never the anchor contact, never another
    client's, same guard as the tag endpoints above."""
    client = await get_client_from_token(token)
    updates = {k: (body[k] or None) for k in _LEAD_FIELDS if k in body}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    set_clauses = [f"{k} = ${i + 3}" for i, k in enumerate(updates)]
    pool = await get_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(
                f"UPDATE contacts SET {', '.join(set_clauses)}, updated_at = now() "
                f"WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor RETURNING *",
                contact_id, client["id"], *updates.values(),
            )
        except asyncpg.UniqueViolationError:
            raise HTTPException(status_code=409, detail="Another contact already uses that phone number")
    if not row:
        raise HTTPException(status_code=404, detail="Lead not found")
    return dict(row)


@router.post("/{token}/leads")
async def portal_create_lead(token: str, body: dict):
    client = await get_client_from_token(token)
    phone = (body.get("phone") or "").strip()
    if not phone:
        raise HTTPException(status_code=400, detail="phone is required")

    pool = await get_pool()
    async with pool.acquire() as conn:
        # contacts.phone is globally unique — never silently claim a lead
        # that already belongs to someone else (another client) just because
        # it shares a phone number, and never the anchor contact (that's
        # Dylan's internal sales contact for this business, not a lead the
        # portal should ever create/overwrite). An UNOWNED contact
        # (client_id NULL, not anchor — e.g. a business sitting in
        # leadgen-agent's raw prospecting pool that never became a client)
        # is fair game: this client's own CSV/lead entry claims it rather
        # than being blocked, since nobody else has a claim on it yet.
        existing = await conn.fetchrow("SELECT client_id, is_client_anchor FROM contacts WHERE phone = $1", phone)
        if existing and existing["is_client_anchor"]:
            raise HTTPException(status_code=409, detail="A lead with this phone number already exists")
        if existing and existing["client_id"] is not None and existing["client_id"] != client["id"]:
            raise HTTPException(status_code=409, detail="A lead with this phone number already exists")

        row = await conn.fetchrow(
            """
            INSERT INTO contacts (id, business, owner, phone, email, website, city, state, notes, status, client_id, lead_source, tags)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,'new',$10,'manual',$11)
            ON CONFLICT (phone) DO UPDATE SET
                lead_source = COALESCE(contacts.lead_source, EXCLUDED.lead_source),
                business  = COALESCE(EXCLUDED.business, contacts.business),
                owner     = COALESCE(EXCLUDED.owner, contacts.owner),
                email     = COALESCE(EXCLUDED.email, contacts.email),
                website   = COALESCE(EXCLUDED.website, contacts.website),
                city      = COALESCE(EXCLUDED.city, contacts.city),
                state     = COALESCE(EXCLUDED.state, contacts.state),
                notes     = COALESCE(EXCLUDED.notes, contacts.notes),
                client_id = COALESCE(contacts.client_id, EXCLUDED.client_id),
                updated_at = now()
            RETURNING *
            """,
            str(uuid.uuid4()),
            (body.get("business") or "").strip() or None,
            (body.get("owner") or "").strip() or None,
            phone,
            (body.get("email") or "").strip() or None,
            (body.get("website") or "").strip() or None,
            (body.get("city") or "").strip() or None,
            (body.get("state") or "").strip() or None,
            (body.get("notes") or "").strip() or None,
            client["id"],
            lead_flags.SOURCE_TAGS["manual"],
        )
    return dict(row)


def _last10(phone) -> str:
    return re.sub(r"\D", "", str(phone or ""))[-10:]


@router.get("/{token}/reengage-setting")
async def portal_get_reengage(token: str):
    """Whether we re-engage patients 60 days after their care ends (default on)."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        on = await conn.fetchval("SELECT reengage_after_care FROM clients WHERE id = $1", client["id"])
    return {"enabled": on is not False}


@router.put("/{token}/reengage-setting")
async def portal_set_reengage(token: str, body: dict):
    client = await get_client_from_token(token)
    enabled = body.get("enabled")
    if not isinstance(enabled, bool):
        raise HTTPException(status_code=400, detail="enabled must be true or false")
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE clients SET reengage_after_care = $2 WHERE id = $1", client["id"], enabled)
    return {"enabled": enabled}


IMPORT_LEAD_SOURCES = {"past_patient", "old_inquiry", "import"}
IMPORT_STAGES = {"lead", "active", "inactive"}


@router.post("/{token}/leads/import")
async def portal_import_leads(token: str, body: dict):
    """Bulk import — mirrors POST /api/contacts/import's contract (a JSON
    array the frontend produces by parsing a CSV client-side), scoped to
    this client and guarded against claiming another client's/DigiGrowth's
    existing lead on a phone collision (see portal_create_lead above). An
    unowned contact (client_id NULL, not anchor) is claimable — it counts
    as inserted/updated, not skipped."""
    client = await get_client_from_token(token)
    rows = body.get("contacts", [])
    if not rows:
        raise HTTPException(status_code=400, detail="No contacts provided")
    import_tags = [t.strip() for t in (body.get("tags") or []) if t.strip()]
    # What kind of list this is decides how the agents talk to these people
    # (response_ai._ORIGIN_NOTES): past patients, old inquiries, or a
    # generic import.
    lead_source = body.get("lead_source") if body.get("lead_source") in IMPORT_LEAD_SOURCES else "import"
    import_tags = list(dict.fromkeys(import_tags + lead_flags.SOURCE_TAGS[lead_source]))

    import care_stage
    # A bad "in care until" date fails the whole import up front, before any row is written.
    for c in rows:
        if (c.get("stage") or "") == "active":
            try:
                if not care_stage.parse_until(c.get("until")):
                    raise ValueError("Enter the date this patient's care runs until.")
            except ValueError as e:
                raise HTTPException(status_code=400, detail=f"{(c.get('phone') or 'a row')}: {e}")
    import patient_intake
    pool = await get_pool()
    inserted = updated = skipped = 0
    skipped_no_phone = skipped_no_name = skipped_other_owner = 0
    stage_errors: list[str] = []
    async with pool.acquire() as conn:
        # Same person, any phone format: match existing contacts by their last 10 digits
        # ("(555) 201-0001", "555-201-0001" and "+15552010001" are one person).
        wanted = list({_last10(c.get("phone")) for c in rows if len(_last10(c.get("phone"))) == 10})
        known: dict[str, dict] = {}
        if wanted:
            for r in await conn.fetch(
                r"""SELECT phone, client_id, is_client_anchor,
                          right(regexp_replace(phone, '\D', '', 'g'), 10) AS k
                   FROM contacts WHERE right(regexp_replace(phone, '\D', '', 'g'), 10) = ANY($1::text[])
                   ORDER BY (client_id = $2) DESC NULLS LAST""", wanted, client["id"]):
                known.setdefault(r["k"], dict(r))
        for c in rows:
            raw_phone = (c.get("phone") or "").strip().lstrip("'")
            if not raw_phone:
                skipped += 1; skipped_no_phone += 1
                continue
            if not ((c.get("owner") or c.get("business") or "").strip()):
                skipped += 1; skipped_no_name += 1  # name and phone are both required
                continue
            k = _last10(raw_phone)
            existing = known.get(k)
            if existing:
                if existing["is_client_anchor"] or (existing["client_id"] is not None and existing["client_id"] != client["id"]):
                    skipped += 1; skipped_other_owner += 1
                    continue
                phone = existing["phone"]  # reuse the stored format so the upsert hits that row
            else:
                phone = ("+1" + k) if len(k) == 10 and len(re.sub(r"\D", "", raw_phone)) in (10, 11) else raw_phone
            # Per-row details from the review step: the stage the clinic says
            # this person is in, and their condition (also stamped as a tag so
            # the list can be filtered by it for marketing).
            row_stage = (c.get("stage") or "").strip()
            if row_stage not in IMPORT_STAGES:
                row_stage = ""
            condition = (c.get("condition") or "").strip()[:40]
            condition = condition[:1].upper() + condition[1:].lower()  # one spelling = one tag
            row_tags = import_tags + ([condition] if condition else [])
            result = await conn.fetchrow(
                """
                INSERT INTO contacts (id, business, owner, phone, email, website, city, state, notes, status, client_id, tags,
                                      lead_source, source_detail)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,'new',$10,$11,$12,$13)
                ON CONFLICT (phone) DO UPDATE SET
                    -- Being on the clinic's patient list outranks how they
                    -- first reached us: a past patient is talked to as one.
                    lead_source = CASE WHEN EXCLUDED.lead_source = 'past_patient' THEN 'past_patient'
                                       ELSE COALESCE(contacts.lead_source, EXCLUDED.lead_source) END,
                    source_detail = COALESCE(EXCLUDED.source_detail, contacts.source_detail),
                    business  = COALESCE(EXCLUDED.business, contacts.business),
                    owner     = COALESCE(EXCLUDED.owner, contacts.owner),
                    email     = COALESCE(EXCLUDED.email, contacts.email),
                    website   = COALESCE(EXCLUDED.website, contacts.website),
                    city      = COALESCE(EXCLUDED.city, contacts.city),
                    state     = COALESCE(EXCLUDED.state, contacts.state),
                    -- Never overwrite what the clinic already wrote: append new info below it.
                    notes     = CASE WHEN contacts.notes IS NULL THEN EXCLUDED.notes
                                     WHEN EXCLUDED.notes IS NULL OR position(EXCLUDED.notes in contacts.notes) > 0 THEN contacts.notes
                                     ELSE contacts.notes || E'\n\n' || EXCLUDED.notes END,
                    client_id = COALESCE(contacts.client_id, EXCLUDED.client_id),
                    tags      = (SELECT array_agg(DISTINCT t) FROM unnest(contacts.tags || EXCLUDED.tags) AS t),
                    updated_at = now()
                RETURNING id, (xmax = 0) AS was_inserted
                """,
                str(uuid.uuid4()),
                (c.get("business") or "").strip() or None,
                (c.get("owner") or "").strip() or None,
                phone,
                (c.get("email") or "").strip() or None,
                (c.get("website") or "").strip() or None,
                (c.get("city") or "").strip() or None,
                (c.get("state") or "").strip() or None,
                (c.get("notes") or "").strip()[:8000] or None,
                client["id"],
                row_tags,
                lead_source,
                (c.get("source_detail") or "").strip() or None,
            )
            if result["was_inserted"]:
                inserted += 1
            else:
                updated += 1
            try:
                # Contact-card (patient intake) fields found in the CSV: condition, body area,
                # duration, ... Filled in as the clinic's own entries; anything already on the
                # card is kept.
                intake = {k: str(v).strip()[:1000] for k, v in (c.get("intake") or {}).items()
                          if k in patient_intake.FIELD_KEYS and str(v or "").strip()}
                if condition and "concern" not in intake:
                    intake["concern"] = condition
                if intake:
                    now = _dt.now(_tz.utc).isoformat()
                    new_fields = {k: {"value": v, "source": "Imported list", "by": "manual", "updated_at": now}
                                  for k, v in intake.items()}
                    await conn.execute(
                        """INSERT INTO patient_intake (contact_id, client_id, fields, updated_at)
                           VALUES ($1, $2, $3::jsonb, now())
                           ON CONFLICT (contact_id) DO UPDATE
                           SET fields = $3::jsonb || patient_intake.fields, updated_at = now(), fingerprint = NULL""",
                        result["id"], client["id"], json.dumps(new_fields))
                if condition:
                    await conn.execute(
                        "INSERT INTO tags (name, color) VALUES ($1, '#3a7bd5') ON CONFLICT (name) DO NOTHING",
                        condition)
                # Only brand-new rows get a stage from the import. A re-import must
                # never force a manual stage onto someone already in care or mid-campaign.
                if row_stage and result["was_inserted"]:
                    await care_stage.set_stage(conn, client["id"], result["id"], row_stage, "client",
                                               until=c.get("until") if row_stage == "active" else None)
            except Exception as e:
                stage_errors.append(f"{phone}: {e}")

    return {"inserted": inserted, "updated": updated, "skipped": skipped, "stage_errors": stage_errors[:5],
            "skipped_no_phone": skipped_no_phone, "skipped_no_name": skipped_no_name,
            "skipped_other_owner": skipped_other_owner}


# ---------------- Inbox (scoped via contacts + the client's OWN channel tables) ----------------
#
# Threaded per-lead, mirroring the internal InboxPanel's UX, but reading/
# writing exclusively through THIS client's own connected Twilio number
# (client_sms_messages) — never DigiGrowth's shared credentials or the
# internal sms_messages table (that's Dylan's own outreach system and
# belongs to a different client entirely: himself). SMS only: DigiGrowth
# stopped offering client email (2026-10-28). client_sms_messages has no
# contact_id column (it's a flat per-client log — see
# client_sms_webhooks.py), so a lead's thread is resolved by matching
# phone against contacts, the same
# normalized-last-10-digits approach routers/sms.py already uses for the
# internal system (sms_router._phone_match) — CRM numbers and Twilio's
# E.164 webhook payloads are never guaranteed to share one exact format.
# Read state lives on contacts.client_channel_last_read_at (a lead only
# ever belongs to one client, so there's no multi-viewer ambiguity).

def _client_sms_counterparty_sql(client_id_param: str) -> str:
    """CTE fragment: this client's own SMS log with the OTHER party's
    number normalized into one column, since which column (from_number vs
    to_number) holds the lead's number depends on direction."""
    return f"""
        SELECT *, CASE WHEN direction = 'outbound' THEN to_number ELSE from_number END AS counterparty
        FROM client_sms_messages WHERE client_id = {client_id_param}
    """


@router.get("/{token}/inbox")
async def portal_inbox_list(
    token: str,
    channel: str = "all",
    since: str = "all",
    tag: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    read: str = "all",
    state: str = "all",
    limit: int = 100,
    offset: int = 0,
):
    """Excludes the anchor contact (is_client_anchor) — same reasoning as
    portal_stats()'s SMS totals: that thread is Dylan's own cold-
    outreach conversation with this business, not something that belongs in
    their own portal inbox.

    Filters mirror the internal InboxPanel/email_inbox.py's GET
    /inbox/conversations shape: `channel` ("all"|"sms", the same thing now
    that the inbox is SMS only), `since`
    ("all"|"today"|"week"|"month" — this portal's own bucket vocabulary,
    see _PERIOD_INTERVAL), `tag` (ANY(c.tags)), `status` (c.status, the
    contact's CRM pipeline status). `since` is applied post-merge in Python
    against each conversation's last_message_at rather than in SQL, since
    "still active in this window" is naturally a property of the merged
    per-contact thread."""
    if since != "all" and since not in _PERIOD_INTERVAL:
        raise HTTPException(status_code=400, detail="since must be 'all', 'today', 'week', or 'month'")
    if channel not in ("all", "sms"):
        raise HTTPException(status_code=400, detail="channel must be 'all' or 'sms'")
    if read not in ("all", "unread", "read"):
        raise HTTPException(status_code=400, detail="read must be 'all', 'unread' or 'read'")
    if state not in ("all", "needs_you", "ai_active", "booked"):
        raise HTTPException(status_code=400, detail="state must be 'all', 'needs_you', 'ai_active' or 'booked'")

    client = await get_client_from_token(token)

    conditions = ["c.client_id = $1", "NOT c.is_client_anchor"]
    params = [client["id"]]
    if tag:
        params.append(tag)
        conditions.append(f"${len(params)} = ANY(c.tags)")
    if status:
        params.append(status)
        conditions.append(f"c.status = ${len(params)}")
    where = " AND ".join(conditions)

    pool = await get_pool()
    async with pool.acquire() as conn:
        sms_rows = await conn.fetch(
            f"""
            WITH csm AS ({_client_sms_counterparty_sql('$1')})
            SELECT c.id AS contact_id, c.business, c.owner, c.phone, c.email, c.tags,
                   EXISTS(
                       SELECT 1 FROM appointment_reminders ar
                       WHERE ar.contact_id = c.id AND ar.status != 'canceled'
                   ) AS booked,
                   (SELECT clc.status FROM client_lead_conversations clc
                       WHERE clc.client_id = $1
                         AND right(regexp_replace(clc.phone, '\\D', '', 'g'), 10) = right(regexp_replace(c.phone, '\\D', '', 'g'), 10)
                       ORDER BY clc.last_message_at DESC NULLS LAST LIMIT 1) AS ai_status,
                   (SELECT csm.body FROM csm WHERE {sms_router._phone_match('csm.counterparty', 'c.phone')}
                        ORDER BY csm.created_at DESC LIMIT 1) AS last_message,
                   (SELECT csm.created_at FROM csm WHERE {sms_router._phone_match('csm.counterparty', 'c.phone')}
                        ORDER BY csm.created_at DESC LIMIT 1) AS last_message_at,
                   EXISTS(
                       SELECT 1 FROM csm WHERE {sms_router._phone_match('csm.counterparty', 'c.phone')}
                       AND csm.direction = 'inbound'
                       AND csm.created_at > COALESCE(c.client_channel_last_read_at, '-infinity'::timestamptz)
                   ) AS unread,
                   EXISTS(
                       SELECT 1 FROM client_lead_conversations clc
                       WHERE clc.client_id = $1 AND clc.status = 'escalated'
                         AND right(regexp_replace(clc.phone, '\\D', '', 'g'), 10) = right(regexp_replace(c.phone, '\\D', '', 'g'), 10)
                   ) AS needs_human
            FROM contacts c
            WHERE {where} AND c.phone IS NOT NULL AND trim(c.phone) != ''
            """,
            *params,
        )

    results = [
        {
            "contact_id": r["contact_id"], "business": r["business"], "owner": r["owner"],
            "phone": r["phone"], "email": r["email"], "channels": ["sms"],
            "last_message": r["last_message"], "last_message_at": r["last_message_at"], "unread": r["unread"],
            # The AI handed this thread off (silently) and is paused on it.
            "needs_human": r["needs_human"],
            "tags": list(r["tags"] or []), "booked": r["booked"], "ai_status": r["ai_status"],
        }
        for r in sms_rows
        if r["last_message_at"] is not None  # no texts yet — don't list it as a thread
    ]
    if since != "all":
        from datetime import datetime, timedelta, timezone as dt_timezone
        cutoff_days = {"today": 1, "week": 7, "month": 30}[since]
        cutoff = datetime.now(dt_timezone.utc) - timedelta(days=cutoff_days)
        results = [e for e in results if e["last_message_at"] and e["last_message_at"] >= cutoff]

    # Search: name/business/email/phone digits, plus ANY message text in the
    # thread (same as the OS inbox), so an old thread is findable by what was said.
    term = (q or "").strip().lower()
    if term:
        import re as _re
        digits = _re.sub(r"\D", "", term)
        async with pool.acquire() as conn:
            hit_rows = await conn.fetch(
                f"""
                WITH csm AS ({_client_sms_counterparty_sql('$1')})
                SELECT DISTINCT c.id AS contact_id
                FROM contacts c JOIN csm ON {sms_router._phone_match('csm.counterparty', 'c.phone')}
                WHERE c.client_id = $1 AND NOT c.is_client_anchor AND csm.body ILIKE $2
                """,
                client["id"], f"%{term}%",
            )
        text_hits = {r["contact_id"] for r in hit_rows}

        def _matches(e):
            if e["contact_id"] in text_hits:
                return True
            hay = " ".join(filter(None, [e["owner"], e["business"], e["email"]])).lower()
            if term in hay:
                return True
            return len(digits) >= 3 and digits in _re.sub(r"\D", "", e["phone"] or "")
        results = [e for e in results if _matches(e)]

    # Counts for the tab badges ignore the read/state filters themselves.
    unread_count = sum(1 for e in results if e["unread"])
    needs_you_count = sum(1 for e in results if e["needs_human"])
    if read == "unread":
        results = [e for e in results if e["unread"]]
    elif read == "read":
        results = [e for e in results if not e["unread"]]
    if state == "needs_you":
        results = [e for e in results if e["needs_human"]]
    elif state == "ai_active":
        results = [e for e in results if e["ai_status"] == "ai_active" and not e["needs_human"]]
    elif state == "booked":
        results = [e for e in results if e["booked"]]

    results.sort(key=lambda e: e["last_message_at"], reverse=True)
    total = len(results)
    start = max(offset, 0)
    return {"rows": results[start:start + max(1, min(limit, 500))], "total": total,
            "unread_count": unread_count, "needs_you_count": needs_you_count}


@router.get("/{token}/inbox/{contact_id}")
async def portal_inbox_thread(token: str, contact_id: str):
    """NOT is_client_anchor here too (not just in the list above) — a
    client can't reach their own anchor contact's thread by guessing/
    remembering its contact_id either."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        contact = await conn.fetchrow(
            "SELECT id, business, owner, phone, email, tags, client_followup_snooze_until, client_followup_snooze_note, "
            "client_followup_set_by FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor",
            contact_id, client["id"],
        )
        if not contact:
            raise HTTPException(status_code=404, detail="Conversation not found")
        from timezone_lookup import clinic_timezone
        clinic_tz = await clinic_timezone(conn, client["id"])

        sms_msgs = []
        if contact["phone"]:
            sms_msgs = await conn.fetch(
                f"""
                SELECT direction, body, created_at AS sent_at
                FROM client_sms_messages
                WHERE client_id = $1
                  AND {sms_router._phone_match("(CASE WHEN direction = 'outbound' THEN to_number ELSE from_number END)", '$2')}
                ORDER BY created_at
                """,
                client["id"], contact["phone"],
            )
        await conn.execute(
            "UPDATE contacts SET client_channel_last_read_at = now() WHERE id = $1",
            contact_id,
        )
        ai = None
        if contact["phone"]:
            ai = await conn.fetchrow(
                r"""
                SELECT status, escalation_reason, escalated_at FROM client_lead_conversations
                WHERE client_id = $1
                  AND right(regexp_replace(phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                ORDER BY last_message_at DESC NULLS LAST LIMIT 1
                """,
                client["id"], contact["phone"],
            )

        # AI voice calls placed to this lead (ads + database reactivation agents),
        # shown as call bubbles in the thread (Dylan, 2026-11-19). Only calls
        # that were actually dialed; queued/skipped/errored ones never happened.
        calls = []
        if contact["phone"]:
            calls = await conn.fetch(
                r"""
                SELECT dialed_at, outcome, status, duration_ms, summary, recording_url, transcript, agent_kind, source
                FROM client_voice_calls
                WHERE client_id = $1 AND dialed_at IS NOT NULL
                  AND right(regexp_replace(phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                ORDER BY dialed_at
                """,
                client["id"], contact["phone"],
            )

    messages = [{"channel": "sms", "direction": m["direction"], "body": m["body"], "subject": None, "sent_at": m["sent_at"]} for m in sms_msgs]
    for c in calls:
        messages.append({
            "channel": "call", "direction": "outbound", "body": c["summary"], "subject": None, "sent_at": c["dialed_at"],
            "call": {
                "outcome": c["outcome"] or ("in_progress" if c["status"] in ("dialing", "ringing", "in_progress") else "unknown"),
                "duration_s": round(c["duration_ms"] / 1000) if c["duration_ms"] else None,
                "recording_url": c["recording_url"],
                "transcript": c["transcript"],
                "agent": "Reactivation call" if c["agent_kind"] == "react" else "AI call",
                "test": c["source"] == "test",
            },
        })
    messages.sort(key=lambda m: m["sent_at"])

    follow_up = ({"due_at": contact["client_followup_snooze_until"], "note": contact["client_followup_snooze_note"],
                  "set_by": contact["client_followup_set_by"] or "ai", "timezone": clinic_tz}
                 if contact["client_followup_snooze_until"] else None)
    base = {k: contact[k] for k in ("id", "business", "owner", "phone", "email")}
    base["tags"] = list(contact["tags"] or [])
    return {"contact": base, "messages": messages, "ai": dict(ai) if ai else None,
            "follow_up": follow_up, "timezone": clinic_tz}


@router.get("/{token}/ai-agent")
async def portal_ai_agent_state(token: str):
    """On/off state of the clinic's text AI (client_marketing_config.response_ai_enabled)
    plus whether a texting number exists, for the inbox's AI switch."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT response_ai_enabled, twilio_number FROM client_marketing_config WHERE client_id = $1", client["id"])
    return {"enabled": bool(row and row["response_ai_enabled"]), "has_number": bool(row and row["twilio_number"])}


@router.post("/{token}/ai-agent")
async def portal_ai_agent_set(token: str, body: dict):
    client = await get_client_from_token(token)
    enabled = bool(body.get("enabled"))
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT twilio_number FROM client_marketing_config WHERE client_id = $1", client["id"])
        if enabled and not (row and row["twilio_number"]):
            raise HTTPException(status_code=400, detail="Your texting number isn't connected yet.")
        await conn.execute(
            "UPDATE client_marketing_config SET response_ai_enabled = $2 WHERE client_id = $1", client["id"], enabled)
    return {"enabled": enabled}


@router.post("/{token}/inbox/{contact_id}/unread")
async def portal_mark_unread(token: str, contact_id: str):
    """Marks a thread unread again: rewinds the read marker to just before the
    lead's latest inbound text, so it shows as unread in the list."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        contact = await conn.fetchrow(
            "SELECT phone FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor",
            contact_id, client["id"],
        )
        if not contact or not (contact["phone"] or "").strip():
            raise HTTPException(status_code=404, detail="Conversation not found")
        last_in = await conn.fetchval(
            f"""
            SELECT max(created_at) FROM ({_client_sms_counterparty_sql('$1')}) m
            WHERE direction = 'inbound' AND {sms_router._phone_match('m.counterparty', '$2')}
            """,
            client["id"], contact["phone"],
        )
        if last_in is None:
            return {"ok": False, "detail": "No texts from this lead to mark unread."}
        await conn.execute(
            "UPDATE contacts SET client_channel_last_read_at = $2 - interval '1 second' WHERE id = $1",
            contact_id, last_in,
        )
    return {"ok": True}


@router.post("/{token}/inbox/read-all")
async def portal_mark_all_read(token: str):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE contacts SET client_channel_last_read_at = now() WHERE client_id = $1 AND NOT is_client_anchor",
            client["id"],
        )
    return {"ok": True}


@router.post("/{token}/inbox/{contact_id}/resume-ai")
async def portal_resume_ai(token: str, contact_id: str):
    """Hands a thread the response AI escalated (or closed) back to it: it
    answers the lead's next text again and follow-ups resume."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        contact = await conn.fetchrow(
            "SELECT phone FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor",
            contact_id, client["id"],
        )
        if not contact or not (contact["phone"] or "").strip():
            raise HTTPException(status_code=404, detail="Conversation not found")
        await conn.execute(
            r"""
            UPDATE client_lead_conversations SET status = 'ai_active', escalation_reason = NULL, escalated_at = NULL
            WHERE client_id = $1 AND status IN ('escalated', 'closed')
              AND right(regexp_replace(phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
            """,
            client["id"], contact["phone"],
        )
    await client_followup_sequence.maybe_enroll(client["id"], contact["phone"])
    return {"ok": True}


@router.post("/{token}/inbox/{contact_id}/send")
async def portal_send_message(token: str, contact_id: str, body: dict):
    """Sends a text for real, through THIS client's own Twilio number
    (client_sms.py) — never DigiGrowth's shared credentials. If the client
    has no number provisioned yet, send_client_sms raises RuntimeError,
    which becomes a friendly "not connected yet" response. SMS only:
    DigiGrowth stopped offering client email (2026-10-28)."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        contact = await conn.fetchrow(
            "SELECT id, phone, email FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor",
            contact_id, client["id"],
        )
    if not contact:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if body.get("channel", "sms") != "sms":
        raise HTTPException(status_code=400, detail="channel must be 'sms'")
    text = (body.get("body") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="body required")

    # Wrapped in asyncio.wait_for — a hung Twilio API call (a network
    # stall, etc.) would otherwise hold this request open
    # indefinitely, which the frontend has no timeout of its own for either
    # — reported live as the whole portal "freezing" on send. This
    # turns a hang into a clean, fast error instead of an infinite wait on
    # both ends.
    _SEND_TIMEOUT_S = 20
    _NOT_CONNECTED = {
        "ok": False,
        "status": "not_connected",
        "detail": "Your texting number isn't connected yet — DigiGrowth is setting this up and will notify you once replies can be sent from here.",
    }

    phone = (contact["phone"] or "").strip()
    if not phone:
        raise HTTPException(status_code=400, detail="This contact has no phone number on file")
    try:
        await asyncio.wait_for(client_sms.send_client_sms(client["id"], phone, text, manual=True), timeout=_SEND_TIMEOUT_S)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="SMS send timed out — check Twilio credentials/status and try again.")
    except RuntimeError:
        return _NOT_CONNECTED
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"SMS send failed: {e}")
    return {"ok": True}


# ── AI follow-ups + lessons in the portal inbox (Dylan, 2026-12-02) ──────────
# The client-side mirror of the OS inbox's Scheduled Follow-Ups and Lessons
# Learned. A follow-up is the contact's client_followup_snooze_until/_note:
# the AI books one with schedule_followup when a lead says "text me in
# January", the clinic (or Dylan via the admin link) books, moves or cancels
# one here. When it's due, client_followup_sequence writes a check-in from the
# thread and the note and sends it, unless the lead texted first.

async def _portal_contact(conn, client_id: int, contact_id: str):
    c = await conn.fetchrow(
        "SELECT id, owner, phone FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor",
        contact_id, client_id)
    if not c or not (c["phone"] or "").strip():
        raise HTTPException(status_code=404, detail="Conversation not found")
    return c


@router.get("/{token}/follow-ups")
async def portal_follow_ups(token: str):
    from timezone_lookup import clinic_timezone
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            WITH csm AS ({_client_sms_counterparty_sql('$1')})
            SELECT c.id AS contact_id, c.owner, c.phone, c.client_followup_snooze_until AS due_at,
                   c.client_followup_snooze_note AS note, coalesce(c.client_followup_set_by, 'ai') AS set_by,
                   (SELECT csm.body FROM csm WHERE {sms_router._phone_match('csm.counterparty', 'c.phone')}
                      AND csm.direction = 'inbound' ORDER BY csm.created_at DESC LIMIT 1) AS last_inbound
            FROM contacts c
            WHERE c.client_id = $1 AND NOT c.is_client_anchor AND c.client_followup_snooze_until IS NOT NULL
            ORDER BY c.client_followup_snooze_until
            """, client["id"])
        tz = await clinic_timezone(conn, client["id"])
    return {"timezone": tz, "follow_ups": [dict(r) for r in rows]}


@router.post("/{token}/follow-ups")
async def portal_schedule_follow_up(token: str, body: dict):
    """Book or move a follow-up: {contact_id, date: YYYY-MM-DD, time: HH:MM
    (clinic time), note}. The note is context for the AI, never sent."""
    from datetime import timedelta as _td
    from timezone_lookup import clinic_timezone
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        c = await _portal_contact(conn, client["id"], (body or {}).get("contact_id") or "")
        tz = _ZoneInfo(await clinic_timezone(conn, client["id"], c["phone"]))
        try:
            day = _dt.strptime(((body or {}).get("date") or "").strip(), "%Y-%m-%d").date()
            hh, mm = (((body or {}).get("time") or "").strip() or "10:00").split(":")[:2]
            when = _dt(day.year, day.month, day.day, int(hh), int(mm), tzinfo=tz)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Pick a date and a time.")
        if when <= _dt.now(tz) + _td(minutes=5):
            raise HTTPException(status_code=400, detail="Pick a time in the future.")
        if when > _dt.now(tz) + _td(days=400):
            raise HTTPException(status_code=400, detail="Pick a date within the next year.")
        note = ((body or {}).get("note") or "").strip()[:500] or None
        await conn.execute(
            "UPDATE contacts SET client_followup_snooze_until = $2, client_followup_snooze_note = coalesce($3, "
            "CASE WHEN $4 THEN client_followup_snooze_note END), client_followup_set_by = CASE WHEN $4 "
            "THEN coalesce(client_followup_set_by, 'team') ELSE 'team' END WHERE id = $1",
            c["id"], when, note, bool((body or {}).get("keep_note")))
    return {"ok": True, "due_at": when.isoformat()}


@router.delete("/{token}/follow-ups/{contact_id}")
async def portal_cancel_follow_up(token: str, contact_id: str):
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        c = await _portal_contact(conn, client["id"], contact_id)
        await conn.execute(
            "UPDATE contacts SET client_followup_snooze_until = NULL, client_followup_snooze_note = NULL, "
            "client_followup_set_by = NULL WHERE id = $1", c["id"])
    return {"ok": True}


@router.get("/{token}/lessons")
async def portal_lessons(token: str):
    """What the AI learned from the clinic's (and Dylan's) own replies. Live
    as soon as they're drafted; edit or turn off any."""
    import client_ai_lessons
    client = await get_client_from_token(token)
    rows = await client_ai_lessons.list_lessons(client["id"])
    return [{k: r[k] for k in ("id", "situation", "lesson", "human_reply", "status", "created_at")}
            for r in rows if r["status"] in ("active", "disabled", "pending")]


@router.patch("/{token}/lessons/{lesson_id}")
async def portal_update_lesson(token: str, lesson_id: int, body: dict):
    import client_ai_lessons
    client = await get_client_from_token(token)
    fields = {k: v for k, v in (body or {}).items() if k in ("lesson", "situation", "status")}
    if fields.get("status") not in (None, "active", "disabled"):
        raise HTTPException(status_code=400, detail="status must be active or disabled")
    try:
        row = await client_ai_lessons.update_lesson(client["id"], lesson_id, fields)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not row:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return row


@router.delete("/{token}/lessons/{lesson_id}")
async def portal_delete_lesson(token: str, lesson_id: int):
    import client_ai_lessons
    client = await get_client_from_token(token)
    if not await client_ai_lessons.delete_lesson(client["id"], lesson_id):
        raise HTTPException(status_code=404, detail="Lesson not found")
    return {"ok": True}


@router.post("/{token}/leads/{contact_id}/call")
async def portal_call_lead(token: str, contact_id: str):
    """Places a real single-lead call through THIS CLIENT's own Twilio
    subaccount/number (client_dialer.py) — never DigiGrowth's shared Twilio
    setup, and never the internal Dialer panel's global session (each call
    here gets its own isolated call_id and conference, so a client calling
    from their portal can never collide with Dylan running the internal
    Dialer, or with another client calling at the same time). Gated on
    whether this client has actually completed Twilio Voice provisioning
    (client_sms.provision_client_number()) rather than is_test specifically
    — any client (test or real) who has a number gets a real call; anyone
    who doesn't gets the same friendly "not connected yet" stub this
    endpoint always returned before."""
    client = await get_client_from_token(token)
    pool = await get_pool()
    async with pool.acquire() as conn:
        contact = await conn.fetchrow(
            "SELECT id, phone, owner FROM contacts WHERE id = $1 AND client_id = $2 AND NOT is_client_anchor",
            contact_id, client["id"],
        )
    if not contact:
        raise HTTPException(status_code=404, detail="Lead not found")
    if not (contact["phone"] or "").strip():
        raise HTTPException(status_code=400, detail="This lead has no phone number on file")

    if not await client_dialer.is_voice_ready(client["id"]):
        return {
            "ok": False,
            "status": "not_connected",
            "detail": "Calling isn't connected for your account yet — DigiGrowth is setting this up and will notify you once you can call leads directly from here.",
        }

    call_id = client_dialer.create_call(client["id"], contact_id, contact["phone"], contact["owner"])
    return {"ok": True, "call_id": call_id}


@router.get("/{token}/calls/{call_id}/token")
async def portal_call_token(token: str, call_id: str):
    """Twilio Voice JS SDK access token scoped to THIS client's own
    subaccount/API key/TwiML app — the portal user becomes the agent leg on
    the call. See client_dialer.get_access_token()."""
    client = await get_client_from_token(token)
    try:
        return {"token": await client_dialer.get_access_token(client["id"])}
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{token}/calls/{call_id}/status")
async def portal_call_status(token: str, call_id: str):
    await get_client_from_token(token)
    return client_dialer.get_status(call_id)


@router.post("/{token}/calls/{call_id}/end")
async def portal_call_end(token: str, call_id: str):
    await get_client_from_token(token)
    await client_dialer.end_call(call_id)
    return {"ok": True}
