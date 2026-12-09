"""Full-funnel breakdown for one client, behind the client portal's Analytics
tab (GET /portal-api/{token}/funnel), the OS (GET /api/clients/{id}/funnel)
and the client reports.

Three parts (Dylan, 2026-12-02), returned as `paths`:
  - "ads": what the ads do on their own. Impressions → clicks (form opened,
    or link clicks for website ads) → lead form submitted (Instant Form ads)
    → funnel page visits from Facebook/Instagram → booking page visits →
    booked the visit themselves.
  - "outreach" ("Texts & calls"): people the AI agents / team had to work.
    Ad leads who didn't book themselves + past patients reached by database
    reactivation → texted or called → replied or picked up → booking link
    sent → booked.
  - "outcomes" (box: True, its own box under the tabs): every visit booked,
    from both → showed up → became a patient.
A booking is the patient's own when it was made on the booking page (a
DigiGrowth Booking row with a browser session), or, with no such row
(Calendly, entered by hand), when nobody had texted or called them first.

Accuracy rules:
  - Nothing counts before the campaign launched (campaign_launched_at).
  - Every stage is scoped to the same period (by when that stage happened).
  - Dylan's own visits/bookings are dropped (tracking_exclusion.py, plus the
    default test phone number).
  - Show/close rates divide by appointments with an outcome recorded, so an
    appointment that hasn't happened yet never reads as a no-show.
  - Past patients (reactivation lists) are never ad leads; they count only in
    the texts & calls tab and the bookings after it.
  - A stage with no data source for this client (no Meta access yet, no
    DigiGrowth Booking page) is flagged `available: false`, never a fake 0.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from db import get_pool
from timezone_lookup import clinic_timezone
from tracking_exclusion import TEST_PHONE_DIGITS

PERIODS = {"today": ("1 day", 0), "week": ("7 days", 6), "month": ("30 days", 29), "all": (None, None)}  # (lookback, unused)

# DigiGrowth's targets per step: (good at or above, ok at or above), percent.
TARGETS = {
    "link_clicks":     (1.0, 0.6),    # link CTR
    "leads_form":      (10.0, 5.0),   # form opens → submitted
    "replied":         (40.0, 20.0),  # leads → reached (texted back or picked up a call)
    "booked_form":     (30.0, 15.0),  # replied → booked (texts & calls)
    "reached_out":     (95.0, 80.0),  # leads to follow up → texted or called
    "responded":       (30.0, 15.0),  # texted/called → replied or picked up
    "funnel_from_form": (40.0, 20.0), # lead form → tapped through to the funnel
    "booked_self":     (20.0, 10.0),  # booking page → booked themselves
    "booking_link":    (50.0, 25.0),  # replied → got a booking link (texts & calls)
    "booked_link":     (50.0, 30.0),  # booking link sent → booked
    "funnel_visits":   (70.0, 50.0),  # link clicks → page actually loaded
    "booking_views":   (25.0, 12.0),  # funnel page → booking page
    "booking_started": (35.0, 20.0),  # booking page → typed name + mobile
    "checkout":        (60.0, 40.0),  # started → went to payment
    "booked_page":     (50.0, 30.0),  # started (or payment page) → booked
    "showed":          (75.0, 60.0),  # of appointments with an outcome
    "patient":         (60.0, 40.0),  # of shows with an outcome
}
# A text that carries a booking link: the agents' one-tap pay link, our booking
# page (booking.digigrowthllc.com, /book/<slug>, a clinic's own book.<domain>),
# a funnel's booking button (/lp/<slug>/book) or Calendly.
_BOOKING_LINK_RE = (r"(/booking/[A-Za-z0-9_-]+/pay|booking\.digigrowthllc\.com/|/book/[A-Za-z0-9_-]|"
                    r"/lp/[A-Za-z0-9_-]+/book|//book\.|calendly\.com/)")
MIN_BASE = 10        # below this many at the previous stage: "not enough data yet"
MIN_BASE_OUTCOME = 5


def _pct(n, d):
    return round(n / d * 100, 1) if d else None


def _status(rate, key, base, min_base=MIN_BASE):
    if rate is None or base < min_base or key not in TARGETS:
        return "low_data"
    good, ok = TARGETS[key]
    return "good" if rate >= good else "ok" if rate >= ok else "poor"


# Reactivation lists (past patients imported for re-engagement) are not ad
# funnel traffic: counting them made Pinnacle, with no ads running, show 174
# "leads" (its Database Reactivation import) and a ~0% lead-to-booking rate.
# Lists are recognized by their source. The "Database Reactivation" tag only
# marks a list contact when no source was recorded: the follow-up / no-show
# sequences also put that tag on real ad leads who never replied, and
# excluding those dropped 10 of Advantage's 31 Meta leads from its final
# report (Dylan, 2026-11-17).
_NOT_ACQUISITION = ("coalesce({col}, '') NOT IN ('past_patient', 'import', 'old_inquiry', 'manual') "
                    "AND NOT ({col} IS NULL AND 'Database Reactivation' = ANY(coalesce({tags}, ARRAY[]::text[])))")


def _not_test(phone_col: str) -> str:
    digits = ",".join(f"'{d}'" for d in TEST_PHONE_DIGITS)
    return f"right(regexp_replace(coalesce({phone_col}, ''), '\\D', '', 'g'), 10) NOT IN ({digits})"


async def build_funnel(client_id: int, period: str = "month", window: tuple | None = None) -> dict:
    """window=(start, end) pins the period to fixed dates (a weekly report's
    own week, for its live numbers); period is then ignored."""
    if period not in PERIODS:
        raise ValueError("period must be 'all', 'today', 'week' or 'month'")
    iv, day_offset = PERIODS[period]

    pool = await get_pool()
    async with pool.acquire() as conn:
        cfg = await conn.fetchrow(
            "SELECT meta_ad_account_id, campaign_launched_at FROM client_marketing_config WHERE client_id = $1",
            client_id)
        tz = ZoneInfo(await clinic_timezone(conn, client_id))

    # Launch gate (Dylan, 2026-11-13): nothing counts before the campaign goes
    # live, so setup traffic and testing never show up. Before launch every
    # stage is 0; after it, the period never reaches back past launch.
    # campaign_launched_at is set by meta_ads.py on the first day with spend,
    # or by hand in Marketing Setup.
    launched_at = cfg["campaign_launched_at"] if cfg else None
    now = datetime.now(timezone.utc)
    if launched_at is None:
        start = now + timedelta(days=36500)          # matches nothing
    else:
        start = launched_at
        if window:
            start = max(start, window[0])
        elif iv:
            start = max(start, now - timedelta(days=int(iv.split()[0])))
    until = window[1] if window else None
    start_iso = start.isoformat()
    start_day = start.astimezone(tz).date().isoformat() if launched_at else "9999-12-31"
    prelaunch = launched_at is None

    def since(col: str) -> str:
        upto = f" AND {col} < '{until.isoformat()}'::timestamptz" if until else ""
        return f"AND {col} >= '{start_iso}'::timestamptz{upto}"

    stat_since = f"AND stat_date >= '{start_day}'::date" + (
        f" AND stat_date <= '{until.astimezone(tz).date().isoformat()}'::date" if until else "")

    async with pool.acquire() as conn:
        ad_rows = await conn.fetch(
            f"SELECT spend, impressions, clicks, leads, raw FROM ad_campaign_stats "
            f"WHERE client_id = $1 AND platform = 'meta' {stat_since}", client_id)
        last_sync = await conn.fetchval(
            "SELECT max(synced_at) FROM ad_campaign_stats WHERE client_id = $1 AND platform = 'meta'", client_id)

        # Funnel page: the beacon on client funnels (source 'client_website',
        # browser-only, so no bots/link previews) wins; the server-side /lp
        # view log is the fallback for pages without the beacon.
        site_ids = [str(r["id"]) for r in await conn.fetch(
            "SELECT id FROM client_websites WHERE client_id = $1", client_id)]
        lp_slugs = [r["slug"] for r in await conn.fetch(
            "SELECT slug FROM landing_pages WHERE client_id = $1", client_id)]
        site_views = await conn.fetchval(
            f"SELECT count(*) FROM content_view_events WHERE source = 'client_website' AND event_type = 'view' "
            f"AND content_key = ANY($1::text[]) {since('occurred_at')}", site_ids) if site_ids else 0
        lp_views = await conn.fetchval(
            f"SELECT count(*) FROM content_view_events WHERE source = 'landing_page' AND event_type = 'view' "
            f"AND content_key = ANY($1::text[]) {since('occurred_at')}", lp_slugs) if lp_slugs else 0

        booking_on = bool(await conn.fetchval(
            "SELECT 1 FROM booking_settings WHERE client_id = $1 AND enabled", client_id))
        paid_offer = bool(await conn.fetchval(
            "SELECT 1 FROM booking_event_types WHERE client_id = $1 AND active AND price_cents > 0", client_id))
        steps = {r["step"]: r["n"] for r in await conn.fetch(
            f"SELECT step, count(DISTINCT session_id) AS n FROM booking_events "
            f"WHERE client_id = $1 {since('created_at')} GROUP BY step", client_id)}
        pay = await conn.fetchrow(
            f"""SELECT count(*) FILTER (WHERE paid_at IS NOT NULL AND refunded_at IS NULL) AS paid,
                       coalesce(sum(price_cents) FILTER (WHERE paid_at IS NOT NULL AND refunded_at IS NULL), 0) AS cents
                FROM bookings WHERE client_id = $1 AND NOT excluded AND {_not_test('phone')} {since('created_at')}""",
            client_id)

        leads = await conn.fetchrow(
            f"""SELECT count(*) AS total,
                       count(*) FILTER (WHERE lead_source = 'meta_form') AS form
                FROM contacts WHERE client_id = $1 AND NOT is_client_anchor AND {_not_test('phone')}
                  AND {_NOT_ACQUISITION.format(col='lead_source', tags='tags')}
                {since('created_at')}""", client_id)
        # ---- Who got each booking (Dylan, 2026-12-02). A booking is the
        # patient's own ("ads" tab) when they booked on the booking page
        # themselves (a DigiGrowth Booking row with a browser session), or,
        # without a DigiGrowth booking row (Calendly / entered by hand), when
        # nobody had texted or called them before it was made. Everything
        # else (the AI agents' pay links and direct bookings, the team) is
        # "texts & calls". Past patients reached by reactivation count too.
        def phone_d(col: str) -> str:
            return f"right(regexp_replace(coalesce({col}, ''), '\\D', '', 'g'), 10)"

        touched_before = (
            f"(EXISTS (SELECT 1 FROM client_sms_messages m WHERE m.client_id = $1 AND m.direction = 'outbound' "
            f"AND {phone_d('m.to_number')} = {phone_d('c.phone')} AND m.created_at < ar.created_at) "
            f"OR EXISTS (SELECT 1 FROM client_voice_calls v WHERE v.client_id = $1 AND v.dialed_at IS NOT NULL "
            f"AND {phone_d('v.phone')} = {phone_d('c.phone')} AND v.dialed_at < ar.created_at))")
        self_booked = (f"(CASE WHEN bk.id IS NOT NULL THEN bk.session_id IS NOT NULL "
                       f"ELSE NOT {touched_before} END)")
        in_scope = (f"({_NOT_ACQUISITION.format(col='c.lead_source', tags='c.tags')} OR EXISTS ("
                    f"SELECT 1 FROM reactivation_enrollments re WHERE re.contact_id = c.id AND re.first_touch_at IS NOT NULL))")
        # An ad-acquired lead (not a reactivated past patient): the only bookings
        # the ad spend can be charged for (Dylan, 2026-12-09).
        ad_lead = _NOT_ACQUISITION.format(col='c.lead_source', tags='c.tags')
        appt_rows = await conn.fetch(
            f"""SELECT {self_booked} AS self,
                       {ad_lead} AS ad_lead,
                       count(*) FILTER (WHERE ar.status != 'canceled') AS booked,
                       count(*) FILTER (WHERE ar.status = 'canceled') AS canceled,
                       count(*) FILTER (WHERE ar.status != 'canceled' AND ar.appointment_at > now()) AS upcoming,
                       count(*) FILTER (WHERE ar.outcome_show = 'show') AS shows,
                       count(*) FILTER (WHERE ar.outcome_show = 'no_show') AS no_shows,
                       count(*) FILTER (WHERE ar.status != 'canceled' AND ar.appointment_at <= now()
                                        AND ar.outcome_show IS NULL) AS awaiting_show,
                       count(*) FILTER (WHERE ar.outcome_close = 'closed') AS closed,
                       count(*) FILTER (WHERE ar.outcome_close = 'not_closed') AS not_closed
                FROM appointment_reminders ar
                JOIN contacts c ON c.id = ar.contact_id
                LEFT JOIN LATERAL (SELECT b.id, b.session_id FROM bookings b WHERE b.appointment_id = ar.id
                                   ORDER BY b.id LIMIT 1) bk ON true
                WHERE c.client_id = $1 AND NOT c.is_client_anchor AND {_not_test('c.phone')} AND {in_scope}
                  AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.appointment_id = ar.id AND b.excluded)
                  {since('ar.created_at')}
                GROUP BY 1, 2""", client_id)

        # Funnel visits that came from the ads (fbclid or a Facebook /
        # Instagram referrer, flagged by the page's beacon). Visits from texts,
        # Google or typing the address don't belong in the ads journey.
        # Booking page visits that came through the funnel (its buttons tag
        # utm_source=paid_ad) or straight from an ad link (utm_content=meta);
        # visits from texted links belong to texts & calls.
        booking_views_ads = await conn.fetchval(
            f"SELECT count(DISTINCT session_id) FROM booking_events WHERE client_id = $1 AND step = 'view' "
            f"AND (utm_source = 'paid_ad' OR utm_content = 'meta') {since('created_at')}", client_id)
        site_views_meta = await conn.fetchval(
            f"SELECT count(*) FROM content_view_events WHERE source = 'client_website' AND event_type = 'view' "
            f"AND from_meta AND content_key = ANY($1::text[]) {since('occurred_at')}", site_ids) if site_ids else 0

        # ---- Texts & calls: everyone the agents worked in this period, one
        # row per person (phone). Ad leads who didn't book themselves, plus
        # past patients the reactivation campaigns reached.
        o = await conn.fetchrow(
            f"""WITH ad AS (
                  SELECT c.id, {phone_d('c.phone')} AS d FROM contacts c
                  WHERE c.client_id = $1 AND NOT c.is_client_anchor AND {_not_test('c.phone')}
                    AND {_NOT_ACQUISITION.format(col='c.lead_source', tags='c.tags')} {since('c.created_at')}
                    AND NOT EXISTS (SELECT 1 FROM appointment_reminders ar2 JOIN bookings b2 ON b2.appointment_id = ar2.id
                                    WHERE ar2.contact_id = c.id AND ar2.status != 'canceled' AND b2.session_id IS NOT NULL)),
                rx AS (
                  SELECT c.id, {phone_d('c.phone')} AS d FROM reactivation_enrollments re
                  JOIN reactivation_campaigns rc ON rc.id = re.campaign_id
                  JOIN contacts c ON c.id = re.contact_id
                  WHERE rc.client_id = $1 AND re.first_touch_at IS NOT NULL AND {_not_test('c.phone')}
                    {since('re.first_touch_at')}),
                p AS (
                  SELECT d, bool_or(src = 'ad') AS is_ad, bool_or(src = 'rx') AS is_rx, array_agg(id) AS ids
                  FROM (SELECT id, d, 'ad' AS src FROM ad UNION ALL SELECT id, d, 'rx' FROM rx) x
                  WHERE length(d) = 10 GROUP BY d),
                z AS (
                  SELECT p.*,
                    EXISTS (SELECT 1 FROM client_sms_messages m WHERE m.client_id = $1 AND m.direction = 'outbound'
                            AND {phone_d('m.to_number')} = p.d {since('m.created_at')}) AS texted_out,
                    EXISTS (SELECT 1 FROM client_voice_calls v WHERE v.client_id = $1 AND v.dialed_at IS NOT NULL
                            AND {phone_d('v.phone')} = p.d {since('v.dialed_at')}) AS called_out,
                    EXISTS (SELECT 1 FROM client_sms_messages m WHERE m.client_id = $1 AND m.direction = 'inbound'
                            AND {phone_d('m.from_number')} = p.d {since('m.created_at')}) AS texted_back,
                    EXISTS (SELECT 1 FROM client_voice_calls v WHERE v.client_id = $1
                            AND v.outcome IN ('answered', 'booked', 'not_interested')
                            AND {phone_d('v.phone')} = p.d {since('v.dialed_at')}) AS picked_up,
                    -- A booking link went out: the agents' one-tap pay link holds a booking
                    -- with no browser session (booking_conversion.ai_book), or a text carried
                    -- a booking link (pay link, booking page, funnel booking button, Calendly).
                    (EXISTS (SELECT 1 FROM bookings b WHERE b.client_id = $1 AND b.session_id IS NULL
                             AND NOT b.excluded AND {phone_d('b.phone')} = p.d {since('b.created_at')})
                     OR EXISTS (SELECT 1 FROM client_sms_messages m WHERE m.client_id = $1 AND m.direction = 'outbound'
                             AND {phone_d('m.to_number')} = p.d AND m.body ~* '{_BOOKING_LINK_RE}'
                             {since('m.created_at')})) AS pay_link,
                    EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = ANY(p.ids)
                            AND ar.status != 'canceled' {since('ar.created_at')}
                            AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.appointment_id = ar.id
                                            AND (b.excluded OR b.session_id IS NOT NULL))) AS booked
                  FROM p)
                SELECT count(*) AS total,
                       count(*) FILTER (WHERE is_ad) AS ad_leads,
                       count(*) FILTER (WHERE is_rx AND NOT is_ad) AS past_patients,
                       count(*) FILTER (WHERE texted_out OR called_out OR is_rx) AS reached_out,
                       count(*) FILTER (WHERE texted_out OR is_rx) AS by_text_out,
                       count(*) FILTER (WHERE called_out) AS by_call_out,
                       count(*) FILTER (WHERE texted_back OR picked_up) AS responded,
                       count(*) FILTER (WHERE texted_back) AS by_text,
                       count(*) FILTER (WHERE picked_up) AS by_call,
                       count(*) FILTER (WHERE pay_link OR booked) AS pay_links,
                       count(*) FILTER (WHERE booked AND NOT pay_link) AS booked_in_chat,
                       count(*) FILTER (WHERE booked) AS booked
                FROM z""", client_id)

    # ---- Meta
    spend = impressions = link_clicks = meta_form_leads = meta_lpv = 0
    for r in ad_rows:
        raw = r["raw"]
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                raw = {}
        raw = raw or {}
        spend += float(r["spend"] or 0)
        impressions += int(r["impressions"] or 0)
        link_clicks += int(float(raw.get("inline_link_clicks") or r["clicks"] or 0))
        acts = {a.get("action_type"): int(float(a.get("value", 0))) for a in (raw.get("actions") or [])}
        meta_form_leads += acts.get("onsite_conversion.lead_grouped", 0) or acts.get("leadgen.other", 0)
        meta_lpv += acts.get("landing_page_view", 0)
    meta_connected = (bool(cfg and cfg["meta_ad_account_id"]) and last_sync is not None) or prelaunch
    meta_leads_total = sum(int(r["leads"] or 0) for r in ad_rows)

    empty = {"booked": 0, "canceled": 0, "upcoming": 0, "shows": 0, "no_shows": 0,
             "awaiting_show": 0, "closed": 0, "not_closed": 0}
    appts = {True: dict(empty), False: dict(empty)}
    ad_appts = dict(empty)   # bookings by ad-acquired leads, however they booked
    for r in appt_rows:
        for k in empty:
            appts[bool(r["self"])][k] += int(r[k] or 0)
            if r["ad_lead"]:
                ad_appts[k] += int(r[k] or 0)
    a_all = {k: appts[True][k] + appts[False][k] for k in empty}

    def chain(stages: list[dict]) -> list[dict]:
        top = next((s["value"] for s in stages if s.get("available", True) and s["value"]), 0)
        prev = None
        for s in stages:
            s.setdefault("available", True)
            if s["available"] and prev is not None and prev["available"] and s.get("rate") is None \
                    and s["key"] != "impressions" and s.get("rate_auto", True):
                s["rate"] = _pct(s["value"], prev["value"])
            if "drop_off" not in s and s["available"] and prev is not None and prev["available"] and prev["value"]:
                s["drop_off"] = max(prev["value"] - s["value"], 0)
            s["pct_of_top"] = _pct(s["value"], top) if s["available"] else None
            s.pop("rate_auto", None)
            prev = s
        return stages

    def step(key: str, label: str, value: int, base: int, tkey: str | None = None, **extra) -> dict:
        rate = extra.pop("rate") if "rate" in extra else _pct(value, base)
        if rate is not None and rate > 100 and key != "link_clicks":
            rate = None   # more here than at the step before: different sources, no honest rate
            extra["rate_auto"] = False
        tkey = tkey or key
        return {"key": key, "tkey": tkey, "label": label, "value": value, "rate": rate,
                "status": _status(rate, tkey, base or 0), **extra}

    # ---- 1. Ads: everything the ad does on its own, up to the patient
    # booking themselves (Dylan, 2026-12-02).
    has_page = bool(site_ids or lp_slugs)
    form_ads = bool(leads["form"] or meta_form_leads or (meta_connected and impressions and not meta_lpv)
                    or (prelaunch and not has_page))
    ads = [{"key": "impressions", "label": "Ad impressions", "source": "meta", "value": impressions,
            "available": meta_connected, "rate": None, "status": None}]
    ctr = _pct(link_clicks, impressions)
    ads.append(step("link_clicks", "Clicks (form opened)" if form_ads else "Link clicks", link_clicks, impressions,
                    rate=ctr, rate_basis="click-through rate", source="meta", available=meta_connected))
    prev_val = link_clicks
    if form_ads:
        lr = _pct(leads["form"], link_clicks) if meta_connected else None
        ads.append(step("leads", "Lead form submitted", leads["form"], link_clicks, "leads_form", rate=lr,
                        source="funnel",
                        note=f"Meta reports {meta_form_leads}" if meta_connected and meta_form_leads != leads["form"] else None))
        prev_val = leads["form"]
    fv = site_views_meta if site_ids else lp_views
    if has_page or prelaunch:
        ads.append(step("funnel_visits", "Funnel page visits", fv, prev_val,
                        "funnel_from_form" if form_ads else "funnel_visits", source="funnel",
                        available=has_page or prelaunch,
                        note=(f"From the ad (Facebook / Instagram) only; {site_views} visits in total"
                              if site_ids and site_views != fv else None)))
        prev_val = fv
    if booking_on:
        bv = booking_views_ads
        ads.append(step("booking_views", "Booking page visits", bv, prev_val, source="booking",
                        note=(f"Through the funnel only; {steps.get('view', 0)} visits in total"
                              if steps.get("view", 0) != bv else None)))
        prev_val = bv
    a_self = appts[True]
    ads.append(step("booked", "Booked the visit themselves", a_self["booked"], prev_val, "booked_self",
                    source="booking",
                    note=f"{a_self['canceled']} canceled (not counted)" if a_self["canceled"] else None))

    # ---- 2. Texts & calls: leads the agents had to work (ad leads who
    # didn't book themselves) plus past patients from reactivation.
    def joined(*parts) -> str | None:
        return " · ".join(x for x in parts if x) or None

    outreach = [
        {"key": "outreach_leads", "label": "Leads to follow up", "source": "funnel", "value": o["total"],
         "rate": None, "status": None,
         "note": joined(f"{o['ad_leads']} ad leads who didn't book themselves" if o["ad_leads"] else "",
                        f"{o['past_patients']} past patients (database reactivation)" if o["past_patients"] else "")},
        step("reached_out", "Texted or called", o["reached_out"], o["total"], source="funnel",
             note=joined(f"{o['by_text_out']} texted" if o["by_text_out"] else "",
                         f"{o['by_call_out']} called" if o["by_call_out"] else "")),
        step("replied", "Replied or picked up", o["responded"], o["reached_out"], "responded", source="funnel",
             note=joined(f"{o['by_text']} texted back" if o["by_text"] else "",
                         f"{o['by_call']} picked up a call" if o["by_call"] else "")),
    ]
    # Every clinic, paid or free visit (Dylan, 2026-12-02). A free visit the
    # agent books straight in the chat needs no link: those people count as
    # past this step too (noted), so the journey never reads "0 links, 11 booked".
    outreach.append(step("booking_link", "Booking link sent", o["pay_links"], o["responded"], source="booking",
                         note=(f"Includes {o['booked_in_chat']} booked straight in the chat (no link needed)"
                               if o["booked_in_chat"] else None)))
    outreach.append(step("booked", "Booked a visit", o["booked"], o["pay_links"], "booked_link", source="booking"))

    # ---- 3. After the visit is booked: every booking, from both tabs.
    decided_show = a_all["shows"] + a_all["no_shows"]
    decided_close = a_all["closed"] + a_all["not_closed"]
    show_rate = _pct(a_all["shows"], decided_show)
    close_rate = _pct(a_all["closed"], decided_close)
    awaiting_close = max(a_all["shows"] - decided_close, 0)
    outcomes = [
        {"key": "booked", "label": "Visits booked", "source": "booking", "value": a_all["booked"],
         "rate": None, "status": None,
         "note": joined(f"{appts[True]['booked']} from ads" if appts[True]["booked"] else "",
                        f"{appts[False]['booked']} from texts & calls" if appts[False]["booked"] else "",
                        f"{a_all['upcoming']} upcoming" if a_all["upcoming"] else "",
                        f"{a_all['canceled']} canceled (not counted)" if a_all["canceled"] else "")},
        {"key": "showed", "label": "Showed up", "source": "outcomes", "value": a_all["shows"],
         "rate": show_rate, "rate_basis": "of visits with an outcome", "drop_off": a_all["no_shows"],
         "status": _status(show_rate, "showed", decided_show, MIN_BASE_OUTCOME),
         "note": f"{a_all['awaiting_show']} past visit(s) still need show/no-show marked" if a_all["awaiting_show"] else None},
        {"key": "patient", "label": "Became a patient", "source": "outcomes", "value": a_all["closed"],
         "rate": close_rate, "rate_basis": "of shows with an outcome", "drop_off": a_all["not_closed"],
         "status": _status(close_rate, "patient", decided_close, MIN_BASE_OUTCOME),
         "note": f"{awaiting_close} show(s) still need an outcome" if awaiting_close else None},
    ]

    paths = [
        {"key": "ads", "label": "Ads", "stages": chain(ads), "leads": leads["total"], "booked": a_self["booked"]},
        {"key": "outreach", "label": "Texts & calls", "stages": chain(outreach), "leads": o["total"],
         "booked": o["booked"]},
        # Its own box under the two tabs (portal) / its own section (reports).
        {"key": "outcomes", "label": "After the visit is booked", "box": True, "stages": chain(outcomes),
         "booked": a_all["booked"], "shows": a_all["shows"], "patients": a_all["closed"]},
    ]

    # ---- Totals + cost KPIs. Bookings, shows and new patients include the
    # texts & calls bookings (reactivation is part of the service); leads are ad leads.
    booked, shows, patients = a_all["booked"], a_all["shows"], a_all["closed"]
    all_leads = leads["total"]

    def cost(n):
        return round(spend / n, 2) if meta_connected and n else None

    kpis = {
        "spend": round(spend, 2) if meta_connected else None,
        "impressions": impressions if meta_connected else None,
        "link_clicks": link_clicks if meta_connected else None,
        "cpm": round(spend / impressions * 1000, 2) if meta_connected and impressions else None,
        "ctr": _pct(link_clicks, impressions) if meta_connected else None,
        "cpc": cost(link_clicks),
        "leads": all_leads,
        "meta_reported_leads": meta_leads_total if meta_connected else None,
        "cost_per_lead": cost(all_leads),
        "booked": booked,
        "booked_self": appts[True]["booked"],
        "booked_outreach": appts[False]["booked"],
        # Ad cost is charged only to bookings by ad-acquired leads. Reactivation
        # bookings (past patients) are in "booked" but never in the cost KPIs.
        "booked_ads": ad_appts["booked"],
        "booked_reactivation": booked - ad_appts["booked"],
        "cost_per_booking": cost(ad_appts["booked"]),
        "shows": shows,
        "cost_per_show": cost(ad_appts["shows"]),
        "patients": patients,
        "cost_per_patient": cost(ad_appts["closed"]),
        "prepaid_revenue": round(pay["cents"] / 100, 2) if paid_offer else None,
        "prepaid_count": pay["paid"] if paid_offer else None,
        "lead_to_booking": _pct(ad_appts["booked"], all_leads),
        "outreach_people": o["total"],
        "outreach_responded": o["responded"],
    }

    # Attach each step's target, then find the biggest leak: the step furthest
    # below its target that has enough data behind it.
    worst = None
    for p in paths:
        for s in p["stages"]:
            tkey = s.pop("tkey", None) or s["key"]
            if tkey in TARGETS:
                s["target"] = {"good": TARGETS[tkey][0], "ok": TARGETS[tkey][1]}
            if s.get("status") in ("poor", "ok") and s.get("target") and s.get("rate") is not None:
                good = s["target"]["good"]
                gap = (good - s["rate"]) / good
                if worst is None or gap > worst["gap"]:
                    worst = {"path": p["key"], "stage": s["key"], "label": s["label"], "rate": s["rate"],
                             "target": good, "gap": round(gap, 3)}

    return {
        "period": period,
        "launched": not prelaunch,
        "launched_at": launched_at.isoformat() if launched_at else None,
        "counting_from": None if prelaunch else start_iso,
        "meta": {"connected": meta_connected, "account_set": bool(cfg and cfg["meta_ad_account_id"]),
                 "last_sync": last_sync.isoformat() if last_sync else None,
                 "landing_page_views": meta_lpv if meta_connected else None},
        "booking_enabled": booking_on,
        "paid_offer": paid_offer,
        "paths": paths,
        "kpis": kpis,
        "biggest_leak": worst,
        "targets": {k: {"good": v[0], "ok": v[1]} for k, v in TARGETS.items()},
    }
