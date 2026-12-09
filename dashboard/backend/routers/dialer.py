"""
Dialer router — auth-protected endpoints for the DialerPanel UI.

  GET  /api/dialer/token         — Twilio access token for Twilio.Device
  GET  /api/dialer/session       — live session state (polled every 1s by frontend)
  POST /api/dialer/session/init  — start session, load leads into engine
  POST /api/dialer/dial-batch    — dial next batch of leads
  GET  /api/dialer/queue         — leads waiting in the current session's queue
  POST /api/dialer/classify      — log disposition after a call
  POST /api/dialer/end-call      — hang up the active bridged call
  POST /api/dialer/gatekeeper/connect  — redirect held gatekeeper into conference
  POST /api/dialer/gatekeeper/decline  — hang up held gatekeeper
  POST /api/dialer/set-lines     — update max parallel lines
  POST /api/dialer/end-session   — request session end
  GET  /api/dialer/script        — the default Call Script's text (read-only; see below)
  GET  /api/dialer/info-template — "Send Info" SMS/email templates
  PUT  /api/dialer/info-template — save "Send Info" SMS/email templates
  GET/PUT /api/dialer/gatekeeper-deferral-template — "Gatekeeper Deferral" email template
  GET  /api/send-info-queue      — pending Send Info Loom queue entries
  POST /api/send-info-queue/{id}/complete — report a generated video, sends the SMS/email
  POST /api/send-info-queue/{id}/fail     — report generation failure
  GET  /api/dialer/no-show-template — "No Show" SMS/email templates
  PUT  /api/dialer/no-show-template — save "No Show" SMS/email templates
  GET  /api/dialer/cancel-template — "Cancellation" recovery SMS/email templates
  PUT  /api/dialer/cancel-template — save "Cancellation" recovery SMS/email templates
  GET  /api/dialer/dm-followup-template — "DM Follow-Up" SMS-only templates
  PUT  /api/dialer/dm-followup-template — save "DM Follow-Up" SMS-only templates
  GET  /api/dialer/reminder-template — appointment reminder SMS/email templates
  PUT  /api/dialer/reminder-template — save appointment reminder templates
  GET  /api/dialer/onboarding-template — "Onboarding Kickoff" welcome email template
  PUT  /api/dialer/onboarding-template — save "Onboarding Kickoff" welcome email template
  GET  /api/dialer/email-handoff-template — "Email Handoff" opener template
  PUT  /api/dialer/email-handoff-template — save "Email Handoff" opener template

SMS outreach sequences moved to their own table/router — see
routers/sms_sequences.py (GET/POST/PATCH/DELETE /api/sms-sequences).
Cold Call Scripts moved to their own table/router the same way — see
routers/cold_call_scripts.py (GET/POST/PATCH/DELETE /api/cold-call-scripts).
"""

import json
import os
import pathlib
import time as _time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException

import cancel_sequence
import client_booking_notification
import dialer_engine as engine
import dm_followup_sequence
import email_handoff_sequence
import integrations
import no_show_sequence
import post_call_followup
import onboarding_sequence
import reminder_engine
import send_info_queue
from db import get_pool
from models import DISPOSITION_TO_STATUS
from routers import sms as sms_router

router = APIRouter()

_CONFIG_FILE = pathlib.Path(__file__).parent.parent / "dialer_config.json"

# Shared eligibility filter for the dialer queue: has a phone number, is
# actively a dialer lead (or a logged voicemail — still eligible, just gated
# by cooldown), isn't tagged not-qualified or not-interested (permanent
# exclusions regardless of status), either past its 6h cooldown or its
# follow-up date has arrived, and isn't a client's own portal-managed lead
# (client_id set and not the anchor contact) — those belong to that
# client's own CRM/leads, not DigiGrowth's internal dialer queue. The
# anchor contact (client_id set but is_client_anchor=true) is exempt since
# that's Dylan's own sales-pipeline contact for that business, not a lead
# generated for the client's own campaign.
_ELIGIBLE_WHERE = """
    phone IS NOT NULL
    AND phone <> ''
    AND status IN ('dialer-lead', 'voicemail')
    AND NOT (tags && ARRAY['not-qualified', 'not-interested'])
    AND (client_id IS NULL OR is_client_anchor)
    AND (
      (follow_up_at IS NULL     AND (last_called_at IS NULL OR last_called_at < now() - interval '6 hours'))
      OR
      (follow_up_at IS NOT NULL AND follow_up_at <= now())
    )
"""


def _load_dialer_config() -> dict:
    try:
        with open(_CONFIG_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def _row_to_lead(r) -> dict:
    return {
        "contact_id": str(r["id"]),
        "phone":      r["phone"],
        "business":   r["business"] or "",
        "owner":      r["owner"] or "",
        "grade":      r["grade"] or "",
        "opener":     r["opener"] or "",
        "email":      r["email"] or "",
        "website":    r["website"] or "",
        "city":       r["city"] or "",
        "state":      r["state"] or "",
        "attempts":   r["call_attempts"],
        "notes":      r["notes"] or "",
    }


# ── Twilio access token (browser Twilio.Device) ───────────────────────────────

@router.get("/dialer/token")
async def get_token():
    from twilio.jwt.access_token import AccessToken
    from twilio.jwt.access_token.grants import VoiceGrant

    account_sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
    api_key     = os.environ.get("TWILIO_API_KEY_SID", "")
    api_secret  = os.environ.get("TWILIO_API_KEY_SECRET", "")
    app_sid     = os.environ.get("TWILIO_TWIML_APP_SID", "")

    if not all([account_sid, api_key, api_secret, app_sid]):
        raise HTTPException(
            status_code=500,
            detail="Missing Twilio env vars: TWILIO_API_KEY_SID, TWILIO_API_KEY_SECRET, TWILIO_TWIML_APP_SID",
        )

    token = AccessToken(account_sid, api_key, api_secret, identity="agent", ttl=3600)
    grant = VoiceGrant(outgoing_application_sid=app_sid, incoming_allow=True)
    token.add_grant(grant)
    return {"token": token.to_jwt()}


# Call script is now editable from Business Resources → Outreach Templates
# as a list of named Cold Call Scripts (routers/cold_call_scripts.py); this
# endpoint stays as a read-only convenience for DialerPanel.jsx, which just
# needs the current default script's full text to fill and display during a
# live call — it never edits it directly.
@router.get("/dialer/script")
async def get_script():
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM cold_call_scripts WHERE is_default = true LIMIT 1")
    if not row:
        return {"script": "", "name": None, "sections": {}}
    sections = {k: row[k] or "" for k in ("opener", "intro", "main_body", "close")}
    # "script" (joined) kept for any other/older consumer; DialerPanel.jsx
    # itself now reads "sections" directly to show each one in its own box,
    # matching how they're edited in Business Resources → Outreach Templates.
    script = "\n\n".join(s for s in sections.values() if s.strip())
    return {"script": script, "name": row["name"], "sections": sections}


# ── "Send Info" disposition templates (edited from Business Resources ────────
# → Outreach Templates). Stored in the same key/value table as the call
# script; sms.send_info_message() and integrations.send_info_email() read
# these keys at send time, falling back to their hardcoded defaults if a key
# has never been saved.

@router.get("/dialer/info-template")
async def get_info_template():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key IN "
            "('info_sms', 'info_email_subject', 'info_email_body', 'info_category')"
        )
    values = {r["key"]: r["value"] for r in rows}
    return {
        "sms":           values.get("info_sms", sms_router.INFO_MESSAGE),
        "email_subject": values.get("info_email_subject", integrations.INFO_EMAIL_SUBJECT),
        "email_body":    values.get("info_email_body", integrations.INFO_EMAIL_BODY),
        "category":      values.get("info_category") or "General",
    }


