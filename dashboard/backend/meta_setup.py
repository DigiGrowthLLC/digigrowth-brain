"""Meta setup through the Graph API (setup autopilot, 2026-12-03).

Everything the Marketing Setup's Meta steps used to need clicks for, done with
DigiGrowth's system user (META_SYSTEM_USER_TOKEN, "DigiGrowth OS Integration",
ADMIN on the DigiGrowth business 695946576605909 with business_management +
ads_management + pages_manage_posts + instagram_content_publish):

- find_shared_assets(): the client's Page + ad account among the assets
  clients have shared with DigiGrowth as a partner (client_pages /
  client_ad_accounts), matched by name / website domain.
- request_page_access() / request_ad_account_access(): when the client
  hasn't shared yet but we know the ID, DigiGrowth asks for access itself
  (the client gets one Approve notification in their Business Settings).
- assign_assets(): puts the Page + ad account on the system user (and the
  Page on Dylan's own business user, for organic posting). Without the Page on
  the system user the DM agent and Page reads fail even when the partner share
  looks fine (Pinnacle, 2026-11-25).
- ensure_pixel(): the ad account's pixel, created when it has none.
- campaign_summary() / campaign_ready() / publish_campaign(): what the launch
  review shows about the uploaded campaign, whether Meta approved the ads, and
  switching it live once launch is approved.

Every function raises MetaSetupError with a readable reason; nothing here
retries on its own (the autopilot runs again in 15 minutes).
"""
from __future__ import annotations

import json
import os
import re

import httpx

GRAPH = "https://graph.facebook.com/v21.0"
BUSINESS_ID = os.environ.get("META_BUSINESS_ID", "695946576605909")
DYLAN_BUSINESS_EMAIL = "dylanrg@digigrowthllc.com"

PAGE_TASKS = ["MANAGE", "CREATE_CONTENT", "MODERATE", "MESSAGING", "ADVERTISE", "ANALYZE"]
AD_ACCOUNT_TASKS = ["MANAGE", "ADVERTISE", "ANALYZE"]
DYLAN_PAGE_TASKS = ["CREATE_CONTENT", "MODERATE", "MESSAGING", "ANALYZE", "ADVERTISE"]


class MetaSetupError(RuntimeError):
    pass


def _token() -> str:
    t = os.environ.get("META_SYSTEM_USER_TOKEN")
    if not t:
        raise MetaSetupError("META_SYSTEM_USER_TOKEN isn't set on the server")
    return t


async def _call(http: httpx.AsyncClient, method: str, path: str, **params) -> dict:
    params = {k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in params.items() if v is not None}
    params["access_token"] = params.get("access_token") or _token()
    if method == "GET":
        r = await http.get(f"{GRAPH}/{path}", params=params, timeout=30)
    else:
        r = await http.request(method, f"{GRAPH}/{path}", data=params, timeout=30)
    data = r.json() if r.content else {}
    if r.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
        err = (data or {}).get("error") or {}
        raise MetaSetupError(err.get("error_user_msg") or err.get("message") or f"HTTP {r.status_code}")
    return data


async def _all(http: httpx.AsyncClient, path: str, **params) -> list[dict]:
    out, after = [], None
    for _ in range(10):
        data = await _call(http, "GET", path, limit=100, after=after, **params)
        out += data.get("data") or []
        after = ((data.get("paging") or {}).get("cursors") or {}).get("after")
        if not after or not (data.get("paging") or {}).get("next"):
            break
    return out


def act(account: str | None) -> str:
    a = (account or "").strip().removeprefix("act_")
    return f"act_{a}" if a else ""


# ---------------------------------------------------------------- matching

_STOP = {"the", "and", "of", "llc", "inc", "pllc", "pc", "co", "physical", "therapy", "pt", "clinic",
         "ad", "account", "page", "wellness", "center", "centre", "rehab", "rehabilitation", "sports"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 1}


