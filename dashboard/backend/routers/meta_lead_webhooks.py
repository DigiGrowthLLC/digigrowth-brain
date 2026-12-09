"""
Public webhook for Meta (Facebook/Instagram) Lead Ads form submissions.
Unlike this codebase's Twilio webhooks (client_sms_webhooks.py, sms.py),
which carry no signature verification, this endpoint IS on the open
internet with no unguessable token in its URL — every POST must be
verified via Meta's X-Hub-Signature-256 HMAC before it's trusted.

Flow: Meta calls the leadgen change → resolve page_id to a client via
client_marketing_config.meta_page_id → fetch the lead's field data via
Graph API using META_SYSTEM_USER_TOKEN (the same one shared System User
token meta_ads.py uses — see that module's docstring for the Business
Manager structure) → create/claim a contacts row using the EXACT same
ownership contract as routers/client_portal.py's portal_create_lead
(never reimplemented separately) → hand off to
response_ai.initiate_conversation() for a genuinely new/claimed contact.

Correction (2026-09-22), part 1 — infrastructure that does NOT need Meta App
Review, since it's all within DigiGrowth's own Business Manager: (1) the
target Page must have leadgen_tos_accepted=true, (2) the Page must be added
as an asset to the same System User meta_ads.py uses, with a token scoped
to include leads_retrieval + pages_manage_ads (confirmed live: calling
{leadgen_id}?fields=field_data requires exchanging the System User token
for a Page access token first — see _get_page_access_token below — plain
ads_read/ads_management alone is not enough), and (3) that Page must be
subscribed to this app's `leadgen` webhook field (POST
/{page-id}/subscribed_apps with subscribed_fields=leadgen, using a
Page-scoped token — a separate one-time step per Page, not automatic just
from creating a Lead Ads form). All three of these were done and verified
live for CrosaCore's Page on 2026-09-22 without any App Review.

Correction, part 2 — this does NOT mean real traffic is unblocked. Verified
directly against Meta's own developer docs (developers.facebook.com/
documentation/ads-commerce/marketing-api/guides/lead-ads) 2026-09-22:
unlike ads_read/ads_management, the leads_retrieval permission specifically
DOES require actual Meta App Review to receive real (non-test) lead data —
Standard Access for this permission only works with test Pages/forms,
regardless of whether the Page is owned within DigiGrowth's own Business
Manager. So until App Review for leads_retrieval is submitted and
approved, this endpoint is correctly wired end-to-end but will only ever
receive Meta's "Test Lead" submissions (sent to Page admins/app
testers/developers only), never a real public lead from a live campaign.

Workaround (2026-09-29): POST /webhooks/make-leadgen below takes the same
leads relayed by a Make.com scenario, which reads them through Make's own
App-Reviewed Meta app. Everything after the Graph API fetch (_ingest_lead)
is shared between the two entry points.
"""
import hashlib
import hmac
import json
import os
import uuid

import httpx
from fastapi import APIRouter, Request, Response

import client_dm_agent
import response_ai
from db import get_pool

router = APIRouter()  # public — no auth, mounted with no prefix in main.py

_GRAPH_BASE = "https://graph.facebook.com/v21.0"

# Meta's Lead Ads standard fields use a few different aliases across form
# templates/API versions — checking several known ones rather than trusting
# exactly one. Flagged as an assumption to verify against Meta's current
# docs once real leads start arriving.
_PHONE_FIELD_NAMES = {"phone_number", "phone"}
_EMAIL_FIELD_NAMES = {"email"}
_NAME_FIELD_NAMES = {"full_name", "name"}


@router.get("/webhooks/meta-leadgen")
async def meta_leadgen_verify(request: Request):
    params = request.query_params
    if (
        params.get("hub.mode") == "subscribe"
        and params.get("hub.verify_token") == os.environ.get("META_WEBHOOK_VERIFY_TOKEN")
    ):
        return Response(content=params.get("hub.challenge", ""), media_type="text/plain")
    return Response(status_code=403)


def _verify_signature(raw_body: bytes, signature_header: str | None) -> bool:
    secret = os.environ.get("META_APP_SECRET")
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.removeprefix("sha256="))


_NON_ANSWER_FIELDS = _PHONE_FIELD_NAMES | _EMAIL_FIELD_NAMES | _NAME_FIELD_NAMES | {"page_id", "leadgen_id", "id", "platform", "ad_id", "ad_name", "adset_name", "campaign_name"}


def _platform(value) -> str | None:
    """Meta's lead `platform` ("fb" / "ig", or spelled out) -> 'facebook' / 'instagram'."""
    v = str(value or "").strip().lower()
    if v in ("ig", "instagram"):
        return "instagram"
    if v in ("fb", "facebook"):
        return "facebook"
    return None


