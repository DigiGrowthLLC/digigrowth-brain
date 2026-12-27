"""Plan of care + Google review campaign (client service, 2026-12-01).

When a clinic marks an appointment Showed + Closed in its portal, the outcome
card also asks how many visits the patient bought and how long their plan of
care runs. The day the plan ends, the patient gets a text from the clinic
(shared client number) asking for a Google review, plus one reminder 3 days
later. Everything is per appointment in `client_review_requests`; the clinic
switches the campaign / reminder on and off and sets the review link on the
portal's Your Messaging tab.

Review link: the clinic's own (client_marketing_config.review_link), else
Google's write-review URL built from booking_settings.google_place_id, else
looked up once via booking_conversion.fetch_google_reviews(). No link ->
the text waits and Dylan gets a To-Do.

Texts are plain GSM-7 (no em dashes, curly quotes or emoji).
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone

from db import get_pool
from merge_fields import first_name_from_owner
from timezone_lookup import clinic_timezone

REMINDER_DAYS = 3
# No "Reply STOP to opt out" line on review texts (Dylan, 2026-12-27): patients know the clinic and a STOP reply is still honored.

MESSAGES = {
    # Never framed as the last visit: patients often keep coming after their plan ends.
    "ask": ("Hi {first_name}, it's {business}. Thank you so much for choosing us for your care! "
            "If we've helped you, would you mind leaving us a quick Google review? It really helps "
            "other people find us: {link}"),
    "reminder": ("Hi {first_name}, just a friendly reminder in case this got buried. A quick Google "
                 "review would mean a lot to our team: {link} Thank you!"),
}


async def ensure_schema(conn) -> None:
    await conn.execute("""
        ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS review_campaign_enabled BOOLEAN NOT NULL DEFAULT true;
        ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS review_reminder_enabled BOOLEAN NOT NULL DEFAULT true;
        ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS review_link TEXT;
        CREATE TABLE IF NOT EXISTS client_review_requests (
            id               SERIAL PRIMARY KEY,
            client_id        INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
            appointment_id   INTEGER NOT NULL UNIQUE REFERENCES appointment_reminders(id) ON DELETE CASCADE,
            contact_id       TEXT,
            patient_name     TEXT,
            phone            TEXT,
            visits           INTEGER,
            plan_length      INTEGER,
            plan_unit        TEXT,
            send_on          DATE,
            -- off (plan saved, no text) | scheduled | waiting_link | sent | canceled | failed
            status           TEXT NOT NULL DEFAULT 'off',
            sent_at          TIMESTAMPTZ,
            reminder_sent_at TIMESTAMPTZ,
            error            TEXT,
            created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_review_requests_due ON client_review_requests(status, send_on);
        -- Plan of care details (2026-12-01): frequency x duration, payment and plan value,
        -- or why they didn't start care.
        ALTER TABLE client_review_requests ADD COLUMN IF NOT EXISTS visits_per_week INTEGER;
        ALTER TABLE client_review_requests ADD COLUMN IF NOT EXISTS payment_type TEXT;
        ALTER TABLE client_review_requests ADD COLUMN IF NOT EXISTS visit_rate NUMERIC(10,2);
        ALTER TABLE client_review_requests ADD COLUMN IF NOT EXISTS package_price NUMERIC(10,2);
        ALTER TABLE client_review_requests ADD COLUMN IF NOT EXISTS plan_value NUMERIC(10,2);
        ALTER TABLE client_review_requests ADD COLUMN IF NOT EXISTS not_started_reason TEXT;
    """)


def plan_end(start: date, length: int, unit: str) -> date:
    if unit == "months":
        m = start.month - 1 + length
        y, m = start.year + m // 12, m % 12 + 1
        return date(y, m, min(start.day, calendar.monthrange(y, m)[1]))
    return start + timedelta(weeks=length)


async def review_link(conn, client_id: int) -> tuple[str | None, str]:
    """(link, source) where source is 'clinic' | 'google' | 'none'."""
    row = await conn.fetchrow(
        "SELECT cmc.review_link, bs.google_place_id FROM clients c "
        "LEFT JOIN client_marketing_config cmc ON cmc.client_id = c.id "
        "LEFT JOIN booking_settings bs ON bs.client_id = c.id WHERE c.id = $1", client_id)
    if row and (row["review_link"] or "").strip():
        return row["review_link"].strip(), "clinic"
    if row and row["google_place_id"]:
        return f"https://search.google.com/local/writereview?placeid={row['google_place_id']}", "google"
    return None, "none"


async def _find_link(client_id: int) -> str | None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        link, _ = await review_link(conn, client_id)
    if link:
        return link
    try:
        import booking_conversion
        await booking_conversion.fetch_google_reviews(client_id)
    except Exception as e:
        print(f"[review_campaign] place lookup failed for client={client_id}: {e}")
        return None
    async with pool.acquire() as conn:
        return (await review_link(conn, client_id))[0]


async def settings(conn, client_id: int) -> dict:
    row = await conn.fetchrow(
        "SELECT review_campaign_enabled, review_reminder_enabled, review_link FROM client_marketing_config "
        "WHERE client_id = $1", client_id)
    link, source = await review_link(conn, client_id)
    return {
        "enabled": row["review_campaign_enabled"] if row else True,
        "reminder_enabled": row["review_reminder_enabled"] if row else True,
        "custom_link": (row["review_link"] if row else None) or "",
        "link": link, "link_source": source,
    }


def fill(template: str, first_name: str, business: str, link: str) -> str:
    text = template.format(first_name=first_name or "there", business=business, link=link)
    return text.replace("Hi there,", "Hi,")


PAYMENT_TYPES = ("per_visit", "package", "insurance")
NOT_STARTED_REASONS = ("price", "insurance", "think_about_it", "schedule", "not_a_fit", "other")


async def save_request(client_id: int, appointment_id: int, body: dict) -> dict | None:
    """Plan of care from the portal outcome card (or the report page): visits
    (frequency x duration), how they pay and what the plan is worth, why they
    didn't start care, and whether to schedule the Google review text for
    the day care ends. Returns the stored row, None if the appointment isn't
    this client's."""
    def _int(v, lo, hi):
        try:
            n = int(float(v))
        except (TypeError, ValueError):
            return None
        return n if lo <= n <= hi else None

    def _money(v):
        try:
            n = round(float(str(v).replace("$", "").replace(",", "")), 2)
        except (TypeError, ValueError):
            return None
        return n if 0 <= n <= 1_000_000 else None

    per_week = _int(body.get("visits_per_week"), 1, 14)
    length = _int(body.get("plan_length"), 1, 104)
    unit = body.get("plan_unit") if body.get("plan_unit") in ("weeks", "months") else "weeks"
    visits = _int(body.get("visits"), 1, 500)
    if not visits and per_week and length and unit == "weeks":
        visits = per_week * length
    payment = body.get("payment_type") if body.get("payment_type") in PAYMENT_TYPES else None
    rate = _money(body.get("visit_rate")) if payment in ("per_visit", "insurance") else None
    package = _money(body.get("package_price")) if payment == "package" else None
    value = package if payment == "package" else (round(rate * visits, 2) if rate is not None and visits else None)
    reason = body.get("not_started_reason") if body.get("not_started_reason") in NOT_STARTED_REASONS else None
    schedule = bool(body.get("schedule"))
    send_on = None
    if body.get("send_on"):
        try:
            send_on = date.fromisoformat(str(body["send_on"])[:10])
        except ValueError:
            raise ValueError("send_on must be a date (YYYY-MM-DD)")

    pool = await get_pool()
    async with pool.acquire() as conn:
        appt = await conn.fetchrow(
            """SELECT a.id, a.contact_id, a.prospect_name, a.prospect_phone, a.appointment_at, a.outcome_show,
                      a.outcome_close, c.phone AS contact_phone
               FROM appointment_reminders a JOIN contacts c ON c.id = a.contact_id
               WHERE a.id = $1 AND c.client_id = $2 AND NOT c.is_client_anchor""", appointment_id, client_id)
        if not appt:
            return None
        started = appt["outcome_show"] == "show" and appt["outcome_close"] == "closed"
        if not started:
            schedule = False
        else:
            reason = None
        care = (visits, length, unit, per_week, payment, rate, package, value, reason)
        existing = await conn.fetchrow("SELECT * FROM client_review_requests WHERE appointment_id = $1", appointment_id)
        if existing and existing["status"] == "sent":
            # Already asked: keep the plan details current, never re-send.
            await conn.execute(
                """UPDATE client_review_requests SET visits = $2, plan_length = $3, plan_unit = $4, visits_per_week = $5,
                     payment_type = $6, visit_rate = $7, package_price = $8, plan_value = $9, not_started_reason = $10,
                     updated_at = now() WHERE id = $1""", existing["id"], *care)
            return dict(await conn.fetchrow("SELECT * FROM client_review_requests WHERE id = $1", existing["id"]))

        if schedule and not send_on:
            if not length:
                raise ValueError("Add how long the plan of care is, or pick a send date.")
            tz = await clinic_timezone(conn, client_id)
            from zoneinfo import ZoneInfo
            start = appt["appointment_at"].astimezone(ZoneInfo(tz)).date()
            send_on = plan_end(start, length, unit)
        status = "scheduled" if schedule else "off"
        phone = appt["prospect_phone"] or appt["contact_phone"]
        if schedule and not phone:
            raise ValueError("This patient has no phone number on file.")
        row = await conn.fetchrow(
            """INSERT INTO client_review_requests
                 (client_id, appointment_id, contact_id, patient_name, phone, visits, plan_length, plan_unit,
                  visits_per_week, payment_type, visit_rate, package_price, plan_value, not_started_reason, send_on, status)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16)
               ON CONFLICT (appointment_id) DO UPDATE SET
                 phone = EXCLUDED.phone, patient_name = EXCLUDED.patient_name, visits = EXCLUDED.visits,
                 plan_length = EXCLUDED.plan_length, plan_unit = EXCLUDED.plan_unit,
                 visits_per_week = EXCLUDED.visits_per_week, payment_type = EXCLUDED.payment_type,
                 visit_rate = EXCLUDED.visit_rate, package_price = EXCLUDED.package_price,
                 plan_value = EXCLUDED.plan_value, not_started_reason = EXCLUDED.not_started_reason,
                 send_on = EXCLUDED.send_on, status = EXCLUDED.status, error = NULL, updated_at = now()
               RETURNING *""",
            client_id, appointment_id, appt["contact_id"], appt["prospect_name"], phone, *care[:8], reason,
            send_on if schedule else (existing["send_on"] if existing else None), status)
    out = dict(row)
    for k in ("visit_rate", "package_price", "plan_value"):
        if out.get(k) is not None:
            out[k] = float(out[k])
    return out


async def cancel_for_appointment(appointment_id: int) -> None:
    """Outcome changed away from Showed + Closed: drop a queued ask."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE client_review_requests SET status = 'canceled', updated_at = now() "
            "WHERE appointment_id = $1 AND status IN ('scheduled', 'waiting_link')", appointment_id)


async def cancel(client_id: int, request_id: int) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        r = await conn.execute(
            "UPDATE client_review_requests SET status = 'canceled', updated_at = now() "
            "WHERE id = $1 AND client_id = $2 AND status IN ('scheduled', 'waiting_link', 'failed')",
            request_id, client_id)
    return r != "UPDATE 0"


async def listing(client_id: int) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, appointment_id, contact_id, patient_name, phone, visits, plan_length, plan_unit, send_on,
                      status, sent_at, reminder_sent_at
               FROM client_review_requests
               WHERE client_id = $1 AND status IN ('scheduled', 'waiting_link', 'sent', 'failed')
               ORDER BY (status = 'sent'), send_on NULLS LAST, id DESC LIMIT 300""", client_id)
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- sender