def _score(client_name: str, domain: str, candidate_name: str, candidate_site: str = "") -> float:
    """0..1: how sure we are this Page/ad account is this client's."""
    if domain and candidate_site and domain in candidate_site.lower():
        return 1.0
    cw, kw = _words(client_name), _words(candidate_name)
    if not cw or not kw:
        return 0.0
    norm = lambda t: " ".join(re.findall(r"[a-z0-9]+", (t or "").lower()))
    if norm(client_name) and norm(client_name) in norm(candidate_name):
        return 1.0  # "Advantage Therapy" in "Advantage Therapy Ad account"
    strong = (cw - _STOP) or cw
    hit = len(strong & kw) / len(strong)
    # The candidate's own distinctive words that aren't in the client's name
    # ("Evolve Sports Medicine" vs "Evolve Physical Therapy": "medicine")
    # mean a different business with a shared word: never a confident match.
    extra = (kw - _STOP) - cw
    if extra and len(strong & kw) < 2:
        return hit * 0.5
    return hit


def domain_of(url: str | None) -> str:
    u = (url or "").lower().strip()
    u = re.sub(r"^https?://", "", u).split("/")[0].split("?")[0]
    return u.removeprefix("www.")


async def find_shared_assets(client_name: str, website: str | None) -> dict:
    """{page: {id,name,score}|None, ad_account: {...}|None, instagram_id} for the
    best name/domain match among the assets shared with DigiGrowth. A match
    under 0.6 is left out (two clinics with similar names must never get
    crossed): the autopilot then flags it for Dylan instead."""
    domain = domain_of(website)
    async with httpx.AsyncClient() as http:
        pages = await _all(http, f"{BUSINESS_ID}/client_pages", fields="id,name,website,instagram_business_account")
        accounts = await _all(http, f"{BUSINESS_ID}/client_ad_accounts", fields="id,name,account_status,currency")
    best_page = max(
        ({"id": p["id"], "name": p.get("name"), "score": _score(client_name, domain, p.get("name") or "", p.get("website") or ""),
          "instagram_id": (p.get("instagram_business_account") or {}).get("id")} for p in pages),
        key=lambda x: x["score"], default=None)
    best_acct = max(
        ({"id": a["id"], "name": a.get("name"), "score": _score(client_name, domain, a.get("name") or ""),
          "status": a.get("account_status")} for a in accounts),
        key=lambda x: x["score"], default=None)
    if best_page and best_page["score"] < 0.6:
        best_page = None
    if best_acct and best_acct["score"] < 0.6:
        best_acct = None
    return {"page": best_page, "ad_account": best_acct}


