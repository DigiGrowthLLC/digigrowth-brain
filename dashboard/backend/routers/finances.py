"""
Finances router — manual ledger.

POST /finances/transactions          — add a manual revenue or expense
DELETE /finances/transactions/{id}   — remove a transaction
PATCH /finances/transactions/{id}    — update category or notes
GET  /finances/summary?days=30       — income / expenses / net / margin
GET  /finances/categories?days=30    — expense breakdown by category + daily trend
GET  /finances/transactions          — paginated transaction list with filters
POST /finances/recurring             — create a recurring rule
GET  /finances/recurring             — list active recurring rules
DELETE /finances/recurring/{id}      — stop a recurring rule
POST /finances/recurring/apply       — generate pending recurring instances
"""

import calendar
from datetime import datetime, timedelta, timezone, date

from fastapi import APIRouter, HTTPException
from db import get_pool
import finance_auto

router = APIRouter()

# ── Period helper ─────────────────────────────────────────────────────────────

def _since_date(days: int) -> date:
    return (datetime.now(timezone.utc) - timedelta(days=days)).date()


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/finances/summary")
async def summary(days: int = 30):
    since = _since_date(days)
    pool  = await get_pool()

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT
                COALESCE(SUM(amount) FILTER (WHERE is_income AND date >= $1), 0) AS income,
                COALESCE(ABS(SUM(amount) FILTER (WHERE NOT is_income AND date >= $1)), 0) AS expenses
            FROM transactions
            WHERE category NOT IN ('Transfer', 'Transfers')
            """,
            since,
        )

    income   = float(row["income"])
    expenses = float(row["expenses"])
    net      = income - expenses
    margin   = round(net / income * 100, 1) if income else None

    return {
        "connected": True,
        "income":    round(income, 2),
        "expenses":  round(expenses, 2),
        "net":       round(net, 2),
        "margin":    margin,
    }


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _generate_periods(since: date, today: date, trunc: str) -> list:
    """Every bucket start-date in [since, today], inclusive, at the given
    granularity — so the trend series has one point per period even when a
    period has zero transactions, instead of silently skipping it."""
    periods = []
    if trunc == "day":
        cur = since
        while cur <= today:
            periods.append(cur)
            cur += timedelta(days=1)
    elif trunc == "week":
        cur = _week_start(since)
        end = _week_start(today)
        while cur <= end:
            periods.append(cur)
            cur = _advance(cur, "weekly")
    else:
        cur = _month_start(since)
        end = _month_start(today)
        while cur <= end:
            periods.append(cur)
            cur = _advance(cur, "monthly")
    return periods


@router.get("/finances/categories")
async def categories(days: int = 30):
    since = _since_date(days)
    today = datetime.now(timezone.utc).date()
    pool  = await get_pool()

    # Choose aggregation granularity based on time window
    if days <= 30:
        trunc    = "day"
        granularity = "daily"
    elif days <= 90:
        trunc    = "week"
        granularity = "weekly"
    else:
        trunc    = "month"
        granularity = "monthly"

    async with pool.acquire() as conn:
        cat_rows = await conn.fetch(
            """
            SELECT category,
                   ABS(SUM(amount)) AS total
            FROM transactions
            WHERE NOT is_income AND date >= $1 AND category NOT IN ('Transfer', 'Transfers')
            GROUP BY category
            ORDER BY total DESC
            """,
            since,
        )
        trend_rows = await conn.fetch(
            f"""
            SELECT date_trunc('{trunc}', date)::date AS period,
                   COALESCE(SUM(amount) FILTER (WHERE is_income), 0)          AS income,
                   COALESCE(ABS(SUM(amount) FILTER (WHERE NOT is_income)), 0) AS expenses
            FROM transactions
            WHERE date >= $1 AND category NOT IN ('Transfer', 'Transfers')
            GROUP BY period
            ORDER BY period
            """,
            since,
        )

    total_expenses = sum(float(r["total"]) for r in cat_rows) or 1

    by_period = {r["period"]: r for r in trend_rows}
    cum_income = 0.0
    cum_expenses = 0.0
    daily = []
    for p in _generate_periods(since, today, trunc):
        cum_income   += float(by_period[p]["income"])   if p in by_period else 0.0
        cum_expenses += float(by_period[p]["expenses"]) if p in by_period else 0.0
        daily.append({
            "date":     str(p),
            "income":   round(cum_income, 2),
            "expenses": round(cum_expenses, 2),
        })

    return {
        "expense_breakdown": [
            {
                "category": r["category"],
                "total":    round(float(r["total"]), 2),
                "pct":      round(float(r["total"]) / total_expenses * 100, 1),
            }
            for r in cat_rows
        ],
        "granularity": granularity,
        "daily": daily,
    }


@router.get("/finances/transactions")
async def transactions(
    days: int = 30,
    limit: int = 50,
    offset: int = 0,
    type: str = "all",
):
    since = _since_date(days)
    pool  = await get_pool()

    filters = ["t.date >= $1"]
    params  = [since]

    if type == "income":
        filters.append("t.is_income = true")
    elif type == "expense":
        filters.append("t.is_income = false")

    where = "WHERE " + " AND ".join(filters)

    async with pool.acquire() as conn:
        total = await conn.fetchval(f"SELECT COUNT(*) FROM transactions t {where}", *params)
        rows  = await conn.fetch(
            f"""
            SELECT t.id, t.date, t.description, t.amount, t.is_income, t.category, t.notes,
                   t.source, t.client_id, c.name AS client_name, t.needs_review, t.ai_note
            FROM transactions t LEFT JOIN clients c ON c.id = t.client_id {where}
            ORDER BY t.date DESC, t.id DESC
            LIMIT ${len(params)+1} OFFSET ${len(params)+2}
            """,
            *params, limit, offset,
        )

    return {
        "total": total,
        "transactions": [
            {
                "id":          r["id"],
                "date":        str(r["date"]),
                "description": r["description"],
                "amount":      float(r["amount"]),
                "is_income":   r["is_income"],
                "category":    r["category"],
                "notes":       r["notes"],
                "source":      r["source"],
                "client_id":   r["client_id"],
                "client_name": r["client_name"],
                "needs_review": r["needs_review"],
                "ai_note":     r["ai_note"],
            }
            for r in rows
        ],
    }


@router.patch("/finances/transactions/{txn_id}")
async def update_transaction(txn_id: int, body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        # A category / client Dylan picks also teaches the auto-sorter
        # (finance_auto.apply_correction); "confirm" accepts the AI's pick.
        if body.get("confirm"):
            await finance_auto.confirm(conn, txn_id)
        if "category" in body or "client_id" in body:
            cid = body.get("client_id")
            await finance_auto.apply_correction(
                conn, txn_id,
                (body.get("category") or "").strip() or None,
                int(cid) if cid not in (None, "") else None,
                "client_id" in body,
            )
        if "notes" in body:
            await conn.execute(
                "UPDATE transactions SET notes=$1 WHERE id=$2",
                (body["notes"] or "").strip() or None, txn_id,
            )
    return {"ok": True}


@router.post("/finances/transactions")
async def add_transaction(body: dict):
    date_str    = (body.get("date") or "").strip()
    description = (body.get("description") or "").strip()
    amount_raw  = body.get("amount")
    is_income   = bool(body.get("is_income", False))
    category    = (body.get("category") or "").strip() or ("Revenue" if is_income else "Uncategorized")
    notes       = (body.get("notes") or "").strip() or None

    if not date_str or amount_raw is None:
        raise HTTPException(status_code=400, detail="date and amount required")
    try:
        amount_float = float(amount_raw)
        txn_date     = date.fromisoformat(date_str)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="invalid date or amount")
    if amount_float <= 0:
        raise HTTPException(status_code=400, detail="amount must be positive")

    stored_amount = amount_float if is_income else -amount_float

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO transactions (date, description, amount, is_income, category, notes)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id, date, description, amount, is_income, category, notes
            """,
            txn_date, description or None, stored_amount, is_income, category, notes,
        )

    return {
        "id":          row["id"],
        "date":        str(row["date"]),
        "description": row["description"],
        "amount":      float(row["amount"]),
        "is_income":   row["is_income"],
        "category":    row["category"],
        "notes":       row["notes"],
    }


