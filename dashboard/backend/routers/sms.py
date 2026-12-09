"""
SMS Inbox router — Twilio inbound webhooks + opening-message handoff + manual send.

Endpoints (all under /api except the public webhook):
  POST /webhooks/sms           — Twilio posts inbound SMS here (no auth)
  GET  /api/sms/conversations  — list all threads
  GET  /api/sms/conversations/{phone} — thread messages
  POST /api/sms/send           — manual outbound send
  POST /api/sms/conversations/{phone}/close — close thread ({"disposition": "booked"|"not_interested"})

Replied/Primed/Engaged/Interested checkboxes live on sms_conversations
(stage_replied/stage_primed/stage_engaged/stage_interested). Only
stage_replied is still auto-set (the moment any inbound reply lands, by
_recompute_stage_flags() below) — Primed/Engaged/Interested used to auto-set
from inbound reply counts too, but that guessed intent from raw reply volume
alone (e.g. three "wrong number" replies would read as "Engaged"), so those
three are now fully manual, same as DM Reached always has been. All stage
overrides (including Replied, if a rep wants to correct it) come through
POST /inbox/contact/{contact_id}/stage in email_inbox.py.

No AI auto-reply: once a contact enters "sms-handoff" status, send_opening_message()
sends a single opener. All further replies land in the inbox for manual response —
except on campaign threads while Dylan's local SMS setter worker is running, which
drafts replies (or, in auto mode, sends them). See sms_setter_ai.py.
"""

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Request, Response
from twilio.rest import Client as TwilioClient

import integrations
from db import get_pool
from merge_fields import apply_merge_fields, first_name_from_owner, greeting_name_from_owner
from routers import campaigns as campaigns_router
from sms_text import gsm7_safe

router         = APIRouter()   # authenticated API routes
webhook_router = APIRouter()  # public Twilio webhook

OPENING_MESSAGE = "Hey is this {first_name}?"

# Fixed SMS sequence step keys/labels/order — canonical across every named
# sequence. Sequence bodies live per-sequence in the sms_sequences table
# (routers/sms_sequences.py), each step its own TEXT column, keyed by name;
# whichever row has is_default=true is what get_sequence() below serves to
# the SMS inbox's SEQUENCE dropdown. Editable in Business Resources →
# Outreach Templates → Outreach Templates category.
SEQUENCE_STEPS = [
    ("gatekeeper", "0. Gatekeeper Message"),
    ("curiosity_opener", "1. Initial Message"),
    ("relevance", "2. Primed Message"),
    ("guarantee", "3. Engaged Message"),
    ("ask", "4. Call To Action"),
    ("cta", "5. Booking Link"),
]

INFO_MESSAGE = (
    "Hey {first_name}, here's that info - {vsl_link}. "
    "Take a look and let me know what stands out. If it makes sense to chat more, "
    "I'll follow up in a couple days."
)


def _twilio():
    return TwilioClient(
        os.environ["TWILIO_ACCOUNT_SID"],
        os.environ["TWILIO_AUTH_TOKEN"],
    )


def _send_twilio(to: str, body: str):
    # GSM-7 guardrail — a stray em dash/curly quote/emoji in a template
    # silently forces the whole message into UCS-2 (70 chars/segment instead
    # of 160), roughly doubling Twilio's per-message segment cost. Catches
    # this here so it's enforced regardless of which template/caller the
    # body came from. See sms_text.py.
    body = gsm7_safe(body)
    _twilio().messages.create(
        to=to,
        from_=os.environ["TWILIO_PHONE_NUMBER"],
        body=body,
    )


def _phone_match(col: str, param: str) -> str:
    """
    Normalized-phone match fragment (last 10 digits) — CRM numbers come in as
    "(754) 291-5582" (Google Places format) while Twilio's inbound webhook
    always reports E.164 "+17542915582". Same approach as dialer.py.
    `param` is the query's positional placeholder (e.g. "$1") holding the
    phone value to compare `col` against.
    """
    return (
        f"right(regexp_replace({col}, '\\D', '', 'g'), 10) = "
        f"right(regexp_replace({param}, '\\D', '', 'g'), 10)"
    )


