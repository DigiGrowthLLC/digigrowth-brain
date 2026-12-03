"""Launch review page (Dylan, 2026-12-03): what Dylan reads before he clicks
Approve launch for a client the setup autopilot (setup_autopilot.py) set up.

Same look as the Patient Acquisition Blueprint / client reports (dark grid,
clinic × DigiGrowth lockup, numbered sections; reuses client_report_html's
CSS + icons). Built live on every open, so it always shows the current state:

  hero        ready or not, judgment calls, how many steps done
  01 Needs your call      every assumption / AI finding / blocker, fixes first
  02 What the autopilot did   the action log, grouped by step
  03 Offer, funnel, booking   links, visit type + price, hours, reviews, Stripe
  04 Meta ads             live from the Graph API: campaign, budget, every ad
                          set's targeting/optimization/schedule, every ad's copy
                          + review status, the Instant Form, pixel, spend cap, goal
  05 AI agents            text, voice, DM, reactivation: what each does at launch
  06 Messages             every automated text, by sequence
  07 Organic posts        the schedule
  08 End-to-end test      what reached the test number
  09 Still finishing      non-blocking steps that finish after launch
  10 Approve launch       what happens on click + the go-live email, button,
                          request-changes box

Served at /launch-review/<slug> (routers/launch_review.py), unguessable slug,
noindex. Internal: never send it to a client.
"""
from __future__ import annotations

import html as _html
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from client_report_html import CSS as REPORT_CSS, _icon

ET = ZoneInfo("America/New_York")

STATE_LABEL = {
    "done": ("good", "Done"), "approval": ("good", "Ready, switches on at launch"), "working": ("info", "Working"),
    "browser": ("info", "In the PC browser"), "client": ("warn", "Waiting on the client"),
    "waiting": ("warn", "Waiting on time"), "dylan": ("bad", "Needs you"), "error": ("bad", "Problem"),
}

