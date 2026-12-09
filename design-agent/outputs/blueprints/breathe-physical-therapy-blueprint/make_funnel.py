import re, base64, io, pathlib
from PIL import Image
HERE = pathlib.Path(__file__).parent
src = (HERE.parent / "rise-reframe-physical-therapy-blueprint/funnel_src.html").read_text(encoding="utf-8")
css = src[src.index("<style>"):src.index("</style>") + 8]
MAP = {"#2e1c0f":"#0f141a","#3b2413":"#141b23","#4a2f1a":"#1b2531","#c69c55":"#8fb3dc","#e0b86f":"#b7d0ea","#a87a35":"#4f7fb0",
 "#9a7232":"#3f6a99","#f6ecdf":"#eaf1f8","#eadfd3":"#dde5ee","#faf3ed":"#f5f8fb","#2b1a0e":"#10161d","#6b5443":"#4b5a69","#7a6453":"#5d6c7b",
 "#8a7362":"#6d7c8b","#f1e6d8":"#e3ecf5","#f3ebe1":"#e8eef5","#d9c6b1":"#b9c8d8","#eadccb":"#d3deea","#f3e6d6":"#e4edf6","#c8b49e":"#a9b8c8",
 "rgba(198,156,85,":"rgba(143,179,220,","rgba(60,35,15,":"rgba(15,30,50,","rgba(20,10,0,":"rgba(5,10,20,","#e0a100":"#8fb3dc"}
for a, b in MAP.items(): css = css.replace(a, b)
css = css.replace(".st{color:#8fb3dc", ".st{color:#e0a100").replace(".badge .bs b{display:block;color:#8fb3dc", ".badge .bs b{display:block;color:#e0a100")
def ic(p, w=2): return f'<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round">{p}</svg>'
CK = ic('<path d="M20 6 9 17l-5-5"/>', 2.6)
ARROW = ic('<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>', 2.4)
def img(path, w, q=78):
    im = Image.open(HERE / path).convert("RGB"); im.thumbnail((w, w * 2)); b = io.BytesIO(); im.save(b, "JPEG", quality=q)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