# Dylan's own contacts only (not a client's own lead/patient). Dylan's
# inbox threads, campaign stamps and sequences must never link to a
# client's lead just because a phone number matches.
_DYLAN_CONTACT = "(client_id IS NULL OR is_client_anchor)"


async def ensure_compose_contact(conn, *, phone: str | None = None, email: str | None = None,
                                 owner: str | None = None, business: str | None = None) -> str | None:
    """The Inbox's New Message box texts/emails someone who may not be in the
    CRM yet. The Inbox only lists threads tied to a contact, so a send to a
    brand-new number used to go out and then never show up. Find the contact
    by phone (normalized) or email, or create one with the name/business
    typed in the compose box; on an existing contact only blank name/business
    fields are filled, never overwritten."""
    owner = (owner or "").strip() or None
    business = (business or "").strip() or None
    if phone:
        row = await conn.fetchrow(f"SELECT id FROM contacts WHERE {_phone_match('phone', '$1')} AND {_DYLAN_CONTACT} LIMIT 1", phone)
    else:
        row = await conn.fetchrow(f"SELECT id FROM contacts WHERE lower(trim(email)) = lower(trim($1)) AND {_DYLAN_CONTACT} LIMIT 1", email)
    if row:
        await conn.execute(
            "UPDATE contacts SET owner = COALESCE(NULLIF(trim(owner), ''), $2), "
            "business = COALESCE(NULLIF(trim(business), ''), $3), updated_at = now() WHERE id = $1",
            row["id"], owner, business,
        )
        return row["id"]
    if phone:
        digits = "".join(c for c in phone if c.isdigit())
        phone = f"+1{digits}" if len(digits) == 10 else (f"+{digits}" if digits else phone)
    contact_id = str(uuid.uuid4())
    inserted = await conn.fetchval(
        "INSERT INTO contacts (id, owner, business, phone, email, status) VALUES ($1, $2, $3, $4, $5, 'new') "
        "ON CONFLICT (phone) DO NOTHING RETURNING id",
        contact_id, owner, business, phone, (email or "").strip() or None,
    )
    if not inserted:
        # The phone is already on a client's own lead (contacts.phone is
        # unique) — leave the thread unlinked rather than claim their lead.
        return None
    return contact_id


async def _get_or_create_conversation(conn, phone: str) -> dict:
    """
    Resolve `phone` (any format) to its one canonical conversation, matching
    by normalized digits so an inbound E.164 reply lands in the same thread
    an outbound message created under the CRM's stored phone format.
    """
    row = await conn.fetchrow(
        f"SELECT * FROM sms_conversations WHERE {_phone_match('phone', '$1')}", phone
    )
    if row:
        return dict(row)

    contact = await conn.fetchrow(
        f"SELECT id, business, owner, city, grade, opener, phone FROM contacts "
        f"WHERE {_phone_match('phone', '$1')} AND {_DYLAN_CONTACT}",
        phone,
    )
    # Prefer the contact's own stored phone as the canonical key so any future
    # outbound send (which always uses contact.phone) matches this same row.
    canonical_phone = contact["phone"] if contact and contact["phone"] else phone
    contact_id = contact["id"] if contact else None

    await conn.execute(
        """
        INSERT INTO sms_conversations (contact_id, phone, messages, status)
        VALUES ($1, $2, '[]', 'active')
        """,
        contact_id,
        canonical_phone,
    )
    return {
        "contact_id": contact_id,
        "phone": canonical_phone,
        "messages": "[]",
        "status": "active",
    }