@router.put("/dialer/info-template")
async def save_info_template(body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        for key, value in (
            ("info_sms", body.get("sms", "")),
            ("info_email_subject", body.get("email_subject", "")),
            ("info_email_body", body.get("email_body", "")),
            ("info_category", body.get("category", "General")),
        ):
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
                ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()
                """,
                key, value,
            )
    return {"ok": True}


# ── "Gatekeeper Deferral" email template (Business Resources → Outreach ─────
# Templates). Read by integrations.gatekeeper_deferral_email() at send time.

@router.get("/dialer/gatekeeper-deferral-template")
async def get_gatekeeper_deferral_template():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key IN "
            "('gk_deferral_email_subject', 'gk_deferral_email_body', 'gk_deferral_category')"
        )
    values = {r["key"]: r["value"] for r in rows}
    return {
        "email_subject": values.get("gk_deferral_email_subject") or integrations.GK_DEFERRAL_EMAIL_SUBJECT,
        "email_body":    values.get("gk_deferral_email_body") or integrations.GK_DEFERRAL_EMAIL_BODY,
        "category":      values.get("gk_deferral_category") or "General",
    }


@router.put("/dialer/gatekeeper-deferral-template")
async def save_gatekeeper_deferral_template(body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        for key, value in (
            ("gk_deferral_email_subject", body.get("email_subject", "")),
            ("gk_deferral_email_body", body.get("email_body", "")),
            ("gk_deferral_category", body.get("category", "General")),
        ):
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
                ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()
                """,
                key, value,
            )
    return {"ok": True}


# ── Send Info Loom queue (drained by a scheduled local Claude Code run — ────
# see send_info_queue.py's module docstring for why generation can't happen
# synchronously here). GET lists pending work for the outreach-video skill's
# Send Info Queue Mode; complete/fail report back once each item's done.

@router.get("/send-info-queue")
async def list_send_info_queue(status: str = "pending"):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT q.id, q.kind, q.status, q.watch_url, q.error, q.created_at, q.email_status, q.email_sent_at, "
            "c.id AS contact_id, c.business, c.owner, c.phone, c.email, c.website "
            "FROM send_info_loom_queue q JOIN contacts c ON c.id = q.contact_id "
            "WHERE q.status = $1 ORDER BY q.created_at",
            status,
        )
    return [dict(r) for r in rows]


@router.post("/send-info-queue/{queue_id}/complete")
async def complete_send_info_queue(queue_id: int, body: dict):
    watch_url = (body.get("watch_url") or "").strip()
    if not watch_url:
        raise HTTPException(status_code=400, detail="watch_url required")
    try:
        return await send_info_queue.complete(queue_id, watch_url)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/send-info-queue/{queue_id}/fail")
