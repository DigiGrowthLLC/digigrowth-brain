"""Texts to clinics that call their own leads (Dylan approved this exception 2026-12-30).

Every text carries a scoped call link (lead_call_bridge.call_page_url), grouped per clinic:
  lead_call_new       new lead(s) arrived (not in the clinic's quiet hours)
  lead_call_reminder  first call still not made 12h in
  lead_call_final     first call still not made 20h in (4h left; also to the clinic's main line; sent even at night)
  lead_call_digest    8am clinic time: leads due for attempt 2 or 3 today
Stages are in client_thread_log.CLIENT_DIRECTED_STAGES (standing rule: every client text shows in their OS thread).
GSM-7 only: no em dash, curly quotes or emoji.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from db import get_pool
import client_sms
import lead_flags
import self_call
import lead_call_bridge as lc
from timezone_lookup import clinic_timezone

NEW_MAX_AGE = timedelta(hours=48)  # never text about a lead that is already old news
REMIND_AT = timedelta(hours=12)
FINAL_AT = timedelta(hours=20)


def _gsm(s: str) -> str:
    """Names with accents or curly quotes would flip the text to UCS-2 (double cost)."""
    import unicodedata
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def _names(rows, n: int = 3) -> str:
    names = [_gsm((r["owner"] or r["phone"] or "lead").strip()) for r in rows]
    out = ", ".join(names[:n])
    return out + (f" +{len(names) - n} more" if len(names) > n else "")


def new_text(rows, url: str) -> str:
    if len(rows) == 1:
        r = rows[0]
        return f"New lead: {_gsm(r['owner'] or 'No name')}, {r['phone']}. Tap to call them within 24 hours: {url}"
    return f"{len(rows)} new leads: {_names(rows)}. Tap to call them within 24 hours: {url}"


def reminder_text(rows, url: str, hours_left: int) -> str:
    return (f"Reminder: {len(rows)} lead{'s' if len(rows) != 1 else ''} not called yet ({_names(rows)}). "
            f"About {hours_left}h left for the first call or the guarantee no longer applies: {url}")


def digest_text(rows, url: str) -> str:
    return (f"Good morning. {len(rows)} lead{'s' if len(rows) != 1 else ''} due for a follow-up call today "
            f"({_names(rows)}). Tap to call: {url}")


async def _clients(conn):
    return await conn.fetch(
        """SELECT c.id, c.name, c.phone AS client_phone, c.lead_call_mode_since, cmc.call_forward_number
           FROM clients c JOIN client_marketing_config cmc ON cmc.client_id = c.id
           WHERE c.lead_call_mode = 'self' AND c.lead_call_mode_since IS NOT NULL""")


async def _send(client_id: int, to: str | None, body: str, stage: str) -> bool:
    if not to:
        return False
    try:
        return bool(await client_sms.send_client_sms(client_id, to, body, stage=stage))
    except Exception as e:
        print(f"[lead_call_alerts] send failed client {client_id} ({stage}): {e}")
        return False


async def process_due() -> None:
    pool = await get_pool()
    now = datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        clients = await _clients(conn)
    for cl in clients:
        try:
            await _one(cl, now)
        except Exception as e:
            print(f"[lead_call_alerts] client {cl['id']} failed: {e}")


async def _one(cl, now: datetime) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        to = lc.e164(cl["call_forward_number"]) or lc.e164(cl["client_phone"])
        main = lc.e164(cl["client_phone"])
        tz = await clinic_timezone(conn, cl["id"])
        rows = await conn.fetch(self_call._LEADS_SQL, cl["id"], list(self_call.SOURCES), cl["lead_call_mode_since"])
        # contacts columns the shared query doesn't select
        flags = {r["id"]: r for r in await conn.fetch(
            "SELECT id, lc_alert_new_at, lc_alert_4h_at, lc_alert_final_at FROM contacts WHERE client_id = $1 AND id = ANY($2::text[])",
            cl["id"], [r["id"] for r in rows])}
    quiet = lead_flags.in_quiet_hours(tz, now)
    url = lc.call_page_url(cl["id"])

    def open_first(r):
        return not r["first_called_at"] and not self_call._complete(r)

    # new leads
    new = [r for r in rows if flags[r["id"]]["lc_alert_new_at"] is None and now - r["created_at"] <= NEW_MAX_AGE and open_first(r)]
    if new and not quiet and await _send(cl["id"], to, new_text(new, url), "lead_call_new"):
        await _mark(cl["id"], [r["id"] for r in new], "lc_alert_new_at")
    # 12h reminder / 20h final
    rem = [r for r in rows if open_first(r) and flags[r["id"]]["lc_alert_4h_at"] is None
           and REMIND_AT <= now - r["created_at"] < FINAL_AT]
    if rem and not quiet and await _send(cl["id"], to, reminder_text(rem, url, 12), "lead_call_reminder"):
        await _mark(cl["id"], [r["id"] for r in rem], "lc_alert_4h_at")
    fin = [r for r in rows if open_first(r) and flags[r["id"]]["lc_alert_final_at"] is None
           and FINAL_AT <= now - r["created_at"] < self_call.DEADLINE]
    if fin:
        ok = await _send(cl["id"], to, reminder_text(fin, url, 4), "lead_call_final")
        if ok and main and main != to:
            await _send(cl["id"], main, reminder_text(fin, url, 4), "lead_call_final")
        if ok:
            await _mark(cl["id"], [r["id"] for r in fin], "lc_alert_final_at")
    # 8am digest of follow-up calls due today
    local = now.astimezone(_zone(tz))
    if 8 <= local.hour < 12 and not await _digested_today(cl["id"], local.date()):
        due = [r for r in rows if r["first_called_at"] and not self_call._complete(r)
               and self_call._state(r, now)["due_now"] and now - r["created_at"] < self_call.SEQUENCE_DEADLINE]
        if due and await _send(cl["id"], to, digest_text(due, url), "lead_call_digest"):
            async with pool.acquire() as conn:
                await conn.execute("UPDATE clients SET lead_call_digest_on = $2 WHERE id = $1", cl["id"], local.date())


def _zone(tz: str):
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo(tz)
    except Exception:
        return ZoneInfo("America/Chicago")


async def _digested_today(client_id: int, day) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return (await conn.fetchval("SELECT lead_call_digest_on FROM clients WHERE id = $1", client_id)) == day


async def _mark(client_id: int, ids: list[str], col: str) -> None:
    assert col in ("lc_alert_new_at", "lc_alert_4h_at", "lc_alert_final_at")
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(f"UPDATE contacts SET {col} = now() WHERE client_id = $1 AND id = ANY($2::text[])", client_id, ids)
