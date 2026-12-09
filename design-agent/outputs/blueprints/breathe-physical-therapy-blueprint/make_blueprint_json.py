import json, pathlib
HERE = pathlib.Path(__file__).parent
d = json.loads((HERE.parent / "rise-reframe-physical-therapy-blueprint/blueprint.json").read_text(encoding="utf-8"))
OFFER = "Only $XX (normally $XXX) and only 10 spots this month."
d.update(slug="breathe-physical-therapy-blueprint", business="Breathe Physical Therapy", business_short="Breathe",
         domain="breathephysicaltherapy.com", brand={"primary": "#141b23", "primary_text": "#ffffff", "avatar_bg": "#ffffff"},
         logo="logo.png", logo_mark="logo_mark.png",
         hero={"headline": "*10-15 new patient visits* on Breathe's calendar in your first 30 days"},
         engine_intro="You see patients the same week. Your leads should hear back in seconds, too.",
         step_blurbs=["Proven AI ads, aimed at Richland and the Tri-Cities", "One page, one offer, plus a booking page we build",
                      "If they don't pick up, it texts them within seconds and books the visit", "Calls every new ad lead within 3 minutes",
                      "Old leads, unbooked leads, no-shows: all texted back", "10 posts + an agent in your DMs",
                      "Your team marks every visit in the portal: did they show, did they become a patient, which package. That sharpens the ads, and a Google review campaign asks happy patients for a review."])
d["ads"] = {
    "headline": "Ads built from what already works",
    "intro": "AI ads that already ran in our campaigns, rebuilt for Breathe with your real patient reviews.",
    "video_items": [],
    "items": [
        {"video": "ads/ugc-thursday-web.mp4", "poster_at": 1.2,
         "primary_text": "Stretching. Rest. And a few days later it's right back?\n\nWhen pain keeps coming back, the sore spot usually isn't the whole story. Ross Craig, PT, OCS, Cert. MDT, the only certified McKenzie therapist within 50 miles of the Tri-Cities, finds what's driving it, one-on-one.\n\nRichland, WA. Book a Demo Offer. " + OFFER,
         "headline": "One-on-one PT in Richland", "cta": "Get Offer", "angle_label": "AI UGC · ran for CrosaCore", "angle": "\"Back by Thursday\" + Jen's review"},
        {"image": "ads/static_review.jpg",
         "primary_text": "\"Ross immediately identified the cause of my neck and shoulder pain, and with one straight-forward exercise, the pain resolved.\" Jared R., real patient review\n\nTried rest, stretching or another PT already? Ross Craig, PT, OCS, Cert. MDT finds the cause in a full evaluation, one-on-one.\n\nRichland, WA. " + OFFER,
         "headline": "Demo Offer · $XX, normally $XXX", "cta": "Get Offer", "angle_label": "AI static · Boulder review-card layout", "angle": "Review card: Jared + AI clinic photo"},
        {"video": "ads/ugc-square-one-web.mp4", "poster_at": 1.2,
         "primary_text": "A few good weeks back running, then a flare-up, and it's square one again?\n\nThat cycle usually needs the real cause found, not another round of resting and starting over.\n\n\"Ross correctly diagnosed me on my first visit and now I'm virtually pain free and happily back to running!\" Mariana N., real patient review\n\nOne-on-one with Ross in Richland. " + OFFER,
         "headline": "Back to running, for good", "cta": "Get Offer", "angle_label": "AI UGC · ran for CrosaCore", "angle": "\"Back to Square One\" + Mariana's review"}],
    "video_label": "Cut from your own videos", "static_label": "AI ads from our live campaigns, rebuilt for you"}
d["funnel"] = {"headline": "Ads go to a funnel, not your website", "intro": "Your website is for research. A funnel is built for one thing: booking.",
    "html_file": "funnel.html", "url": "breathephysicaltherapy.com/visit",
    "why": [{"icon": "target", "title": "Matches the ad", "text": "Same promise they just clicked."},
            {"icon": "ban", "title": "No distractions", "text": "No menu, no blog, no extras."},
            {"icon": "pointer", "title": "One button", "text": "Every button books the visit."}]}