async def fail_send_info_queue(queue_id: int, body: dict):
    error = (body.get("error") or "").strip() or "unknown error"
    try:
        return await send_info_queue.fail(queue_id, error)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ── "No Show" 4-touch sequence templates (Business Resources → Outreach ─────
# Templates). Same key/value store as the editors above; no_show_sequence.py's
# send_due_touches() reads these same keys fresh at send time via
# no_show_sequence._get_templates(). Fired automatically after a rep marks an
# appointment's outcome "No Show" in the Appointments tab — see
# routers/appointments.py's PATCH handler.

@router.get("/dialer/no-show-template")
async def get_no_show_template():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(no_show_sequence.TEMPLATE_DEFAULTS.keys()) + ["no_show_category"],
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    result = {
        key: values.get(key, default)
        for key, default in no_show_sequence.TEMPLATE_DEFAULTS.items()
    }
    result["category"] = values.get("no_show_category") or "General"
    return result


@router.put("/dialer/no-show-template")
async def save_no_show_template(body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        for key in no_show_sequence.TEMPLATE_DEFAULTS:
            if key not in body:
                continue
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
                ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()
                """,
                key, body[key],
            )
        if "category" in body:
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ('no_show_category', $1, now())
                ON CONFLICT (key) DO UPDATE SET value = $1, updated_at = now()
                """,
                body["category"],
            )
    return {"ok": True}


# ── Post-call follow-up templates (Outreach Templates → Post-call follow-up) ─
# post_call_followup.py reads the same dialer_settings keys fresh at send time.

@router.get("/dialer/post-call-template")
async def get_post_call_template():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(post_call_followup.TEMPLATE_DEFAULTS) + ["post_call_category"],
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    result = {k: values.get(k, d) for k, d in post_call_followup.TEMPLATE_DEFAULTS.items()}
    result["category"] = values.get("post_call_category") or "General"
    return result


@router.put("/dialer/post-call-template")
async def save_post_call_template(body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        for key in post_call_followup.TEMPLATE_DEFAULTS:
            if key in body:
                await conn.execute(
                    """INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
                       ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()""",
                    key, body[key])
        if "category" in body:
            await conn.execute(
                """INSERT INTO dialer_settings (key, value, updated_at) VALUES ('post_call_category', $1, now())
                   ON CONFLICT (key) DO UPDATE SET value = $1, updated_at = now()""",
                body["category"])
    return {"ok": True}


# ── "Cancellation" 4-touch sequence templates (Business Resources → Outreach ─
# Templates). Same key/value store as the editors above; cancel_sequence.py's
# send_due_touches() reads these same keys fresh at send time via
# cancel_sequence._get_templates(). Fired automatically after a rep clicks
# Cancel on an appointment in the Appointments tab — see
# routers/appointments.py's cancel_appointment() handler.

@router.get("/dialer/cancel-template")
async def get_cancel_template():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(cancel_sequence.TEMPLATE_DEFAULTS.keys()) + ["cancel_category"],
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    result = {
        key: values.get(key, default)
        for key, default in cancel_sequence.TEMPLATE_DEFAULTS.items()
    }
    result["category"] = values.get("cancel_category") or "General"
    return result


@router.put("/dialer/cancel-template")
async def save_cancel_template(body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        for key in cancel_sequence.TEMPLATE_DEFAULTS:
            if key not in body:
                continue
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
                ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()
                """,
                key, body[key],
            )
        if "category" in body:
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ('cancel_category', $1, now())
                ON CONFLICT (key) DO UPDATE SET value = $1, updated_at = now()
                """,
                body["category"],
            )
    return {"ok": True}


# ── "Onboarding Kickoff" welcome email template (Business Resources → ───────
# Outreach Templates). Same key/value store as the editors above;
# onboarding_sequence.py's send_kickoff() reads these same keys fresh at send
# time via onboarding_sequence._get_templates(). Fired automatically the
# moment a rep marks an appointment's outcome "Closed" (won) in the
# Appointments tab — see routers/appointments.py's PATCH handler. Single
# email template, no per-touch loop (contrast with No Show/Cancel above).

@router.get("/dialer/onboarding-template")
async def get_onboarding_template():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(onboarding_sequence.TEMPLATE_DEFAULTS.keys()) + ["onboarding_category"],
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    result = {
        key: values.get(key, default)
        for key, default in onboarding_sequence.TEMPLATE_DEFAULTS.items()
    }
    result["category"] = values.get("onboarding_category") or "General"
    return result


@router.put("/dialer/onboarding-template")
async def save_onboarding_template(body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        for key in onboarding_sequence.TEMPLATE_DEFAULTS:
            if key not in body:
                continue
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
                ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()
                """,
                key, body[key],
            )
        if "category" in body:
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ('onboarding_category', $1, now())
                ON CONFLICT (key) DO UPDATE SET value = $1, updated_at = now()
                """,
                body["category"],
            )
    return {"ok": True}


# "Client Booking Alert" — the one-shot SMS sent to a CLIENT (business
# owner) the instant a new appointment is booked for one of their leads.
# See client_booking_notification.py's docstring. Distinct from every
# other template on this page: it's the only one addressed to the CLIENT
# rather than a prospect/lead.

@router.get("/dialer/client-booking-template")
async def get_client_booking_template():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(client_booking_notification.TEMPLATE_DEFAULTS.keys()) + ["client_booking_category"],
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    result = {
        key: values.get(key, default)
        for key, default in client_booking_notification.TEMPLATE_DEFAULTS.items()
    }
    result["category"] = values.get("client_booking_category") or "General"
    return result


@router.put("/dialer/client-booking-template")
async def save_client_booking_template(body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        for key in client_booking_notification.TEMPLATE_DEFAULTS:
            if key not in body:
                continue
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
                ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()
                """,
                key, body[key],
            )
        if "category" in body:
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ('client_booking_category', $1, now())
                ON CONFLICT (key) DO UPDATE SET value = $1, updated_at = now()
                """,
                body["category"],
            )
    return {"ok": True}


# ── "Email Handoff" opener template (Business Resources → Outreach ──────────
# Templates). Same key/value store as the editors above; a one-time copy of
# iterates email_handoff_sequence.TEMPLATE_DEFAULTS generically (touch1/2/3
# subject+body), so adding/renaming a touch there is the only backend change
# needed. All 3 touches auto-send — see email_handoff_sequence.py's
# send_due_touches(), enrolled from routers/crm.py the moment a contact's
# status is set to "email-handoff" (same status-transition sites as
# HANDOFF_STATUS/sms-handoff).

@router.get("/dialer/email-handoff-template")
async def get_email_handoff_template():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(email_handoff_sequence.TEMPLATE_DEFAULTS.keys()) + ["email_handoff_category"],
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    result = {
        key: values.get(key, default)
        for key, default in email_handoff_sequence.TEMPLATE_DEFAULTS.items()
    }
    result["category"] = values.get("email_handoff_category") or "General"
    return result


@router.put("/dialer/email-handoff-template")
async def save_email_handoff_template(body: dict):
    bad = sorted({
        tok for key in email_handoff_sequence.TEMPLATE_DEFAULTS if key in body
        for tok in email_handoff_sequence.unknown_tokens(body[key] or "")
    })
    if bad:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported merge field(s): {', '.join(bad)}. Use {{first_name}}, {{full_name}}, "
                   f"{{business}}, {{opener}}, {{link}}, or {{loom}}.",
        )
    pool = await get_pool()
    async with pool.acquire() as conn:
        for key in email_handoff_sequence.TEMPLATE_DEFAULTS:
            if key not in body:
                continue
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
                ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()
                """,
                key, body[key],
            )
        if "category" in body:
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ('email_handoff_category', $1, now())
                ON CONFLICT (key) DO UPDATE SET value = $1, updated_at = now()
                """,
                body["category"],
            )
    return {"ok": True}


@router.get("/dialer/email-handoff-active")
async def list_email_handoff_active():
    """Prospects still mid the Email Handoff sequence — backs the Outreach
    Templates tab's 'View Active Prospects' queue (EmailHandoffQueueModal.jsx),
    same idea as GET /dialer/dm-followup-active. Mirrors the send-side WHERE
    in email_handoff_sequence.send_due_touches(), narrowed to prospects who
    still have a touch left and haven't replied (real reply — auto-replies
    excluded, same as _has_replied — or a manual Replied tick), so a
    prospect drops off here automatically the moment the sequence stops."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT ehs.*, c.business, c.owner, c.email, s.mailbox_email
            FROM email_handoff_state ehs
            JOIN contacts c ON c.id = ehs.contact_id
            LEFT JOIN email_send_identities s ON s.id = ehs.identity_id
            WHERE c.status = $1 AND NOT c.email_opted_out AND ehs.stopped_at IS NULL
              AND ehs.touch3_sent_at IS NULL
              AND NOT (ehs.stage_replied AND ehs.stage_replied_manual)
              AND NOT EXISTS (
                  SELECT 1 FROM email_messages em
                  WHERE em.contact_id = c.id AND em.direction = 'inbound' AND NOT em.is_auto_reply
              )
            ORDER BY ehs.enrolled_at ASC
            """,
            email_handoff_sequence.EMAIL_HANDOFF_STATUS,
        )

    touches = email_handoff_sequence._TOUCHES
    total = len(touches)
    results = []
    for r in rows:
        row = dict(r)
        sent_count = sum(1 for _, col, _, _ in touches if row.get(col) is not None)
        next_due = None
        for _touch_num, sent_col, ref_col, delay in touches:
            if row.get(sent_col) is not None:
                continue
            reference = row["enrolled_at"] if ref_col is None else row.get(ref_col)
            if _touch_num == 1 and row.get("send_immediately"):
                delay = timedelta(0)  # manual enrollment — see email_handoff_sequence.py
            if reference is not None:
                next_due = reference + delay
            break
        results.append({
            **row,
            "touches_sent": sent_count,
            "touches_total": total,
            "step_label": f"Touch {sent_count} of {total} sent" if sent_count else "Countdown to Touch 1",
            "next_touch_due_at": next_due,
        })
    return results


