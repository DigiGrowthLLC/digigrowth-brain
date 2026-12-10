"""
Analytics router — mirrors the Notion KPI structure.

GET /analytics/outreach?days=30  — per-channel table (calling + SMS + content), all-time + period
GET /analytics/pipeline           — 6-stage acquisition funnel + grade breakdown + top states
GET /analytics/sales              — sales statistics (reads sales_stats.json + DB)

Every endpoint also takes ?date=YYYY-MM-DD (the date picker next to the
period toggle): that one Eastern calendar day, overriding `days`.
"""

import json
import pathlib
from datetime import date as date_cls, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from db import get_pool
from routers.content_tracking import _vsl_funnel as vsl_funnel, _loom_outreach_funnel as loom_outreach_funnel
from routers.appointments import follow_up_appointment_sql

router = APIRouter()

_SALES_STATS_PATH   = pathlib.Path(__file__).parent.parent / "sales_stats.json"
_CONTENT_STATS_PATH = pathlib.Path(__file__).parent.parent / "content_stats.json"


_ET = ZoneInfo("America/New_York")


def _et_today():
    """Today's date in Dylan's working timezone (Eastern), not UTC."""
    return datetime.now(_ET).date()


def _since(days: int) -> datetime:
    # "Today" (days=1) is the current Eastern calendar day starting at
    # midnight, not a rolling 24h — a rolling window bled yesterday
    # evening's outreach into this morning's Today numbers.
    if days == 1:
        return datetime.now(_ET).replace(hour=0, minute=0, second=0, microsecond=0)
    return datetime.now(timezone.utc) - timedelta(days=days)


def _day_window(day: str | None) -> tuple[datetime, datetime] | None:
    """A picked Eastern calendar day (YYYY-MM-DD) as [midnight, next
    midnight), or None when no day is picked."""
    if not day:
        return None
    try:
        d = date_cls.fromisoformat(day)
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
    start = datetime(d.year, d.month, d.day, tzinfo=_ET)
    # Aware + timedelta is wall-clock arithmetic, so this is the next
    # midnight even across a DST change.
    return start, start + timedelta(days=1)


def _in_window(col: str, since: str, until: str) -> str:
    """SQL for col inside [since, until), with until optional (NULL = open
    ended). since/until are placeholders like "$1"."""
    return f"({col} >= {since} AND ({until}::timestamptz IS NULL OR {col} < {until}))"


def _stat_is_stale(iso_ts: str, days: int) -> bool:
    try:
        last_changed = datetime.fromisoformat(iso_ts)
        if last_changed.tzinfo is None:
            last_changed = last_changed.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return datetime.now(timezone.utc) - last_changed > timedelta(days=days)


# Cold-calling fields the Sheets Digest breaks out per-day in
# sales_stats.json["daily"] (see _calling_metrics_for_campaign) — the only
# granularity fine enough to answer "how many today", since the digest's
# other buckets are fixed 7d/30d/all-time snapshots.
_DAILY_FIELD_MAP = {
    "sheet_calls_made":          "calls_made",
    "sheet_calls_answered":      "calls_answered",
    "sheet_contacts_reached":    "contacts_reached",
    "sheet_resonations":         "resonations",
    "sheet_appointments_booked": "appointments_booked",
}


def _sheet_stat(stats: dict, base_key: str, days: int, day: str | None = None) -> int:
    """Return the right period bucket from sales_stats.json.
    day    → that day's entry in the per-day breakdown (the date picker);
             0 for fields the breakdown doesn't carry
    days=0 → all-time (base_key)
    days=1 → today's entry in the per-day breakdown (base_key in
             _DAILY_FIELD_MAP only — there's no base_key_1d bucket)
    days=7 → base_key_7d, falling back to 0
    days=30 → base_key_30d, falling back to 0

    Cold-calling ("sheet_"-prefixed) period buckets are a snapshot from
    whenever the Cold Calling Metrics Google Sheet was last actually read —
    sheets-digest only re-reads it when it's been edited in the last 24h
    (see executive-assistant/.claude/skills/sheets-digest/SKILL.md), so an
    idle sheet leaves these numbers frozen indefinitely rather than rolling
    forward. Without this guard, a bucket computed once (e.g. "30 calls in
    the last 7 days" as of the sheet's last edit) keeps getting served as
    "last 7 days" forever, long after those calls have aged out of the real
    window — that's exactly the bug that produced a stale "30" on a genuine
    0-call week. Once the snapshot is older than the window itself, none of
    the calls it counted can still fall inside that window, so it decays to
    0 instead of displaying stale data as if it were current. See
    `sheet_data_last_changed`, set in routers/agents.py's update_os_stats
    handler only when fresh sheet_* data actually comes in (unlike
    `last_sheet_sync`, which bumps on every digest run including no-ops).
    """
    if day or (days == 1 and base_key in _DAILY_FIELD_MAP):
        if base_key not in _DAILY_FIELD_MAP:
            return 0
        day_fields = (stats.get("daily") or {}).get(day or _et_today().isoformat()) or {}
        return day_fields.get(_DAILY_FIELD_MAP[base_key], 0) or 0
    if days == 0:
        return stats.get(base_key, 0) or 0
    if base_key.startswith("sheet_"):
        last_changed = stats.get("sheet_data_last_changed")
        if not last_changed or _stat_is_stale(last_changed, days):
            return 0
    suffix = f"_{days}d"
    if f"{base_key}{suffix}" not in stats and days not in (7, 30):
        # Periods without a stored bucket (1Y, 2026-11-21): add up the per-day
        # numbers inside the window; numbers with no daily history fall back
        # to all-time (the sheet only has buckets for 7d / 30d).
        if base_key in _DAILY_FIELD_MAP and stats.get("daily"):
            start = _et_today() - timedelta(days=days)
            total = 0
            for key, fields in (stats.get("daily") or {}).items():
                try:
                    d = date_cls.fromisoformat(key)
                except ValueError:
                    continue
                if d > start and isinstance(fields, dict):
                    total += fields.get(_DAILY_FIELD_MAP[base_key], 0) or 0
            return total
        return stats.get(base_key, 0) or 0
    return stats.get(f"{base_key}{suffix}", 0) or 0


def _pct(num, denom) -> float:
    if not denom:
        return 0.0
    return round(num / denom * 100, 1)


# contacts.state is free text pulled from whatever a given lead-source scrape
# wrote — the same state ends up stored as both a full name ("Florida") and
# an abbreviation ("FL") depending on which run touched it, which used to
# split one state's count into two separate Top States rows. Normalize both
# forms to the full name before aggregating (see _normalize_state below).
_US_STATE_ABBR = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri",
    "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
    "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "DC": "District of Columbia",
}


def _normalize_state(raw: str) -> str:
    s = (raw or "").strip()
    return _US_STATE_ABBR.get(s.upper(), s)


def _os_sales_baseline(stats: dict) -> dict:
    """
    One-time carry-forward of everything the manually-maintained Sales
    Performance Tracker sheet had already logged before _os_sales_stats
    switched to computing these numbers natively from
    appointment_reminders. Without this, the switchover made discovery
    calls/shows/closes/revenue jump straight to whatever's in that table
    (which starts near-empty) and silently dropped months of pre-migration
    history. Captured once as sheet_baseline_* in sales_stats.json (see
    sheet_baseline_captured_at) and frozen forever after — sheets-digest
    no longer writes these fields, so nothing will bump the baseline again.
    Added only to all-time totals (days=0); the sheet's own historical
    figures were all-time-only too, so there's no meaningful "baseline in
    the last 7/30 days" to add to period-windowed totals.
    """
    return {
        "discovery_calls": stats.get("sheet_baseline_discovery_calls", 0) or 0,
        "shows":            stats.get("sheet_baseline_shows", 0) or 0,
        "closes":           stats.get("sheet_baseline_closes", 0) or 0,
        "total_revenue":    stats.get("sheet_baseline_total_revenue", 0) or 0,
    }


