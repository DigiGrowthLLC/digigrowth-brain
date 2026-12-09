"""
Provisions a REAL client's own Twilio number — deliberately separate from
routers/sms.py, which sends/receives on DigiGrowth's own shared Twilio
number for DigiGrowth's own outreach. Nothing here ever touches
TWILIO_ACCOUNT_SID/TWILIO_AUTH_TOKEN's number (os.environ["TWILIO_PHONE_NUMBER"])
or writes to sms_messages/sms_conversations.

Uses a Twilio Subaccount per client (created under DigiGrowth's master
Twilio account via TWILIO_ACCOUNT_SID/TWILIO_AUTH_TOKEN) so each client's
usage/billing is cleanly isolated and a client's number can be fully
suspended/closed without touching any other client's or DigiGrowth's own
Twilio usage.
"""
import os

from twilio.rest import Client as TwilioClient

from db import get_pool
from sms_text import gsm7_safe


def _master_client() -> TwilioClient:
    return TwilioClient(
        os.environ["TWILIO_ACCOUNT_SID"],
        os.environ["TWILIO_AUTH_TOKEN"],
    )


def _find_number(subaccount_client, area_code: str | None, near_phone: str | None):
    """Most local number Twilio has (Dylan, 2026-11-25: Boulder's 303/720 were
    sold out and the old fallback bought a Minnesota 218 number). Order: the
    clinic's own area code, then near the clinic's phone (50 then 150 miles,
    which covers overlay codes and the rest of the region), then any US number.
    Returns (candidates, match) where match is "area_code", "near_50", "near_150"
    or "anywhere"."""
    local = subaccount_client.available_phone_numbers("US").local
    base = {"limit": 1, "sms_enabled": True, "voice_enabled": True}
    attempts = []
    if area_code:
        attempts.append(("area_code", {"area_code": area_code}))
    if near_phone:
        attempts += [("near_50", {"near_number": near_phone, "distance": 50}),
                     ("near_150", {"near_number": near_phone, "distance": 150})]
    attempts.append(("anywhere", {}))
    for match, kw in attempts:
        try:
            found = local.list(**base, **kw)
        except Exception:
            found = []
        if found:
            return found, match
    return [], None