@router.post("/dialer/email-handoff-active/{contact_id}")
async def add_email_handoff_active(contact_id: str):
    """Manually enroll (or restart) a prospect in the Email Handoff sequence.
    Sets status to email-handoff and calls enroll() directly — a PATCH of
    status alone wouldn't fire enrollment for a contact that's already in
    email-handoff status but was never enrolled."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        contact = await conn.fetchrow("SELECT * FROM contacts WHERE id = $1", contact_id)
        if not contact:
            raise HTTPException(status_code=404, detail="Contact not found")
        if not (contact["email"] or "").strip():
            raise HTTPException(status_code=400, detail="No email on file for this contact.")
        if contact["email_opted_out"]:
            raise HTTPException(status_code=400, detail="This contact unsubscribed from outreach email.")
        await conn.execute(
            "UPDATE contacts SET status = $2, updated_at = now() WHERE id = $1",
            contact_id, email_handoff_sequence.EMAIL_HANDOFF_STATUS,
        )
    await email_handoff_sequence.enroll(dict(contact), immediate=True)
    return {"ok": True}


@router.post("/dialer/email-handoff-test/{contact_id}")
async def email_handoff_test_send(contact_id: str, body: dict | None = None):
    """Send one Email Handoff touch to a contact immediately, as a test (see
    email_handoff_sequence.send_test). Body (all optional): {"touch":
    "touch1"|"touch2"|"touch3", "subject": "...", "body": "...", "to": "..."}
    — subject/body override the saved template, for previewing a draft; "to"
    sends the contact's version to a seed address instead. Can take a
    minute or two when it has to build the {loom} video first."""
    body = body or {}
    try:
        return await email_handoff_sequence.send_test(
            contact_id, body.get("touch") or "touch1", body.get("subject"), body.get("body"), body.get("to"),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"test send failed: {e}")


@router.delete("/dialer/email-handoff-active/{contact_id}")
async def remove_email_handoff_active(contact_id: str):
    """Pull a prospect out of the Email Handoff sequence — no further
    touches. Leaves contacts.status alone (so the 3-day auto-trigger, which
    skips anyone already in email-handoff, won't re-enroll them) and leaves
    stage_replied alone (so reply analytics aren't corrupted)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE email_handoff_state SET stopped_at = now(), updated_at = now() WHERE contact_id = $1",
            contact_id,
        )
    if result == "UPDATE 0":
        raise HTTPException(status_code=404, detail="Not enrolled in Email Handoff")
    return {"ok": True}


# ── "DM Follow-Up" 3-touch sequence templates (Business Resources → Outreach ─
# Templates). Same key/value store as the editors above; dm_followup_sequence.
# py's send_due_touches() reads these same keys fresh at send time via
# dm_followup_sequence._get_templates(). SMS-only — no email fields, since DM
# Reach has no email equivalent. Fired automatically once a conversation
# marked DM Reached in the Inbox goes 24h without a reply — see
# dm_followup_sequence.py's module docstring for the full mechanism.

@router.get("/dialer/dm-followup-template")
async def get_dm_followup_template():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(dm_followup_sequence.TEMPLATE_DEFAULTS.keys()) + ["dm_followup_category"],
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    result = {
        key: values.get(key, default)
        for key, default in dm_followup_sequence.TEMPLATE_DEFAULTS.items()
    }
    result["category"] = values.get("dm_followup_category") or "General"
    return result


@router.put("/dialer/dm-followup-template")
async def save_dm_followup_template(body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        for key in dm_followup_sequence.TEMPLATE_DEFAULTS:
            if key not in body:
                continue
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
                ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()
                """,
                key, body[key],
            )
        if "category" in body:
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ('dm_followup_category', $1, now())
                ON CONFLICT (key) DO UPDATE SET value = $1, updated_at = now()
                """,
                body["category"],
            )
    return {"ok": True}


@router.get("/dialer/dm-followup-active")
async def list_dm_followup_active():
    """Prospects currently mid an active DM Follow-Up silence cycle — backs
    the Outreach Templates tab's 'View Active Prospects' queue for DM
    Follow-Up, same idea as the appointment-sequence queues in
    routers/appointments.py but keyed off sms_conversations instead of
    appointment_reminders.

    Filtered to dm_followup_anchor_at IS NOT NULL (a live countdown is
    running) rather than the poller's broader enrollment WHERE in
    dm_followup_sequence.send_due_touches() — that function clears the
    anchor back to NULL the moment a reply lands (see its module
    docstring's "ball in Dylan's court" step), so this one extra filter is
    what makes a prospect drop off this list on reply, with no separate
    stop hook needed — same self-correcting design as the send side.

    Also filtered to dm_followup_touch3_sent_at IS NULL, so a prospect
    drops off the moment Touch 3 sends (or is skipped due to the lifetime
    cap — either way that column gets stamped, see send_due_touches()) —
    there's no next touch left to count down to. If they later reply and
    go quiet again, a new cycle clears all three touch*_sent_at columns
    back to NULL (is_new_cycle branch in send_due_touches()), so they
    reappear here with a genuinely new countdown, as expected.

    A rep can still be enrolled (dm_followup_enrolled_at IS NOT NULL)
    without showing here — e.g. right after they've replied and the anchor
    was just cleared, waiting on Dylan's next outbound to start a new
    cycle, or after Touch 3 has already gone out. That's correct: there's
    nothing actively counting down for them right now. Enrollment is
    intentionally independent of the "DM Reached" analytics checkbox
    (stage_dm_reached) — see dm_followup_sequence.py's module docstring.

    Add/remove aren't separate endpoints here — the existing
    POST /inbox/contact/{contact_id}/dm-followup (active: true/false)
    already does exactly enroll/unenroll (see email_inbox.py's
    set_dm_followup_active), so the frontend calls that directly instead of
    duplicating the logic.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT sc.*, c.business, c.owner FROM sms_conversations sc
            LEFT JOIN contacts c ON c.id = sc.contact_id
            WHERE sc.status != 'closed' AND (sc.disposition IS NULL OR sc.disposition = 'booked')
            AND sc.dm_followup_enrolled_at IS NOT NULL AND sc.dm_followup_anchor_at IS NOT NULL
            AND sc.dm_followup_touch3_sent_at IS NULL AND sc.stage_dm_reached
            ORDER BY sc.dm_followup_anchor_at ASC
            """
        )

    touches = dm_followup_sequence._TOUCHES
    total = len(touches)
    results = []
    for r in rows:
        row = dict(r)
        anchor = row["dm_followup_anchor_at"]
        sent_count = sum(1 for _, col, _, _ in touches if row.get(col) is not None)
        next_due = None
        for _touch_num, sent_col, ref_col, delay in touches:
            if row.get(sent_col) is not None:
                continue
            reference = anchor if ref_col is None else row.get(ref_col)
            if reference is not None:
                next_due = reference + delay
            break
        results.append({
            **row,
            "touches_sent": sent_count,
            "touches_total": total,
            "step_label": f"Touch {sent_count} of {total} sent" if sent_count else "Countdown to Touch 1",
            "next_touch_due_at": next_due,
        })
    return results