def _os_sales_baseline_cutoff(stats: dict):
    """
    The instant the frozen baseline (see _os_sales_baseline) was captured.
    Several of the sheet's last rows (e.g. Austin Treadwell, Brandon
    Crosdale, Louis Walker) were *also* re-entered natively in
    appointment_reminders once the disposition screen went live, so an
    unwindowed native count double-counts them on top of the baseline.
    Restricting the native, all-time query to rows created at/after this
    cutoff (see its use in _os_sales_stats) keeps every pre-baseline row
    on the sheet side of the ledger and every post-cutoff row (new
    bookings, and any outcome later marked on them) on the native side,
    with nothing counted twice.
    """
    ts = stats.get("sheet_baseline_captured_at")
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


async def _os_sales_stats(conn, days: int, window: tuple | None = None) -> dict:
    """
    OS-native sales KPIs computed straight from appointment_reminders —
    discovery_calls/shows/closes/total_revenue/avg_deal_size — replacing
    the Google-Sheet-sourced sales_stats.json fields of the same names
    (the sheets-digest skill no longer reports these; see
    executive-assistant/.claude/skills/sheets-digest/SKILL.md). All-time
    totals (days=0) get the pre-migration sheet history added back in —
    see _os_sales_baseline.

    Scoped exactly like the old _app_booked_count(): Dylan's own
    sales-pipeline appointments only — excludes a client's own lead
    appointments (booked through their portal) via the same
    (c.id IS NULL OR c.client_id IS NULL OR c.is_client_anchor) exclusion
    used elsewhere (appointments.py's list_appointments(), dialer.py's
    queue, the pipeline funnel above) — and excludes canceled appointments,
    which never count as a win or a booking.

    Every stat is counted on the prospect's FIRST call (Dylan, 2026-10-07).
    Follow-up calls (e.g. the 2nd call of a two-call close — see
    appointments.follow_up_appointment_sql) count toward nothing on their
    own — not a booking, not a show/no-show, not a "not closed" — with one
    exception: marking a follow-up "closed" flips its first call from
    show-no-close to show-close. So closes are one per first call (a
    close marked on both call 1 and call 2 is still one close, revenue
    taken once from the latest priced closed row), windowed like that first
    call's show, so close rate (closes ÷ shows) always compares the same
    set of prospects.

    Each metric windows on the timestamp that actually reflects when that
    thing happened, not a single blanket cutoff: discovery_calls on
    created_at (when booked), shows on outcome_show_at (when marked),
    closes/revenue on outcome_close_at (when marked) — a close logged
    today on a call booked a month ago should count toward today's
    close-rate window, not get excluded because the booking itself is
    old. days=0 (all-time) uses _os_sales_baseline_cutoff instead of no
    window at all — the sheet's last few rows (e.g. Brandon Crosdale's
    close) were also re-entered natively once the disposition screen went
    live, so an unwindowed all-time query would double-count them on top
    of the frozen baseline; windowing on each row's own created_at/
    outcome_*_at against the cutoff naturally excludes exactly the rows
    the baseline already covers (their timestamps predate the cutoff)
    while still picking up any new booking or freshly-marked outcome.

    `window` (a picked day, see _day_window) overrides `days` and windows
    like a period, with an end bound as well.
    """
    stats = _load_sales_stats()
    period = bool(days or window)
    if window:
        since, until = window
    else:
        since, until = (_since(days) if days else _os_sales_baseline_cutoff(stats)), None
    # Discovery calls only — a client's onboarding/launch call is not a
    # sales booking, show or close.
    where = (
        "ar.status != 'canceled' AND ar.call_type = 'discovery' AND NOT ar.exclude_from_analytics "
        "AND (c.id IS NULL OR c.client_id IS NULL OR c.is_client_anchor)"
    )
    join = "LEFT JOIN contacts c ON c.id = ar.contact_id"
    not_follow_up = f"NOT {follow_up_appointment_sql('ar')}"

    discovery_calls = await conn.fetchval(
        f"""
        SELECT COUNT(*) FROM appointment_reminders ar {join}
        WHERE {where} AND {not_follow_up}
        AND ($1::timestamptz IS NULL OR ar.created_at >= $1)
        AND ($2::timestamptz IS NULL OR ar.created_at < $2)
        """,
        since, until,
    ) or 0
    # All-time: shows/closes window on the APPOINTMENT's created_at vs the
    # baseline cutoff, not on when the outcome was marked. Appointments
    # booked before the cutoff are already inside the frozen sheet
    # baseline, even if their show/close got (re-)marked in the OS later —
    # windowing on outcome_*_at double-counted exactly those (Austin
    # Treadwell's and Brandon Crosdale's shows + Brandon's close, fixed
    # 2026-09-24). Period windows (days>0) still use when the outcome was
    # marked, since there's no baseline to overlap with.
    show_col = "ar.created_at" if not period else "ar.outcome_show_at"
    shows = await conn.fetchval(
        f"""
        SELECT COUNT(*) FROM appointment_reminders ar {join}
        WHERE {where} AND {not_follow_up} AND ar.outcome_show = 'show'
        AND ($1::timestamptz IS NULL OR {show_col} >= $1)
        AND ($2::timestamptz IS NULL OR {show_col} < $2)
        """,
        since, until,
    ) or 0
    # Same cohort/window as shows, so show rate = shows ÷ (shows + no-shows)
    # only counts calls whose outcome is actually known. Dividing by
    # discovery_calls instead counted every upcoming or not-yet-marked call
    # as a no-show, and mixed windows (booked on created_at, shows on
    # outcome_show_at) — 30D read 14/14 = 100% while hiding a real no-show.
    no_shows = await conn.fetchval(
        f"""
        SELECT COUNT(*) FROM appointment_reminders ar {join}
        WHERE {where} AND {not_follow_up} AND ar.outcome_show = 'no_show'
        AND ($1::timestamptz IS NULL OR {show_col} >= $1)
        AND ($2::timestamptz IS NULL OR {show_col} < $2)
        """,
        since, until,
    ) or 0
    # Each closed row (first call or follow-up) is credited to its first
    # call: itself if it is one, else the contact's latest first call that
    # had started by the time this follow-up was booked. DISTINCT ON then
    # keeps one close per first call. The window runs on the first call's
    # own show column (falling back to when the close was marked if the
    # show was never marked), so a call-2 close lands in the same period
    # as the call-1 show it converts.
    window_col = (
        "COALESCE(f.created_at, x.created_at)" if not period
        else "COALESCE(f.outcome_show_at, x.outcome_close_at)"
    )
    close_row = await conn.fetchrow(
        f"""
        WITH base AS (
            SELECT ar.* FROM appointment_reminders ar {join} WHERE {where}
        ),
        firsts AS (
            SELECT ar.* FROM base ar WHERE {not_follow_up}
        ),
        credited AS (
            SELECT DISTINCT ON (COALESCE(f.id, x.id))
                   x.pricing, {window_col} AS window_at
            FROM base x
            LEFT JOIN LATERAL (
                SELECT f.* FROM firsts f
                WHERE f.id = x.id
                   OR (f.contact_id = x.contact_id AND f.appointment_at <= x.created_at)
                ORDER BY (f.id = x.id) DESC, f.appointment_at DESC
                LIMIT 1
            ) f ON TRUE
            WHERE x.outcome_close = 'closed'
            ORDER BY COALESCE(f.id, x.id), (x.pricing IS NULL), x.outcome_close_at DESC NULLS LAST
        )
        SELECT COUNT(*) AS closes, COALESCE(SUM(pricing), 0) AS revenue
        FROM credited
        WHERE ($1::timestamptz IS NULL OR window_at >= $1)
          AND ($2::timestamptz IS NULL OR window_at < $2)
        """,
        since, until,
    )
    closes  = close_row["closes"] or 0
    revenue = float(close_row["revenue"] or 0)

    if not period:
        baseline = _os_sales_baseline(stats)
        discovery_calls += baseline["discovery_calls"]
        shows           += baseline["shows"]
        closes          += baseline["closes"]
        revenue         += baseline["total_revenue"]
        # The sheet only tracked booked + shows; every pre-migration call
        # is long past, so each booked-but-not-shown one was a no-show.
        no_shows        += max(baseline["discovery_calls"] - baseline["shows"], 0)

    return {
        "discovery_calls":   discovery_calls,
        "shows":             shows,
        "no_shows":          no_shows,
        "show_rate":         _pct(shows, shows + no_shows),
        "closes":            closes,
        "total_revenue":     revenue,
        "avg_deal_size":     round(revenue / closes) if closes else 0,
    }