def _humanize(text: str) -> str:
    """Meta hands over question keys and multiple-choice answers as
    snake_case keys ("what_have_you_tried_so_far?", "lower_back")."""
    text = text.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _form_answers(field_data: list[dict]) -> list[dict]:
    """The lead's answers to the form's own questions, in form order —
    everything except the contact fields stored in their own columns."""
    answers = []
    for f in field_data or []:
        key = (f.get("name") or "").strip()
        if not key or key.lower() in _NON_ANSWER_FIELDS:
            continue
        values = [str(v).strip() for v in (f.get("values") or []) if str(v).strip()]
        if values:
            answers.append({
                "question": _humanize(key),
                "answer": ", ".join(v if " " in v else _humanize(v) for v in values),
            })
    return answers


def _extract_field(field_data: list[dict], names: set[str]) -> str | None:
    for f in field_data or []:
        if (f.get("name") or "").lower() in names:
            values = f.get("values") or []
            if values:
                return str(values[0]).strip() or None
    return None


async def _get_page_access_token(http: httpx.AsyncClient, page_id: str, system_user_token: str) -> str:
    """Exchange the System User token for a Page-scoped token. Required —
    confirmed live 2026-09-22 against CrosaCore's own Page: calling a
    leadgen endpoint with the System User token directly fails with
    "(#190) This method must be called with a Page Access Token" even
    though the System User has pages_manage_ads + leads_retrieval and the
    Page is a shared asset. The System User token is only valid to look up
    this exchange token, not to read Page-scoped resources itself."""
    resp = await http.get(
        f"{_GRAPH_BASE}/{page_id}",
        params={"fields": "access_token", "access_token": system_user_token},
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Failed to get Page access token for page {page_id}: {resp.status_code} {resp.text.strip()[:300]}")
    page_token = resp.json().get("access_token")
    if not page_token:
        raise RuntimeError(f"No access_token in Page token exchange response for page {page_id}")
    return page_token


async def _fetch_lead_fields(leadgen_id: str, page_id: str, system_user_token: str) -> tuple[list[dict], str | None]:
    async with httpx.AsyncClient() as http:
        page_token = await _get_page_access_token(http, page_id, system_user_token)
        resp = await http.get(
            f"{_GRAPH_BASE}/{leadgen_id}",
            params={"access_token": page_token, "fields": "field_data,platform"},
            timeout=30,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Meta Graph API returned {resp.status_code}: {resp.text.strip()[:300]}")
        j = resp.json()
        return j.get("field_data", []), _platform(j.get("platform"))


async def _process_lead(client_id: int | None, leadgen_id: str, page_id: str, token: str) -> None:
    try:
        field_data, platform = await _fetch_lead_fields(leadgen_id, page_id, token)
    except Exception as e:
        print(f"[meta_lead_webhooks] failed to fetch lead {leadgen_id} for client={client_id}: {e}")
        return
    await _ingest_lead(client_id, leadgen_id, field_data, platform)


_AD_META_KEYS = ("ad_id", "ad_name", "adset_name", "campaign_name")


async def _ingest_lead(client_id: int | None, leadgen_id: str, field_data: list[dict],
                       platform: str | None = None, ad_meta: dict | None = None) -> str:
    """Shared by both entry points — Meta's own webhook (after the Graph API
    fetch above) and the Make.com relay below (which hands over field_data
    already resolved). Returns a short status string for the Make relay's
    response body; Meta's webhook ignores it.

    client_id=None means this form belongs to Dylan's OWN Facebook Page, not a
    client's — mirrors routers/calendly_webhooks.py's Dylan's-own-pipeline
    branch: still creates/claims a contacts row from the submitted form data
    so the lead lands in the internal CRM, it just never touches
    client_marketing_config or fires response_ai (a client-only SMS
    auto-response feature — sms_setter_ai.py only drafts replies on
    campaign-tagged cold threads, so it has no path to open a thread with
    DigiGrowth's own inbound leads yet)."""
    phone = _extract_field(field_data, _PHONE_FIELD_NAMES)
    if not phone:
        print(f"[meta_lead_webhooks] lead {leadgen_id} for client={client_id} has no phone — skipping")
        return "skipped: no phone"
    email = _extract_field(field_data, _EMAIL_FIELD_NAMES)
    name = _extract_field(field_data, _NAME_FIELD_NAMES)
    answers = _form_answers(field_data)
    ad_meta = {k: (str((ad_meta or {}).get(k) or "").strip() or None) for k in _AD_META_KEYS}

    pool = await get_pool()
    async with pool.acquire() as conn:
        # Exact same ownership contract as client_portal.py's
        # portal_create_lead — never claim an anchor contact or another
        # client's already-owned lead just because it shares a phone
        # number; an unowned contact is fair game. For Dylan's own pipeline
        # (client_id is None), an anchor contact IS fair game too — that's
        # just this business's own sales contact, legitimate to link.
        existing = await conn.fetchrow(
            "SELECT id, client_id, is_client_anchor, tags FROM contacts WHERE phone = $1", phone,
        )
        if existing and existing["is_client_anchor"] and client_id is not None:
            print(f"[meta_lead_webhooks] lead {leadgen_id} phone matches the anchor contact — skipping")
            return "skipped: anchor contact"
        if existing and existing["client_id"] is not None and existing["client_id"] != client_id:
            print(f"[meta_lead_webhooks] lead {leadgen_id} phone already belongs to another client — skipping")
            return "skipped: owned by another client"
        is_new_or_claimed = not existing or existing["client_id"] is None

        row = await conn.fetchrow(
            """
            INSERT INTO contacts (id, business, owner, phone, email, status, client_id, tags, lead_source, form_answers, lead_platform,
                                  ad_id, ad_name, adset_name, campaign_name, meta_lead_id)
            VALUES ($1, NULL, $2, $3, $4, 'new', $5, ARRAY['meta_lead'], 'meta_form', $6::jsonb, $7, $8, $9, $10, $11, $12)
            ON CONFLICT (phone) DO UPDATE SET
                meta_lead_id = COALESCE(EXCLUDED.meta_lead_id, contacts.meta_lead_id),
                lead_platform = COALESCE(EXCLUDED.lead_platform, contacts.lead_platform),
                ad_id = COALESCE(EXCLUDED.ad_id, contacts.ad_id),
                ad_name = COALESCE(EXCLUDED.ad_name, contacts.ad_name),
                adset_name = COALESCE(EXCLUDED.adset_name, contacts.adset_name),
                campaign_name = COALESCE(EXCLUDED.campaign_name, contacts.campaign_name),
                owner      = COALESCE(EXCLUDED.owner, contacts.owner),
                email      = COALESCE(EXCLUDED.email, contacts.email),
                form_answers = COALESCE(EXCLUDED.form_answers, contacts.form_answers),
                client_id  = COALESCE(contacts.client_id, EXCLUDED.client_id),
                lead_source = COALESCE(contacts.lead_source, EXCLUDED.lead_source),
                tags       = CASE WHEN 'meta_lead' = ANY(contacts.tags) THEN contacts.tags
                                   ELSE array_append(contacts.tags, 'meta_lead') END,
                updated_at = now()
            RETURNING *
            """,
            str(uuid.uuid4()), name, phone, email, client_id, json.dumps(answers) if answers else None, platform,
            ad_meta["ad_id"], ad_meta["ad_name"], ad_meta["adset_name"], ad_meta["campaign_name"],
            (leadgen_id or None),
        )

    # Every lead this webhook ever sees came from a paid Meta Lead Ads form
    # by definition — there's no organic path into this handler at all — so
    # a client's lead is unconditionally tagged ads-lead here, same
    # ads-lead/organic-lead vocabulary calendly_webhooks.py's invitee.created
    # handler uses for a Calendly booking. Guarded the same way: only applied
    # when the contact doesn't already carry either tag, so this never
    # clobbers a lead the client (or a rep) already tagged some other way.
    if client_id is not None:
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE contacts SET tags = array_append(tags, 'ads-lead'), updated_at = now() "
                "WHERE id = $1 AND NOT ('ads-lead' = ANY(tags)) AND NOT ('organic-lead' = ANY(tags))",
                row["id"],
            )

    if is_new_or_claimed and client_id is not None:
        await response_ai.initiate_conversation(client_id, row["phone"], lead_name=name, lead_email=email)
        return "ok: saved, opener queued"
    return "ok: saved"


async def _page_owner(conn, page_id: str) -> tuple[bool, int | None]:
    """(is_known, client_id) — a client's Page resolves via
    client_marketing_config.meta_page_id; Dylan's own Page via dialer_settings
    key 'dylan_meta_page_id' (set the same way as his own Calendly token —
    see calendly_admin.py), which resolves to client_id=None."""
    mapped = await conn.fetchrow(
        "SELECT client_id FROM client_marketing_config WHERE meta_page_id = $1", page_id,
    )
    if mapped:
        return True, mapped["client_id"]
    dylan_page = await conn.fetchrow("SELECT value FROM dialer_settings WHERE key = 'dylan_meta_page_id'")
    return bool(dylan_page and dylan_page["value"] == page_id), None


@router.post("/webhooks/meta-leadgen")
async def meta_leadgen_inbound(request: Request):
    raw_body = await request.body()
    if not _verify_signature(raw_body, request.headers.get("X-Hub-Signature-256")):
        return Response(status_code=403)

    token = os.environ.get("META_SYSTEM_USER_TOKEN")
    payload = await request.json()

    pool = await get_pool()
    # One callback URL per webhook object, so Page DMs (object "page") and
    # Instagram DMs (object "instagram") arrive here too, as `messaging`
    # events: they go to the social media conversation agent.
    platform = "instagram" if payload.get("object") == "instagram" else "facebook"
    for entry in payload.get("entry", []):
        if entry.get("messaging"):
            await client_dm_agent.handle_webhook_entry(platform, entry)
        for change in entry.get("changes", []):
            if change.get("field") != "leadgen":
                continue
            value = change.get("value", {})
            leadgen_id = value.get("leadgen_id")
            page_id = value.get("page_id")
            if not leadgen_id or not page_id:
                continue
            async with pool.acquire() as conn:
                known, resolved_client_id = await _page_owner(conn, str(page_id))
            if not known:
                print(f"[meta_lead_webhooks] no client or Dylan's own page mapped to page_id={page_id} — skipping lead {leadgen_id}")
                continue
            if not token:
                print(f"[meta_lead_webhooks] META_SYSTEM_USER_TOKEN not set — skipping lead {leadgen_id}")
                continue
            await _process_lead(resolved_client_id, leadgen_id, str(page_id), token)

    return Response(content="", media_type="text/plain")


@router.post("/webhooks/make-leadgen")
async def make_leadgen_inbound(request: Request):
    """Make.com relay — a Make scenario ("Facebook Lead Ads → New Lead", then
    an HTTP POST here) reads leads through Make's own App-Reviewed Meta app,
    which sidesteps the leads_retrieval App Review blocker described in the
    module docstring. Authenticated by a shared secret in the
    X-Webhook-Secret header (MAKE_LEADGEN_SECRET), not the dashboard
    password, so a leaked scenario blueprint can't unlock /api.

    Body: {"page_id", "leadgen_id", "field_data": [{"name", "values"}]} in
    Meta's own shape, or the same fields flat ({"full_name": ..., "phone_number":
    ..., "email": ...}), as JSON or form-encoded — whichever Make's mapping
    produces. answers_json (make_leadgen.py's scenarios) is the lead's whole
    form as a JSON object, custom questions included."""
    secret = os.environ.get("MAKE_LEADGEN_SECRET")
    if not secret or not hmac.compare_digest(request.headers.get("X-Webhook-Secret", ""), secret):
        return Response(status_code=403)

    # Form-encoded is what the scenario actually sends — Make escapes each
    # value itself, unlike a hand-templated JSON body a quote in a name breaks.
    if "application/json" in request.headers.get("content-type", ""):
        body = await request.json()
    else:
        body = dict(await request.form())
    answers_json = body.pop("answers_json", None)
    page_id = str(body.get("page_id") or "")
    leadgen_id = str(body.get("leadgen_id") or body.get("id") or "")
    field_data = body.get("field_data")
    if not isinstance(field_data, list):
        field_data = [{"name": k, "values": [v]} for k, v in body.items() if isinstance(v, (str, int))]
    try:
        answers = json.loads(answers_json) if answers_json else {}
    except ValueError:
        print(f"[meta_lead_webhooks] make relay: unparseable answers_json for lead {leadgen_id}")
        answers = {}
    if isinstance(answers, dict):
        have = {(f.get("name") or "").lower() for f in field_data}
        field_data += [
            {"name": k, "values": v if isinstance(v, list) else [v]}
            for k, v in answers.items() if k.lower() not in have and v not in (None, "")
        ]

    pool = await get_pool()
    async with pool.acquire() as conn:
        known, client_id = await _page_owner(conn, page_id)
    if not known:
        # Never guess an owner — a client's lead must not land in Dylan's own
        # CRM (or vice versa). Set the Page's meta_page_id in the client's
        # marketing config first.
        print(f"[meta_lead_webhooks] make relay: page_id={page_id!r} not mapped — skipping lead {leadgen_id}")
        return {"status": "skipped: page not mapped"}

    platform = _platform(body.get("platform") or (answers.get("platform") if isinstance(answers, dict) else None))
    ad_meta = {k: body.get(k) or (answers.get(k) if isinstance(answers, dict) else None) for k in _AD_META_KEYS}
    status = await _ingest_lead(client_id, leadgen_id, field_data, platform, ad_meta)
    return {"status": status}