# ── Appointment reminder templates (Business Resources → Outreach Templates).
# Same key/value store as the two editors above; reminder_engine.py's
# send_due_reminders()/send_reschedule_confirmation() read these keys fresh at
# send time via reminder_engine._get_templates().

@router.get("/dialer/reminder-template")
async def get_reminder_template():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(reminder_engine.TEMPLATE_DEFAULTS.keys()) + ["reminder_category"],
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    result = {
        key: values.get(key, default)
        for key, default in reminder_engine.TEMPLATE_DEFAULTS.items()
    }
    result["category"] = values.get("reminder_category") or "General"
    return result


@router.put("/dialer/reminder-template")
async def save_reminder_template(body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        for key in reminder_engine.TEMPLATE_DEFAULTS:
            if key not in body:
                continue
            await conn.execute(
                """
                INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
                ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()
                """,
                key, body[key],
            )
        await conn.execute(
            """
            INSERT INTO dialer_settings (key, value, updated_at) VALUES ($1, $2, now())
            ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = now()
            """,
            "reminder_category", body.get("category", "General"),
        )
    return {"ok": True}


# ── Dylan's own Facebook Page id for meta_lead_webhooks.py's Dylan's-own- ─────
# pipeline branch (client_id=None) — same dialer_settings-KV pattern as his
# own Calendly token (calendly_admin.py). Inert until META_SYSTEM_USER_TOKEN
# + real Page leadgen permissions exist; see that module's docstring.

@router.get("/dialer/dylan-meta-page-id")
async def get_dylan_meta_page_id():
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT value FROM dialer_settings WHERE key = 'dylan_meta_page_id'")
    return {"page_id": row["value"] if row else ""}


@router.put("/dialer/dylan-meta-page-id")
async def save_dylan_meta_page_id(body: dict):
    page_id = (body.get("page_id") or "").strip()
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO dialer_settings (key, value, updated_at) VALUES ('dylan_meta_page_id', $1, now())
            ON CONFLICT (key) DO UPDATE SET value = $1, updated_at = now()
            """,
            page_id,
        )
    return {"ok": True}


# ── Native OS session management ──────────────────────────────────────────────

@router.get("/dialer/session")
async def get_session():
    """Polled every 1s by DialerPanel to drive the calling UI state machine."""
    with engine._session["lock"]:
        active       = engine._session.get("active")
        bridged      = engine._session.get("bridged")
        show_cls     = engine._session.get("show_classification", False)
        connected_at = engine._session.get("connected_at")
        session_id   = engine._session.get("id")
        stats        = dict(engine._session.get("stats", {}))
        total        = engine._session.get("total_leads", 0)
        pending      = engine._session.get("pending")
        gk           = engine._session.get("gatekeeper_pending")
        end_req      = engine._session.get("end_requested", False)
        remaining    = max(0, len(engine._session.get("eligible_leads", [])))
        max_lines    = engine._session.get("max_lines", 1)

    calls_made  = stats.get("calls_made", 0)
    dms_reached = stats.get("dms_reached", 0)

    if bridged:
        status = "connected"
    elif show_cls:
        status = "classify"
    elif active:
        status = "waiting"
    else:
        status = "idle"

    return {
        "active":        active,
        "session_id":    session_id,
        "status":        status,
        "current_lead":  pending,
        "connected_at":  connected_at,
        "gatekeeper":    gk["lead"] if gk else None,
        "end_requested": end_req,
        "max_lines":     max_lines,
        "stats": {
            "calls_made":  calls_made,
            "dms_reached": dms_reached,
            "remaining":   remaining,
            "total":       total,
        },
    }


@router.post("/dialer/session/init")
async def session_init():
    """Load eligible leads from DB and initialise the engine session."""
    config = _load_dialer_config()
    session_id = str(uuid.uuid4())[:8]

    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT id, phone, business, owner, grade, opener, email,
                   website, city, state, call_attempts, notes
            FROM contacts
            WHERE {_ELIGIBLE_WHERE}
            ORDER BY
              CASE grade WHEN 'A' THEN 1 WHEN 'B' THEN 2
                         WHEN 'C' THEN 3 WHEN 'D' THEN 4 ELSE 5 END,
              call_attempts ASC
            LIMIT 500
            """,
        )

    leads = [_row_to_lead(r) for r in rows]

    engine.init_session(session_id, config, leads)
    return {"ok": True, "session_id": session_id, "lead_count": len(leads)}