def _load_sales_stats() -> dict:
    try:
        return json.loads(_SALES_STATS_PATH.read_text())
    except Exception:
        return {"discovery_calls": 0, "closes": 0,
                "shows": 0, "total_revenue": 0, "avg_deal_size": 0}


def _load_content_stats() -> dict:
    try:
        return json.loads(_CONTENT_STATS_PATH.read_text())
    except Exception:
        return {
            "posts_published": 0, "posts_published_7d": 0, "posts_published_30d": 0,
            "videos_published": 0, "videos_published_7d": 0, "videos_published_30d": 0,
            "total_views": 0, "total_views_7d": 0, "total_views_30d": 0,
            "leads_from_content": 0, "leads_from_content_7d": 0, "leads_from_content_30d": 0,
        }


def _content_metrics(stats: dict, days: int, day: str | None = None) -> dict:
    return {
        "posts_published":    _sheet_stat(stats, "posts_published", days, day),
        "videos_published":   _sheet_stat(stats, "videos_published", days, day),
        "total_views":        _sheet_stat(stats, "total_views", days, day),
        "leads_from_content": _sheet_stat(stats, "leads_from_content", days, day),
    }


def _calling_metrics(stats: dict, days: int, day: str | None = None) -> dict:
    """Cold calling metrics — sourced from the daily Sheets Digest (sales_stats.json),
    not the dialer DB, since the sheets are the system of record for cold calling.

    Rate formulas match the KPI panel on the source "DigiGrowth Cold Calling
    Metrics" sheets exactly (verified against real sheet data):
      - Pitch Rate (PR)      = contacts_reached ÷ calls_made
                                (the sheet's own Totals row calls contacts_reached "Pitches")
      - Resonation Rate (RR) = resonations ÷ contacts_reached
    """
    calls_made          = _sheet_stat(stats, "sheet_calls_made", days, day)
    calls_answered      = _sheet_stat(stats, "sheet_calls_answered", days, day)
    contacts_reached    = _sheet_stat(stats, "sheet_contacts_reached", days, day)
    resonations         = _sheet_stat(stats, "sheet_resonations", days, day)
    appointments_booked = _sheet_stat(stats, "sheet_appointments_booked", days, day)
    return {
        "total":            calls_made,
        "answer_rate":      _pct(calls_answered, calls_made),
        "pitch_rate":       _pct(contacts_reached, calls_made),
        "resonation_rate":  _pct(resonations, contacts_reached),
        "pitches":          contacts_reached,
        "resonations":      resonations,
        "abr":              _pct(appointments_booked, calls_made),
        "booked":           appointments_booked,
    }


def _calling_metrics_for_campaign(stats: dict, periods: list, since=None, until=None) -> dict:
    """
    Same source and formulas as _calling_metrics(), but summed over the
    campaign's active date range(s) from the Sheets Digest's per-day
    breakdown (`sales_stats.json["daily"]`) instead of the fixed 7d/30d/
    all-time buckets — a reactivated campaign can have multiple periods, so
    this sums every day that falls inside ANY of them (each `ended_at is
    None` period treated as "through today"), correctly excluding days
    another campaign was active in between.

    `since`, when given, further narrows to days on/after it (the Analytics
    tab's Today/7D/30D/All Time toggle, applied on top of the campaign's own
    date range), and `until` (exclusive) ends it there (a picked day) —
    unlike the SMS/email campaign metrics, this data is
    already day-granular, so unlike stage-boolean SMS metrics there's no
    accuracy gap here.
    """
    daily = stats.get("daily") or {}
    today = _et_today()
    since_date = since.date() if since else None
    until_date = until.date() if until else None

    def _in_any_period(day) -> bool:
        if since_date and day < since_date:
            return False
        if until_date and day >= until_date:
            return False
        for started_at, ended_at in periods:
            start_date = started_at.date() if hasattr(started_at, "date") else started_at
            end_date = (ended_at.date() if hasattr(ended_at, "date") else ended_at) if ended_at else today
            if start_date <= day <= end_date:
                return True
        return False

    totals = {"calls_made": 0, "calls_answered": 0, "contacts_reached": 0, "resonations": 0, "appointments_booked": 0}
    for date_key, day_fields in daily.items():
        try:
            day = datetime.strptime(date_key, "%Y-%m-%d").date()
        except ValueError:
            continue
        if not isinstance(day_fields, dict) or not _in_any_period(day):
            continue
        for key in totals:
            totals[key] += day_fields.get(key, 0) or 0

    return {
        "total":           totals["calls_made"],
        "answer_rate":     _pct(totals["calls_answered"], totals["calls_made"]),
        "pitch_rate":      _pct(totals["contacts_reached"], totals["calls_made"]),
        "resonation_rate": _pct(totals["resonations"], totals["contacts_reached"]),
        "pitches":         totals["contacts_reached"],
        "resonations":     totals["resonations"],
        "abr":             _pct(totals["appointments_booked"], totals["calls_made"]),
        "booked":          totals["appointments_booked"],
    }


