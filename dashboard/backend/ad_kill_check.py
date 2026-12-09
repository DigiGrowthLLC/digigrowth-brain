"""Daily ad kill check (Dylan, 2026-12-09). READ-ONLY by itself: it reads per-ad spend/leads from Meta
and bookings from the OS, applies the kill rules, and puts a To-Do on Dylan's list. It never pauses
anything. A pause is a live change, so it only happens through `pause_ad` below, called from
POST /api/clients/{id}/ad-review/pause after Dylan says so.

Rules (see docs/systems.md "Ad kill check"). T = the client's target cost per lead.
  Too early  : under 5 days live, or spend under 2T. No verdict.
  Protected  : at least 1 booking and cost per booking at or under the client's booking target. Never killed.
  Kill 1     : spend >= 2T and zero leads.
  Kill 2     : spend >= 2T and cost per lead > 2T.
  Kill 3     : >= 3,000 impressions and (link CTR < 0.5% or, for video, hook rate < 20%).
  Kill 4     : >= 10 leads older than 7 days (they have had time to book) and zero bookings.
Booking rate: bookings / leads per ad, shown on the To-Do; only leads older than 7 days count toward it.
  Ceiling    : spend >= 3T and cost per lead above 2T.
Stop condition: the check does nothing after STOP_DATE (30-day test window from 2026-12-09).
"""
import os
from datetime import date, datetime, timezone

import httpx
from zoneinfo import ZoneInfo

from db import get_pool

GRAPH = "https://graph.facebook.com/v21.0"
STOP_DATE = date(2027, 1, 8)


def _today() -> date:
    return datetime.now(ZoneInfo("America/New_York")).date()

# client_id -> targets. cpb = break-even cost per booked visit for the guarantee: $900/month / 10 visits = $90
# (Dylan, 2026-12-09). Lead target stays $15 until the real lead-to-booking rate is known.
CLIENTS = {
    6: {"name": "Boulder Body Solutions", "cpl": 15.0, "cpb": 90.0},
    5: {"name": "Pinnacle Physical Therapy", "cpl": 15.0, "cpb": 90.0},
}

MIN_DAYS_LIVE = 5
MIN_IMPRESSIONS_FOR_HOOK = 3000
MIN_CTR = 0.5      # percent, link clicks / impressions
MIN_HOOK_RATE = 20.0  # percent, 3-second views / impressions (video only)
BOOKING_LAG_DAYS = 7  # a lead younger than this may still book


def cpb_target(cfg: dict) -> float:
    return cfg.get("cpb") or cfg["cpl"] * 3


