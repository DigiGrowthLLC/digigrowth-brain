"""Launch review page = the client's launch plan (Dylan, 2026-12-03).

One page, two views:
  internal (default)  what Dylan reads before he clicks Approve launch: every
                      section also shows a "For Dylan" box (fixes, calls,
                      step statuses), the Approve button and the activity log.
  ?view=client        the same document with everything internal hidden, for
                      the launch call: Dylan screen-shares it and walks the
                      client through it, so every sentence is plain language.

Layout (Dylan, 2026-12-03, third pass: "make it look way better, I'll present
it to my client"): a light, document-style page, a sticky contents list on
the left, one chapter per part of the service in the order a patient goes
through it:

  1 Campaign        every campaign + ad set setting read live from Meta
  2 Ads             each ad as it shows in the feed, with all its copy
  3 Lead form       intro, questions, thank-you screen, where the lead goes
  4 Landing page    funnel + domain
  5 Texting         every text, in order, with when it goes out
  6 Calls           a typical call built from the voice script
  7 Booking         the visit, the booking page, hours, payments, reviews
  8 Social media    DM agent + every organic post
  9 Reactivation    every reactivation text as a patient reads it
  10 Tracking and reports
  11 Launch         internal: checks + Approve; client: what happens on launch day

AI review / test notes go to the chapter they talk about by their "Funnel:",
"Text agent:" ... prefix (REVIEW_ROUTES). Served at /launch-review/<slug>
(routers/launch_review.py), unguessable slug, noindex.
"""
from __future__ import annotations

import html as _html
import re
from datetime import datetime
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

STATE_LABEL = {
    "done": ("good", "Done"), "approval": ("good", "Ready at launch"), "working": ("info", "In progress"),
    "browser": ("info", "In progress"), "client": ("warn", "Waiting on the client"),
    "waiting": ("warn", "Waiting"), "dylan": ("bad", "Needs you"), "error": ("bad", "Problem"),
}
# Worst first: a chapter shows the worst state of its steps.
SEVERITY = ["error", "dylan", "client", "waiting", "browser", "working", "approval", "done"]

# (key, title, what it is in plain words (both views), setup step ids)
STAGES = [
    ("campaign", "Campaign", "Who sees your ads, where, and how the budget is spent. These are the exact settings in your Meta ad account.",
     ["meta_access", "campaign_goal", "campaign", "ad_cap"]),
    ("ads", "Ads", "The ads people near you will see on Facebook and Instagram, exactly as they'll appear in the feed.",
     []),
    ("leadform", "Lead form", "Tapping an ad opens this short form right inside Facebook or Instagram. Nothing to load, so more people finish it.",
     ["lead_form"]),
    ("funnel", "Landing page", "Your landing page, where people learn more about the visit and book.",
     ["dns"]),
    ("texting", "Texting", "Every new lead gets a text right away. Here is every message, in the order they get it.",
     ["a2p"]),
    ("calls", "Calls", "New leads from the ads also get a phone call about 3 minutes after they sign up.",
     ["voice"]),
    ("booking", "Booking", "Where patients pick a time that's open on your calendar, and pay if the visit is paid.",
     ["calendar", "booking", "booking_domain", "reviews"]),
    ("social", "Social media", "Your Facebook and Instagram messages get answered, and your pages stay active with regular posts.",
     ["social", "organic_access", "organic"]),
    ("reactivation", "Reactivation", "We reach back out to past patients and people who asked but never booked. Here is what they get.",
     ["lists", "reactivation"]),
    ("analytics", "Tracking and reports", "How results are measured, and how you see them.",
     ["pixel"]),
    ("launch", "Launch", "What happens on launch day.",
     ["autobuild", "review", "test", "golive"]),
]
# Chapters shown only when the client has one of these steps (package / services).
OPTIONAL = {"campaign": {"campaign", "meta_access"}, "ads": {"campaign"}, "leadform": {"lead_form"},
            "calls": {"voice"}, "social": {"social", "organic", "organic_access"},
            "reactivation": {"lists", "reactivation"}}

# Review / test notes start with "<Area>: ...": route them to the chapter they're about. First match wins.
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

SEQ_ORDER = ["prospect_followup", "appointment_reminder", "no_show", "cancellation"]
# sequence_key -> (title, when each SMS goes out, in step order)
SEQ_TITLES = {
    "prospect_followup": ("If they don't book yet", ["3 hours after the first text", "24 hours later", "3 days later", "7 days later"]),
    "appointment_reminder": ("Once they book: confirmation and reminders", ["Right after booking", "24 hours before", "6 hours before", "1 hour before"]),
    "no_show": ("If they miss the visit", ["Right after the missed visit", "3 hours later", "24 hours later"]),
    "cancellation": ("If they cancel", ["Right after they cancel", "3 hours later", "24 hours later"]),
}

# Meta's codes in plain words.
OBJECTIVE = {"OUTCOME_LEADS": "Leads", "OUTCOME_SALES": "Sales", "OUTCOME_TRAFFIC": "Traffic",
             "OUTCOME_AWARENESS": "Awareness", "OUTCOME_ENGAGEMENT": "Engagement", "LEAD_GENERATION": "Leads"}
BID = {"LOWEST_COST_WITHOUT_CAP": "Highest volume: the most leads for the budget",
       "LOWEST_COST_WITH_BID_CAP": "Bid cap", "COST_CAP": "Cost per result goal", "LOWEST_COST_WITH_MIN_ROAS": "ROAS goal"}
OPT = {"LEAD_GENERATION": "Maximize number of leads", "QUALITY_LEAD": "Maximize number of conversion leads",
       "OFFSITE_CONVERSIONS": "Maximize conversions", "LINK_CLICKS": "Link clicks", "LANDING_PAGE_VIEWS": "Landing page views"}
DEST = {"ON_AD": "Instant Form (stays on Facebook / Instagram)", "WEBSITE": "Website", "MESSENGER": "Messenger",
        "ON_POST": "Post", "UNDEFINED": "Not set"}
STATUS = {"ACTIVE": "Active", "PAUSED": "Paused (waiting for launch)", "CAMPAIGN_PAUSED": "Paused (waiting for launch)",
          "ADSET_PAUSED": "Paused (waiting for launch)", "PENDING_REVIEW": "In Meta's review", "IN_PROCESS": "In Meta's review",
          "PREAPPROVED": "In Meta's review", "DISAPPROVED": "Rejected by Meta", "WITH_ISSUES": "Has issues"}
APPROVED = {"ACTIVE", "PAUSED", "CAMPAIGN_PAUSED", "ADSET_PAUSED"}

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