async def _store_message(conn, phone: str, role: str, body: str, stage: str | None = None, is_automated: bool = False,
                         sent_at: datetime | None = None):
    """is_automated marks a send from an unattended sequence (no_show/cancel/
    dm_followup/reminder — see those modules) rather than fresh cold outreach
    or a rep's own manual send. Excluded from outreach-volume analytics (see
    analytics.py::_sms_metrics) and never counts as the "Initial Outreach"
    moment — a follow-up on an existing relationship isn't a prospect's first
    contact, even on the rare case a sequence somehow fires before any manual
    outbound exists."""
    conv = await conn.fetchrow(
        f"SELECT messages, phone FROM sms_conversations WHERE {_phone_match('phone', '$1')}", phone
    )
    msgs = json.loads(conv["messages"]) if conv else []
    msgs.append({"role": role, "content": body, "ts": (sent_at or datetime.now(timezone.utc)).isoformat()})

    # Store against the conversation's own canonical phone (not necessarily
    # the format `phone` arrived in) if a conversation already exists.
    canonical_phone = conv["phone"] if conv else phone

    await conn.execute(
        f"UPDATE sms_conversations SET messages = $1, updated_at = now() WHERE {_phone_match('phone', '$2')}",
        json.dumps(msgs),
        canonical_phone,
    )

    direction = "inbound" if role == "user" else "outbound"

    contact_row = await conn.fetchrow(
        f"SELECT id FROM contacts WHERE {_phone_match('phone', '$1')} AND {_DYLAN_CONTACT}", canonical_phone
    )
    contact_id = contact_row["id"] if contact_row else None

    active_sms_campaign_id = None
    if direction == "outbound":
        # A CRM-assigned pending campaign for this contact (crm.py's
        # POST /contacts/{id}/campaigns) takes priority over whatever's
        # globally active, and is consumed the first time it's used.
        active_sms_campaign_id = await campaigns_router.resolve_send_campaign(conn, "sms", contact_id)
        # Stamp the conversation ("this prospect belongs to campaign X") the
        # first time it sends outbound — sticks for the conversation's
        # lifetime even if a different campaign becomes active later. This is
        # separate from the per-message tag below: total-outreach counts must
        # only include messages actually sent while a campaign was active, not
        # every message ever sent to a phone whose conversation later got
        # tagged (that undercounts/overcounts against prior, unrelated history
        # on the same number).
        await conn.execute(
            f"""
            UPDATE sms_conversations SET campaign_id = COALESCE(campaign_id, $2)
            WHERE {_phone_match('phone', '$1')}
            """,
            canonical_phone,
            active_sms_campaign_id,
        )
        # Initial Outreach — the top of the stage funnel (Initial Outreach →
        # Replied → Primed → Engaged → Interested → Booked), set the moment
        # the first outbound message goes out. Campaign analytics read this
        # flag directly (see analytics.py::_sms_metrics), not raw message
        # counts, so reassigning a prospect to a different campaign from the
        # CRM instantly and correctly updates every stage's numbers with no
        # separate backfill needed — it's just re-filtering conversations by
        # campaign_id. `NOT stage_initial_outreach_manual` respects a human
        # override from the Inbox (see email_inbox.py's stage endpoint).
        # Skipped for automated sends — a sequence follow-up isn't a
        # prospect's first contact.
        if not is_automated:
            await conn.execute(
                f"""
                UPDATE sms_conversations SET stage_initial_outreach = true
                WHERE {_phone_match('phone', '$1')} AND NOT stage_initial_outreach_manual
                """,
                canonical_phone,
            )

    await conn.execute(
        """
        INSERT INTO sms_messages (contact_id, phone, direction, body, stage, campaign_id, is_automated, sent_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, COALESCE($8, now()))
        """,
        contact_id,
        canonical_phone,
        direction,
        body,
        stage,
        active_sms_campaign_id,
        is_automated,
        sent_at,
    )

    if direction == "inbound":
        await _recompute_stage_flags(conn, canonical_phone)


async def _recompute_stage_flags(conn, phone: str):
    """
    Auto-set the Replied checkbox the moment any inbound reply lands, unless
    a human has manually overridden it (stage_replied_manual) — the checkbox
    value, not the raw count, is what analytics reads.

    Primed/Engaged/Interested used to auto-set here too, stepped up from
    raw inbound reply count (1+/2+/3+/4+) — but reply *volume* alone is a
    poor proxy for actual intent (e.g. three "wrong number" replies would
    read as "Engaged"), so those are now exclusively manual, set only via
    POST /inbox/contact/{contact_id}/stage. Same as DM Reached always was.
    """
    inbound_count = await conn.fetchval(
        f"SELECT COUNT(*) FROM sms_messages WHERE {_phone_match('phone', '$1')} AND direction='inbound'",
        phone,
    )
    row = await conn.fetchrow(
        f"SELECT stage_replied, stage_replied_manual FROM sms_conversations WHERE {_phone_match('phone', '$1')}",
        phone,
    )
    if not row or row["stage_replied_manual"]:
        return

    now_replied = inbound_count >= 1
    # Stamp the moment this flips true (first reply ever) so analytics can
    # narrow "Replied" to a period — never overwritten on subsequent
    # replies, this is specifically "when did they first reply".
    stamp_clause = ", stage_replied_at = now()" if (now_replied and not row["stage_replied"]) else ""
    await conn.execute(
        f"UPDATE sms_conversations SET stage_replied = $2{stamp_clause} WHERE {_phone_match('phone', '$1')}",
        phone,
        now_replied,
    )