EXTRA_CSS = """
.pill{display:inline-flex;align-items:center;gap:6px;padding:2px 9px;border-radius:99px;font-size:12px;font-weight:600;border:1px solid var(--line2);white-space:nowrap}
.pill.good{color:var(--green);border-color:rgba(52,211,153,.35);background:rgba(52,211,153,.08)}
.pill.warn{color:var(--amber);border-color:rgba(245,165,36,.35);background:rgba(245,165,36,.08)}
.pill.bad{color:var(--red);border-color:rgba(255,123,123,.35);background:rgba(255,123,123,.08)}
.pill.info{color:var(--cyan);border-color:rgba(95,212,255,.3);background:rgba(95,212,255,.07)}
.call{display:grid;grid-template-columns:38px minmax(0,1fr);gap:14px;padding:16px 20px;border-top:1px solid var(--line)}
.call:first-child{border-top:0}
.call .t{font-size:15px}
.call .s{font-family:'Share Tech Mono',monospace;font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:var(--dim);margin-bottom:3px}
.ib.red{border-color:rgba(255,123,123,.3);background:rgba(255,123,123,.1);color:var(--red)}
.kv{width:100%;border-collapse:collapse;font-size:14.5px}
.kv td{padding:9px 0;border-top:1px solid var(--line);vertical-align:top}
.kv tr:first-child td{border-top:0}
.kv td:first-child{color:var(--muted);width:34%;padding-right:16px}
.pad{padding:18px 22px}
.g2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.g3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.card h3{margin:0 0 10px;font-size:17px}
.sub2{font-size:13px;color:var(--muted);margin:-6px 0 10px}
.log{list-style:none;margin:0;padding:0}
.log li{display:grid;grid-template-columns:120px minmax(0,1fr);gap:14px;padding:8px 0;border-top:1px solid var(--line);font-size:14px}
.log li:first-child{border-top:0}
.log .w{font-family:'Share Tech Mono',monospace;font-size:11.5px;color:var(--dim);padding-top:2px}
.steps{display:grid;gap:8px}
.srow{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px 14px;align-items:center;padding:12px 16px}
.srow .d{grid-column:1/-1;font-size:13.5px;color:var(--muted)}
.ad{display:grid;grid-template-columns:120px minmax(0,1fr);gap:18px;padding:18px 20px}
.ad img{width:120px;height:150px;object-fit:cover;border-radius:10px;border:1px solid var(--line2);background:#0b1230}
.ad .noimg{width:120px;height:150px;border-radius:10px;border:1px dashed var(--line2);display:grid;place-items:center;color:var(--dim);font-size:12px}
.copy{white-space:pre-wrap;font-size:14px;color:#d8def5;background:rgba(255,255,255,.025);border:1px solid var(--line);border-radius:9px;padding:10px 12px;margin:6px 0}
.msg{white-space:pre-wrap;font-size:14px;background:rgba(58,123,213,.1);border:1px solid rgba(95,212,255,.18);border-radius:12px 12px 12px 3px;padding:10px 13px;max-width:560px}
.seqh{margin:18px 0 8px;font-family:'Share Tech Mono',monospace;font-size:11.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--cyan)}
.mrow{display:grid;grid-template-columns:170px minmax(0,1fr);gap:14px;padding:10px 0;border-top:1px solid var(--line)}
.mrow .l{font-size:13.5px;color:var(--muted)}
.tline{font-size:13px;color:var(--dim)}
.approve{padding:30px;border-color:rgba(52,211,153,.35);background:linear-gradient(180deg,rgba(52,211,153,.1),rgba(52,211,153,.02))}
.approve.blocked{border-color:rgba(255,123,123,.3);background:linear-gradient(180deg,rgba(255,123,123,.08),rgba(255,123,123,.01))}
.btn{display:inline-flex;align-items:center;gap:8px;padding:13px 22px;border-radius:10px;border:0;font:600 15px 'Space Grotesk',sans-serif;cursor:pointer;background:linear-gradient(90deg,#34d399,#3a7bd5);color:#04101f}
.btn[disabled]{opacity:.45;cursor:not-allowed}
.btn.sec{background:transparent;color:var(--ink);border:1px solid var(--line2)}
textarea{width:100%;min-height:90px;margin:10px 0;padding:12px;border-radius:10px;border:1px solid var(--line2);background:rgba(255,255,255,.03);color:var(--ink);font:15px 'Space Grotesk',sans-serif}
.ok{display:none;color:var(--green);margin-top:10px}.err{display:none;color:var(--red);margin-top:10px}
footer{padding:30px 0 60px;color:var(--dim);font-size:13px}
footer .wrap{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
@media(max-width:760px){.g2,.g3{grid-template-columns:1fr}.ad{grid-template-columns:1fr}.log li,.mrow{grid-template-columns:1fr}.spec{grid-template-columns:1fr}.spec>div+div{border-left:0;padding-left:0}}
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
    return '<table class="kv">' + "".join(f"<tr><td>{_e(k)}</td><td>{v}</td></tr>" for k, v in rows) + "</table>"


def _pill(state: str, label: str | None = None) -> str:
    cls, lab = STATE_LABEL.get(state, ("info", state))
    return f'<span class="pill {cls}">{_e(label or lab)}</span>'


def _link(url: str | None, text: str | None = None) -> str:
    return f'<a href="{_e(url)}" target="_blank" rel="noopener">{_e(text or url)}</a>' if url else ""


DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def render(d: dict) -> str:
    """d = launch_review.gather() output."""
    c, st, ap = d["client"], d["setup"], d["autopilot"]
    name = c["name"]
    steps = {s["id"]: s for s in st["steps"]}
    ap_steps = ap.get("steps") or {}
    notes = ap.get("notes") or {}
    blockers = ap.get("blockers") or []
    approved = ap.get("approved_at")
    fixes = [(sid, n) for sid, ns in notes.items() for n in ns if n["level"] == "fix"]
    calls = [(sid, n) for sid, ns in notes.items() for n in ns if n["level"] == "judgment"]
    infos = [(sid, n) for sid, ns in notes.items() for n in ns if n["level"] == "info"]
    title_of = lambda sid: steps.get(sid, {}).get("title") or sid.replace("_", " ").capitalize()

    blocks: list[tuple[str, str, str]] = []  # (id, label/icon, inner)
    def head(label, icon, h2, sub=""):
        return (f'<div class="head reveal"><div class="idx"><span class="n">{{NUM}}</span><span class="ln"></span>'
                f'{_icon(icon)}{_e(label)}</div><h2>{h2}</h2>' + (f'<p>{_e(sub)}</p>' if sub else "") + '</div>')

    # ---- 01 Needs your call
    rows = []
    for b in blockers:
        rows.append(("red", "alert", f"Blocking launch · {b['title']}", _e(b.get("detail") or ""), _pill(b.get("state") or "working")))
    for sid, n in fixes:
        rows.append(("red", "alert", f"Fix · {title_of(sid)}", _e(n["text"]), ""))
    for sid, n in calls:
        rows.append(("amb", "star", f"Your call · {title_of(sid)}", _e(n["text"]), ""))
    for sid, n in infos:
        rows.append(("", "check", f"FYI · {title_of(sid)}", _e(n["text"]), ""))
    review = (d.get("ai_review") or {})
    rv = (f'<p class="muted" style="margin:0 0 14px">AI review of the funnel, agent, messages and booking: '
          f'<b>{_e(review.get("summary"))}</b></p>' if review.get("summary") else "")
    inner = "".join(f'<div class="call"><span class="ib {cls}">{_icon(ic)}</span><div><div class="s">{_e(s)} {p}</div>'
                    f'<div class="t">{t}</div></div></div>' for cls, ic, s, t, p in rows)
    blocks.append(("calls", head("Needs your call", "alert", "What to check before you approve",
                                 "Blockers first, then things that are wrong, then the choices the autopilot made for you."),
                   rv + f'<div class="card reveal">{inner or "<div class=pad>Nothing to flag. Every step is proven by real data.</div>"}</div>'))

    # ---- 02 What the autopilot did
    order = [s["id"] for s in st["steps"]]
    srows = []
    for sid in order:
        s = steps[sid]
        a = ap_steps.get(sid) or {}
        state = "done" if s["done"] else (a.get("state") or "working")
        detail = s.get("proof") if s["done"] and s.get("proof") else a.get("detail") or ""
        srows.append(f'<div class="card srow"><b>{_e(s["title"])}</b>{_pill(state)}'
                     f'<div class="d">{_e(detail)}</div></div>')
    log = list(reversed(ap.get("log") or []))[:60]
    log_html = "".join(f'<li><span class="w">{_e(_when(x["at"]))}</span><span>{_e(x["text"])}</span></li>' for x in log)
    blocks.append(("did", head("What the autopilot did", "check", f'{st["done"]} of {st["total"]} steps done',
                               "Every step of the Marketing Setup checklist, with its proof, and the log of what was done."),
                   f'<div class="steps reveal">{"".join(srows)}</div>'
                   + (f'<div class="card pad reveal" style="margin-top:16px"><h3>Activity log</h3><ul class="log">{log_html}</ul></div>' if log_html else "")))

    # ---- 03 Offer, funnel, booking
    ev_html = "".join(
        f'<div class="card pad"><h3>{_e(e["name"])}</h3>'
        + _kv([("Price", _money_c(e["price_cents"]) + (f' <span class="tline">(anchor {_money_c(e["anchor_price_cents"])})</span>' if e.get("anchor_price_cents") else "")),
               ("Length", f'{e["duration_min"]} min'), ("Spots / month", _e(e.get("spots_per_month") or "")),
               ("Where", _e(e.get("location_text") or e.get("location_type"))), ("Min notice", f'{e["min_notice_hours"]} h')])
        + "</div>" for e in d["event_types"]) or '<div class="card pad">No visit type yet.</div>'
    hours = {}
    for h in d["hours"]:
        hours.setdefault(h["weekday"], []).append(f'{h["start_time"].strftime("%I:%M %p").lstrip("0")}–{h["end_time"].strftime("%I:%M %p").lstrip("0")}')
    hours_html = ", ".join(f"{DAYS[k]} {' & '.join(v)}" for k, v in sorted(hours.items())) or "Not set"
    bs = d.get("booking") or {}
    blocks.append(("offer", head("Offer, funnel and booking", "grid", "What a patient sees",
                                 "Open each link and click through it like a patient would."),
                   f'<div class="g2 reveal"><div class="card pad"><h3>Links</h3>' + _kv([
                       ("Funnel", _link(d["funnel_url"])), ("Funnel on their domain", _link(d.get("funnel_domain_url"))),
                       ("Booking page", _link(d.get("booking_url"))), ("Portal", _link(d.get("portal_url"))),
                       ("Texts + calls from", _e(d["cfg"].get("twilio_number"))),
                       ("Calls forward to", _e(d["cfg"].get("call_forward_number") or c.get("phone"))),
                   ]) + '</div><div class="card pad"><h3>Booking</h3>' + _kv([
                       ("Booking", _pill("done", "On") if bs.get("enabled") else _pill("client", "Off")),
                       ("Calendar", _e(bs.get("calendar_id"))), ("Hours", _e(hours_html)),
                       ("Timezone", _e(bs.get("timezone"))),
                       ("Stripe", ("Connected" if bs.get("stripe_charges_enabled") else "Not connected")),
                       ("Google reviews on page", f'{d["review_count"]} (rating {_e(bs.get("review_rating") or "–")}, {_e(bs.get("review_count") or "–")} on Google)'),
                   ]) + f'</div></div><div class="g2 reveal" style="margin-top:16px">{ev_html}</div>'))

    # ---- 04 Meta ads
    camp = d.get("campaign")
    form = d.get("form") or {}
    cap = d.get("cap") or {}
    meta_rows = _kv([
        ("Page", _e((d["meta_page"] or {}).get("name")) + (f' <span class="tline">({_e(d["cfg"].get("meta_page_id"))})</span>' if d["cfg"].get("meta_page_id") else "")),
        ("Instagram", "Linked" if (d["meta_page"] or {}).get("instagram_id") else "Not linked"),
        ("Ad account", _e((d["meta_ad_account"] or {}).get("name")) + (f' · {_e((d["meta_ad_account"] or {}).get("status"))}' if d["meta_ad_account"] else "")),
        ("Payment method", _e((d["meta_ad_account"] or {}).get("payment") or ("none" if d["meta_ad_account"] else ""))),
        ("Pixel", _e(d["cfg"].get("meta_pixel_id"))),
        ("Ad spend cap", f'${float(cap["cap"]):,.0f} (pauses the campaigns there; starts on launch day)' if cap.get("cap") else "Not set"),
        ("Campaign goal", (f'{_e(d["cfg"].get("campaign_booking_goal"))} {_e(d["cfg"].get("campaign_goal_label") or "bookings")} '
                           + (f'in {_e(d["cfg"].get("campaign_length_days"))} days' if d["cfg"].get("campaign_length_days") else "(ends at the ad budget)"))
                          if d["cfg"].get("campaign_booking_goal") else "Not set"),
    ])
    form_rows = _kv([
        ("Form", _e(form.get("name"))), ("Status", _e(form.get("status"))),
        ("Higher intent", "Yes" if form.get("higher_intent") else ("No" if form else "")),
        ("Questions", _e(", ".join(form.get("questions") or []))),
        ("Thank-you button", f'{_e(form.get("thank_you_button"))} → {_link(form.get("thank_you_url"))}' if form.get("thank_you_url") else ""),
        ("Voice-call consent stamped", _e(_when(d["cfg"].get("voice_consent_meta_since"))) or "At publish"),
        ("Lead relay (Make)", "Connected" if d["cfg"].get("make_scenario_id") and not d["cfg"].get("lead_ads_error") else _e(d["cfg"].get("lead_ads_error") or "Not built")),
    ]) if form or d["cfg"].get("meta_form_id") else '<p class="muted">No Instant Form yet.</p>'
    if camp and not camp.get("error"):
        sets = "".join(
            f'<div class="card pad"><h3>{_e(s["name"])} {_pill("info", s["status"])}</h3>' + _kv([
                ("Budget", _e(s.get("daily_budget") and f'{s["daily_budget"]}/day' or s.get("lifetime_budget") and f'{s["lifetime_budget"]} lifetime' or "Campaign budget")),
                ("Optimizing for", _e(s.get("optimization"))), ("Bid strategy", _e(s.get("bid_strategy"))),
                ("Starts", _e(_when(s.get("start")) or "When published")), ("Ends", _e(_when(s.get("end")) or "No end (stops at the cap)")),
                ("Form / page", _e(json.dumps(s.get("promoted") or {}) if s.get("promoted") else "")),
                ("Targeting", "<br>".join(_e(t) for t in s.get("targeting") or [])),
            ]) + "</div>" for s in camp["adsets"])
        ads = ""
        for a in camp["ads"]:
            img = f'<img src="{_e(a["thumbnail"])}" alt="" loading="lazy">' if a.get("thumbnail") else '<div class="noimg">No preview</div>'
            texts = "".join(f'<div class="copy">{_e(t)}</div>' for t in a.get("primary_text") or [])
            heads = ", ".join(a.get("headlines") or [])
            issues = "".join(f'<div class="pill bad" style="margin-top:6px">{_e(i)}</div>' for i in a.get("review_issues") or [])
            form_ok = "" if not a.get("form_id") or a["form_id"] == d["cfg"].get("meta_form_id") else \
                '<div class="pill warn" style="margin-top:6px">Uses a different Instant Form</div>'
            ads += (f'<div class="card ad">{img}<div><h3>{_e(a["name"])} {_pill("info", a["status"])}</h3>'
                    f'<div class="tline">Headline: {_e(heads) or "–"} · Button: {_e(a.get("cta") or "–")}</div>'
                    f'{texts}{issues}{form_ok}</div></div>')
        camp_html = (f'<div class="card pad reveal"><h3>{_e(camp["name"])} {_pill("info", camp["status"])}</h3>' + _kv([
            ("Objective", _e(camp.get("objective"))),
            ("Budget", _e(camp.get("daily_budget") and f'{camp["daily_budget"]}/day (campaign budget)' or camp.get("lifetime_budget") and f'{camp["lifetime_budget"]} lifetime' or "Set per ad set")),
            ("Bid strategy", _e(camp.get("bid_strategy"))),
            ("Special ad category", _e(", ".join(camp.get("special_ad_categories") or []) or "None")),
            ("Meta review", _e(d.get("campaign_ready_why"))),
        ]) + f'</div><div class="seqh">Ad sets</div><div class="g2 reveal">{sets}</div>'
            f'<div class="seqh">Ads ({len(camp["ads"])})</div><div class="stack reveal">{ads}</div>')
    elif camp and camp.get("error"):
        camp_html = f'<div class="card pad reveal">Couldn\'t read the campaign: {_e(camp["error"])}</div>'
    else:
        camp_html = ('<div class="card pad reveal"><h3>No campaign uploaded yet</h3><p class="muted">Build it with '
                     'build-campaign-plan. After you approve the ads it\'s uploaded paused, Meta reviews it, and it shows here.</p></div>')
    blocks.append(("meta", head("Meta ads", "chart", "The campaign, exactly as Meta has it",
                                "Read live from Meta: budget, targeting, optimization, every ad's copy and review status."),
                   f'<div class="g2 reveal"><div class="card pad"><h3>Account</h3>{meta_rows}</div>'
                   f'<div class="card pad"><h3>Instant Form</h3>{form_rows}</div></div>'
                   f'<div style="margin-top:16px">{camp_html}</div>'))

    # ---- 05 AI agents
    cfg = d["cfg"]
    agent_cards = [
        ("Text agent", "chat", [("Mode", "On" if cfg.get("response_ai_enabled", True) else "Off"),
                                ("What it knows", _e((cfg.get("response_ai_context") or "")[:600]) + ("…" if len(cfg.get("response_ai_context") or "") > 600 else ""))]),
    ]
    if "voice" in steps:
        agent_cards.append(("Voice agent", "users", [
            ("At launch", "Switches on: calls new Meta leads ~3 min after the form (after the consent stamp) and funnel leads who ticked the call box"),
            ("Retell agent", _e(cfg.get("retell_agent_id"))),
            ("Transfers to", _e(cfg.get("call_forward_number") or c.get("phone")))]))
    if "social" in steps:
        agent_cards.append(("DM agent", "chat", [
            ("At launch", "Switches on: answers Facebook + Instagram DMs, backs off 12 h when staff reply"),
            ("Instagram", _e(cfg.get("instagram_account_id") or "Not linked")),
            ("Connected", _e(_when(cfg.get("dm_connected_at"))) or _e(cfg.get("dm_connect_error")))]))
    if "reactivation" in steps:
        agent_cards.append(("Database reactivation", "heart", [
            ("Starts", "At the first ad dollar (check-ins), last call when the budget is spent" if (c.get("service_package") or "growth") == "growth" else "At Approve launch"),
            ("Lists on file", f'{d["react_contacts"]} contacts')]))
    blocks.append(("agents", head("AI agents", "users", "Who talks to the clinic's leads",
                                  "Nothing below calls or messages a real lead until you approve launch."),
                   '<div class="g2 reveal">' + "".join(f'<div class="card pad"><h3>{_e(t)}</h3>{_kv(r)}</div>' for t, _, r in agent_cards) + "</div>"))

    # ---- 06 Messages
    seqs: dict[str, list] = {}
    for m in d["messages"]:
        seqs.setdefault(m["sequence_key"], []).append(m)
    msg_html = "".join(
        f'<div class="seqh">{_e(k.replace("_", " "))}</div>' + "".join(
            f'<div class="mrow"><div class="l">{_e(m["label"])}<br><span class="tline">{_e(m["channel"])}</span></div>'
            f'<div class="msg">{_e(m["body"])}</div></div>' for m in v)
        for k, v in seqs.items())
    blocks.append(("messages", head("Messages", "chat", "Every automated text",
                                    "Confirmations, reminders, no-show, cancellation and follow-ups, as they'll be sent."),
                   f'<div class="card pad reveal">{msg_html or "No messages yet."}</div>'))

    # ---- 07 Organic
    if "organic" in steps or d["organic"]:
        org = "".join(f'<div class="mrow"><div class="l">{_e(_when(p["scheduled_at"]))}<br><span class="tline">{_e(p["media_type"])} · {_e(p["status"])}</span></div>'
                      f'<div><b>{_e(p.get("label") or "")}</b><div class="copy">{_e(p["caption"])}</div></div></div>' for p in d["organic"])
        blocks.append(("organic", head("Organic posts", "layers", f'{len(d["organic"])} posts scheduled',
                                       "Posted by the OS to their Facebook Page and Instagram, one every 3 days."),
                       f'<div class="card pad reveal">{org or "Nothing queued yet: the approved creatives get queued at the end of build-campaign-plan."}</div>'))

    # ---- 08 Test
    t = (ap.get("data") or {}).get("test") or {}
    if t:
        texts = "".join(f'<div class="mrow"><div class="l">{_e(x.get("stage") or "text")}</div><div class="msg">{_e(x["body"])}</div></div>'
                        for x in t.get("texts") or [])
        blocks.append(("test", head("End-to-end test", "rocket", "Passed" if t.get("passed") else ("Failed" if t.get("failed_at") else "Running"),
                                    "A fake Meta lead and a booking on your test number, through the real flow, then cleaned up."),
                       f'<div class="card pad reveal">' + "".join(f'<p class="muted" style="margin:0 0 6px">{_e(s)}</p>' for s in t.get("steps") or [])
                       + (texts or "<p class=muted>No texts recorded yet.</p>") + "</div>"))

    # ---- 09 Still finishing
    later = [s for s in st["steps"] if not s["done"] and s["id"] not in {b["id"] for b in blockers}
             and (ap_steps.get(s["id"]) or {}).get("state") != "approval"]
    if later:
        blocks.append(("later", head("Still finishing", "layers", "Finishes after launch, doesn't block it"),
                       '<div class="steps reveal">' + "".join(
                           f'<div class="card srow"><b>{_e(s["title"])}</b>{_pill((ap_steps.get(s["id"]) or {}).get("state") or "working")}'
                           f'<div class="d">{_e((ap_steps.get(s["id"]) or {}).get("detail") or "")}</div></div>' for s in later) + "</div>"))

    # ---- 10 Approve
    mail = d.get("go_live_email") or {}
    can = not [b for b in blockers if b["id"] != "campaign" or not cfg.get("meta_campaign_id")]
    on_click = ["Ticks \"Review what the AI built\""]
    if "voice" in steps:
        on_click.append("Switches the voice agent on")
    if "social" in steps:
        on_click.append("Switches the DM agent on")
    on_click.append("Publishes the campaign as soon as Meta has approved every ad (now, if it already has), starts the ad "
                    "spend cap from today and stamps the form's call consent")
    on_click.append(f"Emails {mail.get('to') or 'the client'} that they're live (below)")
    if approved:
        status = (f'<p class="lead" style="margin:0">Approved {_e(_when(approved))}. '
                  + ("Published " + _e(_when(ap.get("published_at"))) if ap.get("published_at")
                     else "Publishing as soon as Meta approves the ads" + (f' ({_e(ap.get("publish_wait"))})' if ap.get("publish_wait") else "")) + ".</p>")
        actions = ""
    else:
        status = "" if can else f'<p class="lead" style="margin:0 0 10px;color:var(--red)">Not ready yet: {len(blockers)} blocking step(s) above.</p>'
        actions = (f'<button class="btn" id="approve" {"" if can else "disabled"}>{_icon("rocket")} Approve launch</button>'
                   '<div class="ok" id="aOk">Approved. Going live now (refresh to see the status).</div><div class="err" id="aErr"></div>'
                   '<h3 style="margin:26px 0 0">Something to change first?</h3>'
                   '<textarea id="chg" placeholder="What should change before launch? It goes on your To-Do list."></textarea>'
                   '<button class="btn sec" id="changes">Send changes to my To-Do</button><div class="ok" id="cOk">Saved to your To-Do list.</div>')
    blocks.append(("approve", head("Approve launch", "rocket", "One click and it's live" if not approved else "Launch approved"),
                   f'<div class="card approve reveal{"" if can or approved else " blocked"}">{status}'
                   f'<h3>What Approve launch does</h3><ul class="ticks">{"".join(f"<li>{_e(x)}</li>" for x in on_click)}</ul>'
                   f'<div class="seqh">The go-live email · to {_e(mail.get("to") or "no email on file")}</div>'
                   f'<div class="copy"><b>{_e(mail.get("subject"))}</b>\n\n{_e(mail.get("body"))}</div>'
                   f'<div style="margin-top:20px">{actions}</div></div>'))

    parts = []
    for i, (sid, h, inner) in enumerate(blocks):
        parts.append(f'<section id="{sid}"{" class=alt" if i % 2 == 0 else ""}><div class="wrap">'
                     f'{h.replace("{NUM}", "%02d" % (i + 1))}{inner}</div></section>')

    ready_v = ("<span class='st-good'><span class='sdot'></span>Approved</span>" if approved else
               "<span class='st-good'><span class='sdot'></span>Ready to approve</span>" if can else
               f"<span class='st-warn'><span class='sdot'></span>{len(blockers)} blocking</span>")
    logo = (c.get("logo_url") or "").strip()
    lock = (f'<img src="{_e(logo)}" alt="">' if logo else "") + f'<span class="cn">{_e(name)}</span>'
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow"><meta name="theme-color" content="#070c1f">
<title>{_e(name)} · Launch review</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Share+Tech+Mono&display=swap" rel="stylesheet">
<style>{REPORT_CSS}{EXTRA_CSS}</style></head><body>
<div class="bar"><div class="wrap"><span class="dot"></span><b>Launch Review · internal</b><span class="r">Built {_e(datetime.now(ET).strftime("%b %d, %I:%M %p"))} ET</span></div></div>
<header class="hero"><div class="orb"></div><div class="wrap">
  <div class="lockup reveal">{lock}<span class="x">×</span><span class="dg">DigiGrowth</span></div>
  <div class="kicker reveal">Service delivery autopilot</div>
  <h1 class="reveal">{_e(name)} is <span class="grad">{"live" if ap.get("published_at") else "ready for your sign-off" if can else "almost ready"}</span></h1>
  <p class="lead reveal">Everything the autopilot set up, every choice it made for you, and the Meta settings, in one place. Read the first section, open the links, then approve at the bottom.</p>
  <div class="spec reveal">
    <div><div class="k">Status</div><div class="v">{ready_v}</div></div>
    <div><div class="k">Steps</div><div class="v">{st["done"]} of {st["total"]} done</div></div>
    <div><div class="k">Needs your call</div><div class="v hl">{len(fixes)} to fix · {len(calls)} to confirm</div></div>
  </div>
</div></header>
{"".join(parts)}
<footer><div class="wrap"><span>Internal launch review for {_e(name)}. Don't send this page to the client.</span><span>DigiGrowth OS</span></div></footer>
<script>
(function(){{
var els=document.querySelectorAll('.reveal');
if('IntersectionObserver' in window){{var io=new IntersectionObserver(function(es){{es.forEach(function(e){{if(e.isIntersecting){{e.target.classList.add('in');io.unobserve(e.target)}}}})}},{{threshold:0.04}});els.forEach(function(el){{io.observe(el)}})}}else{{els.forEach(function(el){{el.classList.add('in')}})}}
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