async def page_id_from_website(website: str | None) -> str | None:
    """The clinic's Facebook Page ID from the Facebook link on their website."""
    if not website:
        return None
    async with httpx.AsyncClient(follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as http:
        try:
            html = (await http.get(website, timeout=20)).text
        except Exception:
            return None
        handles = re.findall(r"facebook\.com/(?:pg/)?([A-Za-z0-9.\-_]{3,})/?[\"'?]", html)
        handles = [h for h in handles if h.lower() not in {"sharer", "sharer.php", "share", "plugins", "tr", "dialog", "groups"}]
        for h in dict.fromkeys(handles):
            if h.isdigit():
                return h
            try:
                data = await _call(http, "GET", h, fields="id")
                if data.get("id"):
                    return data["id"]
            except MetaSetupError:
                pass
            try:  # logged-out page HTML still carries the numeric id
                page_html = (await http.get(f"https://www.facebook.com/{h}", timeout=20)).text
                m = re.search(r'"pageID":"(\d+)"|fb://page/\?id=(\d+)|"page_id":"(\d+)"', page_html)
                if m:
                    return next(g for g in m.groups() if g)
            except Exception:
                pass
    return None


async def request_page_access(page_id: str) -> str:
    async with httpx.AsyncClient() as http:
        try:
            await _call(http, "POST", f"{BUSINESS_ID}/client_pages", page_id=page_id, permitted_tasks=PAGE_TASKS)
        except MetaSetupError as e:
            if "already" in str(e).lower() or "pending" in str(e).lower():
                return "already requested"
            raise
    return "requested"


async def request_ad_account_access(account: str) -> str:
    async with httpx.AsyncClient() as http:
        try:
            await _call(http, "POST", f"{BUSINESS_ID}/client_ad_accounts", adaccount_id=act(account),
                        permitted_tasks=AD_ACCOUNT_TASKS)
        except MetaSetupError as e:
            if "already" in str(e).lower() or "pending" in str(e).lower():
                return "already requested"
            raise
    return "requested"


# ---------------------------------------------------------------- assignment

async def _system_user_id(http) -> str:
    return (await _call(http, "GET", "me", fields="id"))["id"]


async def _dylan_user_id(http) -> str | None:
    for u in await _all(http, f"{BUSINESS_ID}/business_users", fields="id,email,name"):
        if (u.get("email") or "").lower() == DYLAN_BUSINESS_EMAIL:
            return u["id"]
    return None


async def _assigned(http, asset: str) -> dict[str, list[str]]:
    rows = await _all(http, f"{asset}/assigned_users", business=BUSINESS_ID, fields="id,tasks")
    return {r["id"]: r.get("tasks") or [] for r in rows}


async def _assign(http, asset: str, user_id: str, tasks: list[str]) -> str:
    have = await _assigned(http, asset)
    if user_id in have and set(tasks) <= set(have[user_id]):
        return "already assigned"
    await _call(http, "POST", f"{asset}/assigned_users", user=user_id, tasks=tasks, business=BUSINESS_ID)
    return "assigned"


async def assign_assets(page_id: str | None, account: str | None, include_dylan: bool = True) -> dict:
    """Puts the Page and ad account on the system user (and the Page on Dylan,
    for organic posting). Returns {what: result or 'error: ...'}."""
    out: dict[str, str] = {}
    async with httpx.AsyncClient() as http:
        su = await _system_user_id(http)
        if page_id:
            try:
                out["page_system_user"] = await _assign(http, page_id, su, PAGE_TASKS)
            except MetaSetupError as e:
                out["page_system_user"] = f"error: {e}"
            if include_dylan:
                try:
                    me = await _dylan_user_id(http)
                    out["page_dylan"] = await _assign(http, page_id, me, DYLAN_PAGE_TASKS) if me else \
                        "error: Dylan's business user not found"
                except MetaSetupError as e:
                    out["page_dylan"] = f"error: {e}"
        if account:
            try:
                out["ad_account_system_user"] = await _assign(http, act(account), su, AD_ACCOUNT_TASKS)
            except MetaSetupError as e:
                out["ad_account_system_user"] = f"error: {e}"
    return out


async def page_check(page_id: str) -> dict:
    """Can we act on the Page? {ok, name, instagram_id, error}."""
    from client_dm_agent import _page_token
    try:
        token = await _page_token(page_id)
        async with httpx.AsyncClient() as http:
            p = await _call(http, "GET", page_id, fields="name,instagram_business_account,link", access_token=token)
        return {"ok": True, "name": p.get("name"), "link": p.get("link"),
                "instagram_id": (p.get("instagram_business_account") or {}).get("id")}
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}


async def ad_account_check(account: str) -> dict:
    async with httpx.AsyncClient() as http:
        try:
            a = await _call(http, "GET", act(account),
                            fields="name,account_status,currency,timezone_name,funding_source_details,disable_reason")
        except MetaSetupError as e:
            return {"ok": False, "error": str(e)[:300]}
    status = {1: "active", 2: "disabled", 3: "unsettled", 7: "pending review", 9: "in grace period",
              100: "pending closure", 101: "closed", 201: "any active", 202: "any closed"}.get(a.get("account_status"), "unknown")
    return {"ok": a.get("account_status") == 1, "name": a.get("name"), "status": status,
            "currency": a.get("currency"), "timezone": a.get("timezone_name"),
            "has_payment": bool(a.get("funding_source_details")),
            "payment": (a.get("funding_source_details") or {}).get("display_string")}


# ---------------------------------------------------------------- pixel

async def ensure_pixel(account: str, client_name: str) -> dict:
    """{id, name, created}: the ad account's pixel, made if it has none."""
    async with httpx.AsyncClient() as http:
        pixels = await _all(http, f"{act(account)}/adspixels", fields="id,name,last_fired_time")
        if pixels:
            fired = sorted(pixels, key=lambda p: p.get("last_fired_time") or "", reverse=True)
            return {"id": fired[0]["id"], "name": fired[0].get("name"), "created": False}
        made = await _call(http, "POST", f"{act(account)}/adspixels", name=f"{client_name} Pixel")
    return {"id": made["id"], "name": f"{client_name} Pixel", "created": True}


