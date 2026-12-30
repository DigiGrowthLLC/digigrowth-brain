"""
Admin-side management of each REAL client's OWN marketing infrastructure —
their Twilio number, their self-built AI
response agent (response_ai.py), their landing page, and their ad
creatives. Deliberately separate
from crm.py/sms.py/sms_sequences.py (DigiGrowth's own outreach) — nothing
here ever touches DigiGrowth's shared Twilio/Gmail credentials or the
internal sms_messages/email_messages/campaigns tables.

Mounted with require_auth like clients.py — this is agency-internal admin
tooling (Dylan provisioning a client's stack), not the client-facing portal.
"""
import json

from fastapi import APIRouter, HTTPException, Query

import ad_spend_caps
import calendly_integration
import client_ai_lessons
import client_autosetup
import client_followup_sequence
import client_sms
import context_gen
import dialer_engine
import guide_autocheck
import make_leadgen
import meta_ads
from db import get_pool
from models import ClientMarketingConfigUpdate, ClientSmsSequenceUpdate

router = APIRouter()

# asyncpg has no JSONB codec registered on this pool (matches client_portal.py's
# _decode_response_row) — a JSONB column comes back as a raw JSON string.
_JSONB_FIELDS = ("ad_creative_status", "guide_progress", "response_ai_sequence", "autosetup")


# Credentials never leave the server in full: responses carry a mask (still
# truthy, so the admin UI's "connected" checks work), and a mask sent back on
# save is ignored so it can't overwrite the real value. Found 2026-10-12:
# GET marketing-config was returning all of these in plain JSON.
_SECRET_FIELDS = ("gmail_refresh_token", "calendly_api_token", "ghl_api_token", "twilio_api_key_secret", "calendly_webhook_signing_key")
_MASK_PREFIX = "•••• "


def _mask(value):
    if not value:
        return value
    return _MASK_PREFIX + str(value)[-4:]


def _decode_config(row) -> dict:
    d = dict(row)
    for key in _JSONB_FIELDS:
        if isinstance(d.get(key), str):
            d[key] = json.loads(d[key])
    for key in _SECRET_FIELDS:
        if key in d:
            d[key] = _mask(d[key])
    return d


async def _get_or_create_config(conn, client_id: int) -> dict:
    row = await conn.fetchrow(
        "SELECT * FROM client_marketing_config WHERE client_id = $1", client_id
    )
    if row:
        return _decode_config(row)
    row = await conn.fetchrow(
        "INSERT INTO client_marketing_config (client_id) VALUES ($1) RETURNING *",
        client_id,
    )
    return _decode_config(row)