@router.delete("/finances/transactions/{txn_id}")
async def delete_transaction(txn_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        ext = await conn.fetchval("SELECT external_id FROM transactions WHERE id=$1", txn_id)
        if ext:
            await conn.execute("INSERT INTO finance_deleted_ids (external_id) VALUES ($1) ON CONFLICT DO NOTHING", ext)
        result = await conn.execute("DELETE FROM transactions WHERE id=$1", txn_id)
    if result == "DELETE 0":
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"ok": True}


# ── Recurring transactions ────────────────────────────────────────────────────

_VALID_FREQUENCIES = {"weekly", "monthly", "yearly"}


def _advance(d: date, frequency: str) -> date:
    if frequency == "weekly":
        return d + timedelta(weeks=1)
    if frequency == "monthly":
        month = d.month + 1
        year  = d.year + (month - 1) // 12
        month = (month - 1) % 12 + 1
        day   = min(d.day, calendar.monthrange(year, month)[1])
        return date(year, month, day)
    # yearly
    try:
        return date(d.year + 1, d.month, d.day)
    except ValueError:
        return date(d.year + 1, d.month, d.day - 1)


async def _apply_recurring(conn) -> int:
    today = date.today()
    rules = await conn.fetch(
        "SELECT * FROM recurring_transactions WHERE active = true"
    )
    total = 0
    for rule in rules:
        current  = rule["start_date"]
        last     = rule["last_applied"]
        end      = rule["end_date"]
        freq     = rule["frequency"]

        # fast-forward past already-applied dates
        if last is not None:
            while current <= last:
                current = _advance(current, freq)

        new_last = last
        while current <= today and (end is None or current <= end):
            # Idempotency check — skip if already inserted (handles concurrent apply calls)
            exists = await conn.fetchval(
                "SELECT 1 FROM transactions WHERE recurring_id=$1 AND date=$2",
                rule["id"], current,
            )
            if not exists:
                stored = float(rule["amount"]) if rule["is_income"] else -float(rule["amount"])
                await conn.execute(
                    """
                    INSERT INTO transactions (date, description, amount, is_income, category, notes, recurring_id)
                    VALUES ($1, $2, $3, $4, $5, $6, $7)
                    """,
                    current, rule["description"], stored,
                    rule["is_income"], rule["category"], rule["notes"], rule["id"],
                )
            new_last = current
            current  = _advance(current, freq)
            total   += 1

        if new_last != last:
            await conn.execute(
                "UPDATE recurring_transactions SET last_applied=$1 WHERE id=$2",
                new_last, rule["id"],
            )

    return total