# ── Public Twilio webhook (no auth) ──────────────────────────────────────────

@webhook_router.post("/webhooks/sms")
async def twilio_inbound(request: Request):
    """Store the inbound reply for manual review in the SMS panel. No auto-reply."""
    form = await request.form()

    # Dylan texting a picture to the OS number from his own phone (e.g. his
    # work schedule for the morning planner) — stored in owner_mms, kept out
    # of the prospect inbox. His plain texts still flow through below.
    from routers import owner_mms
    try:
        if await owner_mms.capture_if_owner(form):
            return Response(content="", media_type="text/plain")
    except Exception as e:
        print(f"owner_mms capture error: {e}")

    from_phone = form.get("From", "")
    body       = (form.get("Body") or "").strip()

    if not from_phone or not body:
        return Response(content="", media_type="text/plain")

    pool = await get_pool()
    async with pool.acquire() as conn:
        conv = await _get_or_create_conversation(conn, from_phone)
        if conv["status"] != "closed":
            await _store_message(conn, from_phone, "user", body)

    # Deferred import — no_show_sequence/cancel_sequence import this module
    # (for _send_twilio/_get_or_create_conversation/_store_message), so
    # importing them at module level here would be circular.
    import cancel_sequence
    import no_show_sequence
    await no_show_sequence.stop_sequence_for_reply(phone=from_phone)
    import post_call_followup
    await post_call_followup.stop_for_reply(phone=from_phone)
    await cancel_sequence.stop_sequence_for_reply(phone=from_phone)

    return Response(content="", media_type="text/plain")


# ── Opening-message handoff (called from crm.py when status → sms-handoff) ──

async def send_opening_message(contact: dict) -> bool:
    """
    Send the one-time opener to a lead that just entered sms-handoff status.
    contact needs at least "phone"; "owner" is used for the first-name greeting.
    Returns True if the message was sent.

    Tagged stage="auto_opener" — distinct from the 5 SEQUENCE_STEPS keys.
    This is the true top of the SMS funnel (every lead gets this automatically);
    "1. Initial Message" (stage="curiosity_opener") is a separate, later,
    manually-sent step in the sequence that only goes out after this opener
    gets a reply. Keeping them as different stage values avoids conflating
    "total leads contacted" with "leads who replied and got the next step".
    """
    phone = (contact.get("phone") or "").strip()
    if not phone:
        return False

    # greeting_name_from_owner (not first_name_from_owner) — a "Dr." title on
    # file gets addressed as "Doctor {name}" in this very first text, which
    # reads more professional than a bare first name for a cold open. Every
    # later touch in the funnel still uses first_name_from_owner.
    first_name = greeting_name_from_owner(contact.get("owner"))
    body = OPENING_MESSAGE.format(first_name=first_name)

    pool = await get_pool()
    async with pool.acquire() as conn:
        conv = await _get_or_create_conversation(conn, phone)
        if conv["status"] == "closed":
            return False
        try:
            _send_twilio(phone, body)
        except Exception as e:
            print(f"Twilio send error (opening message) for {phone}: {e}")
            return False
        await _store_message(conn, phone, "assistant", body, stage="auto_opener")

    return True