@router.get("/clients/{client_id}/marketing-config")
async def get_marketing_config(client_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
        cfg = await _get_or_create_config(conn, client_id)
        import funnel_urls  # display only: Open funnel shows the client's own domain once live
        cfg["landing_page_url"] = funnel_urls.on_own_domain(
            cfg.get("landing_page_url"), await funnel_urls.own_funnel_domain(conn, client_id))
        return cfg


@router.put("/clients/{client_id}/marketing-config")
async def update_marketing_config(client_id: int, body: ClientMarketingConfigUpdate):
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
        await _get_or_create_config(conn, client_id)

        fields = {
            k: v for k, v in body.model_dump(exclude_unset=True).items()
            if not (k in _SECRET_FIELDS and isinstance(v, str) and v.startswith(_MASK_PREFIX))
        }
        if not fields:
            return await _get_or_create_config(conn, client_id)

        set_clauses = []
        values = []
        for i, (key, value) in enumerate(fields.items(), start=1):
            set_clauses.append(f"{key} = ${i}")
            values.append(json.dumps(value) if isinstance(value, (dict, list)) else value)
        values.append(client_id)
        query = (
            f"UPDATE client_marketing_config SET {', '.join(set_clauses)}, updated_at = now() "
            f"WHERE client_id = ${len(values)} RETURNING *"
        )
        row = await conn.fetchrow(query, *values)

    # Ticking the last step of a guide ticks its launch checklist item (the
    # client's To Do tab) right away, not on the next 10-minute autocheck.
    if "guide_progress" in fields:
        await guide_autocheck.sync_launch_checklist(client_id)

    # Saving a new Meta Page ID wires up its Lead Ads relay automatically.
    # A failure here (usually Page access not granted yet) never fails the
    # save — it lands in lead_ads_error for the guide to show, with a
    # Connect button to retry once the manual steps are done.
    if fields.get("meta_page_id") and fields["meta_page_id"] != row["lead_ads_connected_page_id"]:
        await _connect_lead_ads(client_id)
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM client_marketing_config WHERE client_id = $1", client_id)
    # Same for a newly saved Calendly token: register the booking webhook
    # right away (booking alerts, reminders, and the Meta opener's
    # already-booked skip all depend on it). Failure lands in
    # calendly_webhook_error; the CONNECT WEBHOOK button retries.
    if fields.get("calendly_api_token"):
        await _connect_calendly_webhook(client_id)
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM client_marketing_config WHERE client_id = $1", client_id)
    return _decode_config(row)


async def _connect_lead_ads(client_id: int) -> str | None:
    """Runs make_leadgen.connect_page for this client's saved Page and records
    the outcome. Returns the error message, or None on success."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT cmc.meta_page_id, c.name FROM client_marketing_config cmc "
            "JOIN clients c ON c.id = cmc.client_id WHERE cmc.client_id = $1",
            client_id,
        )
    page_id = (row["meta_page_id"] or "").strip() if row else ""
    if not page_id:
        return "No Meta Page ID saved for this client yet — add it in the Paid Ad Creatives step."
    try:
        result = await make_leadgen.connect_page(page_id, row["name"])
    except Exception as e:
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE client_marketing_config SET lead_ads_error = $2, updated_at = now() WHERE client_id = $1",
                client_id, str(e),
            )
        return str(e)
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE client_marketing_config SET make_hook_id = $2, make_scenario_id = $3, "
            "lead_ads_connected_page_id = $4, lead_ads_error = NULL, updated_at = now() WHERE client_id = $1",
            client_id, result["hook_id"], result["scenario_id"], page_id,
        )
    return None


@router.post("/clients/{client_id}/marketing-config/connect-lead-ads")
async def connect_client_lead_ads(client_id: int):
    """Builds (or refreshes) this client's Make.com Facebook Lead Ads relay —
    see make_leadgen.py. Safe to re-click: an existing webhook/scenario for
    the Page is reused, never duplicated."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
        await _get_or_create_config(conn, client_id)
    error = await _connect_lead_ads(client_id)
    if error:
        raise HTTPException(400, error)
    return {"ok": True}


@router.post("/clients/{client_id}/marketing-config/provision-sms")
async def provision_sms_number(client_id: int, area_code: str | None = None):
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
    try:
        return _decode_config(await client_sms.provision_client_number(client_id, area_code=area_code))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


@router.post("/clients/{client_id}/marketing-config/take-number")
async def take_number_from_client(client_id: int, from_client_id: int):
    """Hand a former client's Twilio number (and its A2P registration, which
    stays attached to the number's own subaccount) to this client: the
    number is removed from the old client's config so nothing of theirs can
    send on it, saved on this one, and re-provisioned so its SMS/voice
    webhooks point here and this client gets voice keys in that subaccount.
    The A2P brand stays the old business's — re-register under this
    client's EIN when you can."""
    if from_client_id == client_id:
        raise HTTPException(400, "Pick a different client to take the number from")
    pool = await get_pool()
    async with pool.acquire() as conn:
        src = await conn.fetchrow(
            "SELECT twilio_subaccount_sid, twilio_number FROM client_marketing_config WHERE client_id = $1",
            from_client_id,
        )
        if not src or not src["twilio_number"] or not src["twilio_subaccount_sid"]:
            raise HTTPException(400, "That client has no Twilio number to hand over")
        await _get_or_create_config(conn, client_id)
        async with conn.transaction():
            await conn.execute(
                "UPDATE client_marketing_config SET twilio_number = NULL, updated_at = now() WHERE client_id = $1",
                from_client_id,
            )
            # Voice keys from this client's old subaccount can't mint tokens in
            # the new one; provisioning recreates them when they don't belong.
            await conn.execute(
                "UPDATE client_marketing_config SET twilio_subaccount_sid = $2, twilio_number = $3, "
                "updated_at = now() WHERE client_id = $1",
                client_id, src["twilio_subaccount_sid"], src["twilio_number"],
            )
    try:
        return _decode_config(await client_sms.provision_client_number(client_id))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


@router.post("/clients/{client_id}/marketing-config/shared-number")
async def join_shared_number(client_id: int):
    """Move this client onto the shared, already A2P-registered number
    (shared_number.py). Unlike take-number, every other client keeps it too;
    inbound texts and calls are routed by sender."""
    import shared_number
    try:
        return _decode_config(await shared_number.join(client_id))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


@router.post("/clients/{client_id}/marketing-config/autocheck")
async def autocheck_guide(client_id: int):
    """Tick the network-proven Marketing Setup steps (guide_autocheck.py).
    Returns the newly ticked step ids."""
    return {"ticked": await guide_autocheck.autocheck(client_id)}


# ---- Marketing Setup v2 (setup_steps.py / setup_automation.py) ----

@router.get("/clients/{client_id}/setup")
async def get_setup(client_id: int):
    import setup_steps
    st = await setup_steps.status(client_id)
    if not st:
        raise HTTPException(404, "Client not found")
    return st


@router.put("/clients/{client_id}/setup/steps/{step_id}")
async def tick_setup_step(client_id: int, step_id: str, body: dict):
    import setup_steps
    try:
        await setup_steps.set_tick(client_id, step_id, bool(body.get("done")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    await guide_autocheck.sync_launch_checklist(client_id)
    return await setup_steps.status(client_id)


@router.put("/clients/{client_id}/setup/package")
async def set_setup_package(client_id: int, body: dict):
    import setup_steps
    pkg = body.get("package")
    if pkg not in ("growth", "foundations"):
        raise HTTPException(400, "package must be growth or foundations")
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE clients SET service_package = $2 WHERE id = $1", client_id, pkg)
    return await setup_steps.status(client_id)


@router.get("/clients/{client_id}/visit-facts")
async def visit_facts_get(client_id: int):
    """What the clinic wrote about their visit at portal intake (the ad skills pull this)."""
    import visit_facts
    pool = await get_pool()
    async with pool.acquire() as conn:
        if not await conn.fetchval("SELECT 1 FROM clients WHERE id = $1", client_id):
            raise HTTPException(404, "No such client")
    facts = await visit_facts.get(client_id)
    return {**facts, "prompt_block": visit_facts.prompt_block(facts)}


@router.post("/clients/{client_id}/funnel-vsl/presign")
async def funnel_vsl_presign(client_id: int):
    import r2_storage
    if not r2_storage.is_configured():
        raise HTTPException(503, "R2 is not configured")
    key = r2_storage.make_key(client_id, "funnel-vsl.mp4")
    return {"r2_key": key, "upload_url": r2_storage.presign_put(key, "video/mp4")}


@router.get("/clients/{client_id}/funnel-vsl")
async def funnel_vsl_state(client_id: int):
    import funnel_vsl
    return await funnel_vsl.get(client_id) or {"enabled": False}


@router.put("/clients/{client_id}/funnel-vsl")
async def funnel_vsl_attach(client_id: int, body: dict):
    """The approval gate: Dylan watched the render, this puts it live in the funnel hero."""
    import funnel_vsl
    try:
        await funnel_vsl.attach(client_id, (body.get("r2_key") or "").strip())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.delete("/clients/{client_id}/funnel-vsl")
async def funnel_vsl_detach(client_id: int):
    import funnel_vsl
    await funnel_vsl.detach(client_id)
    return {"ok": True}


@router.get("/clients/{client_id}/funnel-vsl-build")
async def funnel_vsl_build_state(client_id: int):
    import vsl_build
    return await vsl_build.get_state(client_id)


@router.post("/clients/{client_id}/funnel-vsl-build/{action}")
async def funnel_vsl_build_action(client_id: int, action: str, body: dict | None = None):
    """draft | save-script | approve-script (gate 1) | attach (gate 2) | detach | reset."""
    import vsl_build as vb
    try:
        if action == "draft":
            await vb.start_draft(client_id)
        elif action == "save-script":
            await vb.save_spec(client_id, (body or {}).get("spec"))
        elif action == "approve-script":
            await vb.approve_script(client_id)
        elif action == "attach":
            return {"ok": True, **await vb.attach(client_id)}
        elif action == "detach":
            await vb.detach(client_id)
        elif action == "reset":
            await vb.reset(client_id)
        else:
            raise HTTPException(404, "unknown action")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.get("/lead-call-board")
async def lead_call_board():
    import self_call
    return await self_call.board()


@router.get("/clients/{client_id}/self-call")
async def self_call_status(client_id: int):
    import self_call
    return await self_call.summary(client_id)


@router.put("/clients/{client_id}/self-call")
async def self_call_set(client_id: int, body: dict):
    """Dylan: switch a client's first-call mode (ai/self) or clear a guarantee forfeit he decides to honor."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        if body.get("mode") in ("ai", "self"):
            await conn.execute(
                """UPDATE clients SET lead_call_mode = $2,
                       lead_call_mode_since = CASE WHEN $2 = 'self' AND lead_call_mode <> 'self' THEN now()
                                                   WHEN $2 = 'ai' THEN NULL ELSE lead_call_mode_since END WHERE id = $1""",
                client_id, body["mode"])
        if body.get("clear_forfeit"):
            await conn.execute(
                "UPDATE clients SET guarantee_forfeited_at = NULL, guarantee_forfeit_reason = NULL WHERE id = $1", client_id)
    import self_call
    return await self_call.summary(client_id)


@router.get("/client-services")
async def list_client_services():
    import client_services
    return client_services.ALL_SERVICES


@router.put("/clients/{client_id}/setup/services")
async def set_setup_services(client_id: int, body: dict):
    """Dylan's override of the services the client picked on their portal intake."""
    import setup_steps
    await setup_steps.set_services(client_id, body.get("services") or [])
    await guide_autocheck.sync_launch_checklist(client_id)
    return await setup_steps.status(client_id)


@router.put("/clients/{client_id}/setup/intake")
async def set_setup_intake(client_id: int, body: dict):
    """ask=true: the client's portal opens on the intake again (answers prefilled)."""
    import setup_steps
    await setup_steps.ask_intake_again(client_id, bool(body.get("ask")))
    return await setup_steps.status(client_id)


async def _setup_action(fn, client_id: int):
    try:
        return await fn(client_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        print(f"[setup] {fn.__name__} failed for client {client_id}: {e}", flush=True)
        raise HTTPException(502, str(e)[:400])


@router.post("/clients/{client_id}/setup/instant-form")
async def setup_instant_form(client_id: int):
    import setup_automation
    return await _setup_action(setup_automation.create_instant_form, client_id)


@router.post("/clients/{client_id}/setup/booking-autofill")
async def setup_booking_autofill(client_id: int):
    import setup_automation
    status, detail = await _setup_action(setup_automation.autosetup_booking, client_id)
    return {"status": status, "detail": detail}


@router.post("/clients/{client_id}/setup/voice-agent")
async def setup_voice_agent(client_id: int):
    import client_voice_agent
    return await _setup_action(client_voice_agent.sync_agent, client_id)


@router.post("/clients/{client_id}/setup/test")
async def setup_run_test(client_id: int):
    import setup_automation
    return await _setup_action(setup_automation.run_test, client_id)


@router.post("/clients/{client_id}/setup/test/cleanup")
async def setup_cleanup_test(client_id: int):
    import setup_automation
    return await _setup_action(setup_automation.cleanup_test, client_id)


@router.get("/clients/{client_id}/funnel")
async def client_funnel_report(client_id: int, period: str = "month"):
    """Same full-funnel report the client sees on their portal's Analytics tab."""
    import client_funnel
    try:
        return await client_funnel.build_funnel(client_id, period)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/clients/{client_id}/marketing-config/sync-meta-ads")
async def sync_client_meta_ads_now(client_id: int, days_back: int = 3):
    """Manual trigger for testing/verification — same code path as the
    scheduled daily sync (meta_ads.sync_meta_ad_stats), scoped to one client
    and surfacing the specific reason it didn't work (no token yet, no ad
    account id saved, or the Graph API's own error) instead of that only
    ever reaching Railway's logs.

    days_back defaults to the daily job's normal 3-day trailing window, but
    can be widened (e.g. ?days_back=30) for a one-time historical backfill —
    the daily job never fills in days from before it started running for a
    given client, so a client whose ads predate this pipeline going live
    needs one manual wider-window sync to pull in that history."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
    try:
        days_synced = await meta_ads.sync_one_client_now(client_id, days_back=days_back)
    except Exception as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "days_synced": days_synced}


def _cap_row(row) -> dict | None:
    if not row:
        return None
    d = dict(row)
    for k in ("cap", "last_spend"):
        d[k] = float(d[k]) if d[k] is not None else None
    if isinstance(d.get("paused_campaigns"), str):
        d["paused_campaigns"] = json.loads(d["paused_campaigns"])
    d["campaign_ids"] = list(d.get("campaign_ids") or [])
    return d


@router.get("/clients/{client_id}/ad-spend-cap")
async def get_ad_spend_cap(client_id: int):
    """The client's Meta ad spend cap (ad_spend_caps.py) or null."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM ad_spend_caps WHERE client_id = $1", client_id)
        account = await conn.fetchval(
            "SELECT meta_ad_account_id FROM client_marketing_config WHERE client_id = $1", client_id,
        )
    return {"cap": _cap_row(row), "meta_ad_account_id": account}


@router.get("/clients/{client_id}/ad-spend-cap/campaigns")
async def list_ad_spend_cap_campaigns(client_id: int):
    """The client's Meta campaigns, for picking which ones the cap covers."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        account = await conn.fetchval(
            "SELECT meta_ad_account_id FROM client_marketing_config WHERE client_id = $1", client_id,
        )
    account = (account or "").strip().removeprefix("act_")
    if not account:
        raise HTTPException(400, "No Meta Ad Account ID saved for this client yet.")
    try:
        return {"campaigns": await ad_spend_caps.list_campaigns(account)}
    except ad_spend_caps.CapError as e:
        raise HTTPException(400, str(e))


@router.put("/clients/{client_id}/ad-spend-cap")
async def save_ad_spend_cap(client_id: int, payload: dict):
    """Body: {cap, start_date (YYYY-MM-DD or null), campaign_ids [], enabled}.
    Raising the cap above current spend clears the paused state, and above
    80% of spend re-arms the warning. Checks spend right away."""
    from datetime import date as _date
    try:
        cap = round(float(payload.get("cap")), 2)
    except (TypeError, ValueError):
        raise HTTPException(400, "Enter the ad spend cap in dollars.")
    if cap <= 0:
        raise HTTPException(400, "The cap must be more than $0.")
    start = payload.get("start_date") or None
    try:
        start = _date.fromisoformat(start) if start else None
    except ValueError:
        raise HTTPException(400, "Start date must be YYYY-MM-DD.")
    ids = [str(c).strip() for c in (payload.get("campaign_ids") or []) if str(c).strip()]
    enabled = bool(payload.get("enabled", True))
    pool = await get_pool()
    async with pool.acquire() as conn:
        if not await conn.fetchval("SELECT 1 FROM clients WHERE id = $1", client_id):
            raise HTTPException(404, "Client not found")
        await conn.execute(
            """
            INSERT INTO ad_spend_caps (client_id, cap, start_date, campaign_ids, enabled, updated_at)
            VALUES ($1, $2, $3, $4, $5, now())
            ON CONFLICT (client_id) DO UPDATE SET
                cap = EXCLUDED.cap, start_date = EXCLUDED.start_date,
                campaign_ids = EXCLUDED.campaign_ids, enabled = EXCLUDED.enabled, updated_at = now(),
                -- scope changed: the old spend figure no longer applies
                last_spend = CASE WHEN ad_spend_caps.start_date IS NOT DISTINCT FROM EXCLUDED.start_date
                                   AND ad_spend_caps.campaign_ids = EXCLUDED.campaign_ids
                                  THEN ad_spend_caps.last_spend END,
                paused_at = CASE WHEN EXCLUDED.cap > COALESCE(ad_spend_caps.last_spend, 0) THEN NULL
                                 ELSE ad_spend_caps.paused_at END,
                warned_at = CASE WHEN EXCLUDED.cap * 0.8 > COALESCE(ad_spend_caps.last_spend, 0) THEN NULL
                                 ELSE ad_spend_caps.warned_at END
            """,
            client_id, cap, start, ids, enabled,
        )
    check_error = None
    try:
        await ad_spend_caps.check_client(client_id)
    except ad_spend_caps.CapError as e:
        check_error = str(e)
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM ad_spend_caps WHERE client_id = $1", client_id)
    return {"cap": _cap_row(row), "check_error": check_error}


@router.post("/clients/{client_id}/ad-spend-cap/check")
async def check_ad_spend_cap_now(client_id: int):
    try:
        await ad_spend_caps.check_client(client_id)
    except ad_spend_caps.CapError as e:
        raise HTTPException(400, str(e))
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM ad_spend_caps WHERE client_id = $1", client_id)
    return {"cap": _cap_row(row)}


@router.delete("/clients/{client_id}/ad-spend-cap")
async def delete_ad_spend_cap(client_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM ad_spend_caps WHERE client_id = $1", client_id)
    return {"ok": True}


@router.post("/clients/{client_id}/marketing-config/connect-calendly-webhook")
async def connect_client_calendly_webhook(client_id: int):
    """Registers (or re-registers) this client's Calendly webhook — real
    bookings on their Calendly link then automatically create the
    appointment_reminders row that drives their No Show reminder sequence
    (client_appointment_reminders.py), instead of a rep entering it
    manually. Requires calendly_api_token already saved (Marketing Setup's
    Response AI step). See routers/calendly_webhooks.py for the receiving
    side."""
    error = await _connect_calendly_webhook(client_id)
    if error:
        raise HTTPException(400, error)
    return {"ok": True}


@router.post("/clients/{client_id}/marketing-config/resync-calendly")
async def resync_client_calendly(client_id: int):
    """Imports upcoming bookings on the client's Calendly link that the
    webhook never recorded. Safe to re-run: events already on file are
    skipped. See calendly_webhooks.resync_client_bookings."""
    from routers.calendly_webhooks import resync_client_bookings
    return await resync_client_bookings(client_id)


async def _connect_calendly_webhook(client_id: int) -> str | None:
    """Registers the client's Calendly webhook and records the outcome
    (calendly_webhook_uri/signing_key, or calendly_webhook_error). Returns
    the error message, or None on success."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        config = await conn.fetchrow(
            "SELECT calendly_api_token FROM client_marketing_config WHERE client_id = $1", client_id,
        )
    token = config["calendly_api_token"] if config else None
    error = None
    if not token:
        error = "No Calendly API token saved for this client yet — add one first."
    base = dialer_engine.base_url()
    if not error and not base:
        error = "DASHBOARD_URL not set — can't build a callback URL."
    result = None
    if not error:
        try:
            org_uri = await calendly_integration.get_organization_uri(token)
            result = await calendly_integration.register_webhook(
                token, f"{base}/webhooks/calendly/client/{client_id}", org_uri,
            )
        except Exception as e:
            error = str(e)

    async with pool.acquire() as conn:
        if result:
            await conn.execute(
                "UPDATE client_marketing_config SET calendly_webhook_uri = $2, "
                "calendly_webhook_signing_key = $3, calendly_webhook_error = NULL, updated_at = now() "
                "WHERE client_id = $1",
                client_id, result["uri"], result["signing_key"],
            )
        else:
            await conn.execute(
                "UPDATE client_marketing_config SET calendly_webhook_error = $2, updated_at = now() WHERE client_id = $1",
                client_id, error,
            )
    return error


@router.post("/clients/{client_id}/response-ai/reset-test")
async def reset_response_ai_test(client_id: int, phone: str = Query(...)):
    """Testing convenience: wipes the client_lead_conversations row and that
    phone's client_sms_messages history for this client, so re-texting the
    number starts response_ai.py fresh — no escalated/booked state or prior
    message context carried over from an earlier test run. Matches on the
    last 10 digits (same normalization dialer_webhooks.py uses for phone
    lookups) rather than an exact string, since client_lead_conversations
    stores E.164 (+1...) but someone testing this might paste the number
    with or without the country code/formatting — an exact-match miss here
    silently "succeeds" with messages_deleted=0, which looks like nothing
    happened."""
    digits = "".join(c for c in phone if c.isdigit())[-10:]
    if not digits:
        raise HTTPException(400, "phone must contain at least 10 digits")

    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
        await conn.execute(
            "DELETE FROM client_lead_conversations WHERE client_id = $1 "
            "AND right(regexp_replace(phone, '\\D', '', 'g'), 10) = $2",
            client_id, digits,
        )
        deleted = await conn.fetchval(
            "WITH d AS (DELETE FROM client_sms_messages WHERE client_id = $1 "
            "AND (right(regexp_replace(from_number, '\\D', '', 'g'), 10) = $2 "
            "OR right(regexp_replace(to_number, '\\D', '', 'g'), 10) = $2) RETURNING id) "
            "SELECT count(*) FROM d",
            client_id, digits,
        )
    return {"ok": True, "messages_deleted": deleted}


@router.post("/clients/{client_id}/marketing-config/generate-response-ai-context")
async def generate_response_ai_context(client_id: int):
    """Drafts a response_ai_context suggestion from everything already on
    file for this client (onboarding answers, linked contact info, uploaded
    PDFs/docx) — see context_gen.py. Returns the draft only; nothing is
    saved here, the admin reviews/edits it in the UI before saving via the
    existing PUT /marketing-config."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
    try:
        context = await context_gen.generate_context(client_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"context": context}


@router.post("/clients/{client_id}/marketing-config/autosetup")
async def run_marketing_autosetup(client_id: int):
    """Re-runs the automatic Marketing Setup that fires on Closed
    (client_autosetup.py) in the background. Only fills what's still empty;
    poll GET /marketing-config for progress in its `autosetup` field."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
    client_autosetup.kick_off(client_id, force=True)
    return {"ok": True}


@router.get("/clients/{client_id}/sms-sequence")
async def get_client_sms_sequence(client_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
        row = await conn.fetchrow(
            "SELECT * FROM client_sms_sequences WHERE client_id = $1", client_id
        )
        if row:
            return dict(row)
        row = await conn.fetchrow(
            "INSERT INTO client_sms_sequences (client_id) VALUES ($1) RETURNING *",
            client_id,
        )
        return dict(row)


@router.put("/clients/{client_id}/sms-sequence")
async def update_client_sms_sequence(client_id: int, body: ClientSmsSequenceUpdate):
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
        await conn.execute(
            "INSERT INTO client_sms_sequences (client_id) VALUES ($1) "
            "ON CONFLICT (client_id) DO NOTHING",
            client_id,
        )

        fields = body.model_dump(exclude_unset=True)
        if not fields:
            row = await conn.fetchrow(
                "SELECT * FROM client_sms_sequences WHERE client_id = $1", client_id
            )
            return dict(row)

        set_clauses = []
        values = []
        for i, (key, value) in enumerate(fields.items(), start=1):
            set_clauses.append(f"{key} = ${i}")
            values.append(value)
        values.append(client_id)
        query = (
            f"UPDATE client_sms_sequences SET {', '.join(set_clauses)}, updated_at = now() "
            f"WHERE client_id = ${len(values)} RETURNING *"
        )
        row = await conn.fetchrow(query, *values)
        return dict(row)


@router.get("/clients/{client_id}/reminder-windows")
async def get_reminder_windows(client_id: int):
    import client_appointment_reminders as car
    pool = await get_pool()
    async with pool.acquire() as conn:
        return {"hours": await car.window_hours(conn, client_id)}


@router.put("/clients/{client_id}/reminder-windows")
async def set_reminder_windows(client_id: int, body: dict):
    """Hours before the visit for each reminder touch, e.g. [72, 24]. null/empty = default 24/6/1."""
    hours = body.get("hours")
    if hours in (None, []):
        hours = None
    elif (not isinstance(hours, list) or len(hours) > 3
          or not all(isinstance(h, int) and not isinstance(h, bool) and 0 < h <= 336 for h in hours)
          or hours != sorted(hours, reverse=True)):
        raise HTTPException(400, "hours must be up to 3 whole numbers, largest first (e.g. [72, 24])")
    pool = await get_pool()
    async with pool.acquire() as conn:
        res = await conn.execute(
            "UPDATE client_marketing_config SET reminder_window_hours = $2 WHERE client_id = $1", client_id, hours)
    if res == "UPDATE 0":
        raise HTTPException(404, "Client has no marketing config")
    return {"ok": True, "hours": hours}


@router.get("/clients/{client_id}/sms-messages")
async def list_client_sms_messages(client_id: int, limit: int = 200):
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id FROM clients WHERE id = $1", client_id)
        if not client:
            raise HTTPException(404, "Client not found")
        rows = await conn.fetch(
            "SELECT * FROM client_sms_messages WHERE client_id = $1 "
            "ORDER BY created_at DESC LIMIT $2",
            client_id, limit,
        )
        return [dict(r) for r in rows]



# ---- Response AI: lessons + funnel stats (Clients -> Agent tab) -------------

@router.get("/clients/{client_id}/ai-lessons")
async def list_ai_lessons(client_id: int):
    return await client_ai_lessons.list_lessons(client_id)


@router.patch("/clients/{client_id}/ai-lessons/{lesson_id}")
async def update_ai_lesson(client_id: int, lesson_id: int, body: dict):
    try:
        row = await client_ai_lessons.update_lesson(client_id, lesson_id, body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not row:
        raise HTTPException(404, "Lesson not found")
    return row


@router.delete("/clients/{client_id}/ai-lessons/{lesson_id}")
async def delete_ai_lesson(client_id: int, lesson_id: int):
    if not await client_ai_lessons.delete_lesson(client_id, lesson_id):
        raise HTTPException(404, "Lesson not found")
    return {"ok": True}


# An AI or manual text that offers a clock time ("2:00pm", "5:45 PM").
_TIME_OFFER_RE = r"\m[0-9]{1,2}(:[0-9]{2})? ?(am|pm)\M"


@router.get("/clients/{client_id}/ai-stats")
async def response_ai_stats(client_id: int, days: int | None = Query(None, ge=1, le=365)):
    """The response AI's funnel per lead: texted -> replied -> offered times
    -> booked -> showed, plus where the rest ended up. `days` limits it to
    leads created in that window. Booked uses the follow-up sequence's own
    definition (an appointment on file, a booked tag/status, or the AI's
    booking), so it counts self-booked leads too; ai_booked is just the ones
    the agent booked in-thread."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            rf"""
            WITH m AS (
                SELECT *, right(regexp_replace(CASE WHEN direction = 'outbound' THEN to_number ELSE from_number END,
                                               '\D', '', 'g'), 10) AS lead10
                FROM client_sms_messages WHERE client_id = $1
            ),
            leads AS (
                SELECT c.id,
                    EXISTS (SELECT 1 FROM m WHERE m.lead10 = right(regexp_replace(c.phone, '\D', '', 'g'), 10)
                            AND m.direction = 'inbound') AS replied,
                    EXISTS (SELECT 1 FROM m WHERE m.lead10 = right(regexp_replace(c.phone, '\D', '', 'g'), 10)
                            AND m.direction = 'outbound' AND coalesce(m.stage, 'ai_reply') IN ('ai_reply', 'manual_reply')
                            AND m.body ~* '{_TIME_OFFER_RE}') AS offered,
                    {client_followup_sequence._BOOKED_SQL} AS booked,
                    EXISTS (SELECT 1 FROM appointment_reminders a WHERE a.contact_id = c.id AND a.outcome_show = 'show') AS showed,
                    (SELECT clc.status FROM client_lead_conversations clc WHERE clc.client_id = c.client_id
                       AND right(regexp_replace(clc.phone, '\D', '', 'g'), 10) = right(regexp_replace(c.phone, '\D', '', 'g'), 10)
                     LIMIT 1) AS ai_status,
                    EXISTS (SELECT 1 FROM unnest(coalesce(c.tags, '{{}}')) t
                            WHERE lower(regexp_replace(t, '[^A-Za-z]', '', 'g')) = 'unqualified') AS unqualified
                FROM contacts c
                WHERE c.client_id = $1 AND NOT c.is_client_anchor AND coalesce(c.phone, '') != ''
                  AND ($2::int IS NULL OR c.created_at > now() - make_interval(days => $2::int))
                  AND EXISTS (SELECT 1 FROM m WHERE m.lead10 = right(regexp_replace(c.phone, '\D', '', 'g'), 10))
            )
            SELECT count(*) AS leads,
                   count(*) FILTER (WHERE replied) AS replied,
                   count(*) FILTER (WHERE offered) AS offered_times,
                   count(*) FILTER (WHERE booked) AS booked,
                   count(*) FILTER (WHERE ai_status = 'booked') AS ai_booked,
                   count(*) FILTER (WHERE showed) AS showed,
                   count(*) FILTER (WHERE unqualified) AS unqualified,
                   count(*) FILTER (WHERE ai_status = 'escalated') AS escalated,
                   count(*) FILTER (WHERE ai_status = 'closed') AS closed
            FROM leads
            """,
            client_id, days,
        )
        pending = await conn.fetchval(
            "SELECT count(*) FROM client_ai_lessons WHERE client_id = $1 AND status = 'pending'", client_id,
        )
    out = dict(row)
    out["lessons_pending"] = pending
    return out