async def _sms_metrics(conn, since=None, campaign_id=None, until=None) -> dict:
    """
    Return SMS funnel metrics. If since is None, returns all-time. If
    campaign_id is given, a campaign is already its own time boundary (see
    campaigns.py) — since further narrows within it (the Analytics tab's
    Today/7D/30D/All Time toggle, applied on top of the campaign's own
    date range).

    Replied/Primed/Engaged/Interested are read straight off sms_conversations'
    checkboxes — NOT recomputed from message counts here. Replied is auto-set
    the moment any inbound reply lands (sms.py::_recompute_stage_flags);
    Primed/Engaged/Interested/DM Reached are exclusively manual. Any of them
    can be corrected by hand from the Inbox (POST /inbox/contact/{contact_id}
    /stage in email_inbox.py) — once touched manually, the checkbox is
    authoritative and stops tracking the raw reply count. Whenever a
    checkbox is actually set, its stage_{x}_at column is stamped at the same
    time (see db.py's migration comment) — `since` narrows Replied/Primed/
    Engaged/Interested using that column, not the boolean alone, so it's an
    accurate answer to "how many became this stage in this period", not a
    proxy. A conversation whose flag was set before these timestamp columns
    existed (or via the auto-reply path before this was added) simply won't
    match a period filter, which is the correct behavior — there's no
    accurate historical "when" to recover for those.

    DM Reached is the one stage that also counts by activity, not just by
    when it was first flagged: a conversation reached on an earlier day
    still counts toward this period if it got fresh SMS activity (either
    direction) within it. Most of a rep's day-to-day SMS work is following
    up with people already flagged reached, not freshly flagging new ones —
    narrowing DM Reached to stage_dm_reached_at alone would only answer "how
    many became newly reached today", undercounting what "Total Reached"
    actually means for a working day of outreach.

    Total Outreach counts each prospect's FIRST-EVER non-automated outbound
    message only — MIN(sent_at) per phone across all history, not every
    message in the conversation. A rep's later sequence steps
    (curiosity_opener/relevance/guarantee/ask/cta only fire after the
    phone's first message already got a reply, per sms.py's docstring) and
    Inbox replies to an ongoing conversation are real activity but not new
    outreach — they'd otherwise double (or 5x-, for a full sequence) count
    the same prospect as if each step were a new person contacted. `since`
    narrows to prospects whose first-ever message fell in this window,
    still excluding is_automated (no_show/cancel/dm_followup/reminder
    sequence touches, which are follow-up on an existing relationship, not
    fresh outreach, and shouldn't set anyone's "first contact" moment
    anyway). Contacted stays the broader "distinct phones touched at all in
    this window" — used as the denominator for reply/DM-reached/etc. rates,
    where every touch in the window is a legitimate opportunity to reply,
    not just the first one.

    Booked = bookings credited to SMS by _booking_channel_ctes (real,
    non-canceled first calls, one channel each — a prospect who watched
    their emailed video before booking goes to Email), windowed on when
    the call was booked. Not Interested still windows on updated_at
    (bumped when disposition is set) — an approximation, since updated_at
    bumps on other edits too, but a disposition set is rare enough after
    the fact that this is close enough.

    `until` (exclusive, a picked day's end) caps every window `since` opens.
    """
    if campaign_id is not None:
        contacted_row = await conn.fetchrow(
            """
            SELECT COUNT(DISTINCT sm.phone) FILTER (WHERE sm.direction = 'outbound') AS contacted
            FROM sms_messages sm
            JOIN sms_conversations sc ON sc.phone = sm.phone
            WHERE sc.campaign_id = $1 AND NOT sm.is_automated
              AND ($2::timestamptz IS NULL OR """ + _in_window("sm.sent_at", "$2", "$3") + ")",
            campaign_id, since, until,
        )
        # Total Outreach — each phone's first-ever non-automated outbound
        # message in this campaign only, not every message (see
        # _sms_metrics' module docstring for why).
        total_outreach = await conn.fetchval(
            f"""
            SELECT COUNT(*) FROM (
                SELECT sm.phone, MIN(sm.sent_at) AS first_sent
                FROM sms_messages sm
                JOIN sms_conversations sc ON sc.phone = sm.phone
                WHERE sc.campaign_id = $1 AND sm.direction = 'outbound' AND NOT sm.is_automated
                GROUP BY sm.phone
            ) first_touch
            WHERE $2::timestamptz IS NULL OR {_in_window("first_sent", "$2", "$3")}
            """,
            campaign_id, since, until,
        )
        # Narrowed by stage_{x}_at, now that it exists (stamped in
        # email_inbox.py's set_contact_stage()) — pre-existing conversations
        # set before these timestamp columns existed just won't match a
        # period filter, which is correct (no accurate historical "when" for
        # those). $2::timestamptz IS NULL means "no period filter" (All Time).
        #
        # DM Reached and Replied are the two exceptions to the "narrow to
        # stage_{x}_at" rule: they also count a conversation that first
        # reached that milestone on an earlier day but has fresh matching
        # activity in this period. stage_{x}_at alone answers "newly reached
        # this milestone in this period", which undercounts what these two
        # actually mean day to day — most of a rep's SMS work on a given day
        # is following up with (or getting replies from) people already
        # past this milestone, not freshly reaching it for the first time,
        # and that ongoing activity is still real in the period. Replied
        # specifically needs a fresh INBOUND message (not just any
        # activity) — stage_replied_at only ever stamps on someone's FIRST
        # reply ever (see sms.py::_recompute_stage_flags), so without this
        # fallback, anyone who'd already replied on an earlier day showed 0
        # replies today no matter how many times they replied again today.
        #
        # Primed/Engaged/Interested need the same fallback for a different
        # reason: stage_{x}_at only started getting stamped the moment that
        # tracking shipped (see email_inbox.py::set_contact_stage) — every
        # one of these flags set by hand BEFORE that (which, for any
        # campaign older than a few hours, is effectively all of them) has
        # stage_{x}_at = NULL forever, since there's no way to recover when
        # it actually happened. Without the fallback, a campaign's real
        # Primed/Engaged/Interested activity was invisible under every
        # period filter except All Time — confirmed live: a 30-day window
        # covering virtually the whole campaign's history still showed 0%
        # for both. Any SMS activity on the conversation in the period is
        # "this milestone is still current" evidence, same reasoning as
        # DM Reached.
        stage_row = await conn.fetchrow(
            f"""
            SELECT
                COUNT(*) FILTER (WHERE stage_replied      AND ($2::timestamptz IS NULL
                                                                OR {_in_window("stage_replied_at", "$2", "$3")}
                                                                OR EXISTS (SELECT 1 FROM sms_messages sm WHERE sm.phone = sc.phone AND sm.direction = 'inbound' AND {_in_window("sm.sent_at", "$2", "$3")}))) AS replied,
                COUNT(*) FILTER (WHERE stage_dm_reached   AND ($2::timestamptz IS NULL
                                                                OR {_in_window("stage_dm_reached_at", "$2", "$3")}
                                                                OR EXISTS (SELECT 1 FROM sms_messages sm WHERE sm.phone = sc.phone AND {_in_window("sm.sent_at", "$2", "$3")}))) AS dm_reached,
                COUNT(*) FILTER (WHERE stage_primed       AND ($2::timestamptz IS NULL
                                                                OR {_in_window("stage_primed_at", "$2", "$3")}
                                                                OR EXISTS (SELECT 1 FROM sms_messages sm WHERE sm.phone = sc.phone AND {_in_window("sm.sent_at", "$2", "$3")}))) AS primed,
                COUNT(*) FILTER (WHERE stage_engaged      AND ($2::timestamptz IS NULL
                                                                OR {_in_window("stage_engaged_at", "$2", "$3")}
                                                                OR EXISTS (SELECT 1 FROM sms_messages sm WHERE sm.phone = sc.phone AND {_in_window("sm.sent_at", "$2", "$3")}))) AS engaged,
                COUNT(*) FILTER (WHERE stage_interested   AND ($2::timestamptz IS NULL
                                                                OR {_in_window("stage_interested_at", "$2", "$3")}
                                                                OR EXISTS (SELECT 1 FROM sms_messages sm WHERE sm.phone = sc.phone AND {_in_window("sm.sent_at", "$2", "$3")}))) AS interested,
                COUNT(*) FILTER (WHERE disposition = 'not_interested' AND ($2::timestamptz IS NULL OR {_in_window("updated_at", "$2", "$3")})) AS not_interested
            FROM sms_conversations sc
            WHERE campaign_id = $1
            """,
            campaign_id, since, until,
        )
        contacted = contacted_row["contacted"]
        replied, primed, engaged, interested = stage_row["replied"], stage_row["primed"], stage_row["engaged"], stage_row["interested"]
        dm_reached = stage_row["dm_reached"]
        not_interested = stage_row["not_interested"]
        booked = await _sms_booked(conn, since, until, campaign_id)
        return {
            "total_outreach":     total_outreach or 0,
            "contacted":          contacted or 0,
            "replied":            replied or 0,
            "reply_rate":         _pct(replied, contacted),
            "dm_reached":         dm_reached or 0,
            "dm_reached_rate":    _pct(dm_reached, contacted),
            "primed":             primed or 0,
            "primed_rate":        _pct(primed, contacted),
            "engaged":            engaged or 0,
            "engaged_rate":       _pct(engaged, contacted),
            "interested":         interested or 0,
            "interested_rate":    _pct(interested, contacted),
            "booked":             booked or 0,
            "abr":                _pct(booked, contacted),
            "not_interested":     not_interested or 0,
            "not_interested_rate": _pct(not_interested, contacted),
        }

    # AND NOT is_automated excludes no_show/cancel/dm_followup/reminder
    # sequence sends from outreach-volume metrics — those are follow-up on
    # an existing relationship, not fresh outreach (see
    # routers/sms.py::_store_message).
    msg_filter = "AND NOT is_automated" + (f" AND {_in_window('sent_at', '$1', '$2')}" if since else "")
    params = [since, until] if since else []

    # Not Interested is windowed by updated_at (bumped when disposition is
    # set), not created_at (when the conversation first started) — same fix
    # as _email_metrics below, whose comment explains why: a disposition
    # change that lands in this period must show up even if the contact was
    # first texted before the window started. Using created_at here meant a
    # disposition change on a conversation that started outside the window
    # never counted, no matter how recent the change itself was. Booked
    # uses its own booked_at column instead (see _sms_metrics' docstring)
    # so it isn't affected by a later disposition change at all.
    not_interested_filter = f"AND {_in_window('updated_at', '$1', '$2')}" if since else ""

    # Total Outreach — each phone's first-ever non-automated outbound
    # message only (MIN(sent_at) across all history), not every message —
    # see module docstring for why. $1::timestamptz IS NULL means "no
    # period filter" (All Time — every phone that's ever gotten a first
    # message counts).
    total_outreach = await conn.fetchval(
        f"""
        SELECT COUNT(*) FROM (
            SELECT phone, MIN(sent_at) AS first_sent
            FROM sms_messages
            WHERE direction='outbound' AND NOT is_automated
            GROUP BY phone
        ) first_touch
        WHERE $1::timestamptz IS NULL OR {_in_window("first_sent", "$1", "$2")}
        """,
        since, until,
    )

    contacted = await conn.fetchval(
        f"SELECT COUNT(DISTINCT phone) FROM sms_messages WHERE direction='outbound' {msg_filter}",
        *params,
    )

    # Narrowed by stage_{x}_at (stamped in email_inbox.py's
    # set_contact_stage() the moment each checkbox is set — see db.py's
    # migration comment), with an activity fallback for the reasons
    # explained at each metric below.
    # Replied also counts a conversation whose FIRST-ever reply was on an
    # earlier day but got a fresh INBOUND message in this period —
    # stage_replied_at only ever stamps once, on someone's first reply ever
    # (see sms.py::_recompute_stage_flags), so without this fallback anyone
    # who'd already replied before showed 0 replies today no matter how
    # many times they replied again today.
    if since:
        replied = await conn.fetchval(
            f"""
            SELECT COUNT(*) FROM sms_conversations sc
            WHERE stage_replied
              AND ({_in_window("stage_replied_at", "$1", "$2")}
                   OR EXISTS (SELECT 1 FROM sms_messages sm WHERE sm.phone = sc.phone AND sm.direction = 'inbound' AND {_in_window("sm.sent_at", "$1", "$2")}))
            """,
            since, until,
        )
    else:
        replied = await conn.fetchval("SELECT COUNT(*) FROM sms_conversations WHERE stage_replied")
    # DM Reached also counts a conversation reached on an earlier day that
    # got fresh SMS activity (either direction) in this period — most of a
    # rep's day-to-day SMS work is following up with people already flagged
    # reached, not freshly flagging new ones, and that follow-up is still a
    # real "reach" in the period. stage_dm_reached_at alone only answers
    # "newly reached this period", which undercounts what Total Reached
    # means for an active day of outreach.
    if since:
        dm_reached = await conn.fetchval(
            f"""
            SELECT COUNT(*) FROM sms_conversations sc
            WHERE stage_dm_reached
              AND ({_in_window("stage_dm_reached_at", "$1", "$2")}
                   OR EXISTS (SELECT 1 FROM sms_messages sm WHERE sm.phone = sc.phone AND {_in_window("sm.sent_at", "$1", "$2")}))
            """,
            since, until,
        )
    else:
        dm_reached = await conn.fetchval("SELECT COUNT(*) FROM sms_conversations WHERE stage_dm_reached")

    # Primed/Engaged/Interested need the same fallback as DM Reached, for a
    # different reason: stage_{x}_at only started getting stamped the
    # moment that tracking shipped (see email_inbox.py::set_contact_stage)
    # — every one of these flags set by hand before that has stage_{x}_at =
    # NULL forever, with no way to recover when it actually happened.
    # Without this fallback, real Primed/Engaged/Interested activity was
    # invisible under every period filter except All Time — confirmed live:
    # a 30-day window covering virtually a whole campaign's history still
    # showed 0% for both. Any SMS activity on the conversation in the
    # period is "this milestone is still current" evidence.
    async def _stage_count_with_activity_fallback(column: str):
        if not since:
            return await conn.fetchval(f"SELECT COUNT(*) FROM sms_conversations WHERE {column}")
        return await conn.fetchval(
            f"""
            SELECT COUNT(*) FROM sms_conversations sc
            WHERE {column}
              AND ({_in_window(column + "_at", "$1", "$2")}
                   OR EXISTS (SELECT 1 FROM sms_messages sm WHERE sm.phone = sc.phone AND {_in_window("sm.sent_at", "$1", "$2")}))
            """,
            since, until,
        )

    primed      = await _stage_count_with_activity_fallback("stage_primed")
    engaged     = await _stage_count_with_activity_fallback("stage_engaged")
    interested  = await _stage_count_with_activity_fallback("stage_interested")

    booked = await _sms_booked(conn, since, until)

    not_interested = await conn.fetchval(
        f"SELECT COUNT(*) FROM sms_conversations WHERE disposition='not_interested' {not_interested_filter}",
        *params,
    )

    return {
        "total_outreach":     total_outreach or 0,
        "contacted":          contacted or 0,
        "replied":            replied or 0,
        "reply_rate":         _pct(replied, contacted),
        "dm_reached":         dm_reached or 0,
        "dm_reached_rate":    _pct(dm_reached, contacted),
        "primed":             primed or 0,
        "primed_rate":        _pct(primed, contacted),
        "engaged":            engaged or 0,
        "engaged_rate":       _pct(engaged, contacted),
        "interested":         interested or 0,
        "interested_rate":    _pct(interested, contacted),
        "booked":             booked or 0,
        "abr":                _pct(booked, contacted),
        "not_interested":     not_interested or 0,
        "not_interested_rate": _pct(not_interested, contacted),
    }