async def send_info_message(contact: dict, loom_url: str | None = None) -> bool:
    """
    Send the "Send Info" text — website + a one-line pitch. Unlike the sms-handoff
    opener, this doesn't require sms-handoff status; it fires for any contact the
    dialer disposition "Send Info" is logged against. Returns True if sent.

    `loom_url` is the personalized outreach-video watch link generated for
    this contact by send_info_queue.py (see its module docstring) — dropped
    into the template's {loom_link} merge field if present. Blank (not the
    literal placeholder) when no video was generated for this send.
    """
    phone = (contact.get("phone") or "").strip()
    if not phone:
        return False

    first_name = first_name_from_owner(contact.get("owner"))

    pool = await get_pool()
    async with pool.acquire() as conn:
        template_row = await conn.fetchrow("SELECT value FROM dialer_settings WHERE key = 'info_sms'")
        template = template_row["value"] if template_row and template_row["value"] else INFO_MESSAGE
        body = (
            template.replace("{first_name}", first_name)
            .replace("{vsl_link}", integrations.vsl_link(contact.get("id")))
            .replace("{loom_link}", loom_url or "")
        )

        conv = await _get_or_create_conversation(conn, phone)
        if conv["status"] == "closed":
            return False
        try:
            _send_twilio(phone, body)
        except Exception as e:
            print(f"Twilio send error (info message) for {phone}: {e}")
            return False
        await _store_message(conn, phone, "assistant", body)

    return True


# ── Authenticated API endpoints ───────────────────────────────────────────────