d["agent"] = {"headline": "Texts every new lead within 30 seconds",
    "intro": "Answers questions, handles objections and books the visit while you're with a patient.",
    "greeting": "Hi! Thanks for checking out Breathe PT. What's been going on?",
    "chips": ["My low back flares up every time I run", "Why don't you take insurance?", "Can I book a visit this week?"],
    "scenarios": [
        {"key": "meta_lead", "label": "Meta ad lead", "icon": "megaphone", "status": "Ross's assistant · SMS",
         "agent_name": "Maddie", "delay_sec": 30, "reply_delay_sec": 15, "lead_name": "Jordan",
         "trigger_label": "Lead form on the ad", "trigger_btn": "Submit lead form", "trigger_event": "{name} submitted the ad lead form",
         "trigger_help": "Real timing: it texts 30 seconds after the form, then about 15 seconds per reply. Use your own first name to test it.",
         "note": "A new lead fills out the ad's form. The agent texts first, by name.",
         "opener": "Hi {name}, it's Maddie, an assistant of Ross at Breathe PT. Thanks for grabbing a Demo Offer spot! What's been bothering you?",
         "chips": ["lower back. did PT last year and it came right back", "do you take insurance?", "can you text me wednesday, slammed at work"]},
        {"key": "reactivation", "label": "Past patient", "icon": "database", "status": "Ross's assistant · SMS",
         "agent_name": "Maddie", "delay_sec": 30, "reply_delay_sec": 15, "lead_name": "Chris",
         "trigger_label": "Reactivation campaign", "trigger_btn": "Send check-in", "trigger_event": "Check-in campaign sent to {name}, a past patient",
         "trigger_help": "Past patients get a check-in every 90 days. Use your own first name to test it.",
         "note": "A past patient's check-in text goes out from Ross's assistant.",
         "opener": "Hey {name}, it's Maddie, an assistant of Ross at Breathe PT. Just reaching out, how's your shoulder doing?",
         "chips": ["honestly its been creeping back since I started lifting again", "I moved to Spokane actually", "not interested, please stop texting"]}]}
d["voice"]["intro"] = "A real phone conversation that books the visit. Try it: it'll call you right here."
d["voice"]["steps"][2]["title"] = "Books the visit"
d["reactivation"] = {"headline": "Old leads, unbooked leads, no-shows: all get booked back in",
    "intro": "People who already raised their hand get another shot, automatically.",
    "sms_when": "Past patients and old leads, every 90 days", "sms_label": "Check-in, from Ross's assistant",
    "sms": [{"from": "practice", "text": "Hey Chris, it's Maddie, an assistant of Ross at Breathe PT. Just reaching out, how's your shoulder doing?"},
            {"from": "lead", "text": "honestly it's been tight again since I started lifting"},
            {"from": "practice", "text": "Ugh, sorry to hear that, lifting will do it. Just wanted to let you know you qualify for a visit with Ross right now, basically a check-in visit."},
            {"from": "practice", "text": "It's something Ross is only offering to the first 10 people who sign up, so I wanted to let you know in case you were interested. Is that something you want to get scheduled in?"},
            {"from": "lead", "text": "yeah let's do it"},
            {"from": "practice", "text": "Awesome! Ross has Wednesday at 8am or Friday at 3pm. Which works better?"}],
    "sms2_label": "Last call, when the ad budget is spent", "sms2_when": "Ad leads who never came in",
    "sms2": [{"from": "practice", "text": "Hey Dana, it's Maddie, an assistant of Ross at Breathe PT. Just a heads up, Ross's Demo Offer spots are wrapping up. Didn't want you to miss out."},
             {"from": "event", "text": "No reply? Next day the AI voice agent calls her"},
             {"from": "lead", "text": "oh good timing, can I still get in this week?"},
             {"from": "practice", "text": "You can! Ross has Wednesday at 4pm or Friday at 9am. Which works better?"}]}