# ---------------------------------------------------------------- campaign

_ADSET_FIELDS = ("id,name,status,effective_status,daily_budget,lifetime_budget,bid_strategy,optimization_goal,"
                 "billing_event,start_time,end_time,targeting,promoted_object,destination_type,attribution_spec,bid_amount,"
                 "pacing_type,adset_schedule,dsa_beneficiary,dsa_payor,daily_min_spend_target,daily_spend_cap,"
                 "lifetime_min_spend_target,lifetime_spend_cap,frequency_control_specs")
_AD_FIELDS = ("id,name,status,effective_status,ad_review_feedback,"
              "creative{id,title,body,call_to_action_type,object_story_spec,asset_feed_spec,thumbnail_url,image_url,url_tags}")


def _money(cents) -> str | None:
    try:
        return f"${int(cents) / 100:,.2f}"
    except (TypeError, ValueError):
        return None


def _targeting_lines(t: dict) -> list[str]:
    lines = []
    geo = t.get("geo_locations") or {}
    for c in geo.get("custom_locations") or []:
        place = c.get("address_string") or c.get("name") or f"{c.get('latitude')},{c.get('longitude')}"
        lines.append(f"{c.get('radius')} {c.get('distance_unit', 'mile')} around {place}")
    for c in geo.get("cities") or []:
        lines.append(f"{c.get('name')}, {c.get('region')} (+{c.get('radius', 0)} {c.get('distance_unit', 'mile')})")
    for z in geo.get("zips") or []:
        lines.append(f"ZIP {z.get('name') or z.get('key')}")
    if geo.get("regions"):
        lines.append("Regions: " + ", ".join(r.get("name", "") for r in geo["regions"]))
    if geo.get("location_types"):
        lines.append("Who: " + ", ".join(geo["location_types"]))
    lines.append(f"Ages {t.get('age_min', 18)}-{t.get('age_max', 65)}{'+' if t.get('age_max', 65) >= 65 else ''}")
    g = t.get("genders")
    lines.append("Gender: " + ({1: "men", 2: "women"}.get(g[0], "all") if g and len(g) == 1 else "all"))
    if t.get("flexible_spec"):
        names = [i.get("name") for spec in t["flexible_spec"] for k, v in spec.items() if isinstance(v, list) for i in v]
        lines.append("Interests: " + ", ".join(n for n in names if n))
    else:
        lines.append("Interests: none (broad)")
    adv = t.get("targeting_automation") or {}
    if adv.get("advantage_audience") == 1:
        lines.append("Advantage+ audience: on")
    if t.get("publisher_platforms"):
        lines.append("Placements: " + ", ".join(t["publisher_platforms"]))
    else:
        lines.append("Placements: Advantage+ (automatic)")
    if t.get("custom_audiences"):
        lines.append("Custom audiences: " + ", ".join(a.get("name", a.get("id", "")) for a in t["custom_audiences"]))
    if t.get("excluded_custom_audiences"):
        lines.append("Excluded: " + ", ".join(a.get("name", a.get("id", "")) for a in t["excluded_custom_audiences"]))
    return lines


_SPEC_LABEL = {"interests": "Interests", "behaviors": "Behaviors", "life_events": "Life events",
               "family_statuses": "Parents / family", "industries": "Job industry", "income": "Income",
               "work_positions": "Job title", "education_statuses": "Education", "relationship_statuses": "Relationship"}


def _names(spec: dict) -> list[str]:
    out = []
    for k, v in (spec or {}).items():
        if isinstance(v, list):
            names = [i.get("name") for i in v if isinstance(i, dict) and i.get("name")]
            if names:
                out.append(f'{_SPEC_LABEL.get(k, k.replace("_", " ").capitalize())}: {", ".join(names)}')
    return out


