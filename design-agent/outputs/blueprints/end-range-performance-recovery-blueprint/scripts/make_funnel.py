"""End Range funnel: Evolve's funnel_src.html head (the Pinnacle-style CSS, palette swapped to End Range's near-black +
teal, dark header bar like her site) with End Range's body; writes funnel_src.html (placeholders {{LOGO}} {{HERO}}
{{PH2}}) and funnel.html (images inlined from funnel_imgs.json). Needs evolve_funnel_src.html next to it the first time."""
import json
import pathlib

P = pathlib.Path(__file__).resolve().parent.parent
src_head = P / ("funnel_src.html" if (P / "funnel_src.html").exists() else "evolve_funnel_src.html")
head = src_head.read_text(encoding="utf-8").split("</head><body>")[0]
# Evolve near-black green / sage -> End Range near-black / teal (no-op once swapped)
for a, b in [("#1a1f1c", "#111416"), ("#f5f4f0", "#f4f6f7"), ("#75a895", "#00b5c5"), ("rgba(117,168,149", "rgba(0,181,197"),
             ("#e2e6e1", "#e1e7e9"), ("#56605b", "#55606a"), ("#17221e", "#0a0a0a"), ("#1f2e29", "#121619"),
             ("#284039", "#17242a"), ("#dcebe4", "#d4f3f6"), ("#9fd0bc", "#5fdde9"), ("#d4e2dc", "#d2dde0"),
             ("#bccfc7", "#b3c3c7"), ("rgba(0,12,8", "rgba(0,8,10"), ("#66706b", "#66717a"), ("#e9f2ee", "#e2f6f8"),
             ("#4f8a73", "#00808c"), ("#e3ece8", "#dfeef0"), ("#eef1ee", "#edf1f2"), ("#78827d", "#78838a"),
             ("rgba(15,40,30", "rgba(10,30,35"), ("#a9b8b1", "#a6b6bb")]:
    head = head.replace(a, b)
# her site: teal buttons with black text
for a in ("background:#00b5c5;color:#fff", "background:#00b5c5;color:#fff;"):
    head = head.replace(a, a.replace("#fff", "#0a0a0a"))
head = head.replace(".top{background:#fff;", ".top{background:#0a0a0a;").replace(
    ".top{background:#0a0a0a;position:relative;z-index:2;border-bottom:1px solid #e1e7e9}",
    ".top{background:#0a0a0a;position:relative;z-index:2;border-bottom:1px solid #1d2326}")
head = head.replace(".top .tel{display:flex;align-items:center;gap:8px;color:#55606a;", ".top .tel{display:flex;align-items:center;gap:8px;color:#b3c3c7;")
head = head.replace("<title>Evolve Physical Therapy | Richland, WA</title>", "<title>End Range Performance &amp; Recovery | Fort Lauderdale, FL</title>")

CK = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>'
ARR = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>'
PIN = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/></svg>'
CLK = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>'
USR = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="m16 11 2 2 4-4"/></svg>'
AWD = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="6"/><path d="M15.48 12.89 17 22l-5-3-5 3 1.52-9.11"/></svg>'
DOC = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="m9 15 2 2 4-4"/></svg>'
CARD = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20"/></svg>'
SRCH = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>'
HAND = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1.1L12 21l7.8-7.5 1-1.1a5.5 5.5 0 0 0 0-7.8z"/></svg>'
BOLT = '<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/></svg>'
DEAL = ('<div class="deal"><div class="deal-prices"><span class="deal-was">$175</span><span class="deal-now">$49</span>'
        '<span class="deal-save">SAVE $126</span></div><div class="deal-spots"><span class="deal-dot"></span>Only <b>10 spots</b> each month</div></div>')


def q(text, name, label):
    return (f'<div class="q"><div class="st">★★★★★</div><p>"{text}"</p><div class="who"><span class="av">{name[0]}</span>'
            f'<div><b>{name}</b><span>{label}</span></div></div></div>')