d["recovery"] = {"headline": "Plus three automatic follow-ups", "intro": "Unbooked leads, unfinished bookings and no-shows, all on autopilot.",
    "items": [
     {"icon": "clock", "label": "Lead didn't book", "when": "4 texts over 7 days, stops when they reply",
      "messages": [{"from": "practice", "text": "Hi Jess, it's Maddie, an assistant of Ross at Breathe PT. Quick heads up: Ross only opens 10 Demo Offers each month, and I'd hate for you to miss yours. Is that something you want to get scheduled in?"},
                   {"from": "lead", "text": "yes please! mornings are best"}]},
     {"icon": "pointer", "label": "Started booking, didn't finish", "when": "Minutes after they leave the booking page",
      "messages": [{"from": "practice", "text": "Hi Mike, it's Maddie, an assistant of Ross at Breathe PT. Looks like you started booking your Demo Offer for Wednesday at 3:00 PM but didn't get to finish. Want to grab it? It only takes a few seconds: booking.digigrowthllc.com/breathe-pt"}]},
     {"icon": "calendarx", "label": "No-show", "when": "Same day, then 2 more touches",
      "messages": [{"from": "practice", "text": "Hi Sam, it's Maddie, an assistant of Ross at Breathe PT. Sorry we missed you for your Demo Offer today. No worries, these things happen! Reply here or give us a call and we'll find a new time that works for you."}]}]}
d["social"] = {"headline": "Social that makes the *ads work harder*", "intro": "People check your profile after an ad. We make sure it looks active.",
    "handle": "breathept_tricities", "bio": "Cash-based PT in Richland, WA. Ross Craig, PT, OCS, Cert. MDT. Book a Demo Offer below.", "button": "Book now",
    "cards": [{"icon": "grid", "title": "10 posts", "text": "Reformatted from the ads. No filming for you."},
              {"icon": "message", "title": "AI agent in your DMs", "text": "Books the visit in the chat."},
              {"icon": "usercheck", "title": "Looks like a real practice", "text": "Recent posts, real reviews, fast replies."}],
    "grid": [{"image": "ads/ugc-thursday_poster.jpg", "reel": True}, {"image": "ads/static_review.jpg"},
             {"quote": "Ross immediately identified the cause of my neck and shoulder pain.", "attr": "JARED"},
             {"image": "ads/tile_ross.jpg"},
             {"quote": "Now I'm virtually pain free and happily back to running!", "attr": "MARIANA"},
             {"image": "ads/ugc-square-one_poster.jpg", "reel": True},
             {"quote": "You get 100% of his professional care and are never passed to an aide.", "attr": "TAMARA"},
             {"image": "ads/tile_shoulder.jpg"},
             {"quote": "He quickly identified the problem and explained it so I could understand.", "attr": "JEN"}],
    "dm_label": "AI agent in the DMs", "dm_when": "Someone messages after seeing an ad",
    "dm": [{"from": "lead", "text": "hey saw your ad, do you work with runners? my IT band is killing me"},
           {"from": "practice", "text": "We do! Ross runs marathons himself, and the goal is to keep you running, not tell you to stop. Want me to find you a time for a Demo Offer?"},
           {"from": "lead", "text": "yes, next week if possible"},
           {"from": "practice", "text": "He has Monday at 8am or Wednesday at 4pm. Which works better?"}]}
d["close_intro"] = "Your patients say Ross found the cause fast and got them moving again. We put that in front of more of the Tri-Cities."
d["outcomes"] = {"lead": {"name": "Jess R.", "sub": "Demo Offer, Wed 1:30 PM", "source": "From your ad: Back by Thursday",
    "fields": [["Showed up", "Yes"], ["Became a patient", "Yes"], ["Package", "6-visit plan"], ["Deal value", "$1,125"],
               ["Length of care", "6 weeks, plan ends Feb 12"], ["Good fit?", "Yes"]]}}
d["outcomes"]["loop"] = None
d["outcomes"]["screenshot"] = "outcome_card.png"  # the real portal disposition screen (from the Evolve blueprint)
d["reviews"] = {"now": "Today: no Google reviews yet", "sender": "Maddie", "label": "Review request",
    "when": "After a visit, from your number", "link": "search.google.com/local/writereview?placeid=ChIJS98Rwhl3mFQRT_zQQ77Rvzc",
    "steps": [{"icon": "usercheck", "title": "Your team marks the visit", "text": "Showed, became a patient, which package. A few taps in your portal."},
              {"icon": "send", "title": "A friendly ask goes out", "text": "A thank-you text from your number with your Google review link."},
              {"icon": "clock", "title": "One reminder, then it stops", "text": "No review after 3 days? One friendly nudge. Never more than that."}],
    "messages": [{"from": "practice", "text": "Hi Rachel, it's Maddie, an assistant of Ross at Breathe PT. We really appreciate you being in service with us! If Ross has helped you out, do you mind taking 30 seconds to leave him a quick Google review? search.google.com/local/writereview?placeid=ChIJS98Rwhl3mFQRT_zQQ77Rvzc"},
                 {"from": "lead", "text": "Of course! Just left one"},
                 {"from": "practice", "text": "Thank you Rachel, that means a lot to Ross!"}]}