CSS = """
:root{--bg:#070c1f;--bg2:#0b1230;--ink:#eef2ff;--ink2:#c9d2ef;--muted:#94a0c4;--dim:#5d6a92;--line:rgba(148,170,255,.13);--line2:rgba(148,170,255,.22);
--card:linear-gradient(180deg,rgba(255,255,255,.045),rgba(255,255,255,.015));
--blue:#3a7bd5;--cyan:#5fd4ff;--violet:#8f7bff;--amber:#f5a524;--green:#34d399;--red:#ff7b7b;color-scheme:dark}
*{box-sizing:border-box}
html{scroll-behavior:smooth;scroll-padding-top:20px}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 'Space Grotesk',Inter,system-ui,sans-serif;-webkit-font-smoothing:antialiased;overflow-x:hidden}
body::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:0;
background-image:linear-gradient(rgba(148,170,255,.045) 1px,transparent 1px),linear-gradient(90deg,rgba(148,170,255,.045) 1px,transparent 1px);
background-size:64px 64px;mask-image:linear-gradient(180deg,#000,rgba(0,0,0,.35) 60%,rgba(0,0,0,.15));-webkit-mask-image:linear-gradient(180deg,#000,rgba(0,0,0,.35) 60%,rgba(0,0,0,.15))}
body>*{position:relative;z-index:1}
h1,h2,h3,h4{font-family:'Space Grotesk',sans-serif;letter-spacing:-.015em;margin:0}
a{color:var(--cyan);text-decoration:none}a:hover{text-decoration:underline}
.mono{font-family:'Share Tech Mono',monospace;letter-spacing:.14em;text-transform:uppercase}
.top{background:rgba(5,9,25,.85);backdrop-filter:blur(8px);border-bottom:1px solid var(--line);font-family:'Share Tech Mono',monospace;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim)}
.top .in{max-width:1180px;margin:0 auto;padding:11px 28px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
.top b{color:var(--ink);font-weight:400;display:flex;align-items:center;gap:10px}
.top b:before{content:"";width:7px;height:7px;border-radius:50%;background:var(--green);box-shadow:0 0 10px var(--green)}
.top a.view{color:var(--cyan);border:1px solid rgba(95,212,255,.35);padding:4px 12px;border-radius:8px;margin-left:10px}
.hero{position:relative;padding:64px 0 60px;overflow:hidden;border-bottom:1px solid var(--line)}
.orb{position:absolute;width:640px;height:640px;border-radius:50%;filter:blur(110px);opacity:.32;background:radial-gradient(circle,var(--blue),transparent 65%);top:-300px;right:-120px}
.hero .in{max-width:1180px;margin:0 auto;padding:0 28px;position:relative}
.lock{display:inline-flex;align-items:center;gap:14px;padding:8px 16px 8px 10px;border:1px solid var(--line2);border-radius:10px;background:rgba(255,255,255,.03);margin-bottom:30px;font-weight:600}
.lock img{height:34px;max-width:150px;object-fit:contain;background:#fff;border-radius:7px;padding:4px 8px}
.lock .x{color:var(--dim);font-family:'Share Tech Mono',monospace}
.kicker{font-family:'Share Tech Mono',monospace;color:var(--cyan);font-size:12.5px;letter-spacing:.16em;text-transform:uppercase}
.hero h1{font-size:clamp(32px,4.6vw,54px);line-height:1.06;font-weight:700;max-width:900px;letter-spacing:-.03em;margin-top:14px}
.grad{background:linear-gradient(90deg,var(--cyan),var(--blue) 55%,var(--violet));-webkit-background-clip:text;background-clip:text;color:transparent}
.hero p.lead{font-size:17px;color:var(--muted);max-width:740px;margin:18px 0 0}
.keys{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));margin-top:40px;border-top:1px solid var(--line2);border-bottom:1px solid var(--line)}
.key{padding:16px 18px 18px 0}.key+.key{padding-left:18px;border-left:1px solid var(--line)}
.key .k{font-family:'Share Tech Mono',monospace;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim)}
.key .v{font-size:19px;font-weight:600;margin-top:5px;line-height:1.3}
.journey{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:28px;font-size:14px}
.journey span.s{border:1px solid rgba(95,212,255,.28);background:rgba(58,123,213,.12);border-radius:99px;padding:6px 14px;color:var(--ink)}
.journey span.a{color:var(--cyan);opacity:.7}
.layout{max-width:1180px;margin:0 auto;padding:44px 28px 80px;display:grid;grid-template-columns:210px minmax(0,1fr);gap:40px}
nav.toc{position:sticky;top:24px;align-self:start;font-size:14.5px}
nav.toc .h{font-family:'Share Tech Mono',monospace;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);margin-bottom:10px}
nav.toc a{display:flex;gap:10px;padding:7px 10px;border-radius:8px;color:var(--muted);text-decoration:none;border:1px solid transparent}
nav.toc a:hover{color:var(--ink);background:rgba(255,255,255,.03);border-color:var(--line)}
nav.toc a .n{color:var(--cyan);font-family:'Share Tech Mono',monospace;width:20px}
nav.toc a .d{width:7px;height:7px;border-radius:50%;margin-left:auto;align-self:center}
.d.bad{background:var(--red);box-shadow:0 0 8px var(--red)}.d.warn{background:var(--amber);box-shadow:0 0 8px var(--amber)}
main{min-width:0}
.chapter{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:38px 42px;margin-bottom:26px;box-shadow:inset 0 1px 0 rgba(255,255,255,.05)}
.ch-head{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.ch-no{font-family:'Share Tech Mono',monospace;color:var(--cyan);font-size:13px;letter-spacing:.16em;display:flex;align-items:center;gap:12px}
.ch-no:after{content:"";width:40px;height:1px;background:linear-gradient(90deg,var(--cyan),transparent)}
.ch-head h2{font-size:clamp(24px,3vw,32px);font-weight:700;letter-spacing:-.025em;width:100%;margin-top:8px}
.ch-head .ionly{position:absolute;right:0}
.ch-head{position:relative}
.ch-sub{color:var(--muted);font-size:16.5px;margin:8px 0 26px;max-width:680px}
.pill{display:inline-flex;align-items:center;padding:3px 11px;border-radius:99px;font-size:12.5px;font-weight:600;white-space:nowrap;border:1px solid var(--line2)}
.pill.good{color:var(--green);border-color:rgba(52,211,153,.35);background:rgba(52,211,153,.08)}
.pill.warn{color:var(--amber);border-color:rgba(245,165,36,.35);background:rgba(245,165,36,.08)}
.pill.bad{color:var(--red);border-color:rgba(255,123,123,.35);background:rgba(255,123,123,.08)}
.pill.info{color:var(--cyan);border-color:rgba(95,212,255,.3);background:rgba(95,212,255,.07)}
.internal{border:1px solid rgba(245,165,36,.3);background:rgba(245,165,36,.05);border-radius:14px;padding:18px 20px;margin-bottom:26px}
.internal .lab{font-family:'Share Tech Mono',monospace;font-size:11.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--amber);margin-bottom:10px;display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
.internal .lab span{color:var(--dim);letter-spacing:.06em}
.note{padding:10px 14px;border-radius:10px;font-size:15px;margin-bottom:8px;background:rgba(255,255,255,.025);border:1px solid var(--line)}
.note b{font-family:'Share Tech Mono',monospace;font-size:11px;font-weight:400;letter-spacing:.12em;text-transform:uppercase;display:block;margin-bottom:2px}
.note.fix{border-color:rgba(255,123,123,.3);background:rgba(255,123,123,.06)}.note.fix b{color:var(--red)}
.note.call{border-color:rgba(245,165,36,.3)}.note.call b{color:var(--amber)}
.note.info{color:var(--muted)}.note.info b{color:var(--dim)}
.steps{margin-top:6px}
.step{display:flex;justify-content:space-between;align-items:flex-start;gap:14px;padding:9px 0;border-top:1px dashed rgba(245,165,36,.2);font-size:14.5px}
.step:first-child{border-top:0}
.step .t{font-weight:600}.step .dt{color:var(--muted);font-size:13.5px}
.block{margin-top:28px}
.block>h3{font-size:19px;font-weight:600;margin-bottom:4px}
.block>p.h{color:var(--muted);font-size:14.5px;margin:0 0 14px}
.spec{display:grid;grid-template-columns:200px minmax(0,1fr);border:1px solid var(--line);border-radius:14px;overflow:hidden;background:rgba(255,255,255,.015)}
.spec>div{padding:12px 18px;border-top:1px solid var(--line);font-size:15px}
.spec>div:nth-child(-n+2){border-top:0}
.spec .k{color:var(--muted)}
.spec .grp{grid-column:1/-1;background:rgba(58,123,213,.1);font-family:'Share Tech Mono',monospace;font-size:11.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--cyan);padding:9px 18px}
.muted{color:var(--muted)}.small{font-size:13.5px}
.empty{border:1px dashed var(--line2);border-radius:14px;padding:22px;color:var(--muted);text-align:center;font-size:15px}
/* Facebook-style ad (white, like the real feed) */
.ads{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:22px}
.fb{border-radius:12px;background:#fff;color:#050505;overflow:hidden;display:flex;flex-direction:column;box-shadow:0 10px 30px rgba(0,0,0,.35);font-family:Inter,system-ui,sans-serif}
.fb-h{display:flex;gap:10px;align-items:center;padding:12px 14px}
.fb-av{width:40px;height:40px;border-radius:50%;background:var(--blue);color:#fff;display:grid;place-items:center;font-weight:700;overflow:hidden;flex:none}
.fb-av img{width:100%;height:100%;object-fit:cover}
.fb-h b{font-size:15px;display:block;line-height:1.2}.fb-h span{font-size:12.5px;color:#65676b}
.fb-t{padding:0 14px 12px;font-size:14.5px;white-space:pre-wrap;line-height:1.5}
.fb-t.clip{max-height:9.2em;overflow:hidden;position:relative}
.fb-t.clip:after{content:"";position:absolute;left:0;right:0;bottom:0;height:2.5em;background:linear-gradient(transparent,#fff)}
.more{border:0;background:none;color:#65676b;font:600 13.5px Inter,sans-serif;padding:0 14px 10px;cursor:pointer;text-align:left}
.fb-m{position:relative;background:#eef1f6}
.fb-m img{width:100%;display:block;max-height:560px;object-fit:contain}
.fb-m .ph{height:240px;display:grid;place-items:center;color:#65676b;font-size:14px}
.fb-m .vid{position:absolute;top:10px;left:10px;font-size:11.5px;font-weight:700;padding:3px 9px;border-radius:6px;background:rgba(0,0,0,.65);color:#fff}
.fb-f{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:12px 14px;background:#f0f2f5}
.fb-f .u{font-size:12px;color:#65676b;text-transform:uppercase}.fb-f b{font-size:15px;line-height:1.3}
.btn-fb{background:#e2e5ea;color:#050505;font-weight:600;font-size:14px;padding:8px 14px;border-radius:7px;white-space:nowrap}
.fb-meta{padding:12px 14px;border-top:1px solid #e4e6eb;font-size:13.5px;margin-top:auto}
.fb-meta .row{display:flex;justify-content:space-between;gap:10px;align-items:center}
.fb-meta .muted{color:#65676b}
.alt{margin-top:10px;padding:10px 12px;background:#f5f7fa;border-radius:10px;white-space:pre-wrap;font-size:13.5px}
.alt .l{display:block;font-size:11.5px;font-weight:700;color:#65676b;text-transform:uppercase;letter-spacing:.05em;margin-bottom:3px}
.fb .pill.good{background:#e7f6ef;color:#047857;border-color:transparent}.fb .pill.warn{background:#fdf3e3;color:#b45309;border-color:transparent}
.fb .pill.bad{background:#fdecec;color:#c62828;border-color:transparent}
/* phone screens (lead form, white like Facebook's) */
.screens{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:18px}
.fscr{border-radius:22px;padding:22px 20px;background:#fff;color:#050505;box-shadow:0 10px 30px rgba(0,0,0,.35);font:14.5px/1.5 Inter,system-ui,sans-serif;overflow-wrap:anywhere}
.fscr .lab{font-size:11.5px;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:#1b74e4;margin-bottom:10px}
.fscr h4{font:600 17px/1.3 Inter,sans-serif;margin-bottom:8px}
.fscr .muted{color:#65676b}.fscr a{color:#1b74e4}
.fscr ul,.fscr ol{margin:6px 0 0;padding-left:20px}.fscr li{margin-bottom:6px}
.opts{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 4px}
.opts span{border:1px solid #ccd0d5;border-radius:99px;padding:2px 10px;font-size:12.5px;color:#333}
.fbtn{display:block;text-align:center;background:#1b74e4;color:#fff;border-radius:9px;padding:10px;font-weight:600;margin-top:14px}
/* live page previews, like the blueprint */
.devices{position:relative;padding-right:200px;margin-top:6px;min-height:650px}
.browser{border-radius:12px;overflow:hidden;background:#fff;box-shadow:0 40px 90px rgba(0,0,0,.55);border:1px solid rgba(255,255,255,.12)}
.bar3{display:flex;align-items:center;gap:7px;padding:10px 14px;background:#e9ebf0}
.bar3 i{width:11px;height:11px;border-radius:50%;background:#ff5f57;display:inline-block}
.bar3 i:nth-child(2){background:#febc2e}.bar3 i:nth-child(3){background:#28c840}
.bar3 .url{margin-left:12px;flex:1;background:#fff;border-radius:7px;padding:5px 12px;font:12px Inter,system-ui,sans-serif;color:#555;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.vp{position:relative;width:100%;aspect-ratio:1280/760;overflow:hidden;background:#fff}
.vp iframe{position:absolute;top:0;left:0;width:1280px;height:760px;border:0;transform-origin:0 0}
.dphone{position:absolute;right:0;top:110px;width:250px;padding:10px;border-radius:40px;background:linear-gradient(145deg,#2a3150,#0b1024);box-shadow:0 40px 90px rgba(0,0,0,.55),inset 0 0 0 1.5px rgba(255,255,255,.12)}
.dphone:before{content:"";position:absolute;top:17px;left:50%;transform:translateX(-50%);width:70px;height:20px;border-radius:12px;background:#000;z-index:2}
.dscreen{border-radius:31px;overflow:hidden;background:#fff;height:500px;position:relative}
.dscreen iframe{position:absolute;top:0;left:0;width:375px;border:0;transform-origin:0 0}
.pvs{display:flex;flex-wrap:wrap;gap:26px}
.pv{flex:none}.pv .lab{font-family:'Share Tech Mono',monospace;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);margin-bottom:8px}
.pv iframe{border:0;border-radius:12px;background:#fff;box-shadow:0 20px 50px rgba(0,0,0,.45);display:block}
.adrow{padding:26px 0;border-top:1px solid var(--line)}.adrow:first-child{border-top:0;padding-top:0}
.adrow .hd{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:16px}
.adrow .hd h4{font-size:17px}
.adrow .copyv{flex:1;min-width:260px}
.adrow .alt{background:rgba(255,255,255,.025);border:1px solid var(--line);color:var(--ink2);margin-top:0;margin-bottom:10px}
.adrow .alt .l{color:var(--dim);font-family:'Share Tech Mono',monospace;font-weight:400;letter-spacing:.12em}
@media(max-width:980px){.devices{padding-right:0;min-height:0}.devices .browser{display:none}.dphone{position:relative;top:0;margin:0 auto}}
.shots{display:flex;flex-wrap:wrap;gap:20px}
.shots figure{margin:0;flex:1 1 220px;max-width:300px}
.shots .lab{font-family:'Share Tech Mono',monospace;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);margin-bottom:8px}
.shots img{width:100%;border-radius:14px;display:block;background:#fff;box-shadow:0 20px 50px rgba(0,0,0,.45)}
/* message threads */
.thread{border:1px solid var(--line);border-radius:16px;padding:20px 22px;margin-top:16px;background:rgba(255,255,255,.015)}
.thread h4{font-size:17px}.thread p.h{color:var(--muted);font-size:14px;margin:2px 0 6px}
.msg{display:grid;grid-template-columns:170px minmax(0,1fr);gap:16px;padding:12px 0;border-top:1px solid var(--line);align-items:start}
.thread h4+.msg,.thread p.h+.msg{border-top:0}
.msg .w{font-family:'Share Tech Mono',monospace;font-size:11.5px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);padding-top:11px}
.bub{background:rgba(58,123,213,.12);border:1px solid rgba(95,212,255,.18);border-radius:16px 16px 16px 4px;padding:10px 15px;font-size:15px;white-space:pre-wrap;max-width:560px;line-height:1.5}
.mf{background:rgba(95,212,255,.15);color:var(--cyan);border-radius:5px;padding:0 5px;font-size:.92em;font-weight:600}
/* call transcript */
.convo{display:flex;flex-direction:column;gap:8px;max-width:680px}
.cv{max-width:80%;padding:10px 15px;border-radius:16px;font-size:15px;line-height:1.5}
.cv .who{display:block;font-family:'Share Tech Mono',monospace;font-size:10.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--dim);margin-bottom:2px}
.cv.a{background:rgba(58,123,213,.12);border:1px solid rgba(95,212,255,.18);align-self:flex-start;border-bottom-left-radius:4px}
.cv.p{background:rgba(255,255,255,.04);border:1px solid var(--line);align-self:flex-end;border-bottom-right-radius:4px}
.bul{margin:0;padding-left:20px;color:var(--ink2)}.bul li{margin-bottom:6px}
.posts{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:16px}
.post{border:1px solid var(--line2);border-radius:14px;overflow:hidden;background:var(--bg2)}
.post img,.post video{width:100%;aspect-ratio:1/1;object-fit:cover;display:block;background:#070c1f}
.post .ph{aspect-ratio:1/1;display:grid;place-items:center;color:var(--dim);font-size:13px}
.post .c{padding:12px 14px;font-size:13.5px;white-space:pre-wrap}
.post .when{font-family:'Share Tech Mono',monospace;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);margin-bottom:4px}
details{margin-top:16px;border:1px solid var(--line);border-radius:12px;background:rgba(255,255,255,.015)}
details>summary{cursor:pointer;padding:12px 16px;font-weight:600;font-size:14.5px;color:var(--cyan);list-style:none}
details>summary::-webkit-details-marker{display:none}
details>summary:before{content:"+ "}details[open]>summary:before{content:"- "}
details .di{padding:0 16px 16px}
.copy{white-space:pre-wrap;font-size:13.5px;background:rgba(255,255,255,.025);border:1px solid var(--line);border-radius:10px;padding:14px;color:var(--ink2);max-height:520px;overflow:auto}
.chg{margin-top:26px;background:none;border:1px dashed var(--line2);color:var(--muted);padding:8px 14px;border-radius:9px;cursor:pointer;font:500 13.5px 'Space Grotesk',sans-serif}
.chg:hover{color:var(--ink);border-color:var(--cyan)}
.ok{display:none;color:var(--green);margin-left:10px;font-size:14px}.err{display:none;color:var(--red);margin-top:10px}
.approve{border:1px solid rgba(52,211,153,.35);background:linear-gradient(180deg,rgba(52,211,153,.1),rgba(52,211,153,.02));border-radius:16px;padding:24px 26px;margin-top:22px}
.approve.blocked{border-color:rgba(255,123,123,.3);background:linear-gradient(180deg,rgba(255,123,123,.07),rgba(255,123,123,.01))}
.approve ul{margin:8px 0 0;padding-left:20px}
.btn{display:inline-flex;align-items:center;gap:8px;padding:13px 22px;border-radius:10px;border:0;font:600 15px 'Space Grotesk',sans-serif;cursor:pointer;background:linear-gradient(90deg,#34d399,#3a7bd5);color:#04101f}
.btn[disabled]{opacity:.45;cursor:not-allowed}.btn.sec{background:transparent;color:var(--ink);border:1px solid var(--line2)}
textarea{width:100%;min-height:80px;margin:10px 0;padding:12px;border-radius:10px;border:1px solid var(--line2);background:rgba(255,255,255,.03);color:var(--ink);font:15px 'Space Grotesk',sans-serif}
.log{list-style:none;margin:0;padding:0}
.log li{display:grid;grid-template-columns:120px minmax(0,1fr);gap:14px;padding:7px 0;border-top:1px solid var(--line);font-size:14px}
.log li:first-child{border-top:0}.log .w{color:var(--dim);font-size:13px}
footer{max-width:1180px;margin:0 auto;padding:0 28px 50px;color:var(--dim);font-size:13px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
body.client .internal,body.client .chg,body.client .ionly{display:none!important}
@media(max-width:980px){.layout{grid-template-columns:1fr}nav.toc{display:none}.chapter{padding:28px 22px}
.key+.key{padding-left:0;border-left:0}.spec{grid-template-columns:1fr}.spec .k{border-top:1px solid var(--line);padding-bottom:2px;font-size:13px}
.spec .v{border-top:0!important;padding-top:0}.msg{grid-template-columns:1fr;gap:6px}.msg .w{padding-top:0}}
@media print{nav.toc,.chg,.top a.view{display:none}.layout{grid-template-columns:1fr}.chapter{break-inside:avoid-page}}
"""