REVIEWS = "\n ".join([
    q("She is knowledgeable and takes time to actually listen to what you're saying and feeling. She was able to help my lower "
      "back pain immensely with dry needling, physical therapy, exercises to work on throughout the week, and stretches that "
      "no one else has given me.", "Kara K.", "Chronic lower back pain"),
    q("After struggling with forearm pain and limited mobility, I booked a consultation with Lindsey. Almost immediately my pain "
      "decreased significantly and within a few days my range of motion improved, and I was able to return to doing pull ups.",
      "Daniel E.", "Forearm pain, back to pull ups"),
    q("I had a torn meniscus, major hip pain and my back was extremely bad. She takes the time to listen to you and explain what "
      "is going on in your body. She is present and focused on you the whole time.", "Tammy H.", "Meniscus, hip and back"),
    q("I booked the sessions due to having neck issues from MMA practice. I started feeling relief and less pain after my first "
      "session. After a couple more sessions I felt back at 100% with no pain.", "Sadhu J.", "Neck pain from MMA"),
    q("I met Lindsey through my golf coach, who noticed some limitations in my flexibility affecting my game. After just one "
      "session using her techniques I felt so much better. This is not your standard physical therapist.", "Gregory R.",
      "Shoulder + golf mobility"),
    q("Being a national champion powerlifter, I push my body to its limit often. Lindsey always goes out of her way to help me "
      "work through my setbacks so I can keep training.", "Mike C.", "Powerlifter"),
])