def _targeting_detail(t: dict) -> list[tuple[str, str]]:
    """Every audience setting on an ad set, as (label, value) rows for the launch review."""
    rows: list[tuple[str, str]] = []
    geo = t.get("geo_locations") or {}
    places = []
    for c in geo.get("custom_locations") or []:
        place = c.get("address_string") or c.get("name") or f"{c.get('latitude')}, {c.get('longitude')}"
        places.append(f"{c.get('radius')} {c.get('distance_unit', 'mile')}s around {place}")
    for c in geo.get("cities") or []:
        places.append(f"{c.get('name')}, {c.get('region')}" + (f" + {c.get('radius')} {c.get('distance_unit', 'mile')}s" if c.get("radius") else ""))
    places += [f"ZIP {z.get('name') or z.get('key')}" for z in geo.get("zips") or []]
    places += [r.get("name", "") for r in geo.get("regions") or []]
    places += [f"Country: {c}" for c in geo.get("countries") or []]
    rows.append(("Locations", "; ".join(places) or "Not set"))
    lt = geo.get("location_types") or []
    rows.append(("Location type", "People who live there" if lt == ["home"] else
                 "People who live there or were recently there" if set(lt) == {"home", "recent"} else
                 ", ".join(lt) or "People who live there or were recently there"))
    ex = t.get("excluded_geo_locations") or {}
    ex_places = [c.get("name") or c.get("address_string") for k in ("custom_locations", "cities", "regions", "zips") for c in ex.get(k) or []]
    if ex_places:
        rows.append(("Excluded locations", ", ".join(p for p in ex_places if p)))
    rows.append(("Age", f"{t.get('age_min', 18)} to {t.get('age_max', 65)}{'+' if t.get('age_max', 65) >= 65 else ''}"))
    g = t.get("genders")
    rows.append(("Gender", {1: "Men", 2: "Women"}.get(g[0], "All") if g and len(g) == 1 else "All"))
    rows.append(("Languages", f"{len(t['locales'])} selected" if t.get("locales") else "All languages"))
    groups = [", ".join(_names(spec)) for spec in t.get("flexible_spec") or []]
    groups = [x for x in groups if x]
    rows.append(("Detailed targeting", " AND ".join(groups) if groups else "None (broad: Meta finds the people most likely to respond)"))
    if t.get("exclusions"):
        rows.append(("Excluded interests", ", ".join(_names(t["exclusions"])) or "Set"))
    adv = (t.get("targeting_automation") or {}).get("advantage_audience")
    rows.append(("Advantage+ audience", "On (Meta can widen the audience when it finds more likely patients)" if adv == 1 else "Off"))
    if t.get("custom_audiences"):
        rows.append(("Custom audiences", ", ".join(a.get("name", a.get("id", "")) for a in t["custom_audiences"])))
    if t.get("excluded_custom_audiences"):
        rows.append(("Excluded audiences", ", ".join(a.get("name", a.get("id", "")) for a in t["excluded_custom_audiences"])))
    return rows


def _placements(t: dict) -> list[tuple[str, str]]:
    if not t.get("publisher_platforms"):
        return [("Placements", "Advantage+ placements: Meta shows the ads wherever they perform best (Facebook, Instagram, Messenger, Audience Network)")]
    rows = [("Platforms", ", ".join(p.replace("_", " ").title() for p in t["publisher_platforms"]))]
    for k, label in (("facebook_positions", "Facebook"), ("instagram_positions", "Instagram"),
                     ("messenger_positions", "Messenger"), ("audience_network_positions", "Audience Network")):
        if t.get(k):
            rows.append((label, ", ".join(x.replace("_", " ").capitalize() for x in t[k])))
    if t.get("device_platforms"):
        rows.append(("Devices", ", ".join(x.capitalize() for x in t["device_platforms"])))
    return rows