@router.post("/finances/recurring/apply")
async def apply_recurring():
    pool = await get_pool()
    async with pool.acquire() as conn:
        applied = await _apply_recurring(conn)
    return {"applied": applied}


@router.get("/finances/recurring")
async def list_recurring():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM recurring_transactions WHERE active = true ORDER BY created_at DESC"
        )

    def next_occurrence(row) -> str:
        last = row["last_applied"]
        base = _advance(last, row["frequency"]) if last else row["start_date"]
        return str(base)

    return [
        {
            "id":             r["id"],
            "description":    r["description"],
            "amount":         float(r["amount"]),
            "is_income":      r["is_income"],
            "category":       r["category"],
            "frequency":      r["frequency"],
            "start_date":     str(r["start_date"]),
            "end_date":       str(r["end_date"]) if r["end_date"] else None,
            "last_applied":   str(r["last_applied"]) if r["last_applied"] else None,
            "next_occurrence": next_occurrence(r),
        }
        for r in rows
    ]


@router.post("/finances/recurring")
async def create_recurring(body: dict):
    description    = (body.get("description") or "").strip()
    amount_raw     = body.get("amount")
    is_income      = bool(body.get("is_income", False))
    category       = (body.get("category") or "").strip() or ("Revenue" if is_income else "Uncategorized")
    notes          = (body.get("notes") or "").strip() or None
    frequency      = (body.get("frequency") or "monthly").lower()
    start_date_str = (body.get("start_date") or "").strip()
    end_date_str   = (body.get("end_date") or "").strip() or None

    if frequency not in _VALID_FREQUENCIES:
        raise HTTPException(status_code=400, detail="frequency must be weekly, monthly, or yearly")
    if not start_date_str or amount_raw is None:
        raise HTTPException(status_code=400, detail="start_date and amount required")
    try:
        amount_float = float(amount_raw)
        start        = date.fromisoformat(start_date_str)
        end          = date.fromisoformat(end_date_str) if end_date_str else None
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="invalid date or amount")
    if amount_float <= 0:
        raise HTTPException(status_code=400, detail="amount must be positive")

    pool = await get_pool()
    async with pool.acquire() as conn:
        rule = await conn.fetchrow(
            """
            INSERT INTO recurring_transactions
                (description, amount, is_income, category, notes, frequency, start_date, end_date)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING *
            """,
            description or None, amount_float, is_income, category,
            notes, frequency, start, end,
        )
        applied = await _apply_recurring(conn)

    return {"id": rule["id"], "frequency": rule["frequency"], "applied": applied}