d["chat_context"] = """Breathe Physical Therapy is a cash-based, one-on-one physical therapy practice in Richland, Washington, serving the Tri-Cities. It was founded by Ross Craig, PT, OCS, Cert. MDT, after years in traditional healthcare, to remove bureaucratic barriers and give individualized one-on-one care.

Ross Craig: Orthopaedic Certified Specialist (OCS) and Certified in the McKenzie Method of Mechanical Diagnosis and Therapy (Cert. MDT), about 18 years of experience. Breathe is the only certified McKenzie therapist within 50 miles of the Tri-Cities. Grew up in Connecticut, former collegiate swimmer, has completed a half-ironman, regularly runs marathons and hikes in the Pacific Northwest, so he understands performance, injury and recovery from both sides. Patients get 100% of his care and are never passed to an aide; he is reachable by text or phone between appointments.

Team: Cecilia Jean (CJ) Shane, DPT, CLT, nearly 20 years of experience in pelvic health, lymphedema and breast cancer care; currently on the administrative side, with clinical care planned to be added soon. Shane Craig manages the clinic.

Approach: listen first, then a full, comprehensive evaluation with no rushing, then a plan built with the patient. Philosophy: not PT 2-3 times a week for weeks on end; evidence-based, individualized care that gives patients a toolkit for lasting results. Specializes in orthopedics and the McKenzie Method.

What Breathe treats: shoulder (rotator cuff, labral and bicep tendon injuries, impingement, frozen shoulder, instability), elbow (tennis and golfer's elbow, distal bicep), knee (IT band syndrome, runner's knee, patellar tendinitis, ACL, ligament and meniscus injuries, sprains and strains, patellofemoral pain, arthritis), lumbar spine (degenerative disc disease, bulging and herniated discs, facet joint pain, sprain/strain), cervical spine (headaches, sprain/strain, whiplash, disc problems, concussions). Services: McKenzie MDT therapy, sports rehab, therapeutic exercise, pre/post-op rehab, individualized care, manual therapy, telehealth available.

First visit: the Demo Offer (always call it the Demo Offer), one-on-one with Ross, a full evaluation. Only 10 Demo Offers open each month. Patients can usually be seen the same week. Price: the Demo Offer's price is a placeholder, shown as $XX (normally $XXX), only 10 spots each month. When asked what it costs, say exactly that placeholder (\"$XX, normally $XXX\") and that the team confirms the final price when they book. Never invent a real number.

Insurance: cash-based, does not accept insurance (out-of-network). On request, Breathe provides a superbill the patient can submit to their insurance for out-of-network benefits. No referral or prior authorization needed to book.

Location and hours: inside Haven Fitness Studio, 3121 Leslie Rd, Suite 111, Richland, WA 99352. Monday, Wednesday and Friday 7:30am to 5:30pm; Saturday 10am to noon, by appointment only. Closed Tuesday, Thursday and Sunday, so never offer those days. Pacific time. [[hours: America/Los_Angeles | Mon Wed Fri 07:30-17:30 | Sat 10:00-12:00]] Phone 509-392-2574. Email ross@breathephysicaltherapy.com.

All texts to leads and past patients (ad lead follow-up and check-ins) are sent by Maddie, an assistant of Ross Craig at Breathe PT. In every text conversation speak as Maddie, introduce yourself as an assistant of Ross if asked who you are, and refer to Ross by name in the third person ("Ross has Wednesday open"), never as Ross.

Real patient reviews from the Breathe website:
- Jared R.: "Ross immediately identified the cause of my neck and shoulder pain, and with one straight-forward exercise, the pain resolved."
- Jen K.: "I was able to see him within a day. He quickly identified the problem and explained what was going on in a way that was easily understood. With a couple of simple exercises, he got me back on track within a few days."
- Mariana N.: "Ross correctly diagnosed me on my first visit and now I'm virtually pain free and happily back to running!"
"""
d["booking"] = {"headline": "Then a booking page we build for you",
    "intro": "Built in our own software, on your calendar. Every click tracked.", "url": "booking.digigrowthllc.com/breathe-pt",
    "accent": "#141b23", "timezone": "America/Los_Angeles",
    "open": {"1": [7.5, 17.5], "3": [7.5, 17.5], "5": [7.5, 17.5], "6": [10, 12]},  # Breathe: Mon/Wed/Fri 7:30-5:30, Sat 10-12
    "profile": {"photo_url": "booking_avatar.jpg", "logo_url": "logo_booking.png", "provider_name": "Ross Craig", "provider_title": "PT, OCS, Cert. MDT",
        "reviews": {"rating": 5.0, "items": [
            {"text": "Ross immediately identified the cause of my neck and shoulder pain, and with one straight-forward exercise, the pain resolved.", "author": "Jared"},
            {"text": "I was able to see him within a day. He quickly identified the problem and explained what was going on in a way that was easily understood.", "author": "Jen"},
            {"text": "Ross correctly diagnosed me on my first visit and now I'm virtually pain free and happily back to running!", "author": "Mariana"},
            {"text": "I went to Ross and he found out the problem very quickly and got me back to doing what I love and feeling good.", "author": "Chris"},
            {"text": "You get 100% of his professional care and are never passed to an aide.", "author": "Tamara"},
            {"text": "Personalized, collaborative, and meaningful care. Thank you, Ross for guiding me on my journey of recovery.", "author": "Krista"}]},
        "what_to_expect": ["One-on-one with Ross, never an aide", "A full evaluation, no rushing", "You leave with a clear plan"]},
    "event": {"name": "Demo Offer", "duration_min": 60, "location_text": "Richland, WA (Haven Fitness Studio)", "price_label": "$XX", "anchor_label": "$XXX", "spots_per_month": 10},
    "demo_note": "Demo only. On the live page this confirms the visit on your calendar and sends a confirmation text.",
    "benefits": [
      {"icon": "star", "title": "Proof where they decide", "text": "Real patient reviews and your photo, right next to the times."},
      {"icon": "pointer", "title": "Built to convert", "text": "Next available time up top, 3 quick steps, just name and mobile."},
      {"icon": "card", "title": "Fewer no-shows", "text": "A confirmation text and reminders go out automatically."},
      {"icon": "chart", "title": "Every click tracked", "text": "Which ad booked, where people dropped off, and a text to finish if they stall."},
      {"icon": "calendar", "title": "On your calendar", "text": "Synced with your Google Calendar. No double booking, no manual entry."}]}