def judge(ad: dict, cfg: dict) -> dict:
    """ad: spend, impressions, link_clicks, leads, booked, days_live, video_views_3s (None for statics).
    Returns {"verdict": kill|watch|keep|too_early|protected, "reasons": [...]}."""
    t = cfg["cpl"]
    spend, imps, leads, booked = ad["spend"], ad["impressions"], ad["leads"], ad.get("booked", 0)
    cpl = spend / leads if leads else None
    cpb = spend / booked if booked else None

    if ad["days_live"] < MIN_DAYS_LIVE:
        return {"verdict": "too_early", "reasons": [f"live {ad['days_live']} of {MIN_DAYS_LIVE} days"]}
    if booked and cpb <= cpb_target(cfg):
        return {"verdict": "protected", "reasons": [f"{booked} booked at ${cpb:.0f} each, under the ${cpb_target(cfg):.0f} target"]}

    reasons = []
    if spend >= 2 * t and leads == 0:
        reasons.append(f"spent ${spend:.0f} (2x target) with no leads")
    if spend >= 2 * t and cpl and cpl > 2 * t:
        reasons.append(f"cost per lead ${cpl:.0f} is over 2x the ${t:.0f} target")
    if imps >= MIN_IMPRESSIONS_FOR_HOOK:
        ctr = ad["link_clicks"] / imps * 100
        if ctr < MIN_CTR:
            reasons.append(f"link CTR {ctr:.2f}% is under {MIN_CTR}%")
        if ad.get("video_views_3s") is not None:
            hook = ad["video_views_3s"] / imps * 100
            if hook < MIN_HOOK_RATE:
                reasons.append(f"hook rate {hook:.0f}% is under {MIN_HOOK_RATE:.0f}%")
    mature = ad.get("mature_leads", 0)
    if mature >= 10 and booked == 0:
        reasons.append(f"{mature} leads older than {BOOKING_LAG_DAYS} days and no bookings")
    if spend >= 3 * t and cpl and cpl > 2 * t and not reasons:
        reasons.append(f"spent ${spend:.0f} (3x target) and cost per lead ${cpl:.0f} is still over 2x the ${t:.0f} target")
    if reasons:
        return {"verdict": "kill", "reasons": reasons}

    if spend < 2 * t and not (imps >= MIN_IMPRESSIONS_FOR_HOOK):
        return {"verdict": "too_early", "reasons": [f"spent ${spend:.0f} of the ${2 * t:.0f} needed to judge"]}
    if leads == 0:
        return {"verdict": "watch", "reasons": [f"no leads yet after {imps} impressions and ${spend:.0f}"]}
    if cpl and cpl > t:
        return {"verdict": "watch", "reasons": [f"cost per lead ${cpl:.0f} is over the ${t:.0f} target"]}
    return {"verdict": "keep", "reasons": []}


def booking_rate(ad: dict) -> float | None:
    """Share of leads that booked, over leads old enough to have had the chance. None until there are 3."""
    m = ad.get("mature_leads", 0)
    return round(ad.get("mature_booked", 0) / m * 100) if m >= 3 else None


def _token() -> str:
    t = os.environ.get("META_SYSTEM_USER_TOKEN")
    if not t:
        raise RuntimeError("META_SYSTEM_USER_TOKEN isn't set")
    return t


async def _account_id(client_id: int) -> str | None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        v = await conn.fetchval("SELECT meta_ad_account_id FROM client_marketing_config WHERE client_id = $1", client_id)
    return (v or "").strip().removeprefix("act_") or None


def _auth() -> dict:
    # Header, not ?access_token=, so a failed request's URL never carries the token into logs.
    return {"Authorization": f"Bearer {_token()}"}


async def _paged(http: httpx.AsyncClient, url: str, params: dict) -> list[dict]:
    out, nxt = [], None
    for _ in range(20):
        r = await (http.get(nxt, headers=_auth(), timeout=40) if nxt else http.get(url, params=params, headers=_auth(), timeout=40))
        r.raise_for_status()
        j = r.json()
        out += j.get("data", [])
        nxt = (j.get("paging") or {}).get("next")
        if not nxt:
            break
    return out


async def _meta_ads(http: httpx.AsyncClient, account: str) -> list[dict]:
    """Active ads with lifetime insights."""
    ads = await _paged(http, f"{GRAPH}/act_{account}/ads", {
        "limit": 200, "fields": "id,name,effective_status,created_time,creative{video_id}",
        "filtering": '[{"field":"effective_status","operator":"IN","value":["ACTIVE"]}]'})
    active = {a["id"]: a for a in ads}
    if not active:
        return []
    rows = await _paged(http, f"{GRAPH}/act_{account}/insights", {
        "level": "ad", "date_preset": "maximum", "limit": 500,
        "fields": "ad_id,ad_name,spend,impressions,inline_link_clicks,actions,date_start"})
    from meta_ads import _extract_lead_count
    out = []
    today = _today()
    for row in rows:
        if row["ad_id"] not in active:
            continue
        acts = {a["action_type"]: int(float(a["value"])) for a in row.get("actions", [])}
        out.append({
            "ad_id": row["ad_id"], "ad_name": row.get("ad_name"),
            "spend": float(row.get("spend", 0)), "impressions": int(row.get("impressions", 0)),
            "link_clicks": int(row.get("inline_link_clicks", 0)),
            "leads": _extract_lead_count(row.get("actions")),
            "video_views_3s": acts.get("video_view", 0) if (active[row["ad_id"]].get("creative") or {}).get("video_id") else None,
            "days_live": (today - date.fromisoformat(max(row["date_start"], active[row["ad_id"]]["created_time"][:10]))).days + 1,
        })
    return out