@router.delete("/finances/recurring/{rule_id}")
async def delete_recurring(rule_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE recurring_transactions SET active=false WHERE id=$1", rule_id
        )
    return {"ok": True}


# ── Automatic bookkeeping (finance_auto.py) ──────────────────────────────────

@router.get("/finances/auto/status")
async def auto_status():
    pool = await get_pool()
    async with pool.acquire() as conn:
        st = await conn.fetchrow("SELECT * FROM finance_settings WHERE id = 1")
        review = await conn.fetchval(
            "SELECT COUNT(*) FROM transactions WHERE needs_review OR (category = 'Uncategorized' AND source <> 'manual')")
        counts = {r["source"]: r["n"] for r in await conn.fetch("SELECT source, COUNT(*) AS n FROM transactions GROUP BY source")}
        rules = await conn.fetchval("SELECT COUNT(*) FROM finance_rules")
        clients = [dict(r) for r in await conn.fetch(
            "SELECT id, name FROM clients WHERE NOT is_test ORDER BY status = 'active' DESC, name")]

    def ts(v):
        return v.isoformat() if v else None
    return {
        "sheet_url": f"https://docs.google.com/spreadsheets/d/{st['sheet_id']}" if st["sheet_id"] else None,
        "sheet_synced_at": ts(st["sheet_synced_at"]), "sheet_error": st["sheet_error"],
        "stripe_synced_at": ts(st["stripe_synced_at"]), "stripe_error": st["stripe_error"],
        "costs_synced_at": ts(st["costs_synced_at"]), "costs_error": st["costs_error"],
        "needs_review": review, "counts": counts, "rules": rules, "clients": clients,
        "categories": {"income": finance_auto.INCOME_CATEGORIES, "expense": finance_auto.EXPENSE_CATEGORIES,
                       "transfer": finance_auto.TRANSFER},
    }


@router.post("/finances/auto/sheet")
async def set_sheet(body: dict):
    raw = (body.get("url") or "").strip()
    sheet_id = finance_auto.sheet_id_from(raw) if raw else None
    if raw and not sheet_id:
        raise HTTPException(400, "That doesn't look like a Google Sheets link.")
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE finance_settings SET sheet_id = $1, sheet_error = NULL WHERE id = 1", sheet_id)
    if not sheet_id:
        return {"ok": True}
    try:
        result = await finance_auto.sync_sheet()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Saved, but the sheet couldn't be read: {e}. Make sure it lives in (or is shared with) "
                                 "the Google account the OS uses for your calendar.")
    return {"ok": True, "result": result}


