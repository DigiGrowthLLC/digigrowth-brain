"""Every text DigiGrowth sends to a CLIENT (the business owner, not their leads) must show
in that client's text thread in the OS (sms_conversations + sms_messages). Dylan's standing rule,
2026-12-06: he kept finding client texts missing from the thread, one text type at a time.

Use `log_to_thread()` for any new client-directed text. send_client_sms() does it automatically for
stage='escalation_alert'. Booking alerts and milestone texts log themselves (client_booking_notification,
csm_extras). Never raises: the text already went out."""
from datetime import datetime

from db import get_pool

# Stages sent through send_client_sms whose recipient is the client, not a lead.
CLIENT_DIRECTED_STAGES = ("escalation_alert", "lead_call_new", "lead_call_reminder", "lead_call_final", "lead_call_digest")


async def thread_phone(conn, client_id: int, fallback: str | None = None) -> str | None:
    """The phone the client's OS thread is keyed on (same one booking alerts use)."""
    row = await conn.fetchrow(
        """SELECT cl.phone, anchor.phone AS anchor_phone FROM clients cl
           LEFT JOIN contacts anchor ON anchor.client_id = cl.id AND anchor.is_client_anchor
           WHERE cl.id = $1""", client_id)
    phone = ((row["phone"] or row["anchor_phone"] or "") if row else "").strip()
    return phone or (fallback or "").strip() or None


async def log_to_thread(conn, client_id: int, text: str, stage: str, sent_at: datetime | None = None,
                        fallback_phone: str | None = None) -> None:
    from routers import sms as sms_router
    try:
        phone = await thread_phone(conn, client_id, fallback_phone)
        if not phone:
            return
        await sms_router._get_or_create_conversation(conn, phone)
        await sms_router._store_message(conn, phone, "assistant", text, stage=stage,
                                        is_automated=True, sent_at=sent_at)
    except Exception as e:
        print(f"[client_thread_log] thread write failed for client {client_id} ({stage}): {e}")


async def _already_logged(conn, phone: str, stage: str, sent_at: datetime, body: str | None = None) -> bool:
    from routers import sms as sms_router
    return bool(await conn.fetchval(
        f"SELECT 1 FROM sms_messages WHERE stage = $2 AND direction = 'outbound' "
        f"AND {sms_router._phone_match('phone', '$1')} "
        f"AND ($4::text IS NULL OR body = $4) AND abs(extract(epoch FROM sent_at - $3)) < 3600 LIMIT 1",
        phone, stage, sent_at, body))


async def backfill_escalation_alerts() -> None:
    """Idempotent. Escalation alerts already sent to clients, with their exact stored text."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT client_id, to_number, body, stage, created_at AS sent_at FROM client_sms_messages "
            "WHERE stage = ANY($1::text[]) AND direction = 'outbound' ORDER BY created_at", list(CLIENT_DIRECTED_STAGES))
        for r in rows:
            try:
                phone = await thread_phone(conn, r["client_id"], r["to_number"])
                if phone and not await _already_logged(conn, phone, r["stage"], r["sent_at"], r["body"]):
                    await log_to_thread(conn, r["client_id"], r["body"], r["stage"],
                                        sent_at=r["sent_at"], fallback_phone=r["to_number"])
            except Exception as e:
                print(f"[client_thread_log] escalation backfill failed for client {r['client_id']}: {e}")


async def backfill_report_texts() -> None:
    """Idempotent. Weekly/final report texts already sent. The sent text wasn't stored, so it's
    rebuilt from the current template (wording is best-effort)."""
    import client_success as cs
    from routers import sms as sms_router
    from merge_fields import first_name_from_owner
    settings = await cs.get_settings()
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT r.id, r.client_id, r.kind, r.week_number, r.slug, r.sent_at, c.name, c.contact_name,
                      c.booking_notification_name
               FROM client_reports r JOIN clients c ON c.id = r.client_id
               WHERE r.sent_at IS NOT NULL AND 'sms' = ANY(r.sent_channels) ORDER BY r.sent_at""")
        for r in rows:
            try:
                phone = await thread_phone(conn, r["client_id"])
                if not phone:
                    continue
                first = ((r["booking_notification_name"] or "").split() or [None])[0] \
                    or first_name_from_owner(r["contact_name"]) or "there"
                pre = "csm_weekly" if r["kind"] == "weekly" else "csm_final"
                text = cs._fill(settings.get(f"{pre}_sms") or "",
                                {"first_name": first, "clinic": r["name"], "week": r["week_number"] or "",
                                 "link": cs.report_url(r["slug"])}).strip()
                if text and not await _already_logged(conn, phone, "client_report", r["sent_at"]):
                    await log_to_thread(conn, r["client_id"], sms_router.gsm7_safe(text), "client_report",
                                        sent_at=r["sent_at"])
            except Exception as e:
                print(f"[client_thread_log] report backfill failed for report {r['id']}: {e}")
