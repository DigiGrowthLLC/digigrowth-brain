"""Launch review page (Dylan, 2026-12-03): what Dylan reads before he clicks
Approve launch for a client the setup autopilot (setup_autopilot.py) set up.

Same look as the Patient Acquisition Blueprint / client reports (dark grid,
clinic × DigiGrowth lockup; reuses client_report_html's CSS + icons). Built
live on every open.

Revamped twice 2026-12-03 (Dylan: "too much information", then "put the fixes in
their category, in the order of the service itself"): one section per part of the
service, in the order a patient goes through it, each holding its own fixes,
calls, step statuses, key facts and folded details. No combined fix list on top,
only a chip per section with its count:

  1 Ads             offer, Meta access, campaign, goal, spend cap
  2 Lead form       Instant Form + the relay into the CRM
  3 Funnel          landing page on the clinic's domain
  4 Texting         texting number, AI text agent, every automated text
  5 Calls           voice agent
  6 Booking         visit type, calendar, booking page, payments, reviews
  7 Social media    DM agent, organic posts
  8 Reactivation    past patient lists, check-ins
  9 Tracking and reports   pixel, portal, reports
  10 Final checks and launch   AI review summary, end-to-end test, Approve
  end Activity log (folded)

AI review / test notes go to the section they talk about by their "Funnel:",
"Text agent:" ... prefix (REVIEW_ROUTES). Served at /launch-review/<slug>
(routers/launch_review.py), unguessable slug, noindex.
Internal: never send it to a client.
"""
from __future__ import annotations

import html as _html
from datetime import datetime
from zoneinfo import ZoneInfo

from client_report_html import CSS as REPORT_CSS, _icon

ET = ZoneInfo("America/New_York")

STATE_LABEL = {
    "done": ("good", "Done"), "approval": ("good", "Ready at launch"), "working": ("info", "In progress"),
    "browser": ("info", "In progress"), "client": ("warn", "Waiting on the client"),
    "waiting": ("warn", "Waiting"), "dylan": ("bad", "Needs you"), "error": ("bad", "Problem"),
}
# Worst first: a stage shows the worst state of its steps.
SEVERITY = ["error", "dylan", "client", "waiting", "browser", "working", "approval", "done"]

# The service, in the order a patient goes through it. Step ids from setup_steps.py.
STAGES = [
    ("campaign", "Campaign", "Every setting on the Meta campaign and its ad sets: budget, goal, schedule, who sees it, spend cap.",
     ["meta_access", "campaign_goal", "campaign", "ad_cap"]),
    ("ads", "Ads", "The ads themselves, exactly as patients will see them in their feed.",
     []),
    ("leadform", "Lead form", "The Instant Form patients fill in on Facebook and Instagram, screen by screen, and where each lead goes.",
     ["lead_form"]),
    ("funnel", "Funnel", "The landing page patients land on, on the clinic's own domain.",
     ["dns"]),
    ("texting", "Texting", "Every text a lead gets, in the order they get it, plus what the AI text agent knows.",
     ["a2p"]),
    ("calls", "Calls", "How the voice agent calls new Meta leads and what it says.",
     ["voice"]),
    ("booking", "Booking", "The visit patients book, the booking page, the calendar, payments and the reviews on the page.",
     ["calendar", "booking", "booking_domain", "reviews"]),
    ("social", "Social media", "How the DM agent answers Facebook and Instagram messages, and every organic post.",
     ["social", "organic_access", "organic"]),
    ("reactivation", "Reactivation", "Every text and call past patients and old leads get, as they'll read it.",
     ["lists", "reactivation"]),
    ("analytics", "Tracking and reports", "How results are measured and shown: the Meta Pixel, the client portal and reports.",
     ["pixel"]),
    ("launch", "Final checks and launch", "An AI review of everything above, a fake lead run through the real flow, then one click to go live.",
     ["autobuild", "review", "test", "golive"]),
]
# Sections shown only when the client has one of these steps (package / services).
OPTIONAL = {"campaign": {"campaign", "meta_access"}, "ads": {"campaign"}, "leadform": {"lead_form"},
            "calls": {"voice"}, "social": {"social", "organic", "organic_access"},
            "reactivation": {"lists", "reactivation"}}

# Review / test notes start with "<Area>: ...": route them to the section they're about. First match wins.
REVIEW_ROUTES = [
    (("paid booking", "payment", "payments", "booking", "calendar", "reminder", "reminders", "visit", "event type",
      "reviews", "google reviews", "stripe"), "booking"),
    (("funnel", "landing", "landing page", "domain"), "funnel"),
    (("instant form", "lead form", "form", "relay"), "leadform"),
    (("voice", "voice agent", "call", "calls"), "calls"),
    (("dm", "dm agent", "social", "organic", "instagram", "facebook"), "social"),
    (("reactivation",), "reactivation"),
    (("pixel", "tracking", "analytics", "report", "reports"), "analytics"),
    (("campaign", "ad set", "adset", "ad cap", "spend cap", "targeting", "budget", "meta"), "campaign"),
    (("ads", "ad", "ad copy", "creative", "headline", "copy"), "ads"),
    (("text agent", "messages", "message", "sms", "text", "texts", "follow-up", "follow-ups", "agent", "a2p"), "texting"),
]