async def _send(row: dict, kind: str, link: str) -> str:
    import client_sms
    import lead_flags
    pool = await get_pool()
    async with pool.acquire() as conn:
        business = await conn.fetchval("SELECT name FROM clients WHERE id = $1", row["client_id"])
    text = fill(MESSAGES[kind], first_name_from_owner(row["patient_name"]) if row["patient_name"] else "",
                business or "our clinic", link)
    try:
        await client_sms.send_client_sms(row["client_id"], row["phone"], text, stage=f"google_review_{kind}")
    except Exception as e:
        if "21610" in str(e):
            await lead_flags.set_opted_out(row["client_id"], row["phone"], True)
            return "skipped"
        print(f"[review_campaign] {kind} failed for request={row['id']}: {e}")
        return f"failed: {e}"[:300]
    return "sent"


async def send_due() -> None:
    """Every 30 min: asks whose plan ended today or earlier, then reminders
    REMINDER_DAYS after the ask. Clinic's local time, 10am-6pm Mon-Sat."""
    import client_reactivation as cr
    now = datetime.now(timezone.utc)
    pool = await get_pool()
    async with pool.acquire() as conn:
        due = await conn.fetch(
            """SELECT r.*, cmc.review_campaign_enabled, cmc.review_reminder_enabled
               FROM client_review_requests r
               LEFT JOIN client_marketing_config cmc ON cmc.client_id = r.client_id
               WHERE (r.status IN ('scheduled', 'waiting_link') AND r.send_on <= CURRENT_DATE + 1)
                  OR (r.status = 'sent' AND r.reminder_sent_at IS NULL AND r.sent_at < now() - interval '%s days')
               ORDER BY r.id""" % REMINDER_DAYS)
    tz_cache: dict[int, str] = {}
    link_cache: dict[int, str | None] = {}
    for r in due:
        r = dict(r)
        cid = r["client_id"]
        if r["review_campaign_enabled"] is False:
            continue
        if cid not in tz_cache:
            async with pool.acquire() as conn:
                tz_cache[cid] = await clinic_timezone(conn, cid)
        tz = tz_cache[cid]
        if not cr.in_send_window(tz, now):
            continue
        reminder = r["status"] == "sent"
        if reminder and r["review_reminder_enabled"] is False:
            continue
        if not reminder and r["send_on"] > now.astimezone(cr._tz(tz)).date():
            continue
        if cid not in link_cache:
            link_cache[cid] = await _find_link(cid)
        link = link_cache[cid]
        if not link:
            async with pool.acquire() as conn:
                if r["status"] != "waiting_link":
                    await conn.execute("UPDATE client_review_requests SET status = 'waiting_link', updated_at = now() "
                                       "WHERE id = $1", r["id"])
                await _todo_missing_link(conn, cid)
            continue
        async with pool.acquire() as conn:
            if reminder:
                claimed = await conn.fetchval(
                    "UPDATE client_review_requests SET reminder_sent_at = now(), updated_at = now() "
                    "WHERE id = $1 AND reminder_sent_at IS NULL RETURNING id", r["id"])
            else:
                claimed = await conn.fetchval(
                    "UPDATE client_review_requests SET status = 'sending', updated_at = now() "
                    "WHERE id = $1 AND status IN ('scheduled', 'waiting_link') RETURNING id", r["id"])
        if not claimed:
            continue
        result = await _send(r, "reminder" if reminder else "ask", link)
        if reminder:
            continue  # one try; a failed reminder isn't retried
        async with pool.acquire() as conn:
            if result == "sent":
                await conn.execute("UPDATE client_review_requests SET status = 'sent', sent_at = now(), "
                                   "updated_at = now() WHERE id = $1", r["id"])
            elif result == "skipped":
                await conn.execute("UPDATE client_review_requests SET status = 'canceled', error = 'opted out', "
                                   "updated_at = now() WHERE id = $1", r["id"])
            else:
                await conn.execute("UPDATE client_review_requests SET status = 'failed', error = $2, "
                                   "updated_at = now() WHERE id = $1", r["id"], result)