def _ad_copy(creative: dict) -> dict:
    spec = creative.get("object_story_spec") or {}
    data = spec.get("video_data") or spec.get("link_data") or {}
    feed = creative.get("asset_feed_spec") or {}
    bodies = [b.get("text") for b in feed.get("bodies") or [] if b.get("text")]
    titles = [b.get("text") for b in feed.get("titles") or [] if b.get("text")]
    cta = ((data.get("call_to_action") or {}).get("type") or creative.get("call_to_action_type")
           or ((feed.get("call_to_action_types") or [None])[0]))
    form_id = ((data.get("call_to_action") or {}).get("value") or {}).get("lead_gen_form_id")
    return {
        "primary_text": bodies or ([data.get("message")] if data.get("message") else ([creative.get("body")] if creative.get("body") else [])),
        "headlines": titles or ([data.get("title") or data.get("name")] if (data.get("title") or data.get("name")) else ([creative.get("title")] if creative.get("title") else [])),
        "cta": cta, "form_id": form_id,
        # Full-size first (the launch review shows the ads big); thumbnail_url is 64px.
        "thumbnail": creative.get("image_url") or data.get("image_url") or data.get("picture") or creative.get("thumbnail_url"),
        "is_video": bool(spec.get("video_data")) or bool(feed.get("videos")),
        "url_tags": creative.get("url_tags"),
        "link": ((data.get("call_to_action") or {}).get("value") or {}).get("link") or data.get("link"),
    }


async def campaign_summary(campaign_id: str) -> dict:
    """Everything the launch review shows about the uploaded campaign."""
    async with httpx.AsyncClient() as http:
        c = await _call(http, "GET", campaign_id,
                        fields="id,name,objective,status,effective_status,daily_budget,lifetime_budget,"
                               "bid_strategy,special_ad_categories,special_ad_category_country,buying_type,"
                               "start_time,stop_time,account_id,spend_cap")
        adsets = await _all(http, f"{campaign_id}/adsets", fields=_ADSET_FIELDS)
        ads = await _all(http, f"{campaign_id}/ads", fields=_AD_FIELDS)
    out_sets = []
    for s in adsets:
        out_sets.append({
            "id": s["id"], "name": s.get("name"), "status": s.get("effective_status"),
            "daily_budget": _money(s.get("daily_budget")), "lifetime_budget": _money(s.get("lifetime_budget")),
            "optimization": s.get("optimization_goal"), "billing": s.get("billing_event"),
            "bid_strategy": s.get("bid_strategy"), "start": s.get("start_time"), "end": s.get("end_time"),
            "destination": s.get("destination_type"), "bid_amount": _money(s.get("bid_amount")),
            "attribution": ", ".join(f'{a.get("window_days")}-day {str(a.get("event_type", "")).replace("_", " ").lower()}'
                                     for a in s.get("attribution_spec") or []),
            "promoted": s.get("promoted_object") or {},
            "targeting": _targeting_lines(s.get("targeting") or {}),
            "audience": _targeting_detail(s.get("targeting") or {}),
            "placements": _placements(s.get("targeting") or {}),
            "pacing": ", ".join(s.get("pacing_type") or []),
            "dayparting": bool(s.get("adset_schedule")),
            "beneficiary": s.get("dsa_beneficiary"), "payor": s.get("dsa_payor"),
            "frequency": ", ".join(f'{f.get("max_frequency")} per {f.get("interval_days")} days'
                                   for f in s.get("frequency_control_specs") or []),
        })
    out_ads = []
    for a in ads:
        fb = a.get("ad_review_feedback") or {}
        issues = [f"{k}: {v}" for part in fb.values() if isinstance(part, dict) for k, v in part.items()]
        out_ads.append({"id": a["id"], "name": a.get("name"), "status": a.get("effective_status"),
                        "review_issues": issues, **_ad_copy(a.get("creative") or {})})
    return {
        "id": c["id"], "name": c.get("name"), "objective": c.get("objective"), "status": c.get("effective_status"),
        "daily_budget": _money(c.get("daily_budget")), "lifetime_budget": _money(c.get("lifetime_budget")),
        "bid_strategy": c.get("bid_strategy"), "special_ad_categories": c.get("special_ad_categories") or [],
        "account_id": c.get("account_id"), "buying_type": c.get("buying_type"),
        "start": c.get("start_time"), "stop": c.get("stop_time"), "spend_cap": _money(c.get("spend_cap")),
        "adsets": out_sets, "ads": out_ads,
    }