async def _top_up_queue():
    """
    Pull more eligible leads from the CRM into the in-memory queue when it's
    running low, instead of letting the session just end once the leads
    fetched at session start are exhausted (newly-eligible leads and
    cooldown-expired leads get picked up this way).

    Dedup against what's actually in-flight right now (queued, ringing, or on
    the line) — NOT against leads_by_phone, which only ever grows for the
    whole session. A lead that got overflow-canceled and retried back into
    'dialer-lead' with its cooldown cleared is genuinely eligible again; if
    we excluded anyone ever seen this session, it would be permanently
    stranded — eligible in the CRM but never re-added to the dial queue.
    """
    with engine._session["lock"]:
        in_queue     = {engine._norm(l["phone"]) for l in engine._session["eligible_leads"]}
        in_flight    = {engine._norm(p) for p in engine._session.get("call_sids", {}).keys()}
        bridged      = engine._session.get("bridged_phone")
        dispositioned = set(engine._session.get("dispositioned", set()))
        exclude     = in_queue | in_flight | dispositioned | ({engine._norm(bridged)} if bridged else set())
        queue_len   = len(engine._session["eligible_leads"])
        max_lines   = engine._session.get("max_lines", 10)
    if queue_len >= max_lines:
        return

    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT id, phone, business, owner, grade, opener, email,
                   website, city, state, call_attempts, notes
            FROM contacts
            WHERE {_ELIGIBLE_WHERE}
            ORDER BY
              CASE grade WHEN 'A' THEN 1 WHEN 'B' THEN 2
                         WHEN 'C' THEN 3 WHEN 'D' THEN 4 ELSE 5 END,
              call_attempts ASC
            LIMIT 500
            """,
        )

    fresh = [_row_to_lead(r) for r in rows if engine._norm(r["phone"]) not in exclude]
    if not fresh:
        return

    with engine._session["lock"]:
        engine._session["eligible_leads"].extend(fresh)
        for lead in fresh:
            engine._session["leads_by_phone"][engine._norm(lead["phone"])] = lead
        engine._session["total_leads"] += len(fresh)


@router.get("/dialer/queue")
async def get_queue():
    """
    Leads currently eligible to be dialed, queried live from the CRM.
    Matches the "In Queue" stat tile exactly (same _ELIGIBLE_WHERE) — unlike
    the in-memory eligible_leads prefetch, which drops a lead the instant
    it's dialed, before its disposition (and CRM status) is even set.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT id, phone, business, owner, grade, opener, email,
                   website, city, state, call_attempts, notes
            FROM contacts
            WHERE {_ELIGIBLE_WHERE}
            ORDER BY
              CASE grade WHEN 'A' THEN 1 WHEN 'B' THEN 2
                         WHEN 'C' THEN 3 WHEN 'D' THEN 4 ELSE 5 END,
              call_attempts ASC
            LIMIT 500
            """,
        )
    leads = [_row_to_lead(r) for r in rows]
    return {"leads": leads, "count": len(leads)}


@router.get("/dialer/session/queue")
async def get_session_queue():
    """
    Leads still sitting in *this session's* in-memory prefetch batch, not
    yet dialed — matches the "Remaining" stat exactly (drops a lead the
    instant it's dialed, unlike /dialer/queue's live CRM count).
    """
    with engine._session["lock"]:
        leads = list(engine._session.get("eligible_leads", []))
    return {"leads": leads, "count": len(leads)}


@router.post("/dialer/dial-batch")
async def dial_batch():
    """Dial the next batch of leads. Called by the frontend after each classification."""
    with engine._session["lock"]:
        if not engine._session.get("active"):
            raise HTTPException(status_code=400, detail="No active session")
        if engine._session.get("end_requested"):
            return {"ok": True, "dialed": 0, "done": True}

        # Guard: while the server-side auto_first_dial background thread is
        # actively placing the first batch's calls, skip this frontend-
        # initiated call so the two don't double-dial the same batch. This
        # flag clears itself the instant that thread finishes (see
        # dialer_webhooks._auto_first_dial_sync) — it must NOT be tied to
        # whether anyone answered, or a fully-unanswered first batch would
        # permanently block every later dial-batch call for the rest of the
        # session even with leads left in the queue.
        if engine._session.get("auto_dial_in_flight"):
            return {"ok": True, "dialed": 0, "done": False, "note": "first batch auto-dialing"}

        # Guard: never start a new batch while a lead is currently bridged or
        # sitting in classify (awaiting a disposition click). Nothing else
        # enforces this — a stray/duplicate dial-batch call (e.g. a page
        # refresh re-triggering the connect flow) would otherwise dial 5 more
        # numbers on top of an already-live call.
        if engine._session.get("bridged") or engine._session.get("show_classification"):
            return {"ok": True, "dialed": 0, "done": False, "busy": True}

    # Top up the queue from the CRM before batching, so batches stay at full
    # strength instead of draining the leads fetched at session start.
    await _top_up_queue()

    with engine._session["lock"]:
        # Prepend any retry phones to the queue (inline to avoid nested lock deadlock)
        retry_phones  = set(engine._session.get("needs_retry", set()))
        engine._session["needs_retry"] = set()
        dispositioned = engine._session.get("dispositioned", set())
        retry_leads   = [
            engine._session["leads_by_phone"][p]
            for p in retry_phones
            if p in engine._session["leads_by_phone"] and p not in dispositioned
        ]
        if retry_leads:
            engine._session["eligible_leads"] = retry_leads + engine._session["eligible_leads"]

        max_lines = engine._session.get("max_lines", 10)
        batch     = engine._session["eligible_leads"][:max_lines]
        engine._session["eligible_leads"] = engine._session["eligible_leads"][max_lines:]

        if not batch:
            return {"ok": True, "dialed": 0, "done": True}

        # Record ring start + dial count before dialing
        now = _time.time()
        engine._session["batch_had_answer"] = False
        for lead in batch:
            norm = engine._norm(lead["phone"])
            engine._session["ring_start"][norm]  = now
            engine._session["dial_count"][norm]  = engine._session["dial_count"].get(norm, 0) + 1

        session_id = engine._session["id"]
        config     = engine._session["config"]

    base = engine.base_url()
    if not base:
        return {
            "ok": False, "dialed": 0, "done": False, "errors":
            ["DASHBOARD_URL not set — Twilio callback URLs cannot be built. Set this env var on Railway."],
            "phones": [],
        }

    phones = [l["phone"] for l in batch]
    sids, errors = await engine.dial_batch(phones, session_id, base, config)

    with engine._session["lock"]:
        engine._session["call_sids"].update(sids)

    return {
        "ok":       True,
        "dialed":   len(sids),
        "done":     False,
        "errors":   errors,
        "phones":   list(sids.keys()),
        "base_url": base,
    }


@router.post("/dialer/classify")
async def classify(body: dict):
    """Log disposition for the given lead and clear classification state."""
    disposition = (body.get("disposition") or "No Answer").strip()
    notes       = (body.get("notes") or "").strip() or None
    direction   = "inbound" if body.get("direction") == "inbound" else "outbound"

    with engine._session["lock"]:
        pending                              = engine._session.get("pending") or {}
        still_bridged                        = engine._session.get("bridged", False)
        engine._session["show_classification"] = False
        # Only clear the lead card / call timer if the call has actually ended.
        # A disposition can now be logged live mid-call (e.g. booking an
        # appointment without hanging up) — in that case the call is still
        # bridged and the UI should keep showing the lead and timer.
        if not still_bridged:
            engine._session["pending"]      = None
            engine._session["connected_at"] = None

    # Prefer the lead identity the client sent with the click over the
    # server's in-memory "pending" state — an unrelated session transition
    # (end/restart) can clear "pending" out from under a still-in-flight
    # classify request, which previously made it silently do nothing.
    contact_id = body.get("contact_id") or pending.get("contact_id")
    phone      = body.get("phone") or pending.get("phone", "")

    if contact_id or phone:
        # Write to DB directly (same logic as log_disposition)
        pool = await get_pool()
        async with pool.acquire() as conn:
            if not contact_id:
                # Fallback: match by normalized phone (Twilio's E.164 "To" vs.
                # the CRM's stored format, e.g. Google Places' "(754) 291-5582").
                contact = await conn.fetchrow(
                    "SELECT id FROM contacts WHERE right(regexp_replace(phone, '\\D', '', 'g'), 10) = $1",
                    engine._norm(phone),
                )
                contact_id = contact["id"] if contact else None

            await conn.execute(
                "INSERT INTO call_logs (contact_id, disposition, notes, direction, phone) VALUES ($1, $2, $3, $4, $5)",
                contact_id, disposition, notes, direction, phone or None,
            )

            if contact_id:
                new_status = DISPOSITION_TO_STATUS.get(disposition)
                updated = await conn.fetchrow(
                    """
                    UPDATE contacts SET
                        call_attempts    = call_attempts + 1,
                        last_disposition = $1,
                        last_called_at   = now(),
                        status           = COALESCE($2, status),
                        updated_at       = now()
                    WHERE id = $3
                    RETURNING call_attempts, phone, owner, email, business
                    """,
                    disposition, new_status, contact_id,
                )
                # Set follow_up_at for 30/90-day dispositions; clear it for all others
                # (manual follow-up carries no automatic re-dial date — Dylan follows
                # up himself).
                if disposition == "Follow Up 30 Day":
                    await conn.execute(
                        "UPDATE contacts SET call_attempts = 0, follow_up_at = now() + interval '30 days' WHERE id = $1",
                        contact_id,
                    )
                elif disposition == "Follow Up 90 Day":
                    await conn.execute(
                        "UPDATE contacts SET call_attempts = 0, follow_up_at = now() + interval '90 days' WHERE id = $1",
                        contact_id,
                    )
                else:
                    await conn.execute(
                        "UPDATE contacts SET follow_up_at = NULL WHERE id = $1",
                        contact_id,
                    )

                # Not Qualified / Not Interested: tag instead of relying only on the
                # status change, so the contact is excluded from the dial queue
                # (_ELIGIBLE_WHERE) permanently, even if status is ever reset
                # elsewhere (e.g. a manual CRM edit or bulk action).
                if disposition in ("Not Qualified", "Not Interested"):
                    tag = "not-qualified" if disposition == "Not Qualified" else "not-interested"
                    await conn.execute(
                        "UPDATE contacts SET tags = array_append(tags, $2), updated_at = now() "
                        "WHERE id = $1 AND NOT ($2 = ANY(tags))",
                        contact_id, tag,
                    )

                # SMS Handoff: fire the one-time Twilio opener immediately.
                if disposition == "SMS Handoff" and updated:
                    try:
                        await sms_router.send_opening_message(dict(updated))
                    except Exception as e:
                        print(f"sms-handoff opener failed for {updated['phone']}: {e}")

                # Send Info: queues a personalized outreach-video Loom for
                # this contact instead of sending immediately — see
                # send_info_queue.py's module docstring.
                if disposition == "Send Info" and updated:
                    try:
                        await send_info_queue.enqueue(dict(updated))
                    except Exception as e:
                        print(f"send-info enqueue failed for contact {updated.get('id')}: {e}")

                # Gatekeeper Deferral: same video, emailed to the address the
                # front desk gave (whatever's on the contact by then).
                if disposition == "Gatekeeper Deferral" and updated:
                    try:
                        await send_info_queue.enqueue(dict(updated), kind=send_info_queue.GATEKEEPER_DEFERRAL)
                    except Exception as e:
                        print(f"gatekeeper-deferral enqueue failed for contact {updated.get('id')}: {e}")

                # Append call notes to the contact card (visible in CRM/dialer/SMS
                # panels), timestamped and tagged with the disposition for context.
                if notes:
                    entry = f"[{datetime.now(timezone.utc).strftime('%Y-%m-%d')}] {disposition}: {notes}"
                    await conn.execute(
                        """
                        UPDATE contacts
                        SET notes = CASE WHEN notes IS NULL OR notes = '' THEN $2 ELSE notes || E'\\n' || $2 END,
                            updated_at = now()
                        WHERE id = $1
                        """,
                        contact_id, entry,
                    )

        # Update in-session stats
        with engine._session["lock"]:
            # Mark dispositioned so the short-ring retry queue and CRM top-up
            # can't re-add this phone later this session — both only look at
            # ring duration / DB cooldown timing, neither of which reflects a
            # disposition logged just now (last_called_at hasn't propagated
            # through their stale in-memory lead snapshot).
            engine._session["dispositioned"].add(engine._norm(phone))
            engine._session["needs_retry"].discard(engine._norm(phone))
            engine._session["stats"]["calls_made"] += 1
            if disposition in ("Appointment Booked", "Follow Up 30 Day", "Follow Up 90 Day", "Follow Up (Manual)", "Send Info", "Not Interested"):
                engine._session["stats"]["dms_reached"] += 1

    return {"ok": True}


@router.post("/dialer/end-call")
async def end_call():
    with engine._session["lock"]:
        bridged_sid                              = engine._session.get("bridged_sid")
        engine._session["bridged"]               = False
        engine._session["show_classification"]   = True
    if bridged_sid:
        engine.hangup_call(bridged_sid)
    return {"ok": True}


@router.post("/dialer/gatekeeper/connect")
async def gatekeeper_connect():
    from datetime import datetime, timezone
    with engine._session["lock"]:
        gk = engine._session.get("gatekeeper_pending")
        if not gk or engine._session.get("bridged"):
            return {"ok": False}

        engine._session["bridged"]             = True
        engine._session["bridged_sid"]         = gk["sid"]
        engine._session["bridged_phone"]       = engine._norm(gk["phone"])
        engine._session["show_classification"] = False
        engine._session["connected_at"]        = datetime.now(timezone.utc).isoformat()
        engine._session["batch_had_answer"]    = True
        engine._session["pending"]             = {**gk["lead"], "gatekeeper": True}
        engine._session["gatekeeper_pending"]  = None
        session_id = engine._session["id"]

    base = engine.base_url()
    engine.redirect_call(gk["sid"], f"{base}/dialer/voice/gatekeeper-join?session_id={session_id}")
    return {"ok": True}


@router.post("/dialer/gatekeeper/decline")
async def gatekeeper_decline():
    with engine._session["lock"]:
        gk = engine._session.get("gatekeeper_pending")
        engine._session["gatekeeper_pending"] = None
    if gk and gk.get("sid"):
        engine.hangup_call(gk["sid"])
    return {"ok": True}


@router.post("/dialer/set-lines")
async def set_lines(body: dict):
    lines = max(1, int(body.get("lines", 10)))
    with engine._session["lock"]:
        engine._session["max_lines"] = lines
    return {"ok": True, "max_lines": lines}


@router.post("/dialer/end-session")
async def end_session():
    with engine._session["lock"]:
        engine._session["end_requested"] = True
    engine.close_session()
    return {"ok": True}


@router.post("/dialer/call-single")
async def call_single(body: dict):
    """Init a one-lead session from the CRM panel for an individual callback."""
    contact_id = (body.get("contact_id") or "").strip()
    if not contact_id:
        raise HTTPException(status_code=400, detail="contact_id required")

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT id, phone, business, owner, grade, opener, email,
                   website, city, state, call_attempts, notes
            FROM contacts
            WHERE id = $1 AND phone IS NOT NULL
            """,
            contact_id,
        )
        if not row:
            raise HTTPException(status_code=404, detail="Contact not found or has no phone")
        await conn.execute(
            "UPDATE contacts SET last_called_at = now(), updated_at = now() WHERE id = $1",
            contact_id,
        )

    config     = _load_dialer_config()
    session_id = str(uuid.uuid4())[:8]
    lead = _row_to_lead(row)
    engine.init_session(session_id, config, [lead])
    return {"ok": True, "session_id": session_id, "lead_count": 1}