@router.post("/finances/auto/import-csv")
async def import_csv(body: dict):
    text = body.get("csv") or ""
    if not text.strip():
        raise HTTPException(400, "Empty file.")
    try:
        rows = finance_auto.parse_bank_csv(text)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not rows:
        raise HTTPException(400, "No transactions found in that file.")
    return await finance_auto.ingest_bank_rows(rows, "csv")


@router.post("/finances/auto/sync")
async def sync_now():
    out = await finance_auto.run_sync()
    try:
        await finance_auto.post_client_costs()
    except Exception as e:  # noqa: BLE001
        out["costs"] = {"error": str(e)[:300]}
    return out


@router.get("/finances/auto/review")
async def review_list():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT t.id, t.date, t.description, t.amount, t.is_income, t.category, t.source,
                      t.client_id, c.name AS client_name, t.ai_note
                 FROM transactions t LEFT JOIN clients c ON c.id = t.client_id
                WHERE t.needs_review OR (t.category = 'Uncategorized' AND t.source <> 'manual')
                ORDER BY t.date DESC LIMIT 200""")
    return [{**dict(r), "date": str(r["date"]), "amount": float(r["amount"])} for r in rows]


@router.get("/finances/auto/by-client")
async def by_client(month: str | None = None):
    if month == "all":
        end = datetime.now(finance_auto.ET).date() + timedelta(days=1)
        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await finance_auto.profit_by_client(conn, date(2000, 1, 1), end)
        return {"month": "all", "label": "All time", "clients": rows}
    try:
        start = date.fromisoformat(f"{month}-01") if month else datetime.now(finance_auto.ET).date().replace(day=1)
    except ValueError:
        raise HTTPException(400, "month must be YYYY-MM")
    start, end = finance_auto._month_bounds(start)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await finance_auto.profit_by_client(conn, start, end)
    return {"month": start.strftime("%Y-%m"), "label": start.strftime("%B %Y"), "clients": rows}


@router.get("/finances/auto/claude-usage")
async def claude_usage(month: str | None = None):
    """Claude API cost recorded per client + feature (client_ai_usage). Read-only.
    Calls with no client (cold outreach, Blueprints, EA) are not recorded here."""
    try:
        start = date.fromisoformat(f"{month}-01") if month else datetime.now(finance_auto.ET).date().replace(day=1)
    except ValueError:
        raise HTTPException(400, "month must be YYYY-MM")
    start, end = finance_auto._month_bounds(start)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT c.name AS client, u.feature, u.model, COUNT(*) AS calls,
                      SUM(u.input_tokens) AS input_tokens, SUM(u.output_tokens) AS output_tokens,
                      SUM(u.cost_usd) AS cost
               FROM client_ai_usage u JOIN clients c ON c.id = u.client_id
               WHERE u.created_at >= $1 AND u.created_at < $2
               GROUP BY c.name, u.feature, u.model ORDER BY cost DESC""",
            start, end)
    items = [{**dict(r), "cost": round(float(r["cost"]), 4)} for r in rows]
    return {"month": start.strftime("%Y-%m"), "total": round(sum(i["cost"] for i in items), 4), "rows": items}


@router.post("/finances/auto/clients/{client_id}/ads-on-card")
async def set_ads_on_card(client_id: int, body: dict):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE clients SET ads_on_our_card = $1 WHERE id = $2", bool(body.get("on")), client_id)
    return {"ok": True}


@router.post("/finances/auto/fal-generation")
async def fal_generation(body: dict):
    """content-agent/tools/generate_creative.py reports each fal.ai request."""
    try:
        return await finance_auto.record_fal_generation(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/finances/auto/rules")
async def list_rules():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT id, merchant_key, category, example FROM finance_rules ORDER BY merchant_key")
    return [dict(r) for r in rows]


@router.delete("/finances/auto/rules/{rule_id}")
async def delete_rule(rule_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM finance_rules WHERE id = $1", rule_id)
    return {"ok": True}