@router.get("/sms/conversations")
async def list_conversations(since: Optional[str] = None):
    """All conversations, newest first. `since` (an updated_at value from an
    earlier response) returns only threads touched at/after it: the global
    new-text notifier polls every 15s from every open OS tab, and pulling the
    full ~200 KB list each time was most of Railway's egress bill."""
    since_dt = None
    if since:
        try:
            since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
            if since_dt.tzinfo is None:
                since_dt = since_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            since_dt = None  # bad cursor: fall back to the full list
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT sc.id, sc.phone, sc.status, sc.disposition, sc.updated_at,
                   sc.stage_initial_outreach, sc.stage_replied, sc.stage_dm_reached, sc.stage_primed, sc.stage_engaged, sc.stage_interested,
                   c.business, c.owner,
                   (SELECT body FROM sms_messages
                    WHERE phone = sc.phone
                    ORDER BY sent_at DESC LIMIT 1) AS last_message,
                   (SELECT direction FROM sms_messages
                    WHERE phone = sc.phone
                    ORDER BY sent_at DESC LIMIT 1) AS last_direction
            FROM sms_conversations sc
            LEFT JOIN contacts c ON c.id = sc.contact_id
            WHERE (c.client_id IS NULL OR c.is_client_anchor)
              AND ($1::timestamptz IS NULL OR sc.updated_at >= $1::timestamptz)
            ORDER BY sc.updated_at DESC NULLS LAST
            """,
            since_dt,
        )
    return [dict(r) for r in rows]


@router.get("/sms/conversations/{phone}")
async def get_conversation(phone: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        conv = await conn.fetchrow(
            """
            SELECT sc.*, c.business, c.owner, c.grade, c.opener
            FROM sms_conversations sc
            LEFT JOIN contacts c ON c.id = sc.contact_id
            WHERE sc.phone = $1
            """,
            phone,
        )
        if not conv:
            return {"phone": phone, "messages": [], "status": "active", "disposition": None}

        # Viewing the thread counts as reading it — clears it from the
        # dashboard's "Needs Reply" list (same read-tracking pattern as
        # Agent Activity's mark-read).
        await conn.execute(
            "UPDATE sms_conversations SET last_read_at = now() WHERE phone = $1", phone
        )

        msgs_raw = await conn.fetch(
            "SELECT direction, body, sent_at FROM sms_messages WHERE phone = $1 ORDER BY sent_at",
            phone,
        )

    return {
        "phone":             phone,
        "contact_id":        conv["contact_id"],
        "status":            conv["status"],
        "disposition":       conv["disposition"],
        "stage_initial_outreach": conv["stage_initial_outreach"],
        "stage_replied":     conv["stage_replied"],
        "stage_dm_reached":  conv["stage_dm_reached"],
        "stage_primed":      conv["stage_primed"],
        "stage_engaged":     conv["stage_engaged"],
        "stage_interested":  conv["stage_interested"],
        "business":          conv["business"],
        "owner":             conv["owner"],
        "grade":             conv["grade"],
        "messages":          [dict(m) for m in msgs_raw],
    }


@router.get("/sms/sequence/{phone}")
async def get_sequence(phone: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        default = await conn.fetchrow("SELECT * FROM sms_sequences WHERE is_default = true LIMIT 1")
        contact = await conn.fetchrow(
            f"SELECT owner, business, opener FROM contacts WHERE {_phone_match('phone', '$1')} AND {_DYLAN_CONTACT}",
            phone,
        )

    if not default:
        return {"ok": True, "sequence_title": "SMS Sequence", "steps": []}

    contact_dict = dict(contact) if contact else None
    steps = []
    for key, label in SEQUENCE_STEPS:
        body = (default[key] or "").strip()
        if not body:
            continue
        steps.append({"key": key, "label": label, "text": apply_merge_fields(body, contact_dict)})

    return {"ok": True, "sequence_title": default["name"], "steps": steps}


@router.post("/sms/send")
async def manual_send(payload: dict):
    phone = payload.get("phone", "").strip()
    body  = payload.get("body", "").strip()
    if not phone or not body:
        return {"ok": False, "error": "phone and body required"}

    stage = payload.get("stage")
    # "ai_setter" marks an auto-mode send from sms_setter_ai.py.
    if stage not in {key for key, _ in SEQUENCE_STEPS} | {"ai_setter"}:
        stage = None

    try:
        _send_twilio(phone, body)
    except Exception as e:
        return {"ok": False, "error": str(e)}

    pool = await get_pool()
    async with pool.acquire() as conn:
        if payload.get("compose"):
            # New Message box: make sure the thread has a contact so it lists
            # in the Inbox (also re-links a thread created before this fix).
            contact_id = await ensure_compose_contact(
                conn, phone=phone, owner=payload.get("owner"), business=payload.get("business"),
            )
            await conn.execute(
                f"UPDATE sms_conversations SET contact_id = $2 WHERE {_phone_match('phone', '$1')} AND contact_id IS NULL",
                phone, contact_id,
            )
        conv = await _get_or_create_conversation(conn, phone)
        # A text Dylan typed himself on a thread the AI setter had a draft
        # for (a handoff, a draft he skipped or edited) is something the
        # setter learns from — see sms_setter_ai.capture_reply. Runs before
        # the message is stored and the draft dismissed below, so it sees
        # the thread as it was. Never allowed to break a send.
        if stage != "ai_setter":
            import sms_setter_ai

            try:
                await sms_setter_ai.capture_reply(conn, phone, body, payload.get("ai_draft_id"))
            except Exception as e:
                print(f"[sms] setter lesson capture failed for {phone}: {e}", flush=True)
        await _store_message(conn, phone, "assistant", body, stage=stage)
        # Record what happened to any pending AI setter draft: used (sent_body
        # kept so the edit rate is measurable) or, if Dylan replied without
        # it, counted as dismissed.
        ai_draft_id = payload.get("ai_draft_id")
        if ai_draft_id:
            await conn.execute(
                "UPDATE sms_ai_drafts SET status = 'sent', sent_body = $2, decided_at = now() "
                "WHERE id = $1 AND status = 'pending'",
                int(ai_draft_id), gsm7_safe(body),
            )
        # An AI setter reply (auto-sent, or its draft sent from the Inbox)
        # means this is a live DM conversation — enroll it in DM Follow-Up
        # so a prospect who goes quiet after the AI's message still gets
        # nudged. Previously only the Inbox's manual enroll did this, so
        # AI-handled threads silently never followed up. Same guard as the
        # manual enroll (email_inbox.py's set_dm_followup_active): never a
        # dispositioned (booked/not interested) thread, and COALESCE keeps
        # an existing enrollment's timestamp. Nor a thread with a scheduled
        # check-in (the prospect said when to come back — see
        # sms_setter_ai.schedule_follow_up), so the two never run together.
        # Except a draft that hands the next step to someone else: a front
        # desk relaying the message, an owner email to send, a check-in, a
        # close. Generic "did you get my message?" nudges to a front desk
        # that just said they'd pass it on read as a bot (Leo got "Hey
        # Becca..." after handing over her number), so those threads come
        # out of the sequence until the conversation moves again.
        if ai_draft_id or stage == "ai_setter":
            import sms_setter_ai

            action = await sms_setter_ai.last_sent_action(conn, phone, ai_draft_id)
            if action in sms_setter_ai.NO_DM_FOLLOWUP_ACTIONS:
                await conn.execute(
                    f"UPDATE sms_conversations SET dm_followup_enrolled_at = NULL, dm_followup_anchor_at = NULL, "
                    f"dm_followup_touch1_sent_at = NULL, dm_followup_touch2_sent_at = NULL, "
                    f"dm_followup_touch3_sent_at = NULL WHERE {_phone_match('phone', '$1')}",
                    phone,
                )
            else:
                await conn.execute(
                    f"UPDATE sms_conversations SET dm_followup_enrolled_at = COALESCE(dm_followup_enrolled_at, now()) "
                    f"WHERE {_phone_match('phone', '$1')} AND disposition IS NULL AND ai_followup_due_at IS NULL",
                    phone,
                )
            if ai_draft_id:
                # Times this text offered stay held for this prospect.
                await sms_setter_ai.hold_offered_slots(conn, int(ai_draft_id))
                # A capture_email reply just went out ("I'll send it over"):
                # queue the Send Info / Gatekeeper Deferral email now rather
                # than on the local worker's next poll.
                await sms_setter_ai.task_todos(conn)
        else:
            # Dylan texting them himself supersedes any check-in the setter
            # had scheduled — but not one he scheduled himself (Inbox's
            # + AI FOLLOW-UP), which he may well set before texting them.
            await conn.execute(
                f"UPDATE sms_conversations SET ai_followup_due_at = NULL, ai_followup_set_at = NULL, "
                f"ai_followup_note = NULL, ai_followup_by = NULL WHERE {_phone_match('phone', '$1')} "
                f"AND ai_followup_due_at IS NOT NULL AND ai_followup_by IS DISTINCT FROM 'dylan'",
                phone,
            )
        await conn.execute(
            f"UPDATE sms_ai_drafts SET status = 'dismissed', decided_at = now() "
            f"WHERE {_phone_match('phone', '$1')} AND status = 'pending'",
            phone,
        )
        # Replying IS the "Reply to X" to-do the SMS setter created for
        # this prospect — complete it (the To-Do tab completes by deleting).
        await conn.execute(
            f"DELETE FROM todos WHERE NOT done AND sms_reply_phone IS NOT NULL "
            f"AND {_phone_match('sms_reply_phone', '$1')}",
            phone,
        )

    return {"ok": True, "contact_id": conv.get("contact_id")}


_CLOSE_DISPOSITION_TO_CONTACT_STATUS = {
    "booked":        "appointment-booked",
    "not_interested": "not-interested",
}


@router.post("/sms/conversations/{phone}/close")
async def close_conversation(phone: str, payload: Optional[dict] = None):
    """Close a thread. `disposition` is 'booked' (default) or 'not_interested' —
    determines both the closed-thread badge and the linked contact's status."""
    disposition = (payload or {}).get("disposition", "booked")
    if disposition not in _CLOSE_DISPOSITION_TO_CONTACT_STATUS:
        disposition = "booked"

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE sms_conversations SET status = 'closed', disposition = $2, updated_at = now() WHERE phone = $1",
            phone, disposition,
        )
        row = await conn.fetchrow(
            "SELECT contact_id FROM sms_conversations WHERE phone = $1", phone
        )
        if row and row["contact_id"]:
            await conn.execute(
                "UPDATE contacts SET status = $2, updated_at = now() WHERE id = $1",
                row["contact_id"], _CLOSE_DISPOSITION_TO_CONTACT_STATUS[disposition],
            )
    return {"ok": True}


@router.post("/sms/conversations/{phone}/mark-unread")
async def mark_unread(phone: str):
    """Undo read-tracking — clears last_read_at so the thread reappears in
    the Inbox's Needs Reply / unread list, symmetric to the auto mark-read
    that happens on GET /sms/conversations/{phone}."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE sms_conversations SET last_read_at = NULL WHERE phone = $1", phone
        )
    return {"ok": True}


@router.post("/sms/conversations/{phone}/reopen")
async def reopen_conversation(phone: str):
    """Undo a close — sets the thread back to active so it shows up in the
    Inbox again (e.g. a conversation auto-closed by an old booking flow)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE sms_conversations SET status = 'active', updated_at = now() WHERE phone = $1",
            phone,
        )
    return {"ok": True}


@router.delete("/sms/conversations/{phone}")
async def delete_conversation(phone: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM sms_messages WHERE phone = $1", phone)
        await conn.execute("DELETE FROM sms_conversations WHERE phone = $1", phone)
    return {"ok": True}