d["ai_ads"] = {"city": "Richland", "areas": "Richland & the Tri-Cities", "doctor_short": "Ross", "doctor_spoken": "Ross Craig",
    "doctor_line": "Ross Craig, PT, OCS · one-on-one",
    "offer": {"name": "Demo Offer", "spots": 10, "spoken_spots": "ten", "was": "$XXX", "now": "$XX", "placeholder": True},
    "rating": "5.0 on Google", "end_footer": "Richland, WA · no referral needed",
    "palette": {"card": [15, 20, 26], "accent": [143, 179, 220], "panel": [22, 30, 40], "warm": [183, 208, 234]},
    "reviews": {
        "thursday": {"quote": "I was able to see him within a day. He quickly identified the problem and explained what was going on in a way that was easily understood. With a couple of simple exercises, he got me back on track within a few days.", "attr": "JEN K. · REAL PATIENT REVIEW"},
        "square_one": {"quote": "I had a leg injury that had been chronic and progressing for almost 30 years. Ross correctly diagnosed me on my first visit and now I'm virtually pain free and happily back to running!", "attr": "MARIANA N. · REAL PATIENT REVIEW"},
        "static": {"quote": "Ross immediately identified the cause of my neck and shoulder pain, and with one straight-forward exercise, the pain resolved."}},
    "photo": {"therapist": "male", "body_part": "shoulder"}}
d["results"] = {"headline": "See every booking and result in *one dashboard*",
    "intro": "Example client portal dashboards (sample numbers): bookings, spend and results at a glance.",
    "items": [{"client": "Client portal dashboard", "period": "", "image": "sample-dashboard-1.jpg"},
              {"client": "Client portal dashboard", "period": "", "image": "sample-dashboard-2.jpg"}]}
(HERE / "blueprint.json").write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
print("ok")