EXTRA_CSS = """
body{font-size:16px}
.wrap{max-width:920px}
.pill{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:99px;font-size:12.5px;font-weight:600;border:1px solid var(--line2);white-space:nowrap}
.pill.good{color:var(--green);border-color:rgba(52,211,153,.35);background:rgba(52,211,153,.08)}
.pill.warn{color:var(--amber);border-color:rgba(245,165,36,.35);background:rgba(245,165,36,.08)}
.pill.bad{color:var(--red);border-color:rgba(255,123,123,.35);background:rgba(255,123,123,.08)}
.pill.info{color:var(--cyan);border-color:rgba(95,212,255,.3);background:rgba(95,212,255,.07)}
.timeline{display:flex;flex-wrap:wrap;gap:8px;margin-top:26px}
.timeline a{display:inline-flex;align-items:center;gap:8px;padding:7px 12px;border-radius:10px;border:1px solid var(--line2);
  color:var(--ink);text-decoration:none;font-size:13.5px;background:rgba(255,255,255,.02)}
.timeline a .num{font-weight:700;color:var(--dim)}
.timeline a.good{border-color:rgba(52,211,153,.35)} .timeline a.bad{border-color:rgba(255,123,123,.45)}
.timeline a.warn{border-color:rgba(245,165,36,.4)}
.tdotc{width:8px;height:8px;border-radius:50%;background:var(--cyan)}
.good .tdotc{background:var(--green)} .bad .tdotc{background:var(--red)} .warn .tdotc{background:var(--amber)}
.timeline .cnt{font-size:11.5px;font-weight:700;min-width:20px;height:20px;padding:0 6px;border-radius:99px;display:inline-grid;place-items:center}
.cnt.bad{background:rgba(255,123,123,.18);color:var(--red)} .cnt.warn{background:rgba(245,165,36,.16);color:var(--amber)}
.subh{font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:16px;margin:0 0 8px}
.thread{margin-top:20px;padding:18px 20px;border:1px solid var(--line);border-radius:14px;background:rgba(255,255,255,.015)}
.thread .mrow:first-of-type{border-top:0}
.adgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:18px}
.adc{border:1px solid var(--line2);border-radius:14px;background:#0d1433;overflow:hidden;display:flex;flex-direction:column}
.adc-top{display:flex;justify-content:space-between;align-items:center;padding:12px 14px 6px;font-size:14px}
.adc-text{padding:0 14px 10px;font-size:14px;line-height:1.5;white-space:pre-wrap;color:#e6eaf8}
.adc-img{position:relative;background:#070c1f}
.adc-img img{width:100%;display:block;max-height:520px;object-fit:contain}
.adc-img .noimg{height:200px;display:grid;place-items:center;color:var(--dim);font-size:13px}
.adc-img .vid{position:absolute;top:10px;left:10px;font-size:11.5px;font-weight:700;padding:3px 8px;border-radius:6px;background:rgba(0,0,0,.6)}
.adc-foot{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:12px 14px;background:rgba(255,255,255,.04);font-size:14px}
.adc-meta{padding:12px 14px;border-top:1px solid var(--line);font-size:13.5px;margin-top:auto}
.alt-copy{margin-top:8px;font-size:13.5px;white-space:pre-wrap;color:#d8def5}.alt-copy .tline{display:block}
.cta{display:inline-block;padding:7px 14px;border-radius:8px;background:rgba(255,255,255,.1);font-weight:600;font-size:13.5px;white-space:nowrap}
.fflow{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px;margin-top:16px}
.fscreen{border:1px solid var(--line2);border-radius:14px;padding:16px 18px;background:#0d1433;font-size:14.5px}
.fs-l{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim);margin-bottom:8px}
.fscreen ul,.fscreen ol{margin:8px 0 0;padding-left:20px;line-height:1.55}
.fq li{margin-bottom:8px}.opts{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.opts span{font-size:12.5px;padding:3px 9px;border-radius:99px;border:1px solid var(--line2);color:var(--muted)}
.convo{display:grid;gap:8px;max-width:680px}
.cv{padding:10px 14px;border-radius:12px;font-size:14.5px;line-height:1.5;max-width:85%}
.cv span{display:block;font-size:11.5px;font-weight:700;color:var(--dim);margin-bottom:2px}
.cv.a{background:rgba(58,123,213,.12);border:1px solid rgba(95,212,255,.18)}
.cv.p{background:rgba(255,255,255,.04);border:1px solid var(--line);justify-self:end}
.plain{margin:0 0 6px;padding-left:20px;line-height:1.65;color:#d8def5}
.postgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}
.post{border:1px solid var(--line2);border-radius:12px;overflow:hidden;background:#0d1433}
.post img,.post video{width:100%;aspect-ratio:1/1;object-fit:cover;display:block;background:#070c1f}
.post .noimg{aspect-ratio:1/1;display:grid;place-items:center;color:var(--dim);font-size:13px}
.post .pin{padding:10px 12px}.post .cap{font-size:13.5px;white-space:pre-wrap;margin-top:6px;line-height:1.5}
.chg{margin-top:18px;background:transparent;border:1px dashed var(--line2);color:var(--muted);padding:8px 14px;border-radius:9px;cursor:pointer;font:500 13.5px Inter,sans-serif}
.chg:hover{color:var(--ink);border-color:var(--cyan)} .chg+.ok{margin-left:10px}
.mrow .l{padding-top:10px}
.mf{display:inline-block;padding:0 6px;border-radius:5px;background:rgba(95,212,255,.15);color:var(--cyan);font-size:.92em}
.stage-h .need.soft{color:var(--amber)}
.stage-h .need{font-size:13.5px;color:var(--red);font-weight:600}
.srow.blk{background:rgba(255,123,123,.05)}
.stage-h{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:6px}
.stage-h .no{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:15px;color:var(--cyan);
  width:34px;height:34px;border-radius:50%;display:grid;place-items:center;border:1px solid rgba(95,212,255,.35)}
.stage-h h2{margin:0;font-size:26px}
.stage-sub{color:var(--muted);margin:0 0 18px 48px;max-width:640px;line-height:1.55}
.notes{margin:0 0 14px 0;display:grid;gap:8px}
.note{padding:12px 16px;border-radius:12px;font-size:15px;line-height:1.5;border:1px solid var(--line)}
.note b{display:block;font-size:12px;letter-spacing:.08em;text-transform:uppercase;margin-bottom:3px}
.note.fix{border-color:rgba(255,123,123,.3);background:rgba(255,123,123,.06)} .note.fix b{color:var(--red)}
.note.call{border-color:rgba(245,165,36,.3);background:rgba(245,165,36,.05)} .note.call b{color:var(--amber)}
.note.info{color:var(--muted)} .note.info b{color:var(--dim)}
.rows{padding:4px 0}
.srow{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 14px;align-items:center;padding:13px 20px;border-top:1px solid var(--line)}
.srow:first-child{border-top:0}
.srow .d{grid-column:1/-1;font-size:14px;color:var(--muted);line-height:1.5}
.kv{width:100%;border-collapse:collapse;font-size:15px}
.kv td{padding:10px 0;border-top:1px solid var(--line);vertical-align:top;line-height:1.5}
.kv tr:first-child td{border-top:0}
.kv td:first-child{color:var(--muted);width:32%;padding-right:16px}
.pad{padding:16px 22px}
.facts{margin-top:14px}
details{margin-top:12px;border:1px solid var(--line);border-radius:12px;background:rgba(255,255,255,.015)}
details>summary{cursor:pointer;padding:12px 18px;font-weight:600;font-size:14.5px;color:var(--cyan);list-style:none}
details>summary::-webkit-details-marker{display:none}
details>summary::before{content:"+ ";}
details[open]>summary::before{content:"− ";}
details .in{padding:0 18px 16px}
.ad{display:grid;grid-template-columns:96px minmax(0,1fr);gap:16px;padding:14px 0;border-top:1px solid var(--line)}
.ad:first-child{border-top:0}
.ad img{width:96px;height:120px;object-fit:cover;border-radius:9px;border:1px solid var(--line2);background:#0b1230}
.ad .noimg{width:96px;height:120px;border-radius:9px;border:1px dashed var(--line2);display:grid;place-items:center;color:var(--dim);font-size:12px}
.ad h4{margin:0 0 4px;font-size:15px}
.copy{white-space:pre-wrap;font-size:14px;color:#d8def5;background:rgba(255,255,255,.025);border:1px solid var(--line);border-radius:9px;padding:10px 12px;margin:6px 0}
.msg{white-space:pre-wrap;font-size:14.5px;background:rgba(58,123,213,.1);border:1px solid rgba(95,212,255,.18);border-radius:12px 12px 12px 3px;padding:10px 13px;max-width:600px}
.seqh{margin:16px 0 6px;font-weight:600;font-size:14px;color:var(--ink)}
.mrow{display:grid;grid-template-columns:150px minmax(0,1fr);gap:14px;padding:9px 0;border-top:1px solid var(--line)}
.mrow .l{font-size:13.5px;color:var(--muted)}
.tline{font-size:13px;color:var(--dim)}
.log{list-style:none;margin:0;padding:0}
.log li{display:grid;grid-template-columns:110px minmax(0,1fr);gap:14px;padding:7px 0;border-top:1px solid var(--line);font-size:14px}
.log li:first-child{border-top:0}
.log .w{font-size:12.5px;color:var(--dim);padding-top:2px}
.approve{padding:28px;border-color:rgba(52,211,153,.35);background:linear-gradient(180deg,rgba(52,211,153,.1),rgba(52,211,153,.02))}
.approve.blocked{border-color:rgba(255,123,123,.3);background:linear-gradient(180deg,rgba(255,123,123,.07),rgba(255,123,123,.01))}
.approve ul{margin:8px 0 0;padding-left:20px;line-height:1.7}
.btn{display:inline-flex;align-items:center;gap:8px;padding:13px 22px;border-radius:10px;border:0;font:600 15px 'Space Grotesk',sans-serif;cursor:pointer;background:linear-gradient(90deg,#34d399,#3a7bd5);color:#04101f}
.btn[disabled]{opacity:.45;cursor:not-allowed}
.btn.sec{background:transparent;color:var(--ink);border:1px solid var(--line2)}
textarea{width:100%;min-height:80px;margin:10px 0;padding:12px;border-radius:10px;border:1px solid var(--line2);background:rgba(255,255,255,.03);color:var(--ink);font:15px 'Space Grotesk',sans-serif}
.ok{display:none;color:var(--green);margin-top:10px}.err{display:none;color:var(--red);margin-top:10px}
section{padding:54px 0}
footer{padding:30px 0 60px;color:var(--dim);font-size:13px}
footer .wrap{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
@media(max-width:760px){.stage-sub{margin-left:0}.mrow,.log li{grid-template-columns:1fr}.spec{grid-template-columns:1fr}.spec>div+div{border-left:0;padding-left:0}}
"""