async def _todo_missing_link(conn, client_id: int) -> None:
    import client_success as cs
    name = await conn.fetchval("SELECT name FROM clients WHERE id = $1", client_id)
    await cs._todo_once(
        conn, f"Google review link missing: {name}",
        "A Google review text is due but there's no review link. Find the clinic on Google "
        "(Booking setup -> reviews -> fetch) or paste their review link on their portal's Your Messaging tab "
        "(Google Review Request). The text goes out on the next run once it's there.")


# ---------------------------------------------------------------- reports

async def report_summary(client_id: int, since: datetime, before_count: int | None = None) -> dict | None:
    """For the weekly / final campaign report (client_success.gather): review
    texts sent in the period, what's lined up, closed patients still missing a
    plan of care, and the clinic's Google rating now vs. the earlier report
    (before_count). None when the campaign has nothing to show yet."""
    try:
        import booking_conversion
        await booking_conversion.fetch_google_reviews(client_id)  # refresh rating + count
    except Exception as e:
        print(f"[review_campaign] review refresh failed for client={client_id}: {e}")
    pool = await get_pool()
    async with pool.acquire() as conn:
        r = await conn.fetchrow(
            """SELECT count(*) FILTER (WHERE sent_at >= $2) AS sent,
                      count(*) FILTER (WHERE reminder_sent_at >= $2) AS reminders,
                      count(*) FILTER (WHERE status = 'sent') AS sent_total,
                      count(*) FILTER (WHERE status IN ('scheduled', 'waiting_link')) AS scheduled,
                      min(send_on) FILTER (WHERE status IN ('scheduled', 'waiting_link')) AS next_on
               FROM client_review_requests WHERE client_id = $1""", client_id, since)
        missing = await conn.fetchval(
            """SELECT count(*) FROM appointment_reminders a JOIN contacts c ON c.id = a.contact_id
               LEFT JOIN client_review_requests rr ON rr.appointment_id = a.id
               WHERE c.client_id = $1 AND NOT c.is_client_anchor AND a.outcome_show = 'show'
                 AND a.outcome_close = 'closed' AND a.appointment_at > now() - interval '120 days'
                 AND (rr.id IS NULL OR (rr.plan_length IS NULL AND rr.send_on IS NULL))""", client_id)
        g = await conn.fetchrow("SELECT review_rating, review_count FROM booking_settings WHERE client_id = $1", client_id)
        on = await conn.fetchval("SELECT review_campaign_enabled FROM client_marketing_config WHERE client_id = $1",
                                 client_id)
    if on is False:
        return None
    count = g["review_count"] if g else None
    out = {
        "texts_sent": r["sent"], "reminders_sent": r["reminders"], "texts_sent_total": r["sent_total"],
        "scheduled": r["scheduled"], "next_send_on": r["next_on"].isoformat() if r["next_on"] else None,
        "patients_missing_plan": missing,
        "google_rating": float(g["review_rating"]) if g and g["review_rating"] is not None else None,
        "google_review_count": count,
        "new_google_reviews": (count - before_count) if count is not None and before_count is not None
        and count >= before_count else None,
    }
    if not (out["texts_sent"] or out["scheduled"] or out["texts_sent_total"] or missing):
        return None
    return out