async def provision_client_number(client_id: int, area_code: str | None = None,
                                  near_phone: str | None = None) -> dict:
    """
    Idempotent: if the client already has a subaccount/number in
    client_marketing_config, skips straight to Voice provisioning instead of
    buying a second number. Buys the first available local number in
    `area_code` (or Twilio's default search if omitted) under a new (or
    existing) subaccount named for the client.

    Also provisions Voice calling (client_dialer.py's "Call" button) in the
    same subaccount — a Signing API Key + a TwiML Application, both required
    to mint a Twilio Access Token, neither of which the SMS-only path above
    ever needed. Checked/created independently of the SMS provisioning above
    (its own `if`, not an `elif`) so re-running this for a client who
    already has a number just backfills the missing Voice pieces, rather
    than being skipped entirely by the SMS branch's own early return.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        client = await conn.fetchrow("SELECT id, name FROM clients WHERE id = $1", client_id)
        if not client:
            raise ValueError(f"Client {client_id} not found")

        config = await conn.fetchrow(
            "SELECT * FROM client_marketing_config WHERE client_id = $1",
            client_id,
        )

        master = _master_client()
        subaccount_sid = config["twilio_subaccount_sid"] if config else None
        if not subaccount_sid:
            subaccount = master.api.accounts.create(
                friendly_name=f"DigiGrowth Client — {client['name']}"
            )
            subaccount_sid = subaccount.sid
            # Save it right away: if the number search below fails (no numbers
            # in their area code), client_autosetup retries with any area code,
            # and that retry must reuse this subaccount. Saving only at the end
            # left an empty duplicate subaccount per client (Advantage 10-07,
            # Boulder 10-28, created a second apart).
            await conn.execute(
                """
                INSERT INTO client_marketing_config (client_id, twilio_subaccount_sid, updated_at)
                VALUES ($1, $2, now())
                ON CONFLICT (client_id) DO UPDATE
                    SET twilio_subaccount_sid = EXCLUDED.twilio_subaccount_sid, updated_at = now()
                """,
                client_id, subaccount_sid,
            )

        # Number purchases must be made as the subaccount, using its own
        # auth token (not the master's) — Twilio subaccounts have their own
        # auth_token, fetched via the master client.
        subaccount_client = TwilioClient(
            subaccount_sid,
            master.api.accounts(subaccount_sid).fetch().auth_token,
        )

        number_match = None
        if not (config and config["twilio_number"]):
            candidates, number_match = _find_number(subaccount_client, area_code, near_phone)
            if not candidates:
                raise RuntimeError(f"No available Twilio numbers found for client {client_id}")

            purchased = subaccount_client.incoming_phone_numbers.create(
                phone_number=candidates[0].phone_number,
                sms_url=f"{os.environ.get('DASHBOARD_URL', '').rstrip('/')}/webhooks/client-sms/{client_id}",
            )
            phone_number = purchased.phone_number
        else:
            phone_number = config["twilio_number"]

        # Leads call this number back after the AI agent texts them —
        # forward those calls (routers/client_voice_webhooks.py). Both
        # webhooks are re-applied on every run so re-clicking Buy Number
        # fixes an older number, and re-points a number handed over from
        # another client (its URLs still carried the old client_id).
        dashboard_url = os.environ.get("DASHBOARD_URL", "").rstrip("/")
        for number in subaccount_client.incoming_phone_numbers.list(phone_number=phone_number, limit=1):
            number.update(
                sms_url=f"{dashboard_url}/webhooks/client-sms/{client_id}",
                sms_method="POST",
                voice_url=f"{dashboard_url}/webhooks/client-voice/{client_id}/incoming",
                voice_method="POST",
            )

        # A saved TwiML app / API key only works in the subaccount that owns
        # it — after a number handover the client's saved ones live in their
        # old subaccount, so recreate them here.
        def _owned(fetch) -> bool:
            try:
                fetch()
                return True
            except Exception:
                return False

        has_app = bool(config and config["twilio_twiml_app_sid"]) and _owned(
            lambda: subaccount_client.applications(config["twilio_twiml_app_sid"]).fetch())
        has_key = bool(config and config["twilio_api_key_sid"]) and _owned(
            lambda: subaccount_client.keys(config["twilio_api_key_sid"]).fetch())

        voice_fields = {}
        if not has_app:
            app = subaccount_client.applications.create(
                friendly_name=f"DigiGrowth Client Voice — {client['name']}",
                voice_url=f"{dashboard_url}/webhooks/client-voice/{client_id}/agent-join",
                voice_method="POST",
            )
            voice_fields["twilio_twiml_app_sid"] = app.sid
        if not has_key:
            key = subaccount_client.new_keys.create(friendly_name=f"DigiGrowth Client Voice — {client['name']}")
            voice_fields["twilio_api_key_sid"] = key.sid
            voice_fields["twilio_api_key_secret"] = key.secret

        row = await conn.fetchrow(
            f"""
            INSERT INTO client_marketing_config (
                client_id, twilio_subaccount_sid, twilio_number,
                twilio_twiml_app_sid, twilio_api_key_sid, twilio_api_key_secret, updated_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, now())
            ON CONFLICT (client_id) DO UPDATE
                SET twilio_subaccount_sid = EXCLUDED.twilio_subaccount_sid,
                    twilio_number = EXCLUDED.twilio_number,
                    {"twilio_twiml_app_sid = EXCLUDED.twilio_twiml_app_sid," if "twilio_twiml_app_sid" in voice_fields else ""}
                    {"twilio_api_key_sid = EXCLUDED.twilio_api_key_sid, twilio_api_key_secret = EXCLUDED.twilio_api_key_secret," if "twilio_api_key_sid" in voice_fields else ""}
                    updated_at = now()
            RETURNING *
            """,
            client_id, subaccount_sid, phone_number,
            voice_fields.get("twilio_twiml_app_sid") or (config["twilio_twiml_app_sid"] if config else None),
            voice_fields.get("twilio_api_key_sid") or (config["twilio_api_key_sid"] if config else None),
            voice_fields.get("twilio_api_key_secret") or (config["twilio_api_key_secret"] if config else None),
        )
        # number_match: how local the newly bought number is (None = kept the
        # existing one). Not a DB column; callers flag anything but "area_code".
        return {**dict(row), "number_match": number_match}


# Stages of texts that are part of the live conversation rather than a
# sequence. None covers rows logged before AI and manual replies got their
# own stage.
from client_thread_log import CLIENT_DIRECTED_STAGES  # noqa: E402

CONVERSATIONAL_STAGES = (None, "ai_reply", "manual_reply", "meta_lead_opener", "dm_handoff")


async def send_client_sms(client_id: int, to_number: str, body: str, stage: str | None = None,
                          manual: bool = False) -> bool:
    """Sends from the client's own provisioned number, via their own subaccount.

    Automated sends (everything except a reply the client types in the portal
    inbox, which passes manual=True) are silently skipped for a lead tagged
    Unqualified — see lead_flags.py.

    A manual send is logged with stage 'manual_reply' (response AI replies use
    'ai_reply'), so a human's text can be told apart from the agent's — the
    response AI learns from those (client_ai_lessons.py).

    Returns True if the text was handed to Twilio, False if an automated send
    was skipped (Unqualified / care stage / STOP). Callers that tell a person
    "I just texted you" (the voice agent) must check it."""
    if manual and stage is None:
        stage = "manual_reply"
    # Stored numbers come in every format ("'+13035073442" from a spreadsheet
    # import, "3033847150" from a form): send and log E.164 so Twilio takes it
    # and the thread lookups match (Boulder, 2026-12-02).
    from client_reactivation import normalize_phone
    to_number = normalize_phone(to_number) or to_number
    import lead_flags
    if not manual and await lead_flags.is_unqualified(client_id, phone=to_number):
        print(f"[client_sms] {to_number} (client={client_id}) is tagged Unqualified — skipping automated SMS ({stage or 'reply'})")
        return False
    if not manual and stage:
        import care_stage
        cs = await care_stage.stage_for_phone(client_id, to_number)
        if care_stage.blocks_marketing(stage, cs):
            print(f"[client_sms] {to_number} (client={client_id}) is care stage {cs!r} — skipping marketing SMS ({stage})")
            return False
    if not manual and await lead_flags.is_opted_out(client_id, to_number):
        print(f"[client_sms] {to_number} (client={client_id}) texted STOP — skipping automated SMS ({stage or 'reply'})")
        return False
    pool = await get_pool()
    async with pool.acquire() as conn:
        config = await conn.fetchrow(
            "SELECT twilio_subaccount_sid, twilio_number FROM client_marketing_config WHERE client_id = $1",
            client_id,
        )
        if not config or not config["twilio_subaccount_sid"] or not config["twilio_number"]:
            raise RuntimeError(f"Client {client_id} has no provisioned Twilio number yet")

        master = _master_client()
        subaccount_client = TwilioClient(
            config["twilio_subaccount_sid"],
            master.api.accounts(config["twilio_subaccount_sid"]).fetch().auth_token,
        )
        message = subaccount_client.messages.create(
            to=to_number, from_=config["twilio_number"], body=gsm7_safe(body),
        )

        await conn.execute(
            """
            INSERT INTO client_sms_messages (client_id, from_number, to_number, direction, body, twilio_sid, stage)
            VALUES ($1, $2, $3, 'outbound', $4, $5, $6)
            """,
            client_id, config["twilio_number"], to_number, body, message.sid, stage,
        )

    # Texts to the client themselves (not a lead) also show in the client's OS text thread.
    if stage in CLIENT_DIRECTED_STAGES:
        import client_thread_log
        async with pool.acquire() as conn:
            await client_thread_log.log_to_thread(conn, client_id, body, stage, fallback_phone=to_number)

    # A conversational text (a response AI reply, the Meta lead opener, or a
    # manual portal reply) enrolls the lead in the prospect follow-up.
    # Automated sequence sends carry their own stage and never enroll anyone.
    if stage == "manual_reply":
        # A human picking a closed thread back up reopens it (an escalated
        # one stays with the human until they hand it back in the portal).
        async with pool.acquire() as conn:
            await conn.execute(
                r"""
                UPDATE client_lead_conversations SET status = 'ai_active'
                WHERE client_id = $1 AND status = 'closed'
                  AND right(regexp_replace(phone, '\D', '', 'g'), 10) = right(regexp_replace($2, '\D', '', 'g'), 10)
                """,
                client_id, to_number,
            )
    if stage in CONVERSATIONAL_STAGES:
        import client_followup_sequence
        await client_followup_sequence.maybe_enroll(client_id, to_number)
    if stage == "manual_reply":
        import client_ai_lessons
        await client_ai_lessons.record_human_reply(client_id, to_number, body)
    return True