_VIDEO_PLAY_EVENTS = "('play', 'progress_25', 'progress_50', 'progress_75', 'complete')"


def _booking_channel_ctes() -> str:
    """CTEs (no leading WITH) ending in booking_channel(contact_id,
    booked_at, channel): one row per prospect who really booked, credited
    to exactly one channel, so the SMS and Email "Booked" cards add up to
    the funnel's own count instead of overlapping it (Dylan, 2026-11-21).

    A booking = the prospect's first discovery call that wasn't canceled
    and isn't a follow-up call (same rule as the funnel / _os_sales_stats),
    for Dylan's own prospects only. The old per-channel booked_at flags
    were stamped at booking and never cleared, so canceled calls, a second
    SMS thread for the same person, and a booking stamped on every
    campaign-tagged thread all inflated the cards.

    Channel: email when they played a video emailed to them (Email Handoff
    / Send Info / Gatekeeper Deferral) before booking — the video was the
    persuasion (Dylan). Otherwise SMS if they were cold-texted before
    booking, else email if they were only emailed. Bookings with neither
    (cold calls, inbound) get no channel here.
    """
    return f"""
    real_booking AS (
        SELECT DISTINCT ON (ar.contact_id) ar.contact_id, ar.created_at AS booked_at
        FROM appointment_reminders ar
        JOIN contacts bc_c ON bc_c.id = ar.contact_id
        WHERE ar.status != 'canceled' AND ar.call_type = 'discovery' AND NOT ar.exclude_from_analytics
          AND (bc_c.client_id IS NULL OR bc_c.is_client_anchor)
          AND bc_c.status IS DISTINCT FROM 'test'
          AND NOT {follow_up_appointment_sql('ar')}
        ORDER BY ar.contact_id, ar.created_at
    ),
    video_email_sends AS (
        SELECT contact_id, touch1_sent_at AS sent_at, loom_url AS url FROM email_handoff_state
        WHERE touch1_sent_at IS NOT NULL AND NOT exclude_from_analytics
        UNION ALL
        SELECT contact_id, email_sent_at, watch_url FROM send_info_loom_queue WHERE email_sent_at IS NOT NULL
    ),
    booking_channel AS (
        SELECT rb.contact_id, rb.booked_at,
            CASE
                WHEN EXISTS (
                    SELECT 1 FROM video_email_sends ves
                    JOIN content_view_events v ON v.content_key = regexp_replace(ves.url, '^.*/', '')
                    WHERE ves.contact_id = rb.contact_id AND ves.url IS NOT NULL
                      AND v.source = 'outreach_video' AND v.event_type IN {_VIDEO_PLAY_EVENTS}
                      AND v.occurred_at >= ves.sent_at AND v.occurred_at < rb.booked_at) THEN 'email'
                WHEN EXISTS (
                    SELECT 1 FROM sms_conversations bsc
                    JOIN sms_messages bsm ON bsm.phone = bsc.phone
                    WHERE bsc.contact_id = rb.contact_id AND bsm.direction = 'outbound'
                      AND NOT bsm.is_automated AND bsm.sent_at < rb.booked_at) THEN 'sms'
                WHEN EXISTS (
                    SELECT 1 FROM video_email_sends ves
                    WHERE ves.contact_id = rb.contact_id AND ves.sent_at < rb.booked_at) THEN 'email'
            END AS channel
        FROM real_booking rb
    )"""