def _e(v) -> str:
    return _html.escape("" if v is None else str(v))


def _when(v) -> str:
    """'Dec 3, 9:40 AM' (ET) from an ISO string or datetime; '' when empty."""
    if not v:
        return ""
    try:
        dt = v if isinstance(v, datetime) else datetime.fromisoformat(str(v))
    except ValueError:
        return str(v)
    if dt.tzinfo:
        dt = dt.astimezone(ET)
    return f"{dt.strftime('%b')} {dt.day}, {dt.strftime('%I:%M %p').lstrip('0')}"


def _money_c(cents) -> str:
    return "Free" if not cents else f"${cents / 100:,.0f}"


def _kv(rows: list[tuple[str, str]]) -> str:
    rows = [(k, v) for k, v in rows if v not in (None, "")]
    if not rows:
        return ""
    return '<table class="kv">' + "".join(f"<tr><td>{_e(k)}</td><td>{v}</td></tr>" for k, v in rows) + "</table>"


def _pill(state: str, label: str | None = None) -> str:
    cls, lab = STATE_LABEL.get(state, ("info", state))
    return f'<span class="pill {cls}">{_e(label or lab)}</span>'


def _link(url: str | None, text: str | None = None) -> str:
    return f'<a href="{_e(url)}" target="_blank" rel="noopener">{_e(text or url)}</a>' if url else ""


def _fold(summary: str, inner: str) -> str:
    return f'<details><summary>{_e(summary)}</summary><div class="in">{inner}</div></details>' if inner else ""


DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


SEQ_ORDER = ["prospect_followup", "appointment_reminder", "no_show", "cancellation"]
# sequence_key -> (title, when each SMS goes out, in step order)
SEQ_TITLES = {
    "prospect_followup": ("If they don't book", ["3 hours after the first text", "24 hours later", "3 days later", "7 days later"]),
    "appointment_reminder": ("Once they book: confirmation and reminders", ["Right after booking", "24 hours before", "6 hours before", "1 hour before"]),
    "no_show": ("If they don't show up", ["Right after the missed visit", "3 hours later", "24 hours later"]),
    "cancellation": ("If they cancel", ["Right after they cancel", "3 hours later", "24 hours later"]),
}


def _nice(v) -> str:
    """'LEAD_GENERATION' -> 'Lead generation'."""
    return str(v).replace("_", " ").capitalize() if v else ""


def _host(url: str | None) -> str:
    return (url or "").split("//")[-1].split("/")[0].upper() if url else ""


def _area(address: str | None) -> str:
    """'123 Main St, Denver, CO 80202' -> 'Denver'."""
    import re
    m = re.search(r",\s*([A-Za-z .'-]+),\s*[A-Z]{2}\b", address or "")
    return m.group(1).strip() if m else ""


def _thread(title: str, sub: str, rows: list[tuple[str, str]]) -> str:
    """One message sequence as phone bubbles with when each goes out."""
    return (f'<div class="thread"><div class="subh">{_e(title)}</div>' + (f'<p class="tline" style="margin:0 0 10px">{_e(sub)}</p>' if sub else "")
            + "".join(f'<div class="mrow"><div class="l">{_e(w)}</div><div class="msg">{_merge(b)}</div></div>' for w, b in rows) + "</div>")


def _merge(text: str) -> str:
    """Escaped text with {merge_fields} highlighted (filled in per patient)."""
    import re
    return re.sub(r"\{([a-z_]+)\}", r'<span class="mf">\1</span>', _e(text))


def _route_review(text: str, fallback: str) -> str:
    """'booking' for 'Booking page: ...'; fallback when the note has no known area prefix."""
    head, sep, _ = text.partition(":")
    if sep and len(head) <= 30:
        h = head.strip().lower()
        for keys, stage in REVIEW_ROUTES:
            if any(h == k or h.startswith(k + " ") for k in keys):
                return stage
    return fallback


