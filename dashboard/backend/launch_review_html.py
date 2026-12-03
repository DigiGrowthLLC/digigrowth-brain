"""Launch review page (Dylan, 2026-12-03): what Dylan reads before he clicks
Approve launch for a client the setup autopilot (setup_autopilot.py) set up.

Same look as the Patient Acquisition Blueprint / client reports (dark grid,
clinic × DigiGrowth lockup; reuses client_report_html's CSS + icons). Built
live on every open.

Revamped 2026-12-03 (Dylan: "too much information, hard to understand"):
the page follows the service in the order it's delivered, one stage per
section, each with a status, one plain sentence, only what needs Dylan, a few
key facts, and everything long folded into "Show" toggles:

  top   Before you can approve: blockers + fixes, one line each, linked
  1     Kickoff                  Auto-Setup, the offer, the campaign goal
  2     What we need from the clinic   texting number, Meta, calendar/Stripe, domain, lists
  3     Patient journey          landing page -> booking page
  4     Lead follow-up           text / voice / DM agents + every automated text
  5     Meta ads                 pixel, Instant Form + relay, campaign + ads, spend cap
  6     Checks                   AI review + end-to-end test
  7     Approve launch           what the click does, the button, the go-live email
  8     After launch             reactivation, organic posts
  end   Activity log (folded)

AI review findings (notes on the "review" step) are routed to the stage they
talk about by their "Funnel:", "Text agent:" ... prefix. Served at
/launch-review/<slug> (routers/launch_review.py), unguessable slug, noindex.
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

# The service, in the order it's delivered. Step ids from setup_steps.py.
STAGES = [
    ("kickoff", "Kickoff", "The deal closed and Auto-Setup built the basics: the offer patients book and the goal we promised.",
     ["autobuild", "campaign_goal"]),
    ("access", "What we need from the clinic", "Access to their accounts so we can run everything: texting, Meta, calendar, payments, domain, patient lists.",
     ["a2p", "meta_access", "calendar", "dns", "booking_domain", "lists"]),
    ("journey", "Patient journey", "What a patient sees, from the landing page to a booked visit.",
     ["booking", "reviews"]),
    ("followup", "Lead follow-up", "Who texts, calls and messages each new lead, and what they say.",
     ["voice", "social"]),
    ("ads", "Meta ads", "The ads that bring the leads in, read live from Meta.",
     ["pixel", "lead_form", "campaign", "ad_cap"]),
    ("checks", "Checks", "An AI review of everything built, then a fake lead and booking run through the real flow.",
     ["review", "test"]),
    ("launch", "Approve launch", "One click switches the agents on and publishes the ads once Meta has approved them.",
     ["golive"]),
    ("after", "After launch", "Runs on its own once the campaign is live.",
     ["reactivation", "organic", "organic_access"]),
]

# AI review notes start with "<Area>: ...": route them to the stage they're about.
REVIEW_ROUTES = [
    (("funnel", "landing", "booking", "booking page", "reviews"), "journey"),
    (("text agent", "voice", "dm", "messages", "message", "reminder", "agent"), "followup"),
    (("ads", "ad ", "instant form", "form", "campaign", "pixel"), "ads"),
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
.todo{padding:22px 24px;border-color:rgba(255,123,123,.3)}
.todo.clear{border-color:rgba(52,211,153,.35)}
.todo h3{margin:0 0 12px;font-size:18px}
.todo ol{margin:0;padding-left:22px}
.todo li{padding:5px 0;line-height:1.5}
.todo li a{color:var(--ink)}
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


def _route_review(text: str) -> tuple[str, str]:
    """('journey', 'rest of the note') for 'Funnel: ...'; ('checks', text) when unrouted."""
    head, sep, rest = text.partition(":")
    if sep and len(head) <= 30:
        h = head.strip().lower()
        for keys, stage in REVIEW_ROUTES:
            if any(h == k.strip() or h.startswith(k) for k in keys):
                return stage, f"{head.strip()}: {rest.strip()}"
    return "checks", text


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
            if sid == "review":
                stage, text = _route_review(n["text"])
            else:
                stage, text = stage_of.get(sid, "checks"), n["text"]
            snotes.setdefault(stage, []).append((n["level"], text))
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

    facts["kickoff"] = _kv([
        ("Offer patients book", _e(ev["name"]) if ev else "No visit type yet"),
        ("Price", (_money_c(ev["price_cents"]) + (f' <span class="tline">(normally {_money_c(ev["anchor_price_cents"])})</span>'
                                                 if ev.get("anchor_price_cents") else "")) if ev else ""),
        ("Spots per month", _e(ev.get("spots_per_month")) if ev and ev.get("spots_per_month") else ""),
        ("Where", _e(ev.get("location_text") or "No address yet") if ev and ev.get("location_type") == "in_person"
         else _e(ev.get("location_type")) if ev else ""),
        ("Campaign goal", goal or "Not set"),
        ("Client portal", _link(d.get("portal_url"), "Open portal")),
    ])

    facts["journey"] = _kv([
        ("Landing page", _link(d.get("funnel_domain_url") or d.get("funnel_url"))),
        ("Booking page", _link(d.get("booking_url"))),
        ("Bookable hours", _e(hours_txt) + (f' <span class="tline">({_e(bs.get("timezone"))})</span>' if bs.get("timezone") else "")),
        ("Payments", ("Stripe connected" if bs.get("stripe_charges_enabled") else "Stripe not connected")
         if ev and ev.get("price_cents") else "Free visit, no payment"),
        ("Google reviews shown", f'{d["review_count"]}' + (f' <span class="tline">({_e(bs.get("review_rating"))} stars on Google)</span>'
                                                           if bs.get("review_rating") else "")),
    ])

    agents = [("Text agent", "On: texts every new lead and books them" if cfg.get("response_ai_enabled", True) else "Off")]
    if "voice" in steps:
        agents.append(("Voice agent", "Switches on at launch: calls new Meta leads about 3 minutes after the form"))
    if "social" in steps:
        agents.append(("DM agent", "Switches on at launch: answers Facebook and Instagram messages"))
    facts["followup"] = _kv([(k, _e(v)) for k, v in agents])
    seqs: dict[str, list] = {}
    for m in d["messages"]:
        seqs.setdefault(m["sequence_key"], []).append(m)
    msg_html = "".join(
        f'<div class="seqh">{_e(k.replace("_", " ").capitalize())}</div>' + "".join(
            f'<div class="mrow"><div class="l">{_e(m["label"])}</div><div class="msg">{_e(m["body"])}</div></div>' for m in v)
        for k, v in seqs.items())
    ctx_txt = (cfg.get("response_ai_context") or "").strip()
    folds["followup"] = (_fold(f'Show all {len(d["messages"])} automated texts', msg_html)
                         + _fold("Show what the text agent knows", f'<div class="copy">{_e(ctx_txt)}</div>' if ctx_txt else ""))

    relay_ok = cfg.get("make_scenario_id") and not cfg.get("lead_ads_error")
    camp_line = ""
    if camp and not camp.get("error"):
        budget = (camp.get("daily_budget") and f'{camp["daily_budget"]}/day') or (camp.get("lifetime_budget") and f'{camp["lifetime_budget"]} total') or "set per ad set"
        camp_line = f'{_e(camp["name"])} · {_e(camp["status"])} · {len(camp["ads"])} ads · {_e(budget)}'
    elif camp and camp.get("error"):
        camp_line = f'Couldn\'t read it: {_e(camp["error"])}'
    facts["ads"] = _kv([
        ("Page", _e(page.get("name")) + (" · Instagram linked" if page.get("instagram_id") else (" · no Instagram" if page else "")) if page else "Not connected yet"),
        ("Ad account", (_e(acct.get("name")) + (f' · {_e(acct.get("status"))}' if acct.get("status") else "")
                        + ("" if acct.get("payment") else " · <span style='color:var(--amber)'>no payment method</span>")) if acct else "Not shared yet"),
        ("Lead form", (f'{_e(form.get("status") or "Built")} · thank-you button opens {_link(form.get("thank_you_url"))}'
                       if form.get("thank_you_url") else _e(form.get("status") or "")) if form else ("Built" if cfg.get("meta_form_id") else "Not built yet")),
        ("Leads reach the CRM", "Yes, through the Make relay" if relay_ok else _e(cfg.get("lead_ads_error") or "Not connected yet")),
        ("Campaign", camp_line or "Not uploaded yet (build-campaign-plan)"),
        ("Meta review", _e(d.get("campaign_ready_why")) if camp_line and d.get("campaign_ready_why") else ""),
        ("Ad spend cap", f'${float(cap["cap"]):,.0f}, starts on launch day' if cap.get("cap") else "Not set yet"),
    ])
    if camp and not camp.get("error"):
        sets = "".join(
            f'<div class="seqh">{_e(s["name"])} <span class="tline">· {_e(s["status"])}</span></div>' + _kv([
                ("Budget", _e((s.get("daily_budget") and f'{s["daily_budget"]}/day') or (s.get("lifetime_budget") and f'{s["lifetime_budget"]} total') or "Campaign budget")),
                ("Optimizing for", _e(s.get("optimization"))),
                ("Schedule", _e((_when(s.get("start")) or "When published") + " → " + (_when(s.get("end")) or "no end date (stops at the cap)"))),
                ("Who sees it", "<br>".join(_e(t) for t in s.get("targeting") or [])),
            ]) for s in camp["adsets"])
        ads = ""
        for a in camp["ads"]:
            img = f'<img src="{_e(a["thumbnail"])}" alt="" loading="lazy">' if a.get("thumbnail") else '<div class="noimg">No preview</div>'
            issues = "".join(f'<div class="pill bad" style="margin-top:6px">{_e(i)}</div>' for i in a.get("review_issues") or [])
            other_form = ('<div class="pill warn" style="margin-top:6px">Uses a different lead form</div>'
                          if a.get("form_id") and a["form_id"] != cfg.get("meta_form_id") else "")
            ads += (f'<div class="ad">{img}<div><h4>{_e(a["name"])} <span class="tline">· {_e(a["status"])}</span></h4>'
                    f'<div class="tline">Headline: {_e(", ".join(a.get("headlines") or []) or "–")} · Button: {_e(a.get("cta") or "–")}</div>'
                    + "".join(f'<div class="copy">{_e(t)}</div>' for t in a.get("primary_text") or []) + f'{issues}{other_form}</div></div>')
        folds["ads"] = _fold("Show targeting, budget and schedule", sets) + _fold(f'Show all {len(camp["ads"])} ads with their copy', ads)

    t = (ap.get("data") or {}).get("test") or {}
    review = d.get("ai_review") or {}
    facts["checks"] = _kv([
        ("AI review", _e(review.get("summary")) or ("Done, findings are in the stages above" if n_fix or n_call else "")),
        ("End-to-end test", "Passed: texts reached your test number, then it cleaned up" if t.get("passed")
         else "Failed, see the Problem above" if t.get("failed_at") else "Not run yet" if not t else "Running"),
        ("Paid booking", ("Works: " if (t.get("payment") or {}).get("ok") else "Failed: ") + _e((t.get("payment") or {}).get("detail"))
         if t.get("payment") else ""),
        ("Auto-fixed", _e(f'{len((ap.get("data") or {}).get("autofix", {}).get("applied") or [])} change(s) before this review: '
                          + "; ".join((ap.get("data") or {}).get("autofix", {}).get("applied") or []))
         if ((ap.get("data") or {}).get("autofix") or {}).get("applied") else ""),
    ])
    if t:
        tt = "".join(f'<div class="mrow"><div class="l">{_e(x.get("stage") or "text")}</div><div class="msg">{_e(x["body"])}</div></div>'
                     for x in t.get("texts") or [])
        folds["checks"] = _fold("Show what the test did", "".join(f'<p class="muted" style="margin:0 0 6px">{_e(s)}</p>' for s in t.get("steps") or []) + tt)

    org = d["organic"]
    nxt = next((p for p in org if p.get("status") == "queued"), None)
    facts["after"] = _kv([
        ("Database reactivation", _e(f'{d["react_contacts"]} past patients and old inquiries on file. Check-ins start at the first ad dollar, '
                                     'a last-call text and call when the budget is spent')
         if (c.get("service_package") or "growth") == "growth" else _e(f'{d["react_contacts"]} contacts on file, starts at Approve launch')),
        ("Organic posts", _e(f'{len(org)} scheduled, one every 3 days' + (f', next {_when(nxt["scheduled_at"])}' if nxt else ""))
         if org else "None queued yet (queued at the end of build-campaign-plan)"),
    ])
    if org:
        folds["after"] = _fold("Show the post schedule", "".join(
            f'<div class="mrow"><div class="l">{_e(_when(p["scheduled_at"]))}<br><span class="tline">{_e(p["media_type"])} · {_e(p["status"])}</span></div>'
            f'<div class="copy">{_e(p["caption"])}</div></div>' for p in org))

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
        status = "" if can else f'<p style="margin:0 0 12px;color:var(--red);font-weight:600">Not ready yet: clear the list at the top first.</p>'
        actions = (f'<div style="margin-top:20px"><button class="btn" id="approve" {"" if can else "disabled"}>{_icon("rocket")} Approve launch</button>'
                   '<div class="ok" id="aOk">Approved. Going live now (refresh to see the status).</div><div class="err" id="aErr"></div></div>'
                   '<h3 style="margin:26px 0 0;font-size:16px">Something to change first?</h3>'
                   '<textarea id="chg" placeholder="What should change before launch? It goes on your To-Do list."></textarea>'
                   '<button class="btn sec" id="changes">Send to my To-Do</button><div class="ok" id="cOk">Saved to your To-Do list.</div>')
    mail_html = f'<div class="copy"><b>{_e(mail.get("subject"))}</b>\n\n{_e(mail.get("body"))}</div>'
    facts["launch"] = (f'<div class="card approve{"" if can or approved else " blocked"}">{status}'
                       f'<b>Clicking Approve launch:</b><ul>{"".join(f"<li>{_e(x)}</li>" for x in on_click)}</ul>'
                       + _fold(f'Show the go-live email (to {mail.get("to") or "no email on file"})', mail_html)
                       + f'{actions}</div>')

    # ---------------------------------------------------------- assemble stages
    def stage_state(ids: list[str]) -> str:
        present = [s for s in ids if s in steps or s in ap_steps]
        if not present:
            return "done"
        return min((state_of(s) for s in present), key=lambda x: SEVERITY.index(x) if x in SEVERITY else 5)

    sections, chips, todo = [], [], []
    for i, (key, title, sub, ids) in enumerate(STAGES, 1):
        sst = "done" if key == "launch" and approved else stage_state(ids)
        if key == "launch" and not approved:
            sst = "approval" if can else "working"
        cls = STATE_LABEL.get(sst, ("info", ""))[0]
        chips.append(f'<a class="{cls}" href="#{key}"><span class="tdotc"></span><span class="num">{i}</span>{_e(title)}</a>')
        # Step rows: only steps that apply to this client; skip the launch stage (its card says it all).
        rows = ""
        if key != "launch":
            for sid in ids:
                if sid not in steps:
                    continue
                stt = state_of(sid)
                if sid in blocker_ids:
                    todo.append((key, i, steps[sid]["title"], detail_of(sid)))
                rows += (f'<div class="srow"><b>{_e(steps[sid]["title"])}</b>{_pill(stt)}'
                         + (f'<div class="d">{_e(detail_of(sid))}</div>' if detail_of(sid) else "") + "</div>")
        notes = snotes.get(key) or []
        stage_fixes = [txt for lv, txt in notes if lv == "fix"]
        if stage_fixes:
            # One line per stage on top ("5 things to fix: Funnel (3), Booking (2)"); the full text stays in the stage.
            areas: dict[str, int] = {}
            for txt in stage_fixes:
                h, sep, _ = txt.partition(":")
                a = h.strip() if sep and len(h) <= 30 else "Other"
                areas[a] = areas.get(a, 0) + 1
            todo.append((key, i, f'{len(stage_fixes)} thing{"s" if len(stage_fixes) > 1 else ""} to fix in {title}',
                         ", ".join(f"{a} ({n})" if n > 1 else a for a, n in areas.items())))
            if key != "launch" and SEVERITY.index(sst) > SEVERITY.index("dylan"):
                sst = "dylan"
                cls = STATE_LABEL["dylan"][0]
                chips[-1] = f'<a class="{cls}" href="#{key}"><span class="tdotc"></span><span class="num">{i}</span>{_e(title)}</a>'
        order = {"fix": 0, "judgment": 1, "info": 2}
        notes_html = "".join(
            f'<div class="note {"fix" if lv == "fix" else "call" if lv == "judgment" else "info"}">'
            f'<b>{"Fix before launch" if lv == "fix" else "Your call" if lv == "judgment" else "Fixed automatically" if "Fixed automatically:" in txt else "Good to know"}</b>'
            f'{_e(txt.replace("Fixed automatically: ", ""))}</div>'
            for lv, txt in sorted(notes, key=lambda x: order.get(x[0], 3)))
        body = (f'<div class="notes">{notes_html}</div>' if notes_html else "") \
            + (f'<div class="card rows">{rows}</div>' if rows else "") \
            + (f'<div class="card pad facts">{facts[key]}</div>' if facts.get(key) and key != "launch" else facts.get(key, "")) \
            + folds.get(key, "")
        sections.append(
            f'<section id="{key}"{" class=alt" if i % 2 else ""}><div class="wrap reveal">'
            f'<div class="stage-h"><span class="no">{i}</span><h2>{_e(title)}</h2>{_pill(sst)}</div>'
            f'<p class="stage-sub">{_e(sub)}</p>{body}</div></section>')

    if todo:
        items = "".join(
            f'<li><a href="#{k}"><b>{_e(t1)}</b></a> <span class="tline">(stage {n})</span>'
            + (f'<br><span class="muted">{_e(t2)}</span>' if t2 else "") + '</li>'
            for k, n, t1, t2 in todo)
        todo_html = (f'<div class="card todo"><h3>Before you can approve ({len(todo)})</h3><ol>{items}</ol></div>')
    else:
        todo_html = ('<div class="card todo clear"><h3>Nothing blocking.</h3><p class="muted" style="margin:0">'
                     'Skim each stage, open the links, then approve in stage 7.</p></div>')

    log = list(reversed(ap.get("log") or []))[:50]
    log_html = "".join(f'<li><span class="w">{_e(_when(x["at"]))}</span><span>{_e(x["text"])}</span></li>' for x in log)
    log_fold = _fold("Show the activity log (what the autopilot did, newest first)", f'<ul class="log">{log_html}</ul>') if log_html else ""

    ready_v = ("<span class='st-good'><span class='sdot'></span>Approved</span>" if approved else
               "<span class='st-good'><span class='sdot'></span>Ready to approve</span>" if can else
               f"<span class='st-warn'><span class='sdot'></span>{len(todo)} to clear</span>")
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
  <p class="lead">The service in the order we deliver it. Each stage shows only what needs you. Details are folded under "Show".</p>
  <div class="spec">
    <div><div class="k">Status</div><div class="v">{ready_v}</div></div>
    <div><div class="k">Setup steps</div><div class="v">{st["done"]} of {st["total"]} done</div></div>
    <div><div class="k">Needs you</div><div class="v hl">{n_fix} to fix · {n_call} to confirm</div></div>
  </div>
  <div class="timeline">{"".join(chips)}</div>
  <div style="margin-top:26px">{todo_html}</div>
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
var c=document.getElementById('changes');
if(c)c.onclick=function(){{var t=document.getElementById('chg').value.trim();if(!t)return;c.disabled=true;
fetch(base+'/changes',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{notes:t}})}}).then(function(r){{if(!r.ok)throw 0;document.getElementById('cOk').style.display='block'}}).catch(function(){{c.disabled=false}})}};
}})();
</script></body></html>"""