async def _sms_booked(conn, since=None, until=None, campaign_id=None) -> int:
    """SMS-credited bookings (see _booking_channel_ctes), windowed on when
    the call was booked; a campaign view = the prospect's SMS thread
    carries that campaign."""
    campaign_sql = "" if campaign_id is None else (
        " AND EXISTS (SELECT 1 FROM sms_conversations sc WHERE sc.contact_id = bc.contact_id AND sc.campaign_id = $3)"
    )
    args = [since, until] + ([] if campaign_id is None else [campaign_id])
    return await conn.fetchval(
        f"""
        WITH {_booking_channel_ctes()}
        SELECT COUNT(*) FROM booking_channel bc
        WHERE bc.channel = 'sms'
          AND ($1::timestamptz IS NULL OR bc.booked_at >= $1)
          AND ($2::timestamptz IS NULL OR bc.booked_at < $2){campaign_sql}
        """,
        *args,
    ) or 0


async def _email_metrics(conn, since=None, campaign_id=None, until=None) -> dict:
    """
    Email Outreach analytics = the Email Handoff sequence (Dylan,
    2026-09-24) plus, from 2026-10-20, the Send Info and Gatekeeper Deferral
    video emails. Every other email the account sends (Inbox replies,
    reminders, newsletters, manual sends) is excluded. One prospect = one
    "sent": Touch 1 is the outreach, Touches 2/3 are follow-ups and never
    add to Sent, and a prospect reached by more than one of these counts
    once, at their first send.

    Population: email_handoff_state rows whose Touch 1 has gone out plus
    send_info_loom_queue rows whose email went out (email_sent_at), windowed
    on that first send; campaign view = Handoff rows tagged with that
    campaign at Touch 1 send — see email_handoff_sequence._send_touch and
    campaigns.py's backfill-history. Test-status contacts excluded.
    Per prospect:
      - replied: same rule as the Inbox's Email "Replied" stage — Dylan's
        explicit tick/untick wins; otherwise a real inbound email (not an
        out-of-office auto-reply) after the send. A positive reply always
        counts as replied.
      - positive: Email stage Engaged (= a positive reply, Dylan) or
        Interested ticked in the Inbox (email_contact_stages), the
        conversation marked Interested, or booked
      - video play: pressed play on a video linked in an email they were
        sent (matched by each link's slug, so a "-test" preview or a video
        never emailed doesn't count), after that email went out. Any of
        their sends counts, not just the first: a Send Info resend carries a
        new dated slug, and a play on it read 0 when only the first send's
        link was checked (Core Physical Therapy, 2026-10-24). Watch
        page 'play'/progress/complete beacons only: email link scanners
        that just fetch the page don't count, and neither do Dylan's
        excluded IPs. Same events as Email Handoff's Touch 2/3 gate
        (email_handoff_sequence._played_video). Rate is out of Sent (this
        card's email cohort, Dylan), never the SMS/Loom video totals. Send
        Info texts the same link, so a play
        there can come from the SMS.
      - booked: a booking credited to Email by _booking_channel_ctes (real,
        non-canceled first call; they watched an emailed video before
        booking, or were only ever emailed), made after their first send

    `until` (exclusive, a picked day's end) caps the first-send window.
    """
    handoff_clauses, clauses, args = ["ehs.touch1_sent_at IS NOT NULL", "NOT ehs.exclude_from_analytics"], [
        "c.status IS DISTINCT FROM 'test'",
    ], []
    if since:
        args.append(since)
        clauses.append(f"f.touch1_sent_at >= ${len(args)}")
    if until:
        args.append(until)
        clauses.append(f"f.touch1_sent_at < ${len(args)}")
    if campaign_id is not None:
        args.append(campaign_id)
        handoff_clauses.append(f"ehs.campaign_id = ${len(args)}")
    # Send Info / Gatekeeper Deferral video emails (send_info_queue.py) count
    # too, from 2026-10-20 on (Dylan) — email_sent_at only exists from then.
    # They carry no campaign, so a campaign view stays Handoff-only.
    send_info_sql = "" if campaign_id is not None else """
            UNION ALL
            SELECT q.contact_id, q.email_sent_at, q.watch_url
            FROM send_info_loom_queue q WHERE q.email_sent_at IS NOT NULL"""

    row = await conn.fetchrow(
        f"""
        WITH {_booking_channel_ctes()},
        sends AS (
            SELECT ehs.contact_id, ehs.touch1_sent_at AS sent_at, ehs.loom_url
            FROM email_handoff_state ehs
            WHERE {" AND ".join(handoff_clauses)}{send_info_sql}
        ),
        first_send AS (
            SELECT DISTINCT ON (contact_id) contact_id, sent_at AS touch1_sent_at, loom_url
            FROM sends ORDER BY contact_id, sent_at
        ),
        pop AS (
            SELECT f.contact_id, f.touch1_sent_at, f.loom_url, c.email_opted_out, c.status,
                   s.stage_replied AS replied_tick,
                   coalesce(s.stage_engaged OR s.stage_interested, false) AS positive_tick,
                   EXISTS (SELECT 1 FROM booking_channel bc
                           WHERE bc.contact_id = f.contact_id AND bc.channel = 'email'
                             AND bc.booked_at >= f.touch1_sent_at) AS is_booked
            FROM first_send f
            JOIN contacts c ON c.id = f.contact_id
            LEFT JOIN email_contact_stages s ON s.contact_id = f.contact_id
            WHERE {" AND ".join(clauses)}
        )
        SELECT
            COUNT(*) AS sent,
            COUNT(*) FILTER (WHERE pop.positive_tick OR CASE WHEN pop.replied_tick IS NOT NULL THEN pop.replied_tick
                ELSE EXISTS (
                SELECT 1 FROM email_messages em
                WHERE em.contact_id = pop.contact_id AND em.direction = 'inbound'
                  AND NOT em.is_auto_reply AND em.sent_at >= pop.touch1_sent_at) END) AS replied,
            COUNT(*) FILTER (WHERE pop.is_booked OR pop.positive_tick
                OR EXISTS (SELECT 1 FROM email_conversations ec
                           WHERE ec.contact_id = pop.contact_id AND ec.disposition = 'interested')) AS positive,
            COUNT(*) FILTER (WHERE pop.loom_url IS NOT NULL) AS videos_sent,
            COUNT(*) FILTER (WHERE EXISTS (
                SELECT 1 FROM sends s
                JOIN content_view_events v ON v.content_key = regexp_replace(s.loom_url, '^.*/', '')
                WHERE s.contact_id = pop.contact_id AND s.loom_url IS NOT NULL
                  AND v.source = 'outreach_video'
                  AND v.event_type IN ('play', 'progress_25', 'progress_50', 'progress_75', 'complete')
                  AND v.occurred_at >= s.sent_at)) AS video_plays,
            COUNT(*) FILTER (WHERE pop.email_opted_out) AS unsubscribed,
            COUNT(*) FILTER (WHERE pop.is_booked) AS booked,
            COUNT(*) FILTER (WHERE pop.status = 'not-interested' OR EXISTS (
                SELECT 1 FROM email_conversations ec
                WHERE ec.contact_id = pop.contact_id AND ec.disposition = 'not_interested')) AS not_interested
        FROM pop
        """,
        *args,
    )
    sent = row["sent"] or 0
    return {
        "total_sent":          sent,
        "initial_sent":        sent,
        "total_outreach":      sent,
        "replied":             row["replied"] or 0,
        "reply_rate":          _pct(row["replied"], sent),
        "positive_replied":    row["positive"] or 0,
        "positive_reply_rate": _pct(row["positive"], sent),
        "videos_sent":         row["videos_sent"] or 0,
        "video_plays":         row["video_plays"] or 0,
        "video_play_rate":     _pct(row["video_plays"], sent),
        "unsubscribed":        row["unsubscribed"] or 0,
        "unsubscribe_rate":    _pct(row["unsubscribed"], sent),
        "booked":              row["booked"] or 0,
        "abr":                 _pct(row["booked"], sent),
        "not_interested":      row["not_interested"] or 0,
        "not_interested_rate": _pct(row["not_interested"], sent),
    }