async def review_client(client_id: int) -> dict:
    cfg = CLIENTS[client_id]
    account = await _account_id(client_id)
    if not account:
        return {"client_id": client_id, "error": "no meta_ad_account_id", "ads": []}
    from routers.capi import ads_by_booking
    by_ad = {a["ad_id"]: a for a in (await ads_by_booking(client_id))["ads"]}
    async with httpx.AsyncClient() as http:
        ads = await _meta_ads(http, account)
    for a in ads:
        b = by_ad.get(a["ad_id"], {})
        a["booked"] = b.get("booked", 0)
        a["mature_leads"] = b.get("mature_leads", 0)
        a["mature_booked"] = b.get("mature_booked", 0)
        a["booking_rate"] = booking_rate(a)
        a.update(judge(a, cfg))
    order = {"kill": 0, "watch": 1, "protected": 2, "keep": 3, "too_early": 4}
    ads.sort(key=lambda a: order[a["verdict"]])
    return {"client_id": client_id, "client": cfg["name"], "target_cpl": cfg["cpl"],
            "target_cpb": cpb_target(cfg), "ads": ads}


async def pause_ad(client_id: int, ad_id: str) -> dict:
    """The ONLY write. Called after Dylan approves. Confirms the ad belongs to this client's account first."""
    account = await _account_id(client_id)
    if not account:
        raise ValueError("client has no Meta ad account")
    async with httpx.AsyncClient() as http:
        r = await http.get(f"{GRAPH}/{ad_id}", params={"fields": "account_id,name"}, headers=_auth(), timeout=30)
        r.raise_for_status()
        if str(r.json().get("account_id")) != account:
            raise ValueError("that ad is not in this client's ad account")
        p = await http.post(f"{GRAPH}/{ad_id}", data={"status": "PAUSED"}, headers=_auth(), timeout=30)
        p.raise_for_status()
    return {"ad_id": ad_id, "name": r.json().get("name"), "status": "PAUSED"}


async def run_daily() -> None:
    if _today() > STOP_DATE:
        return
    pool = await get_pool()
    for client_id, cfg in CLIENTS.items():
        try:
            res = await review_client(client_id)
        except Exception as e:  # one client's failure must not block the other
            print(f"[ad_kill_check] client={client_id} failed: {type(e).__name__} {getattr(getattr(e, 'response', None), 'status_code', '')}")
            continue
        kills = [a for a in res["ads"] if a["verdict"] == "kill"]
        prefix = f"Ad check: {cfg['name']}"
        async with pool.acquire() as conn:
            await conn.execute("UPDATE todos SET done = TRUE WHERE NOT done AND text LIKE $1", prefix + "%")
            if not kills:
                continue
            def rate(a):
                r = a.get("booking_rate")
                return "booking rate n/a yet" if r is None else f"{r}% of leads booked ({a['mature_booked']}/{a['mature_leads']})"
            lines = [f"- {a['ad_name']} (id {a['ad_id']}): " + "; ".join(a["reasons"]) + f" [{rate(a)}]" for a in kills]
            await conn.execute(
                "INSERT INTO todos (text, description, due_date) VALUES ($1, $2, $3)",
                f"{prefix}: {len(kills)} ad(s) to pause",
                "Kill rules hit. Nothing was paused. Tell Claude \"pause <ad name>\" or pause in Ads Manager:\n" + "\n".join(lines),
                _today())