lb=io.BytesIO(); _l=Image.open(HERE/"logo.png").convert("RGBA"); _l.thumbnail((420,200)); _l.save(lb,"PNG",optimize=True); logo = "data:image/png;base64," + base64.b64encode(lb.getvalue()).decode()
HERO, PH2 = img("photo_hero.jpg", 620, 70), img("photo_ph2.jpg", 620, 70)
deal = '<div class="deal"><div class="deal-prices"><span class="deal-was">$XXX</span><span class="deal-now">$XX</span><span class="deal-save">SAVE $XX</span></div><div class="deal-spots"><span class="deal-dot"></span>Demo Offer: only <b>10 spots</b> each month</div></div>'
def q(text, n, who, sub): return f'<div class="q"><div class="st">★★★★★</div><p>{text}</p><div class="who"><span class="av">{n}</span><div><b>{who}</b><span>{sub}</span></div></div></div>'
body = f'''<body>
<div class="top"><div class="w"><img src="{logo}" alt="Breathe Physical Therapy">
 <div class="hb"><a class="tel">{ic('<path d="M12 22s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/>')}Richland, WA</a><a class="btn" href="#">Book your Demo Offer</a></div>
</div></div>
<div class="hero"><div class="w">
 <div>
  <span class="pill"><b></b>Richland physical therapy</span>
  <h1>Pain keeps coming back? <em>Find out why.</em></h1>
  <p>One-on-one with <b>Ross Craig, PT, OCS, Cert. MDT</b>, the only certified McKenzie therapist within 50 miles of the Tri-Cities. A full evaluation, a clear cause, and a plan you can use.</p>
  {deal}<br>
  <a class="btn" href="#">Book my Demo Offer{ARROW}</a>
  <div class="under">{ic('<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>')}Same-week appointments. No referral needed.</div>
 </div>
 <div class="pic"><img src="{HERO}" alt="Ross Craig assessing a patient's shoulder">
  <div class="badge2">{ic('<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="m16 11 2 2 4-4"/>',2.2)}1-on-1, every visit</div>
  <div class="badge"><span class="bn">Ross Craig</span><span class="bs"><b>★★★★★</b>5.0 on Google</span></div>
 </div>
</div></div>
<div class="trust"><div class="w">
 <div class="t"><span class="ic">{ic('<circle cx="12" cy="8" r="6"/><path d="M15.48 12.89 17 22l-5-3-5 3 1.52-9.11"/>',1.9)}</span><div><b>Certified McKenzie</b><span>Only one within 50 miles</span></div></div>
 <div class="t"><span class="ic">{ic('<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="m16 11 2 2 4-4"/>',1.9)}</span><div><b>Ross, every visit</b><span>Never passed to an aide</span></div></div>
 <div class="t"><span class="ic">{ic('<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="m9 15 2 2 4-4"/>',1.9)}</span><div><b>No referral needed</b><span>No insurance hoops</span></div></div>
 <div class="t"><span class="ic">{ic('<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',1.9)}</span><div><b>Seen the same week</b><span>Not weeks from now</span></div></div>
</div></div>
<div class="s"><div class="w"><p class="eye">Real patient reviews</p><h2>Patients who wanted <em>answers, fast</em></h2><div class="wall">
 {q('"Ross immediately identified the cause of my neck and shoulder pain, and with one straight-forward exercise, the pain resolved."','J','Jared R.','Neck and shoulder pain')}
 {q('"I was able to see him within a day. He quickly identified the problem and explained what was going on in a way that was easily understood. With a couple of simple exercises, he got me back on track within a few days."','J','Jen K.','Low back pain')}
 {q('"Ross correctly diagnosed me on my first visit and now I\'m virtually pain free and happily back to running!"','M','Mariana N.','A leg injury, almost 30 years')}
 {q('"I went to book a doctor\'s appointment and 3 months was the soonest they could get me in. I went to Ross and he found out the problem very quickly and got me back to doing what I love."','C','Chris A.','Pain that wouldn\'t quit')}
 {q('"You get 100% of his professional care and are never passed to an aide. He was able to help me navigate some particularly crippling pain."','T','Tamara P.','Patient review')}
 {q('"Personalized, collaborative, and meaningful care. Thank you, Ross for guiding me on my journey of recovery to regain happiness, function, and life."','K','Krista A.','Patient review')}
</div></div></div>
<div class="s" style="padding-top:0"><div class="w two">
 <div><p class="eye">Who we help</p><h2>You're a <em>good fit</em> if you:</h2><ul class="fit">
  <li><span class="ck">{CK}</span>Have back, neck, knee or shoulder pain that keeps getting in the way</li>
  <li><span class="ck">{CK}</span>Have done PT or chiropractic care before and it didn't stick</li>
  <li><span class="ck">{CK}</span>Want to keep running, lifting or training, not be told to stop</li>
  <li><span class="ck">{CK}</span>Want a clear answer and a plan, not 3 visits a week for months</li></ul></div>
 <div class="ph2"><img src="{PH2}" alt="Ross Craig treating a patient"></div>
</div></div>
<div class="s" style="padding-top:0"><div class="w"><div class="disc">
 <p class="eye">The Demo Offer</p><h2>What you'll <em>leave with</em></h2>
 {deal}
 <p class="lead">Tell Ross your story, get a full evaluation, and leave knowing:</p>
 <div class="steps">
  <div class="step"><span class="n">01</span><p>What's actually driving your pain, not just where it hurts</p></div>
  <div class="step"><span class="n">02</span><p>Whether Breathe can help, with an honest answer</p></div>
  <div class="step"><span class="n">03</span><p>A clear plan for how to move forward</p></div>
  <div class="step"><span class="n">04</span><p>Exercises you can start at home right away</p></div>
 </div>
</div></div></div>
<div class="s" style="padding-top:0"><div class="w"><p class="eye">The Breathe approach</p><h2>How we <em>treat it</em></h2><div class="cards">
 <div class="c"><div class="hd"><span class="ic">{ic('<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',1.9)}</span><span class="no">01</span></div><b>Listen first</b><p>A full evaluation using the McKenzie Method. No rushing you out the door.</p></div>
 <div class="c"><div class="hd"><span class="ic">{ic('<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',1.9)}</span><span class="no">02</span></div><b>Find the cause</b><p>Evidence-based treatment built around your body and your circumstances, one-on-one with Ross.</p></div>
 <div class="c"><div class="hd"><span class="ic">{ic('<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',1.9)}</span><span class="no">03</span></div><b>Leave with a toolkit</b><p>Not PT 2-3 times a week for weeks. You get the tools to keep the result.</p></div>
</div></div></div>
<div class="s faq" style="padding-top:0"><div class="w"><p class="eye">Before you book</p><h2>Quick <em>questions</em></h2>
 <details open><summary>What does it cost?<span class="pm">+</span></summary><p>The Demo Offer is $XX (normally $XXX), a placeholder until the offer is set. We only open 10 each month so every new patient gets Ross's full attention. No surprise bills.</p></details>
 <details><summary>Do you take insurance?<span class="pm">+</span></summary><p>Breathe is a cash-based clinic, on purpose. Insurance decides how long you're seen and how often. At your request we provide a superbill you can submit for out-of-network benefits.</p></details>
 <details><summary>Do I need a referral?<span class="pm">+</span></summary><p>No. You can book directly and be seen the same week, with no prior authorization or waiting on a doctor's appointment.</p></details>
 <details><summary>Where are you?<span class="pm">+</span></summary><p>Inside Haven Fitness Studio: 3121 Leslie Rd, Suite 111, Richland, WA 99352. Mon, Wed, Fri 7:30am to 5:30pm, Saturday 10am to noon, by appointment.</p></details>
</div></div>
<div class="end"><div class="w"><h2>Book your Demo Offer</h2>{deal}<p>We only open 10 each month, so grab yours while spots are open.</p><a class="btn" href="#">Book my Demo Offer{ARROW}</a>
 <div class="row"><span>{CK}One-on-one with Ross</span><span>{CK}No referral needed</span><span>{CK}Richland, WA</span></div>
</div></div>
<div class="sticky"><div class="tx"><b class="st-now" style="font-size:15px">Demo Offer</b><span class="st-spots">$XX, normally $XXX · 10 spots/month</span></div><a class="btn" href="#">Book my visit</a></div>
</body></html>'''
html = '<!doctype html><html lang="en"><head>\n<title>Breathe Physical Therapy</title><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">\n' + css + '\n</head>' + body
(HERE / "funnel.html").write_text(html, encoding="utf-8")
print(len(html)//1024, "KB")