# ── Endpoints ─────────────────────────────────────────────────────────────────

_GSM7 = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
_GSM7_EXT = set("^{}\\[~]|€\f")


def sms_segments(body: str) -> tuple[int, bool]:
    """(billed segments, is_unicode) — GSM-7: 160 / 153 per part; any
    character outside GSM-7 switches the whole message to UCS-2: 70 / 67."""
    body = body or ""
    if all(ch in _GSM7 or ch in _GSM7_EXT for ch in body):
        units = sum(2 if ch in _GSM7_EXT else 1 for ch in body)
        return (1 if units <= 160 else -(-units // 153)), False
    units = sum(2 if ord(ch) > 0xFFFF else 1 for ch in body)
    return (1 if units <= 70 else -(-units // 67)), True


@router.get("/analytics/sms-cost")
async def sms_cost(days: int = 30):
    """Read-only Twilio spend breakdown from the stored message bodies
    (Twilio bills per segment, so segments here track the bill)."""
    from collections import Counter, defaultdict

    since = datetime.now(timezone.utc) - timedelta(days=days)
    pool = await get_pool()
    async with pool.acquire() as conn:
        own = await conn.fetch(
            "SELECT direction, body, sent_at, coalesce(stage, CASE WHEN is_automated THEN 'automated' ELSE 'manual' END) AS source "
            "FROM sms_messages WHERE sent_at >= $1", since,
        )
        client = await conn.fetch(
            "SELECT direction, body, created_at AS sent_at, 'client:' || client_id || ':' || coalesce(stage, '?') AS source "
            "FROM client_sms_messages WHERE created_at >= $1", since,
        )

    by_source = defaultdict(lambda: {"messages": 0, "segments": 0, "unicode_messages": 0, "unicode_extra_segments": 0})
    by_day = defaultdict(lambda: {"out_segments": 0, "in_segments": 0})
    bad_chars, templates = Counter(), defaultdict(lambda: {"count": 0, "segments": 0})
    totals = {"out_messages": 0, "out_segments": 0, "in_messages": 0, "in_segments": 0}
    for r in [*own, *client]:
        segs, uni = sms_segments(r["body"])
        day = r["sent_at"].astimezone(ZoneInfo("America/New_York")).date().isoformat()
        if r["direction"] == "inbound":
            totals["in_messages"] += 1
            totals["in_segments"] += segs
            by_day[day]["in_segments"] += segs
            continue
        totals["out_messages"] += 1
        totals["out_segments"] += segs
        by_day[day]["out_segments"] += segs
        s = by_source[r["source"]]
        s["messages"] += 1
        s["segments"] += segs
        if uni:
            s["unicode_messages"] += 1
            gsm_segs, _ = sms_segments("".join(ch if ch in _GSM7 else "?" for ch in r["body"]))
            s["unicode_extra_segments"] += segs - gsm_segs
            bad_chars.update(ch for ch in r["body"] if ch not in _GSM7 and ch not in _GSM7_EXT)
        key = (r["body"] or "")[:60]
        templates[key]["count"] += 1
        templates[key]["segments"] += segs

    top = sorted(templates.items(), key=lambda kv: -kv[1]["segments"])[:15]
    return {
        "days": days,
        "totals": totals,
        "by_source": dict(sorted(by_source.items(), key=lambda kv: -kv[1]["segments"])),
        "by_day": dict(sorted(by_day.items())),
        "non_gsm_chars": [{"char": c, "codepoint": f"U+{ord(c):04X}", "count": n} for c, n in bad_chars.most_common(20)],
        "top_bodies": [{"starts": k, **v} for k, v in top],
    }


@router.post("/analytics/email-outreach/reset")
async def reset_email_outreach():
    """Zeroes the Email Outreach card by flagging every prospect whose
    Touch 1 has already gone out as exclude_from_analytics (used for the
    2026-10-20 relaunch). Nothing is deleted: sends, replies and threads
    stay, and the sequence itself ignores the flag."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE email_handoff_state SET exclude_from_analytics = true, updated_at = now() "
            "WHERE touch1_sent_at IS NOT NULL AND NOT exclude_from_analytics"
        )
    return {"ok": True, "excluded": int(result.split()[-1])}


@router.get("/analytics/outreach")
async def outreach(days: int = 30, date: str | None = None):
    pool  = await get_pool()
    since, until = _day_window(date) or (_since(days), None)
    cs    = _load_content_stats()
    sales = _load_sales_stats()

    async with pool.acquire() as conn:
        sms_all        = await _sms_metrics(conn)
        sms_period     = await _sms_metrics(conn, since, until=until)
        email_all      = await _email_metrics(conn)
        email_period   = await _email_metrics(conn, since, until=until)

    return {
        "period_days": days,
        "period_date": date,
        "calling": {
            "all_time": _calling_metrics(sales, 0),
            "period":   _calling_metrics(sales, days, date),
        },
        "sms": {
            "all_time": sms_all,
            "period":   sms_period,
        },
        "email": {
            "all_time": email_all,
            "period":   email_period,
        },
        "content": {
            "all_time": _content_metrics(cs, 0),
            "period":   _content_metrics(cs, days, date),
        },
    }


@router.get("/analytics/pipeline")
async def pipeline(days: int = 0, date: str | None = None):
    pool  = await get_pool()
    sales = _load_sales_stats()
    window = _day_window(date)
    all_time = (days == 0 and not window)
    since, until = window or ((None, None) if all_time else (_since(days), None))
    week_ago  = _since(7)
    month_ago = _since(30)

    async with pool.acquire() as conn:
        # Funnel's total_leads was previously an unconditional COUNT(*) --
        # ignored the period toggle entirely, so "Today" showed the same
        # lifetime total as "All Time". Scope it to leads created within the
        # selected window, same pattern as new_week/new_month below.
        # (client_id IS NULL OR is_client_anchor) everywhere below: a
        # client's own portal-managed leads (client_id set, not the anchor)
        # belong to that client's own Leads tab, not DigiGrowth's internal
        # analytics — excluding them keeps this funnel scoped to Dylan's
        # own lead-gen, same exclusion as crm.py's contact list and
        # dialer.py's queue.
        total_leads = await conn.fetchval(
            "SELECT COUNT(*) FROM contacts WHERE (client_id IS NULL OR is_client_anchor)" if all_time
            else f"SELECT COUNT(*) FROM contacts WHERE {_in_window('created_at', '$1', '$2')} AND (client_id IS NULL OR is_client_anchor)",
            *([] if all_time else [since, until]),
        )
        new_week    = await conn.fetchval("SELECT COUNT(*) FROM contacts WHERE created_at >= $1 AND (client_id IS NULL OR is_client_anchor)", week_ago)
        new_month   = await conn.fetchval("SELECT COUNT(*) FROM contacts WHERE created_at >= $1 AND (client_id IS NULL OR is_client_anchor)", month_ago)
        sms         = await _sms_metrics(conn, since, until=until)
        email       = await _email_metrics(conn, since, until=until)
        grade_rows  = await conn.fetch(
            """
            SELECT grade,
                   COUNT(*) AS cnt,
                   COUNT(*) FILTER (WHERE status = 'appointment-booked') AS booked
            FROM contacts
            WHERE grade IS NOT NULL AND (client_id IS NULL OR is_client_anchor)
            GROUP BY grade ORDER BY grade
            """
        )
        # Raw GROUP BY state used to split the same state into two rows
        # whenever it was stored inconsistently (e.g. "Florida" from one
        # scrape vs "FL" from another) — fetch every distinct value
        # ungrouped-by-abbreviation and normalize in Python below instead of
        # a giant SQL CASE expression.
        state_rows_raw = await conn.fetch(
            """
            SELECT state, COUNT(*) AS cnt
            FROM contacts
            WHERE state IS NOT NULL AND state != '' AND (client_id IS NULL OR is_client_anchor)
            GROUP BY state
            """
        )
        os_sales = await _os_sales_stats(conn, days, window)

    by_grade = [
        {"grade": r["grade"], "cnt": r["cnt"], "booked": r["booked"], "book_rate": _pct(r["booked"], r["cnt"])}
        for r in grade_rows
    ]

    state_counts: dict[str, int] = {}
    for r in state_rows_raw:
        norm = _normalize_state(r["state"])
        state_counts[norm] = state_counts.get(norm, 0) + r["cnt"]
    top_states = sorted(
        ({"state": s, "cnt": c} for s, c in state_counts.items()),
        key=lambda x: x["cnt"], reverse=True,
    )[:8]

    # Funnel is channel-agnostic — cold calling (sheets) + SMS (DB) + email
    # (DB) combined at every stage, not cold-calling-only.
    #
    # "Pitched" (the reached stage) sums calls reached + SMS's own DM
    # Reached stage — not the later Engaged stage, which undercounts what
    # "reached" means — + Email Handoff prospects who played their video
    # pitch (email opens were dropped 2026-09-24 with the tracking pixel).
    #
    # "Booked" is OS-native now — appointment_reminders (Dylan's own
    # sales-pipeline bookings, any source: Inbox/CRM/Dialer/DM/etc.) is the
    # single system of record going forward, not a manually-synced sheet
    # total plus an app-bookings-not-yet-reflected patch (see
    # _os_sales_stats). "Shows"/"closes" are OS-native for the same reason —
    # they're read straight off outcome_show/outcome_close on the same
    # table (see AppointmentOutcomeCard.jsx / routers/appointments.py's PATCH
    # handler), not the old Sales Performance Tracker sheet.
    # "Dialed" (labeled "Total Outreach" in the funnel UI) uses SMS/email's
    # total_outreach — each prospect's first-ever message only, not
    # sms["contacted"]/email["initial_sent"] (every distinct recipient
    # touched in the window, including follow-ups) — see
    # _sms_metrics'/_email_metrics' docstrings for why that distinction
    # matters: a rep's later sequence steps or a newsletter to an existing
    # contact aren't new prospects reached.
    dialed   = _sheet_stat(sales, "sheet_calls_made",       days, date) + sms["total_outreach"] + email["total_outreach"]
    answered = _sheet_stat(sales, "sheet_calls_answered",   days, date) + sms["replied"]      + email["replied"]
    pitched  = _sheet_stat(sales, "sheet_contacts_reached", days, date) + sms["dm_reached"] + email["video_plays"]
    booked   = os_sales["discovery_calls"]

    return {
        "funnel": {
            "total_leads": ((sales.get("sheet_calls_made") or 0) + (total_leads or 0)) if all_time else (total_leads or 0),
            "dialed":   dialed,
            "answered": answered,
            "pitched":  pitched,
            "booked":   booked,
            "shows":    os_sales["shows"],
            "no_shows": os_sales["no_shows"],
            "closes":   os_sales["closes"],
        },
        "by_grade":       by_grade,
        "top_states":     top_states,
        "new_this_week":  new_week  or 0,
        "new_this_month": new_month or 0,
    }


@router.get("/analytics/sales")
async def sales_stats(days: int = 0, date: str | None = None):
    pool  = await get_pool()
    stats = _load_sales_stats()

    async with pool.acquire() as conn:
        total_leads = await conn.fetchval(
            "SELECT COUNT(*) FROM contacts WHERE (client_id IS NULL OR is_client_anchor)"
        )
        os_sales = await _os_sales_stats(conn, days, _day_window(date))

    discovery = os_sales["discovery_calls"]
    closes    = os_sales["closes"]
    revenue   = os_sales["total_revenue"]
    shows     = os_sales["shows"]

    sheet_sync = None
    if stats.get("last_sheet_sync"):
        sheet_sync = {
            "synced_at":           stats.get("last_sheet_sync"),
            "source_note":         stats.get("last_sheet_sync_note", ""),
            "calls_made":          stats.get("sheet_calls_made"),
            "contacts_reached":    stats.get("sheet_contacts_reached"),
            "appointments_booked": stats.get("sheet_appointments_booked"),
            "sms_sent":            stats.get("sheet_sms_sent"),
        }

    return {
        "total_leads":       total_leads or 0,
        "discovery_calls":   discovery,
        "closes":            closes,
        # Closed ÷ shows (who actually showed up), not ÷ discovery calls
        # booked — a booked call that no-shows was never a chance to close,
        # so counting it in the denominator understated the real close
        # rate. Matches the funnel widget's own close-rate math elsewhere
        # in AnalyticsPanel.jsx, which already divides by shows.
        "close_rate":        _pct(closes, shows),
        "total_revenue":     revenue,
        "avg_deal_size":     os_sales["avg_deal_size"],
        "shows":             shows,
        "no_shows":          os_sales["no_shows"],
        "show_rate":         os_sales["show_rate"],
        "sheet_sync":        sheet_sync,
    }


@router.get("/analytics/campaign/{campaign_id}")
async def campaign_analytics(campaign_id: int, days: int = 0, date: str | None = None):
    """`days` narrows the campaign's own metrics with the Analytics tab's
    Today/7D/30D/All Time toggle (days=0 means no narrowing — the whole
    campaign), `date` to one picked day. See _sms_metrics/_email_metrics/
    _calling_metrics_for_campaign docstrings for what can and can't be
    narrowed accurately per channel. VSL/Loom funnels only take a start, so
    a picked day runs from that day on for those."""
    since, until = _day_window(date) or ((_since(days) if days else None), None)
    pool = await get_pool()
    async with pool.acquire() as conn:
        campaign = await conn.fetchrow("SELECT * FROM campaigns WHERE id = $1", campaign_id)
        if not campaign:
            return {"error": "Campaign not found"}
        period_rows = await conn.fetch(
            "SELECT started_at, ended_at FROM campaign_periods WHERE campaign_id = $1 ORDER BY started_at",
            campaign_id,
        )
        periods = [{"started_at": p["started_at"], "ended_at": p["ended_at"]} for p in period_rows]

        if campaign["channel"] == "sms":
            metrics = await _sms_metrics(conn, since=since, campaign_id=campaign_id, until=until)
        elif campaign["channel"] == "email":
            metrics = await _email_metrics(conn, since=since, campaign_id=campaign_id, until=until)
        elif campaign["channel"] == "vsl":
            metrics = await vsl_funnel(campaign_id=campaign_id, since_override=since, until_override=until)
        elif campaign["channel"] == "loom":
            metrics = await loom_outreach_funnel(campaign_id=campaign_id, since_override=since, until_override=until)
        elif campaign["channel"] == "sales":
            # Cohort of first discovery calls stamped with this campaign,
            # narrowed by when the call was held (sales_tracking.py).
            import sales_tracking
            metrics = await sales_tracking.campaign_metrics(conn, campaign_id, since=since, until=until)
        else:
            sales = _load_sales_stats()
            metrics = _calling_metrics_for_campaign(
                sales, [(p["started_at"], p["ended_at"]) for p in period_rows], since=since, until=until,
            )

    return {
        "campaign": {
            "id": campaign["id"], "name": campaign["name"], "channel": campaign["channel"],
            "created_at": campaign["created_at"],
            "is_active": any(p["ended_at"] is None for p in periods),
        },
        "periods": periods,
        "metrics": metrics,
    }