@router.get("/dialer/session/calls")
async def get_session_calls():
    """Call log entries from the current (or most recently ended) session,
    for the 'Calls Made' stat's drill-down — matched by session start time
    since call_logs isn't itself keyed by session_id."""
    with engine._session["lock"]:
        start = engine._session.get("session_start_time")
    if not start:
        return {"calls": []}
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT cl.disposition, cl.notes, cl.started_at,
                   c.business, c.owner, c.phone, c.grade
            FROM call_logs cl
            LEFT JOIN contacts c ON c.id = cl.contact_id
            WHERE cl.started_at >= $1
            ORDER BY cl.started_at DESC
            """,
            start,
        )
    return {"calls": [dict(r) for r in rows]}


@router.get("/dialer/debug")
async def debug_config():
    """Returns resolved config so you can verify Railway env vars without checking logs."""
    config = _load_dialer_config()
    base = engine.base_url()
    twilio_phone = os.environ.get("TWILIO_PHONE_NUMBER") or config.get("twilio_phone_number", "")
    account_sid  = os.environ.get("TWILIO_ACCOUNT_SID", "")
    twiml_app    = os.environ.get("TWILIO_TWIML_APP_SID", "")
    with engine._session["lock"]:
        sess_active = engine._session.get("active", False)
        sess_leads  = len(engine._session.get("eligible_leads", []))
    return {
        "base_url":        base or "(EMPTY — DASHBOARD_URL, WEBHOOK_BASE_URL and RAILWAY_PUBLIC_DOMAIN all unset)",
        "twilio_phone":    twilio_phone or "(EMPTY — TWILIO_PHONE_NUMBER not set and not in config.json)",
        "account_sid_set": bool(account_sid),
        "twiml_app_set":   bool(twiml_app),
        "lead_answered_url": f"{base}/dialer/voice/lead-answered" if base else "(base_url empty)",
        "agent_join_url":    f"{base}/dialer/voice/agent-join" if base else "(base_url empty)",
        "session_active":  sess_active,
        "eligible_leads":  sess_leads,
    }


_REACHED_DISPOSITIONS = ("Appointment Booked", "Follow Up 30 Day", "Follow Up 90 Day", "Follow Up (Manual)", "Send Info", "Not Interested")


@router.get("/dialer/history/booked")
async def get_history_booked():
    """Contacts behind the all-time 'Booked' stat."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, phone, business, owner, grade, opener, email,
                   website, city, state, call_attempts, notes
            FROM contacts
            WHERE status = 'appointment-booked' AND (client_id IS NULL OR is_client_anchor)
            ORDER BY updated_at DESC
            LIMIT 200
            """,
        )
    return {"leads": [_row_to_lead(r) for r in rows]}


@router.get("/dialer/history/reached")
async def get_history_reached():
    """Contacts behind the all-time 'Reached' stat."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, phone, business, owner, grade, opener, email,
                   website, city, state, call_attempts, notes
            FROM contacts
            WHERE last_disposition = ANY($1::text[]) AND (client_id IS NULL OR is_client_anchor)
            ORDER BY updated_at DESC
            LIMIT 200
            """,
            list(_REACHED_DISPOSITIONS),
        )
    return {"leads": [_row_to_lead(r) for r in rows]}


@router.get("/dialer/incoming-calls")
async def get_incoming_calls(limit: int = 20):
    """Recent inbound callbacks — both missed and answered/dispositioned."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT cl.disposition, cl.notes, cl.started_at,
                   COALESCE(c.phone, cl.phone) AS phone,
                   c.business, c.owner, c.grade
            FROM call_logs cl
            LEFT JOIN contacts c ON c.id = cl.contact_id
            WHERE cl.direction = 'inbound'
            ORDER BY cl.started_at DESC NULLS LAST
            LIMIT $1
            """,
            limit,
        )
    return {"calls": [dict(r) for r in rows]}


@router.get("/dialer/history/by-disposition/{disposition}")
async def get_history_by_disposition(disposition: str):
    """Call log entries behind one row of the all-time breakdown."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT cl.disposition, cl.notes, cl.started_at,
                   c.business, c.owner, c.phone, c.grade
            FROM call_logs cl
            LEFT JOIN contacts c ON c.id = cl.contact_id
            WHERE cl.disposition = $1
            ORDER BY cl.started_at DESC NULLS LAST
            LIMIT 200
            """,
            disposition,
        )
    return {"calls": [dict(r) for r in rows]}


# ── Stats ─────────────────────────────────────────────────────────────────────

@router.get("/dialer/stats")
async def get_stats():
    pool = await get_pool()
    async with pool.acquire() as conn:
        total_calls = await conn.fetchval("SELECT COUNT(*) FROM call_logs")

        by_disposition = await conn.fetch(
            """
            SELECT disposition, COUNT(*) AS cnt
            FROM call_logs
            WHERE disposition IS NOT NULL
            GROUP BY disposition
            ORDER BY cnt DESC
            """
        )

        recent = await conn.fetch(
            """
            SELECT cl.disposition, cl.notes, cl.started_at,
                   c.business, c.owner, c.phone, c.grade
            FROM call_logs cl
            LEFT JOIN contacts c ON c.id = cl.contact_id
            ORDER BY cl.started_at DESC NULLS LAST
            LIMIT 20
            """
        )

        booked = await conn.fetchval(
            "SELECT COUNT(*) FROM contacts WHERE status = 'appointment-booked' AND (client_id IS NULL OR is_client_anchor)"
        )
        reached = await conn.fetchval(
            "SELECT COUNT(*) FROM contacts WHERE last_disposition = ANY($1::text[]) AND (client_id IS NULL OR is_client_anchor)",
            list(_REACHED_DISPOSITIONS),
        )
        leads_ready = await conn.fetchval(
            f"SELECT COUNT(*) FROM contacts WHERE {_ELIGIBLE_WHERE}"
        )

    with engine._session["lock"]:
        active      = engine._session.get("active", False)
        session_id  = engine._session.get("id")
        eng_stats   = dict(engine._session.get("stats", {}))
        total_leads = engine._session.get("total_leads", 0)
        remaining   = len(engine._session.get("eligible_leads", []))

    calls_made  = eng_stats.get("calls_made", 0)
    dms_reached = eng_stats.get("dms_reached", 0)

    reach_rate = round(dms_reached / calls_made * 100, 1) if calls_made > 0 else 0

    return {
        "session": {
            "active":       active,
            "session_id":   session_id,
            "calls_made":   calls_made,
            "dms_reached":  dms_reached,
            "total_leads":  total_leads,
            "remaining":    remaining,
            "reach_rate":   reach_rate,
            "leads_ready":  leads_ready,
        },
        "history": {
            "total_calls":     total_calls,
            "total_booked":    booked,
            "total_reached":   reached,
            "by_disposition":  [dict(r) for r in by_disposition],
            "recent":          [dict(r) for r in recent],
        },
    }