def _e(v) -> str:
    return _html.escape("" if v is None else str(v))


def _when(v) -> str:
    """'Dec 3, 9:40 AM' (ET) from an ISO string or datetime; '' when empty."""
    if not v:
        return ""
    try:
        dt = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("+0000", "+00:00"))
    except ValueError:
        try:
            dt = datetime.strptime(str(v), "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            return str(v)
    if dt.tzinfo:
        dt = dt.astimezone(ET)
    return f"{dt.strftime('%b')} {dt.day}, {dt.strftime('%I:%M %p').lstrip('0')}"


def _money_c(cents) -> str:
    return "Free" if not cents else f"${cents / 100:,.0f}"


def _spec(rows: list, raw: bool = True) -> str:
    """Label/value grid. A row whose value is None and label starts with '#' is a group heading."""
    out = ""
    for k, v in rows:
        if k.startswith("#"):
            out += f'<div class="grp">{_e(k[1:])}</div>'
        elif v not in (None, ""):
            out += f'<div class="k">{_e(k)}</div><div class="v">{v if raw else _e(v)}</div>'
    return f'<div class="spec">{out}</div>' if out else ""


def _pill(state: str, label: str | None = None) -> str:
    cls, lab = STATE_LABEL.get(state, ("info", state))
    return f'<span class="pill {cls}">{_e(label or lab)}</span>'


def _link(url: str | None, text: str | None = None) -> str:
    return f'<a href="{_e(url)}" target="_blank" rel="noopener">{_e(text or url)}</a>' if url else ""


def _fold(summary: str, inner: str, internal: bool = False) -> str:
    return (f'<details{" class=ionly" if internal else ""}><summary>{_e(summary)}</summary><div class="di">{inner}</div></details>'
            if inner else "")


def _block(title: str, inner: str, sub: str = "", internal: bool = False) -> str:
    return (f'<div class="block{" ionly" if internal else ""}"><h3>{_e(title)}</h3>' + (f'<p class="h">{_e(sub)}</p>' if sub else "")
            + inner + "</div>") if inner else ""


def _nice(v) -> str:
    """'LEAD_GENERATION' -> 'Lead generation'."""
    return str(v).replace("_", " ").capitalize() if v else ""


def _host(url: str | None) -> str:
    return (url or "").split("//")[-1].split("/")[0].upper() if url else ""


def _area(address: str | None) -> str:
    """'123 Main St, Denver, CO 80202' -> 'Denver'."""
    m = re.search(r",\s*([A-Za-z .'-]+),\s*[A-Z]{2}\b", address or "")
    return m.group(1).strip() if m else ""


def _merge(text: str) -> str:
    """Escaped text with {merge_fields} shown as chips (filled in per patient)."""
    return re.sub(r"\{([a-z_]+)\}", lambda m: f'<span class="mf">{m.group(1).replace("_", " ")}</span>', _e(text))


def _thread(title: str, sub: str, rows: list[tuple[str, str]]) -> str:
    """One message sequence: when each goes out + the text as a phone bubble."""
    return (f'<div class="thread"><h4>{_e(title)}</h4>' + (f'<p class="h">{_e(sub)}</p>' if sub else "")
            + "".join(f'<div class="msg"><div class="w">{_e(w)}</div><div class="bub">{_merge(b)}</div></div>' for w, b in rows) + "</div>")


def _pins(text: str) -> str:
    """Escaped text with 'lat, lng' turned into a Google Maps link."""
    return re.sub(r"(-?\d{1,3}\.\d+), (-?\d{1,3}\.\d+)",
                  lambda m: f'<a href="https://www.google.com/maps?q={m.group(1)},{m.group(2)}" target="_blank" rel="noopener">'
                            f'a pin at {m.group(1)}, {m.group(2)} (map)</a>', _e(text))


def _route_review(text: str, fallback: str) -> str:
    """'booking' for 'Booking page: ...'; fallback when the note has no known area prefix."""
    head, sep, _ = text.partition(":")
    if sep and len(head) <= 30:
        h = head.strip().lower()
        for keys, stage in REVIEW_ROUTES:
            if any(h == k or h.startswith(k + " ") for k in keys):
                return stage
    return fallback


def render(d: dict, view: str = "internal") -> str:
    """d = launch_review.gather() output; view 'client' hides everything internal."""
    client_view = view == "client"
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
    snotes: dict[str, list[tuple[str, str]]] = {}
    for sid, ns in (ap.get("notes") or {}).items():
        for n in ns:
            home = stage_of.get(sid, "launch")
            stage = _route_review(n["text"], home) if sid in ("review", "test", "autobuild") else home
            snotes.setdefault(stage, []).append((n["level"], n["text"]))
    can = not [b for b in blockers if b["id"] != "campaign" or not cfg.get("meta_campaign_id")]

    ev = (d["event_types"] or [None])[0]
    bs = d.get("booking") or {}
    hours: dict[int, list[str]] = {}
    for h in d["hours"]:
        hours.setdefault(h["weekday"], []).append(
            f'{h["start_time"].strftime("%I:%M %p").lstrip("0")} to {h["end_time"].strftime("%I:%M %p").lstrip("0")}')
    hours_txt = "<br>".join(f"{DAYS[k]}: {' and '.join(v)}" for k, v in sorted(hours.items())) or "Not set"
    page = d.get("meta_page") or {}
    acct = d.get("meta_ad_account") or {}
    form = d.get("form") or {}
    camp = d.get("campaign")
    good_camp = bool(camp and not camp.get("error"))
    cap = d.get("cap") or {}
    t = (ap.get("data") or {}).get("test") or {}
    vo = d.get("voice") or {}
    relay_ok = cfg.get("make_scenario_id") and not cfg.get("lead_ads_error")
    offer_name = ev["name"] if ev else "the offer"
    price = _money_c(ev["price_cents"]) if ev and ev.get("price_cents") else ""
    goal = (f'{cfg.get("campaign_booking_goal")} {cfg.get("campaign_goal_label") or "bookings"} '
            + (f'in {cfg.get("campaign_length_days")} days' if cfg.get("campaign_length_days") else "")).strip() \
        if cfg.get("campaign_booking_goal") else ""

    content: dict[str, str] = {}

    def _budget(x):
        return (x.get("daily_budget") and f'{x["daily_budget"]} a day') or (x.get("lifetime_budget") and f'{x["lifetime_budget"]} total') or ""

    # ---------------------------------------------------------- 1 Campaign
    rows = [
        ("#The basics", None),
        ("Offer advertised", _e(offer_name) + (f" · {price}" if price else "") if ev else "Not set yet"),
        ("Goal", _e(goal) or "Not set yet"),
        ("Facebook Page", (_e(page.get("name")) + (" (Instagram connected)" if page.get("instagram_id") else "")) if page.get("name") else "Not connected yet"),
        ("Ad account", _e(acct.get("name")) if acct and acct.get("name") else "Not shared yet"),
        ("Total ad spend", f'${float(cap["cap"]):,.0f}, then the ads stop on their own' if cap.get("cap") else "Not set yet"),
    ]
    if good_camp:
        rows += [
            ("#Campaign", None),
            ("Campaign name", _e(camp["name"])),
            ("Status", _e(STATUS.get(camp.get("status"), _nice(camp.get("status"))))),
            ("Objective", _e(OBJECTIVE.get(camp.get("objective"), _nice(camp.get("objective"))))),
            ("Budget", _e(_budget(camp) + ", shared across the ad sets (Advantage+ campaign budget)") if _budget(camp) else "Set on each ad set"),
            ("Bid strategy", _e(BID.get(camp.get("bid_strategy"), _nice(camp.get("bid_strategy"))) or "Highest volume: the most leads for the budget")),
            ("Special ad category", _e(", ".join(_nice(x) for x in camp.get("special_ad_categories") or []) or "None")),
            ("Campaign spend limit", _e(camp.get("spend_cap") or "")),
            ("Buying type", _e(_nice(camp.get("buying_type")))),
        ]
        sets = ""
        for s_ in camp["adsets"]:
            promoted = ", ".join(("Facebook Page: " + (page.get("name") or v)) if k == "page_id" else
                                 "Pixel" if k == "pixel_id" else f"{_nice(k)}: {v}"
                                 for k, v in (s_.get("promoted") or {}).items() if v not in (None, False, ""))
            srows = [
                ("#Ad set: " + (s_.get("name") or ""), None),
                ("Status", _e(STATUS.get(s_.get("status"), _nice(s_.get("status"))))),
                ("Budget", _e(_budget(s_) or "Uses the campaign budget")),
                ("Schedule", _e(("Starts " + _when(s_.get("start"))) if s_.get("start") else "Starts when we launch")
                 + " · " + _e(("ends " + _when(s_.get("end"))) if s_.get("end") else "no end date, stops at the total ad spend")),
                ("Delivery", "Only at chosen hours" if s_.get("dayparting") else "All day"),
                ("Where leads come in", _e(DEST.get(s_.get("destination"), _nice(s_.get("destination"))))),
                ("Performance goal", _e(OPT.get(s_.get("optimization"), _nice(s_.get("optimization"))))),
                ("Charged per", _e(_nice(s_.get("billing")))),
                ("Bid", _e(BID.get(s_.get("bid_strategy"), _nice(s_.get("bid_strategy"))) or "Campaign bid strategy")
                 + (f' · {_e(s_["bid_amount"])}' if s_.get("bid_amount") else "")),
                ("Promotes", _e(promoted)),
                ("Attribution", _e(s_.get("attribution") or "Meta's default (7-day click, 1-day view)")),
                ("Frequency limit", _e(s_.get("frequency") or "")),
                ("Beneficiary / payer", _e(" / ".join(x for x in (s_.get("beneficiary"), s_.get("payor")) if x))),
                ("#Audience", None),
            ]
            srows += [(k, _pins(v)) for k, v in s_.get("audience") or [(x, "") for x in s_.get("targeting") or []]]
            srows += [("#Placements", None)] + [(k, _e(v)) for k, v in s_.get("placements") or []]
            sets += f'<div style="margin-top:16px">{_spec(srows)}</div>'
        ads_rows = [("#Ads in this campaign", None)] + [
            (a["name"], f'{"Video" if a.get("is_video") else "Image"} · button "{_e(_nice(a.get("cta")) or "none")}" · '
                        + ("your Instant Form" if a.get("form_id") and a["form_id"] == cfg.get("meta_form_id")
                           else "<span style='color:var(--red)'>a different form</span>" if a.get("form_id") else _e(_host(a.get("link")) or "no form"))
                        + f' · {_e(STATUS.get(a["status"], _nice(a["status"])))}'
                        + (f'<br><span class="small muted">Tracking tags: {_e(a["url_tags"])}</span>' if a.get("url_tags") else ""))
            for a in camp["ads"]]
        content["campaign"] = _spec(rows) + sets + f'<div style="margin-top:16px">{_spec(ads_rows)}</div>'
    else:
        content["campaign"] = _spec(rows) + '<div class="empty" style="margin-top:16px">' + (
            f'Couldn\'t read the campaign from Meta: {_e(camp["error"])}' if camp and camp.get("error") else
            "The full campaign settings (budget, schedule, audience, locations, ages, placements) appear here once the "
            "campaign is built in the ad account. It's built paused, so nothing runs before launch.") + "</div>"

    # ---------------------------------------------------------- 2 Ads
    if good_camp and camp["ads"] and any(a.get("previews") for a in camp["ads"]):
        rows_ = ""
        for a in camp["ads"]:
            pv = a.get("previews") or {}
            frames = "".join(
                f'<div class="pv"><div class="lab">{lab}</div><iframe src="{_e(pv[k]["src"])}" width="{pv[k]["width"]}" height="{pv[k]["height"]}" '
                f'loading="lazy" scrolling="no" title="{_e(a["name"])} on {lab}"></iframe></div>'
                for k, lab in (("facebook", "Facebook feed"), ("instagram", "Instagram feed")) if pv.get(k))
            texts = a.get("primary_text") or []
            alts = "".join(f'<div class="alt"><span class="l">Text version {n}</span>{_e(x)}</div>' for n, x in enumerate(texts[1:], 2)) \
                + "".join(f'<div class="alt"><span class="l">Headline version {n}</span>{_e(x)}</div>' for n, x in enumerate((a.get("headlines") or [])[1:], 2))
            issues = "".join(f'<div class="pill bad" style="margin:0 6px 6px 0">{_e(i)}</div>' for i in a.get("review_issues") or [])
            rows_ += (f'<div class="adrow"><div class="hd"><h4>{_e(a["name"])}</h4><span class="ionly">'
                      f'{_pill("done" if a["status"] in APPROVED else "bad" if a["status"] in ("DISAPPROVED", "WITH_ISSUES") else "waiting", STATUS.get(a["status"], _nice(a["status"])))}</span></div>'
                      f'<div class="pvs">{frames}' + (f'<div class="copyv"><div class="ionly">{issues}</div>{alts}</div>' if alts or issues else "")
                      + '</div></div>')
        content["ads"] = ('<p class="small muted" style="margin:-8px 0 20px">Rendered by Meta itself, exactly as it shows in the feed. '
                          'Press play on a video ad to watch it.</p>' + rows_)
    elif good_camp and camp["ads"]:
        pg = page.get("name") or name
        logo = (c.get("logo_url") or "").strip()
        av = f'<img src="{_e(logo)}" alt="">' if logo else _e(pg[:1].upper())
        cards = ""
        for a in camp["ads"]:
            texts = a.get("primary_text") or []
            body = texts[0] if texts else ""
            media = (f'<img src="{_e(a["thumbnail"])}" alt="" loading="lazy">' if a.get("thumbnail") else '<div class="ph">No preview from Meta</div>')
            issues = "".join(f'<div class="pill bad" style="margin-top:8px">{_e(i)}</div>' for i in a.get("review_issues") or [])
            alts = "".join(f'<div class="alt"><span class="l">Text version {n}</span>{_e(x)}</div>' for n, x in enumerate(texts[1:], 2)) \
                + "".join(f'<div class="alt"><span class="l">Headline version {n}</span>{_e(x)}</div>' for n, x in enumerate((a.get("headlines") or [])[1:], 2))
            long_ = len(body) > 320
            cards += (f'<div class="fb"><div class="fb-h"><div class="fb-av">{av}</div><div><b>{_e(pg)}</b><span>Sponsored</span></div></div>'
                      f'<div class="fb-t{" clip" if long_ else ""}">{_e(body)}</div>'
                      + ('<button class="more" onclick="this.previousElementSibling.classList.remove(\'clip\');this.remove()">See more</button>' if long_ else "")
                      + f'<div class="fb-m">{media}{"<span class=vid>Video</span>" if a.get("is_video") else ""}</div>'
                      f'<div class="fb-f"><div><div class="u">{_e(_host(a.get("link")) or "Form on Facebook")}</div>'
                      f'<b>{_e((a.get("headlines") or [""])[0])}</b></div><span class="btn-fb">{_e(_nice(a.get("cta")) or "Learn more")}</span></div>'
                      f'<div class="fb-meta"><div class="row"><span class="muted">{_e(a["name"])}</span>'
                      f'<span class="ionly">{_pill("done" if a["status"] in APPROVED else "bad" if a["status"] in ("DISAPPROVED", "WITH_ISSUES") else "waiting", STATUS.get(a["status"], _nice(a["status"])))}</span></div>'
                      f'{alts}<div class="ionly">{issues}</div></div></div>')
        content["ads"] = f'<div class="ads">{cards}</div>'
    else:
        content["ads"] = ('<div class="empty">' + (_e(camp["error"]) if camp and camp.get("error") else
                          "The approved ads appear here once the campaign is built.") + "</div>")

    # ---------------------------------------------------------- 3 Lead form
    flow = ("Their answers go straight into your CRM, our assistant texts them within a minute"
            + (" and calls them about 3 minutes later" if "voice" in steps else "") + ", and they get the booking link.")
    if form:
        qs = form.get("question_detail") or [{"label": q, "options": []} for q in form.get("questions") or []]
        intro = ""
        if form.get("intro_title") or form.get("intro_lines"):
            intro = (f'<div class="fscr"><div class="lab">Screen 1 · Intro</div><h4>{_e(form.get("intro_title"))}</h4>'
                     + (f'<ul>{"".join(f"<li>{_e(x)}</li>" for x in form.get("intro_lines") or [])}</ul>' if form.get("intro_lines") else "")
                     + '<span class="fbtn">Continue</span></div>')
        qhtml = "".join(f'<li><b>{_e(q["label"])}</b>' + (f'<div class="opts">{"".join(f"<span>{_e(o)}</span>" for o in q["options"])}</div>' if q.get("options") else "")
                        + "</li>" for q in qs)
        questions = f'<div class="fscr"><div class="lab">Screen 2 · Questions</div><ol>{qhtml}</ol><span class="fbtn">Submit</span></div>'
        ty = (f'<div class="fscr"><div class="lab">Screen 3 · Thank you</div><h4>{_e(form.get("thank_you_title") or "")}</h4>'
              f'<p class="muted" style="margin:0">{_e(form.get("thank_you_body") or "")}</p>'
              f'<span class="fbtn">{_e(form.get("thank_you_button") or "Continue")}</span>'
              f'<p class="small muted" style="margin:8px 0 0">Opens {_link(form.get("thank_you_url"))}</p></div>')
        shots = d.get("form_shots") or []
        screens = (f'<div class="shots">' + "".join(
            f'<figure><div class="lab">{_e(x["label"])}</div><img src="{_e(x["url"])}" alt="{_e(x["label"])}" loading="lazy"></figure>'
            for x in shots) + '</div><p class="small muted" style="margin:14px 0 0">Screenshots of the real form, taken from Meta during setup.</p>'
                   ) if shots else f'<div class="screens">{intro}{questions}{ty}</div>'
        content["leadform"] = (screens + _block("Form settings", _spec([
            ("Form type", "Higher intent: people review their answers before they send, so you get fewer junk leads"
             if form.get("higher_intent") else "More volume"),
            ("Privacy policy", _link(form.get("privacy_url"))),
            ("After they submit", _e(flow)),
            ("Form name", _e(form.get("name")) + f' <span class="muted small">· {_e(_nice(form.get("status")))}</span>'),
            ("Lead delivery", ("Connected" if relay_ok else _e(cfg.get("lead_ads_error") or "Not connected yet"))),
        ])))
    else:
        content["leadform"] = '<div class="empty">The form appears here once it is built.</div>'

    # ---------------------------------------------------------- 4 Landing page
    url = d.get("funnel_domain_url") or d.get("funnel_url")
    live = d.get("funnel_url") or url
    if live:
        src = live + ("&" if "?" in live else "?") + "dgpreview=1"
        content["funnel"] = (f'<div class="devices"><div class="browser"><div class="bar3"><i></i><i></i><i></i><span class="url">{_e((url or "").split("//")[-1])}</span></div>'
                             f'<div class="vp"><iframe class="fit-desk" src="{_e(src)}" loading="lazy" title="Landing page on a computer"></iframe></div></div>'
                             f'<div class="dphone"><div class="dscreen"><iframe class="fit-phone" src="{_e(src)}" loading="lazy" title="Landing page on a phone"></iframe></div></div></div>'
                             '<p class="small muted" style="margin:18px 0 0">This is the live page. Scroll inside either screen to see all of it.</p>')
    else:
        content["funnel"] = ""
    content["funnel"] += '<div class="block">' + _spec([
        ("Landing page", _link(url) or "Not built yet"),
        ("Your domain", _e(cfg.get("funnel_domain")) if cfg.get("funnel_domain") else "Being connected; the link above works in the meantime"),
        ("Booking page", _link(d.get("booking_url"))),
    ]) + "</div>"

    # ---------------------------------------------------------- 5 Texting
    seqs: dict[str, list] = {}
    for m in d["messages"]:
        seqs.setdefault(m["sequence_key"], []).append(m)
    opener = [x for x in t.get("texts") or [] if "opener" in (x.get("stage") or "")][:1]
    threads = _thread("The first text", "Written for each person based on what they put on the form, sent the moment they sign up. An example:",
                      [("Right away", x["body"]) for x in opener]) if opener else _thread(
        "The first text", "Written for each person based on what they put on the form, sent the moment they sign up.", [])
    for key in sorted(seqs, key=lambda k_: SEQ_ORDER.index(k_) if k_ in SEQ_ORDER else 99):
        title_, when_ = SEQ_TITLES.get(key, (key.replace("_", " ").capitalize(), []))
        sms = [v for v in seqs[key] if v["channel"] == "sms"]
        threads += _thread(title_, "", [((when_[n] if n < len(when_) else m["label"]), m["body"]) for n, m in enumerate(sms)])
    ctx_txt = (cfg.get("response_ai_context") or "").strip()
    rules_txt = (cfg.get("response_ai_rules") or "").strip()
    content["texting"] = (
        '<ul class="bul"><li>Any reply is answered by our assistant within a minute, day or night, and it books the visit right in the text thread.</li>'
        '<li>Highlighted words (like <span class="mf">first name</span>) are filled in for each person.</li>'
        '<li>The follow-ups stop as soon as someone books or asks us to stop.</li></ul>'
        + threads
        + _fold("Show what the text assistant knows about the clinic", f'<div class="copy">{_e(ctx_txt)}</div>' if ctx_txt else "")
        + _fold("Show the assistant's extra rules", f'<div class="copy">{_e(rules_txt)}</div>' if rules_txt else "", internal=True))

    # ---------------------------------------------------------- 6 Calls
    if "voice" in steps and vo:
        agent = vo.get("agent_name") or "the assistant"
        offer = vo.get("offer") or offer_name
        in_person = bool(ev and ev.get("location_type") == "in_person")
        area = _area(ev.get("location_text") if ev else "") or "the clinic"
        vprice = _money_c(vo.get("price_cents")) if vo.get("paid") else ""
        convo = [
            ("a", "Hi, is this Sarah?"), ("p", "Yeah, this is her."),
            ("a", f"Hey, it's {agent} over at {name}. So, um, I saw you filled out our Facebook form for {offer}, something about some back pain. Is that right?"),
            ("p", "Yes."), ("a", "Okay. And how long has that been going on?"), ("p", "About three months."),
            ("a", "Gotcha. And uh, have you tried anything for it so far?"), ("p", "Just stretching."),
            ("a", f"Okay. And you live near {area}, correct?"), ("p", "Yep."),
            ("a", f"Awesome. So if you're still interested, you do qualify for our {offer}. It's {'an in-person visit' if in_person else 'a call'} "
                  "that goes over how we help with things like back pain. Is that something you'd wanna get scheduled in?"),
            ("p", "Sure."),
            ("a", "I've got Tuesday at nine in the morning or four thirty in the afternoon. Which works better for you?"),
            ("p", "Tuesday at nine."),
        ]
        if vprice:
            convo += [("a", f"So it's {vprice} to lock that in. Sound good?"), ("p", "Yeah."),
                      ("a", "I just sent you a text with a link to lock that in. Takes like a minute, Apple Pay works too. I'll hang on while you do it.")]
        convo += [("a", "You're all set for Tuesday at nine. A confirmation text is on its way. Anything else I can help with?"),
                  ("p", "No, that's it."), ("a", "Okay, see you Tuesday. Take care.")]
        content["calls"] = (
            _spec([
                ("Who calls", f"{_e(agent)}, the clinic's phone assistant"),
                ("When", "About 3 minutes after someone fills out the ad form, between 8am and 7:45pm your time. After hours, the next morning."),
                ("No answer", "Calls again, leaves a voicemail, then texts. Up to 4 calls over 3 days, and it stops as soon as they reply."),
                ("It can", "Answer questions, book the visit on your calendar, text the payment link, set a callback, or transfer to your front desk during business hours."),
            ])
            + _block("A typical call", '<div class="convo">' + "".join(
                f'<div class="cv {w}"><span class="who">{_e(agent if w == "a" else "Patient")}</span>{_e(line)}</div>' for w, line in convo) + "</div>",
                     "Every call adapts to what the person says. This is how a typical one goes, with your offer and location.")
            + _fold("Show the full call script", f'<div class="copy">{_e(vo.get("script"))}</div>', internal=True))

    # ---------------------------------------------------------- 7 Booking
    bk = d.get("booking_url")
    bk_frame = (f'<div class="browser" style="margin-bottom:24px"><div class="bar3"><i></i><i></i><i></i><span class="url">{_e(bk.split("//")[-1])}</span></div>'
                f'<div class="vp"><iframe class="fit-desk" src="{_e(bk + ("&" if "?" in bk else "?") + "dgpreview=1")}" loading="lazy" title="Booking page"></iframe></div></div>'
                ) if bk else ""
    content["booking"] = bk_frame + _spec([
        ("Visit", _e(offer_name) if ev else "Not set yet"),
        ("Price", (price + (f' <span class="muted small">(normally {_money_c(ev["anchor_price_cents"])})</span>' if ev.get("anchor_price_cents") else ""))
         if ev and price else ("Free" if ev else "")),
        ("Spots per month", _e(ev.get("spots_per_month")) if ev and ev.get("spots_per_month") else ""),
        ("Where", (_e(ev.get("location_text") or "Address not added yet") if ev.get("location_type") == "in_person"
                   else _e(_nice(ev.get("location_type")))) if ev else ""),
        ("Booking page", _link(d.get("booking_url"))),
        ("Bookable hours", hours_txt + (f'<br><span class="muted small">{_e(bs.get("timezone"))}</span>' if bs.get("timezone") else "")),
        ("Your calendar", "Synced: only open times are offered, and every booking lands on your calendar" if (steps.get("calendar") or {}).get("done") else "Being connected"),
        ("Payment", ("Paid upfront by card or Apple Pay through Stripe" + ("" if bs.get("stripe_charges_enabled") else " (Stripe not connected yet)"))
         if price else "No payment needed"),
        ("Google reviews shown", f'{d["review_count"]}' + (f' ({_e(bs.get("review_rating"))} stars on Google)' if bs.get("review_rating") else "")),
    ])
    if t.get("payment"):
        content["booking"] += f'<p class="small ionly" style="margin:12px 0 0"><b>Paid booking test:</b> {"Works. " if t["payment"].get("ok") else "Failed. "}{_e(t["payment"].get("detail"))}</p>'

    # ---------------------------------------------------------- 8 Social media
    org = d["organic"]
    dmi = d.get("dm") or {}
    soc = ""
    if "social" in steps:
        soc += _block("Messages on Facebook and Instagram", (
            '<ul class="bul"><li>Every message gets a reply, using the same knowledge as the text assistant.</li>'
            '<li>Short and casual, like someone at the front desk. It finds out what they need first.</li>'
            '<li>When they want to come in, it asks for their mobile number and books them right there in the chat.</li>'
            f'<li>If they go quiet, one short follow-up after {dmi.get("nudge_hours", 3):g} hours. If they shared a number, '
            'the text assistant picks it up by text.</li></ul>'))
        soc += _fold("Show the exact instructions", f'<div class="copy">{_e(dmi.get("rules"))}</div>' if dmi.get("rules") else "", internal=True)
    if org:
        nxt = next((p_ for p_ in org if p_.get("status") == "queued"), None)
        soc += _block(f"Your posts ({len(org)})", '<div class="posts">' + "".join(
            '<div class="post">' + (
                (f'<video src="{_e(p_["preview_url"])}" muted playsinline preload="metadata" controls></video>' if p_.get("media_type") == "video"
                 else f'<img src="{_e(p_["preview_url"])}" alt="" loading="lazy">') if p_.get("preview_url") else '<div class="ph">No preview</div>')
            + f'<div class="c"><div class="when">{_e(_when(p_["scheduled_at"]))} · {_e(" + ".join(x.capitalize() for x in p_.get("platforms") or []))}</div>'
              f'{_e(p_["caption"])}</div></div>' for p_ in org) + "</div>",
                      "One every 3 days on Facebook and Instagram" + (f", starting {_when(nxt['scheduled_at'])}." if nxt else "."))
    elif "organic" in steps:
        soc += _block("Your posts", '<div class="empty">The posts appear here once they are scheduled.</div>')
    content["social"] = soc

    # ---------------------------------------------------------- 9 Reactivation
    rx = d.get("reactivation") or {}
    rx_html = _spec([
        ("People on the list", f'{_e(d["react_contacts"])} past patients and old inquiries' if d["react_contacts"] else "Your patient list is being imported"),
        ("Texts come from", _e(rx.get("sender"))),
        ("Offer mentioned", _e(rx.get("offer"))),
    ])
    for pb in rx.get("playbooks") or []:
        if pb["key"] == "last_call" and (c.get("service_package") or "growth") != "growth":
            continue
        when = []
        for n, x in enumerate(pb["texts"]):
            if x.get("repeat"):
                when.append(f'Then {x["repeat"]}')
            elif x.get("call"):
                when.append(f'Day {x["day"]}: a call first, this text if no answer')
            else:
                when.append("First text" if n == 0 else f'Day {x["day"]}, if no reply')
        if pb["key"] == "checkin":
            title_, sub_ = "Check-in with past patients", ("A friendly check-in on how they've been. A visit only comes up if something is bothering them. "
                                                          "Starts when the ads start, then again every 90 days until they book.")
        else:
            title_, sub_ = "Last call for ad leads who didn't book", "Starts on its own when the ad budget is spent."
        rx_html += _thread(title_, sub_, [(w, x["body"]) for w, x in zip(when, pb["texts"])])
    content["reactivation"] = rx_html + (_fold("Show the reactivation call script", f'<div class="copy">{_e(vo["react_script"])}</div>', internal=True)
                                         if vo.get("react_script") and "voice" in steps else "")

    # ---------------------------------------------------------- 10 Tracking and reports
    content["analytics"] = _spec([
        ("Meta Pixel", "Installed on your landing page and booking page, so Meta learns who books and finds more people like them"
         if cfg.get("meta_pixel_id") else ("Being set up" if "pixel" in steps else "")),
        ("Your portal", _link(d.get("portal_url"), "Open your portal") or "Set up"),
        ("Reports", "A weekly report by email: leads, bookings, cost per lead and what we're changing"),
    ])

    # ---------------------------------------------------------- 11 Launch
    mail = d.get("go_live_email") or {}
    day = ["Meta reviews the ads (usually within a day). They go live as soon as every one is approved."]
    if "voice" in steps:
        day.append("The phone assistant starts calling new leads.")
    if "social" in steps:
        day.append("The message assistant starts answering Facebook and Instagram.")
    day += ["Leads start coming in, get texted within a minute, and book on your calendar.",
            "You get an email the moment it's live, and the first weekly report after 7 days."]
    launch = '<ul class="bul">' + "".join(f"<li>{_e(x)}</li>" for x in day) + "</ul>"
    review = d.get("ai_review") or {}
    fixed = ((ap.get("data") or {}).get("autofix") or {}).get("applied") or []
    checks = _spec([
        ("AI review", _e(review.get("summary")) if review.get("summary") else "Not run yet"),
        ("Fixed automatically", _e(f'{len(fixed)} change(s), listed in their chapters') if fixed else ""),
        ("End-to-end test", "Passed: texts reached your test number, then it cleaned up" if t.get("passed")
         else "Failed, see the chapters above" if t.get("failed_at") else "Not run yet" if not t else "Running"),
    ])
    if t:
        checks += _fold("Show what the test did", "".join(f'<p class="small" style="margin:0 0 6px">{_e(s)}</p>' for s in t.get("steps") or [])
                        + "".join(f'<div class="msg"><div class="w">{_e(x.get("stage") or "text")}</div><div class="bub">{_e(x["body"])}</div></div>'
                                  for x in t.get("texts") or []))
    on_click = (["Switches the phone assistant on"] if "voice" in steps else []) + (["Switches the DM assistant on"] if "social" in steps else []) \
        + ["Publishes the ads as soon as Meta has approved every one, and starts the ad spend limit",
           f"Emails {mail.get('to') or 'the client'} that they're live"]
    if approved:
        status = (f'<p style="margin:0 0 6px;font-weight:600">Approved {_e(_when(approved))}. '
                  + ("Published " + _e(_when(ap.get("published_at"))) if ap.get("published_at")
                     else "Publishing as soon as Meta approves the ads" + (f' ({_e(ap.get("publish_wait"))})' if ap.get("publish_wait") else "")) + ".</p>")
        actions = ""
    else:
        status = "" if can else '<p style="margin:0 0 10px;color:var(--red);font-weight:600">Not ready yet: clear what each chapter\'s "For Dylan" box lists first.</p>'
        actions = (f'<div style="margin-top:18px"><button class="btn" id="approve" {"" if can else "disabled"}>Approve launch</button>'
                   '<span class="ok" id="aOk">Approved. Going live now (refresh to see the status).</span><div class="err" id="aErr"></div></div>'
                   '<h4 style="margin:24px 0 0;font-size:15px">Something to change first?</h4>'
                   '<textarea id="chg" placeholder="What should change before launch? It goes on your To-Do list."></textarea>'
                   '<button class="btn sec" id="changes">Send to my To-Do</button><span class="ok" id="cOk">Saved to your To-Do list.</span>')
    approve_html = (f'<div class="approve ionly{"" if can or approved else " blocked"}">{status}<b>Clicking Approve launch:</b>'
                    f'<ul>{"".join(f"<li>{_e(x)}</li>" for x in on_click)}</ul>'
                    + _fold(f'Show the go-live email (to {mail.get("to") or "no email on file"})',
                            f'<div class="copy"><b>{_e(mail.get("subject"))}</b>\n\n{_e(mail.get("body"))}</div>')
                    + actions + "</div>")
    content["launch"] = launch + _block("Final checks", checks, internal=True) + approve_html

    # ---------------------------------------------------------- assemble chapters
    def stage_state(ids: list[str]) -> str:
        present = [s for s in ids if s in steps or s in ap_steps]
        if not present:
            return "done"
        return min((state_of(s) for s in present), key=lambda x: SEVERITY.index(x) if x in SEVERITY else 5)

    order = {"fix": 0, "judgment": 1, "info": 2}
    chapters, toc, needs = [], [], 0
    shown = [s_ for s_ in STAGES if s_[0] not in OPTIONAL or OPTIONAL[s_[0]] & set(steps) or snotes.get(s_[0])]
    for i, (key, title, sub, ids) in enumerate(shown, 1):
        sst = ("done" if approved else "approval" if can else stage_state([x for x in ids if x != "golive"])) if key == "launch" else stage_state(ids)
        notes = snotes.get(key) or []
        n_fx = sum(1 for lv, _ in notes if lv == "fix")
        n_bl = sum(1 for sid in ids if sid in blocker_ids and sid in steps)
        n_cl = sum(1 for lv, _ in notes if lv == "judgment")
        if n_fx and SEVERITY.index(sst) > SEVERITY.index("dylan"):
            sst = "dylan"
        needs += n_fx + n_bl
        dot = "bad" if n_fx + n_bl else "warn" if n_cl else ""
        toc.append(f'<a href="#{key}"><span class="n">{i}</span>{_e(title)}' + (f'<span class="d {dot} ionly"></span>' if dot else "") + "</a>")
        # The "For Dylan" box: fixes, calls, then step statuses.
        notes_html = "".join(
            f'<div class="note {"fix" if lv == "fix" else "call" if lv == "judgment" else "info"}">'
            f'<b>{"Fix before launch" if lv == "fix" else "Your call" if lv == "judgment" else "Fixed automatically" if "Fixed automatically:" in txt else "Good to know"}</b>'
            f'{_e(txt.replace("Fixed automatically: ", ""))}</div>'
            for lv, txt in sorted(notes, key=lambda x: order.get(x[0], 3)))
        step_html = "".join(
            f'<div class="step"><div><div class="t">{_e(steps[sid]["title"])}</div>'
            + (f'<div class="dt">{_e(detail_of(sid))}</div>' if detail_of(sid) else "") + f'</div>{_pill(state_of(sid))}</div>'
            for sid in ids if sid in steps and sid != "golive")
        bits = [f"{n_fx} to fix" if n_fx else "", f'{n_bl} blocked' if n_bl else "", f"{n_cl} to confirm" if n_cl else ""]
        summary = " · ".join(b for b in bits if b) or "Nothing needs you"
        internal = (f'<div class="internal"><div class="lab">For Dylan<span>{_e(summary)} · hidden in the client view</span></div>'
                    f'{notes_html}<div class="steps">{step_html}</div></div>') if notes_html or step_html else ""
        chapters.append(
            f'<section class="chapter" id="{key}"><div class="ch-head"><span class="ch-no">{i:02d} / {len(shown):02d}</span><h2>{_e(title)}</h2>'
            f'<span class="ionly">{_pill(sst)}</span></div><p class="ch-sub">{_e(sub)}</p>{internal}{content.get(key, "")}'
            + ("" if approved or key == "launch" else f'<button class="chg" data-sec="{_e(title)}">Ask for a change in {_e(title)}</button><span class="ok">Saved to your To-Do list.</span>')
            + "</section>")

    log = list(reversed(ap.get("log") or []))[:50]
    log_html = "".join(f'<li><span class="w">{_e(_when(x["at"]))}</span><span>{_e(x["text"])}</span></li>' for x in log)
    if log_html:
        chapters.append(f'<section class="chapter ionly" id="log"><div class="ch-head"><h2 style="font-size:20px">Activity log</h2></div>'
                        + _fold("Show what the autopilot did, newest first", f'<ul class="log">{log_html}</ul>') + "</section>")

    # ---------------------------------------------------------- hero
    logo = (c.get("logo_url") or "").strip()
    lock = (f'<img src="{_e(logo)}" alt="">' if logo else "") + f'<span>{_e(name)}</span><span class="x">×</span><span>DigiGrowth</span>'
    status_v = ("Live" if ap.get("published_at") else "Approved, going live" if approved else
                "Ready to launch" if can else "Getting ready")
    keys = [("Offer", _e(offer_name) + (f" · {price}" if price else "")),
            ("Goal", _e(goal) or "Being set"),
            ("Total ad spend", f'${float(cap["cap"]):,.0f}' if cap.get("cap") else "Being set"),
            ("Status", _e(status_v) + (f'<span class="ionly" style="display:block;font-size:13px;color:var(--red);font-weight:500">{needs} thing{"s" if needs != 1 else ""} need you</span>'
                                       if needs and not approved else ""))]
    keys_html = "".join(f'<div class="key"><div class="k">{k}</div><div class="v">{v}</div></div>' for k, v in keys)
    journey = ["Sees an ad", "Fills out the form", "Gets a text and a call", "Books a visit", "Gets reminders", "Comes in"]
    journey_html = '<span class="a">→</span>'.join(f'<span class="s">{_e(x)}</span>' for x in journey)
    toggle = (f'<a class="view" href="?view=client">Client view</a>' if not client_view else "")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow"><meta name="theme-color" content="#070c1f">
<title>{_e(name)} · Launch plan</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@400;500;600;700&family=Share+Tech+Mono&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body class="{"client" if client_view else "internal-view"}">
<div class="top"><div class="in"><b>{_e(name)} · Launch plan</b><span>{"" if client_view else "Internal view · "}Updated {_e(datetime.now(ET).strftime("%b %d, %I:%M %p"))} ET {toggle}</span></div></div>
<header class="hero"><div class="orb"></div><div class="in">
  <div class="lock">{lock}</div>
  <div class="kicker">Launch plan</div>
  <h1>Your new patient system, <span class="grad">step by step</span></h1>
  <p class="lead">Everything we've built to bring {_e(name)} new patients, in the order a patient goes through it: from the ad they see to the visit they book.</p>
  <div class="keys">{keys_html}</div>
  <div class="journey">{journey_html}</div>
</div></header>
<div class="layout"><nav class="toc"><div class="h">Contents</div>{"".join(toc)}</nav><main>{"".join(chapters)}</main></div>
<footer><span>Prepared by DigiGrowth for {_e(name)}</span><span>{"" if client_view else "Internal: don't send this link to the client"}</span></footer>
<script>
(function(){{
function fit(){{document.querySelectorAll('iframe.fit-desk').forEach(function(f){{f.style.transform='scale('+(f.parentNode.clientWidth/1280)+')'}});
document.querySelectorAll('iframe.fit-phone').forEach(function(f){{var sc=f.parentNode.clientWidth/375;f.style.transform='scale('+sc+')';f.style.height=(f.parentNode.clientHeight/sc)+'px'}})}}
fit();window.addEventListener('resize',fit);
var base=location.pathname.replace(/\\/$/,'');
var a=document.getElementById('approve');
if(a)a.onclick=function(){{if(!confirm('Approve launch for {_e(name)}? This switches the agents on and publishes the ads.'))return;a.disabled=true;
fetch(base+'/approve',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:'{{}}'}}).then(function(r){{return r.json().then(function(j){{if(!r.ok)throw new Error(j.detail||'Failed');document.getElementById('aOk').style.display='inline'}})}})
.catch(function(e){{a.disabled=false;var x=document.getElementById('aErr');x.textContent=e.message;x.style.display='block'}})}};
document.querySelectorAll('.chg').forEach(function(b){{b.onclick=function(){{var t=prompt('What should change in '+b.dataset.sec+'?');if(!t||!t.trim())return;b.disabled=true;
fetch(base+'/changes',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{notes:b.dataset.sec+': '+t.trim()}})}}).then(function(r){{if(!r.ok)throw 0;b.nextElementSibling.style.display='inline';b.disabled=false}}).catch(function(){{b.disabled=false;alert('Could not save, try again')}})}}}});
var c=document.getElementById('changes');
if(c)c.onclick=function(){{var t=document.getElementById('chg').value.trim();if(!t)return;c.disabled=true;
fetch(base+'/changes',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{notes:t}})}}).then(function(r){{if(!r.ok)throw 0;document.getElementById('cOk').style.display='inline'}}).catch(function(){{c.disabled=false}})}};
}})();
</script></body></html>"""