def render(d: dict) -> str:
    """d = launch_review.gather() output."""
    c, st, ap, cfg = d["client"], d["setup"], d["autopilot"], d["cfg"]
    name = c["name"]
    steps = {s["id"]: s for s in st["steps"]}
    ap_steps = ap.get("steps") or {}
    blockers = ap.get("blockers") or []
    blocker_ids = {b["id"] for b in blockers}
    approved = ap.get("approved_at")

    def state_of(sid: str) -> str:
        if sid in steps and steps[sid]["done"]:
            return "done"
        return (ap_steps.get(sid) or {}).get("state") or "working"

    def detail_of(sid: str) -> str:
        s = steps.get(sid) or {}
        if s.get("done") and s.get("proof"):
            return s["proof"]
        return (ap_steps.get(sid) or {}).get("detail") or ""

    stage_of = {sid: key for key, _, _, ids in STAGES for sid in ids}
    # Notes per stage: (level, text)
    snotes: dict[str, list[tuple[str, str]]] = {}
    for sid, ns in (ap.get("notes") or {}).items():
        for n in ns:
            home = stage_of.get(sid, "launch")
            stage = _route_review(n["text"], home) if sid in ("review", "test", "autobuild") else home
            snotes.setdefault(stage, []).append((n["level"], n["text"]))
    n_fix = sum(1 for v in snotes.values() for lv, _ in v if lv == "fix")
    n_call = sum(1 for v in snotes.values() for lv, _ in v if lv == "judgment")
    can = not [b for b in blockers if b["id"] != "campaign" or not cfg.get("meta_campaign_id")]

    # ---------------------------------------------------------- per-stage content
    ev = (d["event_types"] or [None])[0]
    bs = d.get("booking") or {}
    hours: dict[int, list[str]] = {}
    for h in d["hours"]:
        hours.setdefault(h["weekday"], []).append(
            f'{h["start_time"].strftime("%I:%M %p").lstrip("0")}–{h["end_time"].strftime("%I:%M %p").lstrip("0")}')
    hours_txt = ", ".join(f"{DAYS[k]} {' & '.join(v)}" for k, v in sorted(hours.items())) or "Not set"
    page = d.get("meta_page") or {}
    acct = d.get("meta_ad_account") or {}
    form = d.get("form") or {}
    camp = d.get("campaign")
    cap = d.get("cap") or {}
    goal = (f'{_e(cfg.get("campaign_booking_goal"))} {_e(cfg.get("campaign_goal_label") or "bookings")} '
            + (f'in {_e(cfg.get("campaign_length_days"))} days' if cfg.get("campaign_length_days") else "(until the ad budget is spent)")
            if cfg.get("campaign_booking_goal") else "")

    facts: dict[str, str] = {}
    folds: dict[str, str] = {}
    t = (ap.get("data") or {}).get("test") or {}
    vo = d.get("voice") or {}

    offer_rows = [
        ("Offer patients book", _e(ev["name"]) if ev else "No visit type yet"),
        ("Price", (_money_c(ev["price_cents"]) + (f' <span class="tline">(normally {_money_c(ev["anchor_price_cents"])})</span>'
                                                 if ev.get("anchor_price_cents") else "")) if ev else ""),
        ("Spots per month", _e(ev.get("spots_per_month")) if ev and ev.get("spots_per_month") else ""),
    ]

    # 1 Campaign
    relay_ok = cfg.get("make_scenario_id") and not cfg.get("lead_ads_error")
    good_camp = camp and not camp.get("error")

    def _budget(x):
        return (x.get("daily_budget") and f'{x["daily_budget"]} a day') or (x.get("lifetime_budget") and f'{x["lifetime_budget"]} total') or ""

    camp_rows = [
        ("Offer advertised", _e(ev["name"]) + (f' · {_money_c(ev["price_cents"])}' if ev.get("price_cents") else "") if ev else "No visit type yet"),
        ("Campaign goal", goal or "Not set"),
        ("Facebook Page", _e(page.get("name")) + (" · Instagram linked" if page.get("instagram_id") else (" · no Instagram" if page else "")) if page else "Not connected yet"),
        ("Ad account", (_e(acct.get("name")) + (f' · {_e(acct.get("status"))}' if acct.get("status") else "")
                        + ("" if acct.get("payment") else " · <span style='color:var(--amber)'>no payment method</span>")) if acct else "Not shared yet"),
        ("Ad spend cap", f'${float(cap["cap"]):,.0f}, starts on launch day' if cap.get("cap") else "Not set yet"),
    ]
    if good_camp:
        camp_rows += [
            ("Campaign", f'{_e(camp["name"])} <span class="tline">· {_e(camp["status"])}</span>'),
            ("Objective", _e(_nice(camp.get("objective")))),
            ("Budget", _e(_budget(camp) or "Set on each ad set")),
            ("Bid strategy", _e(_nice(camp.get("bid_strategy")) or "Highest volume (automatic)")),
            ("Special ad category", _e(", ".join(_nice(x) for x in camp.get("special_ad_categories") or []) or "None")),
            ("Meta review", _e(d.get("campaign_ready_why") or "")),
        ]
    elif camp and camp.get("error"):
        camp_rows.append(("Campaign", f'Couldn\'t read it from Meta: {_e(camp["error"])}'))
    else:
        camp_rows.append(("Campaign", "Not uploaded yet (build-campaign-plan uploads it)"))
    facts["campaign"] = _kv(camp_rows)
    if good_camp:
        folds["campaign"] = "".join(
            f'<div class="card pad facts"><div class="subh">Ad set: {_e(s_["name"])} <span class="tline">· {_e(s_["status"])}</span></div>' + _kv([
                ("Budget", _e(_budget(s_) or "Uses the campaign budget")),
                ("Optimizing for", _e(_nice(s_.get("optimization")))),
                ("Charged per", _e(_nice(s_.get("billing")))),
                ("Bid", _e(_nice(s_.get("bid_strategy")) or "") + (f' · cap {_e(s_["bid_amount"])}' if s_.get("bid_amount") else "")),
                ("Leads come in on", _e(_nice(s_.get("destination")))),
                ("Promotes", _e(", ".join(("Facebook Page " + (page.get("name") or v) if k == "page_id" and v == cfg.get("meta_page_id")
                                         else "Pixel" if k == "pixel_id" else f'{_nice(k)} {v}')
                                        for k, v in (s_.get("promoted") or {}).items()))),
                ("Attribution", _e(s_.get("attribution") or "")),
                ("Runs", _e((_when(s_.get("start")) or "When published") + " to " + (_when(s_.get("end")) or "no end date (stops at the spend cap)"))),
                ("Who sees it", "<br>".join(_e(t_) for t_ in s_.get("targeting") or [])),
            ]) + '</div>' for s_ in camp["adsets"])

    # 2 Ads
    if good_camp and camp["ads"]:
        cards = ""
        for a in camp["ads"]:
            img = (f'<img src="{_e(a["thumbnail"])}" alt="" loading="lazy">' if a.get("thumbnail")
                   else '<div class="noimg">No preview from Meta</div>')
            issues = "".join(f'<div class="pill bad" style="margin-top:8px">{_e(i)}</div>' for i in a.get("review_issues") or [])
            other_form = ('<div class="pill warn" style="margin-top:8px">Uses a different lead form</div>'
                          if a.get("form_id") and a["form_id"] != cfg.get("meta_form_id") else "")
            cards += (f'<div class="adc"><div class="adc-top"><b>{_e(page.get("name") or name)}</b><span class="tline">Sponsored</span></div>'
                      + "".join(f'<div class="adc-text">{_e(t_)}</div>' for t_ in (a.get("primary_text") or [])[:1])
                      + f'<div class="adc-img">{img}{"<span class=vid>Video</span>" if a.get("is_video") else ""}</div>'
                      f'<div class="adc-foot"><div><div class="tline">{_e(_host(a.get("link")) or "Instant Form")}</div>'
                      f'<b>{_e((a.get("headlines") or ["(no headline)"])[0])}</b></div><span class="cta">{_e(_nice(a.get("cta")) or "–")}</span></div>'
                      f'<div class="adc-meta"><b>{_e(a["name"])}</b> {_pill("done" if a["status"] in ("ACTIVE", "PAUSED", "CAMPAIGN_PAUSED", "ADSET_PAUSED") else "waiting", _nice(a["status"]))}'
                      + ("".join(f'<div class="alt-copy"><span class="tline">Other text version</span>{_e(t_)}</div>' for t_ in (a.get("primary_text") or [])[1:]))
                      + ("".join(f'<div class="alt-copy"><span class="tline">Other headline</span>{_e(h_)}</div>' for h_ in (a.get("headlines") or [])[1:]))
                      + f'{issues}{other_form}</div></div>')
        facts["ads"] = f'<div class="adgrid">{cards}</div>'
    else:
        facts["ads"] = _kv([("Ads", _e(camp["error"]) if camp and camp.get("error") else "Not uploaded yet (build-campaign-plan uploads them)")])

    # 3 Lead form
    if form:
        qhtml = "".join(
            f'<li><b>{_e(q["label"])}</b>' + (f'<div class="opts">{"".join(f"<span>{_e(o)}</span>" for o in q["options"])}</div>' if q.get("options") else "")
            + '</li>' for q in form.get("question_detail") or [{"label": q} for q in form.get("questions") or []])
        intro = (f'<div class="fscreen"><div class="fs-l">Screen 1 · Intro</div><b>{_e(form.get("intro_title"))}</b>'
                 + (f'<ul>{"".join(f"<li>{_e(x)}</li>" for x in form.get("intro_lines") or [])}</ul>' if form.get("intro_lines") else "")
                 + '</div>') if form.get("intro_title") or form.get("intro_lines") else ""
        qs = f'<div class="fscreen"><div class="fs-l">Questions</div><ol class="fq">{qhtml}</ol></div>'
        ty = (f'<div class="fscreen"><div class="fs-l">Last screen · Thank you</div><b>{_e(form.get("thank_you_title") or "")}</b>'
              f'<p class="muted" style="margin:4px 0 10px">{_e(form.get("thank_you_body") or "")}</p>'
              f'<span class="cta">{_e(form.get("thank_you_button") or "Button")}</span>'
              f'<div class="tline" style="margin-top:8px">Opens {_link(form.get("thank_you_url"))}</div></div>')
        facts["leadform"] = (_kv([
            ("Form", f'{_e(form.get("name"))} <span class="tline">· {_e(form.get("status"))}</span>'),
            ("Type", "Higher intent (patients review their answers before sending)" if form.get("higher_intent") else "More volume"),
            ("Privacy policy", _link(form.get("privacy_url"))),
            ("Where each lead goes", "Meta → Make relay → the client's CRM, then the text agent texts them"
             + (" and the voice agent calls them about 3 minutes later" if "voice" in steps else "")
             if relay_ok else _e(cfg.get("lead_ads_error") or "Relay not connected yet")),
        ]) + f'<div class="fflow">{intro}{qs}{ty}</div>')
    else:
        facts["leadform"] = _kv([("Instant Form", "Built" if cfg.get("meta_form_id") else "Not built yet"),
                                 ("Leads reach the CRM", "Yes, through the Make relay" if relay_ok else _e(cfg.get("lead_ads_error") or "Not connected yet"))])

    # 4 Funnel
    facts["funnel"] = _kv([
        ("Landing page", _link(d.get("funnel_domain_url") or d.get("funnel_url"))),
        ("Own domain", _e(cfg.get("funnel_domain")) if cfg.get("funnel_domain") else "Not yet, the hosted link is used"),
    ])

    # 5 Texting: every text in the order a lead gets it
    seqs: dict[str, list] = {}
    for m in d["messages"]:
        seqs.setdefault(m["sequence_key"], []).append(m)
    opener = [x for x in t.get("texts") or [] if "opener" in (x.get("stage") or "")][:1]
    blocks = [("First text to a new lead", "Written by the AI for each lead, the moment they come in. Example from the test lead:",
               [("Right away", x["body"]) for x in opener])] if opener else [
              ("First text to a new lead", "Written by the AI for each lead, the moment they come in (run the test to see an example).", [])]
    for key in sorted(seqs, key=lambda k_: SEQ_ORDER.index(k_) if k_ in SEQ_ORDER else 99):
        title_, when_ = SEQ_TITLES.get(key, (key.replace("_", " ").capitalize(), []))
        rows_ = [((when_[n] if n < len(when_) else m["label"]), m["body"]) for n, m in enumerate(v for v in seqs[key] if v["channel"] == "sms")]
        blocks.append((title_, "", rows_))
    facts["texting"] = _kv([
        ("Text agent", "On: answers every lead and books them" if cfg.get("response_ai_enabled", True) else "Off"),
        ("Texts from", _e(cfg.get("twilio_number") or "the shared clinic number")),
    ]) + "".join(_thread(t1, t2, rows_) for t1, t2, rows_ in blocks)
    ctx_txt = (cfg.get("response_ai_context") or "").strip()
    rules_txt = (cfg.get("response_ai_rules") or "").strip()
    folds["texting"] = (_fold("Show what the text agent knows (business info)", f'<div class="copy">{_e(ctx_txt)}</div>' if ctx_txt else "")
                        + _fold("Show the text agent's extra rules", f'<div class="copy">{_e(rules_txt)}</div>' if rules_txt else ""))

    # 6 Calls: a sample call built from the script
    if "voice" in steps and vo:
        agent = vo.get("agent_name") or "the agent"
        offer = vo.get("offer") or "our offer"
        in_person = bool(ev and ev.get("location_type") == "in_person")
        area = _area(ev.get("location_text") if ev else "") or "[the clinic's area]"
        price = _money_c(vo.get("price_cents")) if vo.get("paid") else ""
        convo = [
            ("Agent", "Hi, is this Sarah?"), ("Patient", "Yeah, this is her."),
            ("Agent", f"Hey, it's {agent} over at {name}. So, um, I saw you filled out our Facebook form for {offer}, something about some back pain. Is that right?"),
            ("Patient", "Yes."), ("Agent", "Okay. And how long has that been going on?"), ("Patient", "About three months."),
            ("Agent", "Gotcha. And uh, have you tried anything for it so far?"), ("Patient", "Just stretching."),
            ("Agent", f"Okay. And you live near {area}, correct?"), ("Patient", "Yep."),
            ("Agent", f"Awesome. So if you're still interested, you do qualify for our {offer}. It's {'an in-person visit' if in_person else 'a call'} "
                      "that goes over how we help with things like back pain. Is that something you'd wanna get scheduled in?"),
            ("Patient", "Sure."),
            ("Agent", "I've got Tuesday at nine in the morning or four thirty in the afternoon. Which works better for you?"),
            ("Patient", "Tuesday at nine."),
        ]
        if price:
            convo += [("Agent", f"So it's {price} to lock that in. Sound good?"), ("Patient", "Yeah."),
                      ("Agent", "I just sent you a text with a link to lock that in. Takes like a minute, Apple Pay works too. I'll hang on while you do it.")]
        convo += [("Agent", "You're all set for Tuesday at nine. A confirmation text is on its way. Anything else I can help with?"),
                  ("Patient", "No, that's it."), ("Agent", "Okay, see you Tuesday. Take care.")]
        facts["calls"] = _kv([
            ("Voice agent", f'{_e(agent)} <span class="tline">· voice {_e(vo.get("voice_id"))}</span>'),
            ("When it calls", "About 3 minutes after a Meta lead sends the form (8am to 7:45pm clinic time; after hours, the next morning). "
                              "No answer: redials and leaves a voicemail, then the text agent texts. Up to 4 calls over 3 days, stops when they text back."),
            ("Can also", "Book the visit, text the payment link, schedule a callback, transfer to the clinic in business hours, mark not interested / do not call"),
            ("Script", "Edited for this client" if vo.get("edited") else "DigiGrowth default"),
        ]) + '<div class="subh" style="margin-top:18px">A typical call</div><p class="tline" style="margin:0 0 8px">Built from the script with this client\'s names and offer. The agent adapts to what the patient says.</p>' \
            + '<div class="convo">' + "".join(f'<div class="cv {"a" if who == "Agent" else "p"}"><span>{_e(agent if who == "Agent" else who)}</span>{_e(line)}</div>' for who, line in convo) + '</div>'
        folds["calls"] = _fold("Show the full call script", f'<div class="copy">{_e(vo.get("script"))}</div>')

    # 6 Booking
    facts["booking"] = _kv(offer_rows + [
        ("Where", (_e(ev.get("location_text") or "No address yet") if ev.get("location_type") == "in_person"
                   else _e(ev.get("location_type"))) if ev else ""),
        ("Booking page", _link(d.get("booking_url"))),
        ("Bookable hours", _e(hours_txt) + (f' <span class="tline">({_e(bs.get("timezone"))})</span>' if bs.get("timezone") else "")),
        ("Payments", ("Stripe connected" if bs.get("stripe_charges_enabled") else "Stripe not connected")
         if ev and ev.get("price_cents") else "Free visit, no payment"),
        ("Paid booking test", ("Works: " if (t.get("payment") or {}).get("ok") else "Failed: ") + _e((t.get("payment") or {}).get("detail"))
         if t.get("payment") else ""),
        ("Google reviews shown", f'{d["review_count"]}' + (f' <span class="tline">({_e(bs.get("review_rating"))} stars on Google)</span>'
                                                           if bs.get("review_rating") else "")),
    ])

    # 8 Social media
    org = d["organic"]
    dmi = d.get("dm") or {}
    nxt = next((p_ for p_ in org if p_.get("status") == "queued"), None)
    soc = _kv([
        ("Organic posts", _e(f'{len(org)} scheduled, one every 3 days' + (f', next {_when(nxt["scheduled_at"])}' if nxt else ""))
         if org else ("None queued yet (queued at the end of build-campaign-plan)" if "organic" in steps else "")),
    ])
    if "social" in steps:
        soc = ('<div class="subh">DM agent: how it answers</div><ul class="plain">'
               '<li>Switches on at launch and answers every Facebook and Instagram message, with the same business info as the text agent.</li>'
               '<li>Short and casual, like someone at the clinic answering DMs. Finds out what they need first.</li>'
               '<li>Once they want to come in, it asks for their mobile number (Meta only allows replies for 24 hours) and can book them right in the DM, sending the payment link there for a paid visit.</li>'
               f'<li>Quiet for {dmi.get("nudge_hours", 3):g} hours: one short follow-up. At {dmi.get("last_hours", 22):g} hours: a last message offering to text them instead.</li>'
               f'<li>Gave a number and went quiet for {dmi.get("handoff_hours", 20):g} hours: the text agent picks it up by SMS.</li></ul>') + soc
        folds["social"] = _fold("Show the DM agent's exact instructions", f'<div class="copy">{_e(dmi.get("rules"))}</div>' if dmi.get("rules") else "")
    if org:
        soc += '<div class="subh" style="margin-top:18px">Every post</div><div class="postgrid">' + "".join(
            f'<div class="post">' + (
                (f'<video src="{_e(p_["preview_url"])}" muted playsinline preload="metadata" controls></video>' if p_.get("media_type") == "video"
                 else f'<img src="{_e(p_["preview_url"])}" alt="" loading="lazy">') if p_.get("preview_url") else '<div class="noimg">No preview</div>')
            + f'<div class="pin"><div class="tline">{_e(_when(p_["scheduled_at"]))} · {_e(", ".join(p_.get("platforms") or []))} · {_e(p_["status"])}</div>'
              f'<div class="cap">{_e(p_["caption"])}</div></div></div>' for p_ in org) + '</div>'
    facts["social"] = soc

    # 9 Reactivation
    rx = d.get("reactivation") or {}
    rx_html = _kv([
        ("Contacts on file", _e(d["react_contacts"])),
        ("Texts come from", _e(rx.get("sender"))),
        ("Offer named", _e(rx.get("offer"))),
    ])
    for pb in rx.get("playbooks") or []:
        if pb["key"] == "last_call" and (c.get("service_package") or "growth") != "growth":
            continue
        when = []
        for n, x in enumerate(pb["texts"]):
            if x.get("repeat"):
                when.append(f'Then {x["repeat"]}')
            elif x.get("call"):
                when.append(f'Day {x["day"]}: calls first, this text only if no answer')
            else:
                when.append("First text" if n == 0 else f'Day {x["day"]}, if no reply')
        start = ("Starts at the first ad dollar, then a fresh check-in every 90 days until they book" if pb["key"] == "checkin"
                 else "Starts by itself when the ad budget is spent")
        rx_html += _thread(pb["label"], f'{pb["description"]} {start}.', [(w, x["body"]) for w, x in zip(when, pb["texts"])])
    facts["reactivation"] = rx_html
    if vo.get("react_script") and "voice" in steps:
        folds["reactivation"] = _fold("Show the reactivation call script", f'<div class="copy">{_e(vo["react_script"])}</div>')

    # 9 Tracking and reports
    facts["analytics"] = _kv([
        ("Meta Pixel", f'On the funnel and booking page ({_e(cfg.get("meta_pixel_id"))})' if cfg.get("meta_pixel_id")
         else ("Not set up yet" if "pixel" in steps else "")),
        ("Client portal", _link(d.get("portal_url"), "Open portal")),
        ("Client reports", "Weekly report built and emailed automatically by the AI Client Success Manager"),
    ])

    # 10 Final checks
    review = d.get("ai_review") or {}
    fixed = ((ap.get("data") or {}).get("autofix") or {}).get("applied") or []
    facts["checks"] = _kv([
        ("AI review", _e(review.get("summary")) + (' <span class="tline">(its findings are in the sections above)</span>'
                                                  if n_fix or n_call else "") if review.get("summary") else "Not run yet"),
        ("Auto-fixed", _e(f'{len(fixed)} change(s) before the review, listed in their sections') if fixed else ""),
        ("End-to-end test", "Passed: texts reached your test number, then it cleaned up" if t.get("passed")
         else "Failed, see the sections above" if t.get("failed_at") else "Not run yet" if not t else "Running"),
    ])
    if t:
        tt = "".join(f'<div class="mrow"><div class="l">{_e(x.get("stage") or "text")}</div><div class="msg">{_e(x["body"])}</div></div>'
                     for x in t.get("texts") or [])
        folds["launch"] = _fold("Show what the test did", "".join(f'<p class="muted" style="margin:0 0 6px">{_e(s)}</p>' for s in t.get("steps") or []) + tt)

    # ---------------------------------------------------------- approve block
    mail = d.get("go_live_email") or {}
    on_click = []
    if "voice" in steps:
        on_click.append("Switches the voice agent on")
    if "social" in steps:
        on_click.append("Switches the DM agent on")
    on_click += ["Publishes the ads as soon as Meta has approved every one, and starts the ad spend cap",
                 f"Emails {mail.get('to') or 'the client'} that they're live"]
    if approved:
        status = (f'<p class="lead" style="margin:0 0 6px">Approved {_e(_when(approved))}. '
                  + ("Published " + _e(_when(ap.get("published_at"))) if ap.get("published_at")
                     else "Publishing as soon as Meta approves the ads" + (f' ({_e(ap.get("publish_wait"))})' if ap.get("publish_wait") else "")) + ".</p>")
        actions = ""
    else:
        status = "" if can else f'<p style="margin:0 0 12px;color:var(--red);font-weight:600">Not ready yet: clear every section marked Needs you first.</p>'
        actions = (f'<div style="margin-top:20px"><button class="btn" id="approve" {"" if can else "disabled"}>{_icon("rocket")} Approve launch</button>'
                   '<div class="ok" id="aOk">Approved. Going live now (refresh to see the status).</div><div class="err" id="aErr"></div></div>'
                   '<h3 style="margin:26px 0 0;font-size:16px">Something to change first?</h3>'
                   '<textarea id="chg" placeholder="What should change before launch? It goes on your To-Do list."></textarea>'
                   '<button class="btn sec" id="changes">Send to my To-Do</button><div class="ok" id="cOk">Saved to your To-Do list.</div>')
    mail_html = f'<div class="copy"><b>{_e(mail.get("subject"))}</b>\n\n{_e(mail.get("body"))}</div>'
    approve_html = (f'<div class="card approve{"" if can or approved else " blocked"}">{status}'
                       f'<b>Clicking Approve launch:</b><ul>{"".join(f"<li>{_e(x)}</li>" for x in on_click)}</ul>'
                       + _fold(f'Show the go-live email (to {mail.get("to") or "no email on file"})', mail_html)
                       + f'{actions}</div>')

    # ---------------------------------------------------------- assemble sections
    def stage_state(ids: list[str]) -> str:
        present = [s for s in ids if s in steps or s in ap_steps]
        if not present:
            return "done"
        return min((state_of(s) for s in present), key=lambda x: SEVERITY.index(x) if x in SEVERITY else 5)

    order = {"fix": 0, "judgment": 1, "info": 2}
    sections, chips, needs = [], [], 0
    shown = [st_ for st_ in STAGES if st_[0] not in OPTIONAL or OPTIONAL[st_[0]] & set(steps) or snotes.get(st_[0])]
    for i, (key, title, sub, ids) in enumerate(shown, 1):
        if key == "launch":
            sst = "done" if approved else "approval" if can else stage_state([x for x in ids if x != "golive"])
        else:
            sst = stage_state(ids)
        notes = snotes.get(key) or []
        n_fx = sum(1 for lv, _ in notes if lv == "fix")
        n_bl = sum(1 for sid in ids if sid in blocker_ids and sid in steps)
        n_cl = sum(1 for lv, _ in notes if lv == "judgment")
        if n_fx and SEVERITY.index(sst) > SEVERITY.index("dylan"):
            sst = "dylan"
        needs += n_fx + n_bl
        cls = STATE_LABEL.get(sst, ("info", ""))[0]
        badge = (f'<span class="cnt bad">{n_fx + n_bl}</span>' if n_fx + n_bl
                 else f'<span class="cnt warn">{n_cl}</span>' if n_cl else "")
        chips.append(f'<a class="{cls}" href="#{key}"><span class="tdotc"></span><span class="num">{i}</span>{_e(title)}{badge}</a>')
        # What needs Dylan in this section, one line: "2 to fix · 1 blocked step · 1 to confirm"
        bits = [f"{n_fx} to fix" if n_fx else "", f'{n_bl} step{"s" if n_bl > 1 else ""} blocked' if n_bl else "",
                f"{n_cl} to confirm" if n_cl else ""]
        summary = " · ".join(b for b in bits if b)
        rows = ""
        for sid in ids:
            if sid not in steps or sid == "golive":
                continue
            stt = state_of(sid)
            rows += (f'<div class="srow{" blk" if sid in blocker_ids else ""}"><b>{_e(steps[sid]["title"])}</b>{_pill(stt)}'
                     + (f'<div class="d">{_e(detail_of(sid))}</div>' if detail_of(sid) else "") + "</div>")
        notes_html = "".join(
            f'<div class="note {"fix" if lv == "fix" else "call" if lv == "judgment" else "info"}">'
            f'<b>{"Fix before launch" if lv == "fix" else "Your call" if lv == "judgment" else "Fixed automatically" if "Fixed automatically:" in txt else "Good to know"}</b>'
            f'{_e(txt.replace("Fixed automatically: ", ""))}</div>'
            for lv, txt in sorted(notes, key=lambda x: order.get(x[0], 3)))
        fact = facts.get("checks" if key == "launch" else key)
        body = (f'<div class="notes">{notes_html}</div>' if notes_html else "")             + (f'<div class="card rows">{rows}</div>' if rows else "")             + ((fact if key == "ads" else f'<div class="card pad facts">{fact}</div>') if fact else "")             + folds.get(key, "")             + (f'<div style="margin-top:22px">{approve_html}</div>' if key == "launch" else "")
        sections.append(
            f'<section id="{key}"{" class=alt" if i % 2 else ""}><div class="wrap reveal">'
            f'<div class="stage-h"><span class="no">{i}</span><h2>{_e(title)}</h2>{_pill(sst)}'
            + (f'<span class="need{"" if n_fx + n_bl else " soft"}">{_e(summary)}</span>' if summary else "") + '</div>'
            f'<p class="stage-sub">{_e(sub)}</p>{body}'
            + ("" if approved or key == "launch" else f'<button class="chg" data-sec="{_e(title)}">Ask for a change in {_e(title)}</button><span class="ok">Saved to your To-Do list.</span>')
            + '</div></section>')

    log = list(reversed(ap.get("log") or []))[:50]
    log_html = "".join(f'<li><span class="w">{_e(_when(x["at"]))}</span><span>{_e(x["text"])}</span></li>' for x in log)
    log_fold = _fold("Show the activity log (what the autopilot did, newest first)", f'<ul class="log">{log_html}</ul>') if log_html else ""

    ready_v = ("<span class='st-good'><span class='sdot'></span>Approved</span>" if approved else
               "<span class='st-good'><span class='sdot'></span>Ready to approve</span>" if can else
               f"<span class='st-warn'><span class='sdot'></span>{needs} to clear</span>")
    logo = (c.get("logo_url") or "").strip()
    lock = (f'<img src="{_e(logo)}" alt="">' if logo else "") + f'<span class="cn">{_e(name)}</span>'
    headline = "is live" if ap.get("published_at") else "is ready for your sign-off" if can else "is almost ready"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow"><meta name="theme-color" content="#070c1f">