async def ad_previews(ad_id: str) -> dict:
    """Meta's own rendering of an ad: {format: {src, width, height}} for the
    Facebook and Instagram feeds (iframe URLs, valid for a few hours, so the
    launch review fetches them on every open)."""
    import re as _re
    out = {}
    async with httpx.AsyncClient() as http:
        for key, fmt in (("facebook", "MOBILE_FEED_STANDARD"), ("instagram", "INSTAGRAM_STANDARD")):
            try:
                r = await _call(http, "GET", f"{ad_id}/previews", ad_format=fmt)
                body = (r.get("data") or [{}])[0].get("body") or ""
            except Exception:
                continue
            m = _re.search(r'src="([^"]+)"', body)
            if m:
                w = _re.search(r'width="(\d+)"', body)
                h = _re.search(r'height="(\d+)"', body)
                out[key] = {"src": m.group(1).replace("&amp;", "&"), "width": int(w.group(1)) if w else 335,
                            "height": int(h.group(1)) if h else 640}
    return out


_UNDER_REVIEW = {"PENDING_REVIEW", "IN_PROCESS", "PREAPPROVED"}
_REJECTED = {"DISAPPROVED", "WITH_ISSUES"}


def campaign_ready(summary: dict) -> tuple[bool, str]:
    """(ready to publish, why not). Paused ads that Meta approved show as
    effective_status PAUSED / CAMPAIGN_PAUSED / ADSET_PAUSED."""
    ads = summary.get("ads") or []
    if not ads:
        return False, "The campaign has no ads yet"
    rejected = [a["name"] for a in ads if a["status"] in _REJECTED or a.get("review_issues")]
    if rejected:
        return False, "Meta rejected: " + ", ".join(rejected)
    pending = [a["name"] for a in ads if a["status"] in _UNDER_REVIEW]
    if pending:
        return False, f"{len(pending)} of {len(ads)} ads still in Meta review"
    return True, "All ads approved by Meta"


async def publish_campaign(campaign_id: str) -> dict:
    """Switch the campaign, its ad sets and ads to ACTIVE."""
    summary = await campaign_summary(campaign_id)
    async with httpx.AsyncClient() as http:
        for a in summary["ads"]:
            await _call(http, "POST", a["id"], status="ACTIVE")
        for s in summary["adsets"]:
            await _call(http, "POST", s["id"], status="ACTIVE")
        await _call(http, "POST", campaign_id, status="ACTIVE")
    return {"published": True, "ads": len(summary["ads"]), "adsets": len(summary["adsets"])}


async def form_summary(form_id: str, page_id: str) -> dict:
    """The Instant Form as the patient sees it (launch review)."""
    from client_dm_agent import _page_token
    token = await _page_token(page_id)
    async with httpx.AsyncClient() as http:
        f = await _call(http, "GET", form_id, access_token=token,
                        fields="id,name,status,locale,questions,thank_you_page,is_optimized_for_quality,context_card,"
                               "privacy_policy_url,legal_content{custom_disclaimer},follow_up_action_url")
    ty = f.get("thank_you_page") or {}
    card = f.get("context_card") or {}
    qs = []
    for q in f.get("questions") or []:
        qs.append({"label": q.get("label") or (q.get("type") or "").replace("_", " ").capitalize(),
                   "type": q.get("type"), "options": [o.get("value") for o in q.get("options") or [] if o.get("value")]})
    return {"id": f["id"], "name": f.get("name"), "status": f.get("status"),
            "higher_intent": bool(f.get("is_optimized_for_quality")),
            "questions": [q["label"] for q in qs], "question_detail": qs,
            "intro_title": card.get("title"), "intro_lines": card.get("content") or [],
            "intro_style": card.get("style"),
            "thank_you_title": ty.get("title"), "thank_you_body": ty.get("body"),
            "thank_you_button": ty.get("button_text"), "thank_you_url": ty.get("website_url"),
            "privacy_url": f.get("privacy_policy_url"),
            "disclaimer": _disclaimer(f.get("legal_content"))}


def _disclaimer(legal) -> str | None:
    cd = legal.get("custom_disclaimer") if isinstance(legal, dict) else None
    body = cd.get("body") if isinstance(cd, dict) else None
    return body.get("text") if isinstance(body, dict) else (body if isinstance(body, str) else None)