BODY = f'''
<div class="top"><div class="w"><img src="{{{{LOGO}}}}" alt="End Range Performance &amp; Recovery">
 <div class="hb"><a class="tel">{PIN}Fort Lauderdale, FL</a><a class="btn" href="#">Book the $49 New Patient Assessment</a></div>
</div></div>
<div class="hero"><div class="w">
 <div>
  <span class="pill"><b></b>Fort Lauderdale sports physical therapy</span>
  <h1>Don't push through the pain. <em>Get back to training.</em></h1>
  <p>Every visit is <b>one-on-one with Dr. Lindsey Meeks, DPT</b>, inside a real training gym. She finds what's driving your pain, treats it hands-on, then builds you back to the training you love.</p>
  {DEAL}<br>
  <a class="btn" href="#">Book my $49 New Patient Assessment{ARR}</a>
  <div class="under">{CLK}Paid when you book. No referral needed.</div>
 </div>
 <div class="pic"><img src="{{{{HERO}}}}" alt="Dr. Lindsey Meeks treating a patient's knee">
  <div class="badge2">{USR}1-on-1 with a Doctor of PT</div>
  <div class="badge"><span class="bn">5.0</span><span class="bs"><b>★★★★★</b>on Google</span></div>
 </div>
</div></div>
<div class="trust"><div class="w">
 <div class="t"><span class="ic">{AWD}</span><div><b>Doctor of PT</b><span>Manual therapy + dry needling certified</span></div></div>
 <div class="t"><span class="ic">{USR}</span><div><b>One-on-one, every visit</b><span>No aides, no handoffs</span></div></div>
 <div class="t"><span class="ic">{DOC}</span><div><b>No referral needed</b><span>Start right away</span></div></div>
 <div class="t"><span class="ic">{CARD}</span><div><b>HSA / FSA welcome</b><span>Superbills on request</span></div></div>
</div></div>
<div class="s"><div class="w"><p class="eye">Real patient reviews</p><h2>Active people who <em>got back to it</em></h2><div class="wall">
 {REVIEWS}
</div></div></div>
<div class="s" style="padding-top:0"><div class="w two">
 <div><p class="eye">Who we help</p><h2>You're a <em>good fit</em> if you:</h2><ul class="fit">
  <li><span class="ck">{CK}</span>Have back, neck, shoulder, hip or knee pain that gets in the way of training</li>
  <li><span class="ck">{CK}</span>Were told to rest it, and it came right back</li>
  <li><span class="ck">{CK}</span>Lift, run, fight, golf or play, and want to keep doing it</li>
  <li><span class="ck">{CK}</span>Want one doctor, hands-on care and a training plan in one place</li></ul></div>
 <div class="ph2"><img src="{{{{PH2}}}}" alt="Dr. Lindsey Meeks coaching a patient in the gym"></div>
</div></div>
<div class="s" style="padding-top:0"><div class="w"><div class="disc">
 <p class="eye">The $49 New Patient Assessment</p><h2>What you'll <em>leave with</em></h2>
 {DEAL}
 <p class="lead">One-on-one with Dr. Meeks: your history, a posture and movement analysis, injury screening and hands-on treatment the same day. You leave knowing:</p>
 <div class="steps">
  <div class="step"><span class="n">01</span><p>What's actually driving your pain, not just where it hurts</p></div>
  <div class="step"><span class="n">02</span><p>Whether we can help, with an honest answer</p></div>
  <div class="step"><span class="n">03</span><p>A clear plan built around how you actually train</p></div>
  <div class="step"><span class="n">04</span><p>What to do at home, starting today</p></div>
 </div>
</div></div></div>
<div class="s" style="padding-top:0"><div class="w"><p class="eye">The End Range approach</p><h2>Where rehab <em>meets performance</em></h2><div class="cards">
 <div class="c"><div class="hd"><span class="ic">{SRCH}</span><span class="no">01</span></div><b>Find the real cause</b><p>A movement assessment that finds the compensations, restrictions and weak links behind your pain.</p></div>
 <div class="c"><div class="hd"><span class="ic">{HAND}</span><span class="no">02</span></div><b>Hands-on relief</b><p>Manual therapy, joint mobilization, dry needling and cupping, chosen for your body, not by routine.</p></div>
 <div class="c"><div class="hd"><span class="ic">{BOLT}</span><span class="no">03</span></div><b>Build it back stronger</b><p>Progressive strength work coached in real time, so the pain doesn't come back when you train again.</p></div>
</div></div></div>
<div class="s faq" style="padding-top:0"><div class="w"><p class="eye">Before you book</p><h2>Quick <em>questions</em></h2>
 <details open><summary>What does it cost?<span class="pm">+</span></summary><p>Our first visit is normally <span class="was-inline">$175</span>. The New Patient Assessment is <b>$49</b>, paid when you book. We only open 10 each month so every new patient gets real one-on-one time with Dr. Meeks. If you continue, she walks you through follow-up and package pricing before you commit. No surprise bills.</p></details>
 <details><summary>Do you take insurance?<span class="pm">+</span></summary><p>We're cash-based, on purpose: your care follows what your body needs, not what's covered. If you have a PPO plan, we'll give you a superbill to submit for out-of-network reimbursement, and HSA/FSA cards are welcome.</p></details>
 <details><summary>Do I need a referral?<span class="pm">+</span></summary><p>No. Florida is a direct access state, so you can book and get started right away.</p></details>
 <details><summary>Where are you?<span class="pm">+</span></summary><p>Inside Symmetry Fitness &amp; Performance, 1226 NE 8th Ave, Fort Lauderdale, FL 33304. Free parking in any "Symmetry" or "Customer" spot. Monday to Friday, 8am to 6pm.</p></details>
</div></div>
<div class="end"><div class="w"><h2>Start with a $49 New Patient Assessment</h2>{DEAL}<p>Normally $175, now $49. We only open 10 each month, so grab yours while spots are open.</p><a class="btn" href="#">Book my $49 New Patient Assessment{ARR}</a>
 <div class="row"><span>{CK}One-on-one with Dr. Meeks</span><span>{CK}No referral needed</span><span>{CK}Fort Lauderdale, FL</span></div>
</div></div>
<div class="sticky"><div class="tx"><span class="st-prices"><s class="st-was">$175</s><b class="st-now">$49</b></span><span class="st-spots">Only 10 spots/month</span></div><a class="btn" href="#">Book my visit</a></div>
</body></html>'''

src = head + "</head><body>" + BODY
(P / "funnel_src.html").write_text(src, encoding="utf-8")
imgs = json.load(open(P / "funnel_imgs.json"))
out = src.replace("{{LOGO}}", imgs["logo"]).replace("{{HERO}}", imgs["hero"]).replace("{{PH2}}", imgs["ph2"])
(P / "funnel.html").write_text(out, encoding="utf-8")
print(f"funnel.html {len(out.encode()) // 1024} KB, leftover placeholders: {'{{' in out}")