<title>{_e(name)} · Launch review</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Share+Tech+Mono&display=swap" rel="stylesheet">
<style>{REPORT_CSS}{EXTRA_CSS}</style></head><body>
<div class="bar"><div class="wrap"><span class="dot"></span><b>Launch review · internal</b><span class="r">Built {_e(datetime.now(ET).strftime("%b %d, %I:%M %p"))} ET</span></div></div>
<header class="hero"><div class="orb"></div><div class="wrap">
  <div class="lockup">{lock}<span class="x">×</span><span class="dg">DigiGrowth</span></div>
  <h1>{_e(name)} <span class="grad">{headline}</span></h1>
  <p class="lead">The service in the order a patient goes through it. Each section holds its own fixes, read it top to bottom. Details are folded under "Show".</p>
  <div class="spec">
    <div><div class="k">Status</div><div class="v">{ready_v}</div></div>
    <div><div class="k">Setup steps</div><div class="v">{st["done"]} of {st["total"]} done</div></div>
    <div><div class="k">Needs you</div><div class="v hl">{n_fix} to fix · {n_call} to confirm</div></div>
  </div>
  <div class="timeline">{"".join(chips)}</div>
</div></header>
{"".join(sections)}
<section><div class="wrap">{log_fold}</div></section>
<footer><div class="wrap"><span>Internal launch review for {_e(name)}. Don't send this page to the client.</span><span>DigiGrowth OS</span></div></footer>
<script>
(function(){{
var els=document.querySelectorAll('.reveal');
if('IntersectionObserver' in window){{var io=new IntersectionObserver(function(es){{es.forEach(function(e){{if(e.isIntersecting){{e.target.classList.add('in');io.unobserve(e.target)}}}})}},{{threshold:0.02}});els.forEach(function(el){{io.observe(el)}})}}else{{els.forEach(function(el){{el.classList.add('in')}})}}
var base=location.pathname.replace(/\\/$/,'');
var a=document.getElementById('approve');
if(a)a.onclick=function(){{if(!confirm('Approve launch for {_e(name)}? This switches the agents on and publishes the ads.'))return;a.disabled=true;
fetch(base+'/approve',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:'{{}}'}}).then(function(r){{return r.json().then(function(j){{if(!r.ok)throw new Error(j.detail||'Failed');document.getElementById('aOk').style.display='block'}})}})
.catch(function(e){{a.disabled=false;var x=document.getElementById('aErr');x.textContent=e.message;x.style.display='block'}})}};
document.querySelectorAll('.chg').forEach(function(b){{b.onclick=function(){{var t=prompt('What should change in '+b.dataset.sec+'?');if(!t||!t.trim())return;b.disabled=true;
fetch(base+'/changes',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{notes:b.dataset.sec+': '+t.trim()}})}}).then(function(r){{if(!r.ok)throw 0;b.nextElementSibling.style.display='inline';b.disabled=false}}).catch(function(){{b.disabled=false;alert('Could not save, try again')}})}}}});
var c=document.getElementById('changes');
if(c)c.onclick=function(){{var t=document.getElementById('chg').value.trim();if(!t)return;c.disabled=true;
fetch(base+'/changes',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{notes:t}})}}).then(function(r){{if(!r.ok)throw 0;document.getElementById('cOk').style.display='block'}}).catch(function(){{c.disabled=false}})}};
}})();
</script></body></html>"""