async def care_summary(client_id: int, since: datetime) -> dict | None:
    """Plans of care the clinic logged for evaluations since `since` (report
    data): how many started, total + average plan value, average visits,
    payment mix, and why the others didn't start."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT a.outcome_close, rr.visits, rr.payment_type, rr.plan_value, rr.not_started_reason
               FROM appointment_reminders a JOIN contacts c ON c.id = a.contact_id
               LEFT JOIN client_review_requests rr ON rr.appointment_id = a.id
               WHERE c.client_id = $1 AND NOT c.is_client_anchor AND a.outcome_show = 'show'
                 AND a.outcome_close IS NOT NULL AND a.appointment_at >= $2 AND a.status != 'canceled'""",
            client_id, since)
    started = [r for r in rows if r["outcome_close"] == "closed"]
    if not started and not any(r["not_started_reason"] for r in rows):
        return None
    values = [float(r["plan_value"]) for r in started if r["plan_value"] is not None]
    visits = [r["visits"] for r in started if r["visits"]]
    mix: dict[str, int] = {}
    for r in started:
        if r["payment_type"]:
            mix[r["payment_type"]] = mix.get(r["payment_type"], 0) + 1
    reasons: dict[str, int] = {}
    for r in rows:
        if r["outcome_close"] == "not_closed" and r["not_started_reason"]:
            reasons[r["not_started_reason"]] = reasons.get(r["not_started_reason"], 0) + 1
    return {
        "started": len(started), "not_started": sum(1 for r in rows if r["outcome_close"] == "not_closed"),
        "with_plan_logged": sum(1 for r in started if r["visits"] or r["payment_type"]),
        "total_plan_value": round(sum(values), 2) if values else None,
        "avg_plan_value": round(sum(values) / len(values), 2) if values else None,
        "avg_visits": round(sum(visits) / len(visits), 1) if visits else None,
        "payment_mix": mix, "not_started_reasons": reasons,
    }
