# Pinnacle Physical Therapy: client context

Client id 5 in the dashboard. Dr. Brian Murphy, DPT, OCS, ATC, TPI Level 2 (+ Steve Forbush, PT, orthopedic specialist). 12511 Cantrell Rd, Suite 100, Little Rock, AR 72223 (West Little Rock). Contacts: Brian (brian@pinnacledpt.com), Chelsea Murphy (operations, mrschelseamurphy@gmail.com), Madison (part-time front desk, admin@pinnacledpt.com).

## Rules (override the shared skills)
- **SUPERSEDED 2026-12-23: the $49 visit is a consult, see "Offer" below. No "normally $150" anchor, no spot scarcity.** (Earlier: **Offer:** $49 New Patient Assessment (renamed from "Discovery Visit" by Dylan 2026-11-16: it's an assessment; kept at 30 min to match the live campaign, practice default is 60), in person, 30 min, paid on Calendly at booking. **Anchor wording is "a full evaluation is normally $150"** (their real full-eval price, confirmed by Dylan 2026-11-05). Never "the Discovery Visit is normally $150": the Discovery Visit has always been $49. Scarcity: only 10 Discovery Visits a month.)
- **Lead segment (2026-11-05):** golfers with low back pain/stiffness, 63 or younger, mostly men; Brian is TPI Level 2. Broader back/neck/shoulder/knee pain can support, not lead.
- **Age:** no Medicare-age patients (reimbursed much less). Hard age cap, not an Advantage+ suggestion.
- **Geo:** Little Rock, mostly West Little Rock.
- **Insurance (Chelsea + Madison, 2026-12-28/29):** in-network with all BCBS (incl. BCBS Medicare Advantage) and traditional Medicare; in-network is NOT fully covered (copay/coinsurance vary; secondary usually covers Medicare coinsurance); never promise $0. Other Medicare Advantage carriers or unsure plans: team verifies, AI escalates. Everything else cash pay. Main drop-off reason is price when their insurance isn't taken.
- **Voice (client's own rule):** stay positive, never dump on competitors, no negative tone. Frame the Discovery Visit as "an opportunity to see if we are a good fit for each other. We want to make sure we can achieve the outcome you are looking for."
- **Testimonials:** first names only. Ned Perme (public figure) needs explicit consent before his testimonial runs as a paid ad. The 2020 golfer testimonials (Darrell, Kevin) are cleared for paid ads (Dylan, 2026-11-05).
- **Copy in Brian's voice** (first person, signed "Brian") is cleared (Dylan, 2026-11-05).
- **Past ads:** they ran Facebook and Google ads before and felt they weren't worth the money; SEO works for them (~16 inquiries/month). Expect skepticism: report booked, paid visits, not clicks.

## Targets (Dylan, 2026-12-09; read by the daily ad check)

- **Target cost per lead: $15.** **Target cost per booked visit: $90** ($900/month ÷ the 10-visit guarantee). Reset the CPL target from the real lead-to-booking rate after about 2 weeks. The daily ad check (`dashboard/backend/ad_kill_check.py`) uses these to flag ads to pause. Change the number in `CLIENTS` there when it changes here.

## Offer (approved by Dylan 2026-11-05, campaign G5)
- Golf ads call it the **"$49 Pain-Free Golf Visit"**: the same $49 Discovery Visit and Calendly link, framed for golfers. Not back-only (Dylan): it covers whatever pain or stiffness is limiting their game (back, shoulder, hip, knee, elbow).
- ~~Anchor "a full evaluation is normally $150"; only 10 a month~~ **Dropped 2026-12-23 (Chelsea: not true), see the consult rule below.** Paid at booking; in person at Cantrell Rd.
- **The TPI screen is NOT part of the $49 visit** (Dylan, 2026-11-05). The visit is a history + a movement screen (Brian's own words) + a straight answer. Copy says "movement screen", never "TPI screen" or "golf movement screen". TPI Level 2 can be named as Brian's credential, and his TPI footage can show his golf expertise, but never as what the $49 buys.
- **The $49 visit is a consult, not treatment** (Chelsea Murphy, 2026-12-23): Brian talks with the patient, helps decide whether Pinnacle can help and makes a plan of care; he may watch them move a little. Never say or show hands-on treatment for it. No "normally $150" anchor and no "only 10 spots" scarcity anywhere (she says it isn't true). The AI asks what's going on, what it stops them doing and what they've tried before it offers the visit. Past patients: BCBS/Medicare (all plan types) book an evaluation with nothing to pay; other plans pay $49 now and $200 at the visit, paying by card adds 4% (check avoids it; confirmed 2026-12-28). Switches: `[[visit: consult]]` + `[[insurance-eval]]` in `response_ai_rules`.
- Brian's separate $99 TPI Golf Body Screen (Chenal Country Club) is still live but is NOT part of our offer: leave it alone. Never mention, compare or upsell it in our ads, funnel or texts (Dylan, 2026-11-05).

## Assets
- Portal uploads: photos of Brian, Brian + Steve, clinic shots, logos (white-text logo needs a dark/teal background). Brand colors: teal #248ca1, orange #ffab5e.
- YouTube: @pinnaclephysicaltherapy4551 (many videos: testimonials, TMJ, "how are you different", TPI golf screens).
- Blueprint (2026-10-08, design-agent/outputs/blueprint-pinnacle-physical-therapy-blueprint-2026-10-08.md) has cut 3 own-video ads + 2 rebranded UGC ads.

## Texting number (temporary swap, 2026-11-30)
- Pinnacle's own number +15014431257 (Pinnacle's own Twilio subaccount, messaging service "Pinnacle Patient Texts") has NO approved A2P campaign: rejected 2026-11-11, error 30896 (message flow / opt-in). Every text from it fails with 30034.
- Ads launch 2026-12-03, so Dylan moved Pinnacle onto Advantage Therapy's old A2P-verified number +12202262781 (Advantage's Twilio subaccount, Advantage brand + Low Volume campaign verified 2026-09-10) via take-number. The registration still names Advantage Therapy.
- **Dylan, 2026-11-30: EVERYTHING stays on +12202262781 (texts, AI agent, follow-ups, reminders, voice agents AND database reactivation) until Dylan says otherwise. Do NOT switch back automatically when Pinnacle's own A2P is approved; tell Dylan it's approved and wait.** A2P resubmitted via API 2026-11-30 (in review).
- How to switch back (only when Dylan says so): set twilio_subaccount_sid back to Pinnacle's own subaccount (the one holding +15014431257 in the Twilio console) and twilio_number back to +15014431257 in client_marketing_config, re-provision, re-sync the voice agents. Leads who texted +12202262781 keep that thread.

## Launch decisions (2026-11-30)
- Ads launched 2026-11-30 (moved up from Dec 3). $30/day, $900 cap. The ad account's card (Amex ending 6250) is NOT Dylan's; Dylan added $900 of prepaid ad credits to cover the campaign.
- Instant Form is now "Pinnacle Golf $49 Visit - funnel ending" (form 2612897802520784): same questions and consent as the old one, but the thank-you button goes to the funnel https://go.pinnacledpt.com/ instead of the booking page. All 10 ads use it. c5 and c6 (image ads) use a square crop for Facebook in-stream reels (Meta rejects portrait there).
- Reactivation runs automatically (Dylan, 2026-11-30): check-in campaign id 3 started at the first ad dollar (173 people, 30/day, from +12202262781); last call auto-starts when the $900 is spent.
- Check-in texts sign off as Brian (confirmed by Dylan).

## Winning variables (read 2026-12-09, ~$289 spend, 10 form leads, 0 booked; small sample)
Booking truth: all 3 Pinnacle bookings are Database Reactivation; 0 of 10 Meta leads booked. The post-click leak is bigger than any ad difference: 4 of 10 replied, none were sent a link (AI re-asked "9 or 4:30?" after a yes; fixed 2026-12-09). Most voice calls ended in voicemail.

| Variable | Source ad | Evidence | Status |
|---|---|---|---|
| Real golfer testimonial card with the offer strip | c5 barry-review-card | Best CPL (~$16), 23% click to lead despite lowest CTR (2.1%); mostly Facebook placement | promising |
| Lo-fi 23s video, "over 40 play 18" hook, no proof before the click | c4 | 6% click to lead; ~$26 CPL on Facebook only; $39 on Instagram got 0 leads | lost as built |
| Instagram placement | c4 | $39 spend, 0 leads | lost, consider Facebook only |
| Form lets in non-golf-pain leads ("Hips" with a broken femur) | form | 1 of 10 clearly not the target patient | fix the qualifying question |

## Meta data restrictions + Conversions API (2026-12-09)
- Events Manager flags `go.pinnacledpt.com` (pixel 539009009959223) as "Health & wellness provider/condition" (diagnostic `tiered_enforcement_full_blocking_web_actions`). Starting about 2026-12-31, standard events from that site may be blocked and the source is in a core setup; EU visitor data may be restricted. A "Request review" button exists (Diagnostics > Review solution > Review). Not requested: a PT clinic's health categorization is probably accurate, and it is a client-account action for Dylan to decide.
- Lead-form ads are the safer path while this stands; website-conversion ads (optimizing on funnel events) are the exposed ones. Re-check delivery once the restriction starts.
- Server-side Conversions API (`meta_capi.py`) was disabled for Pinnacle for a few hours on 2026-12-09, then ENABLED again at Dylan's request (`META_CAPI_DISABLED_CLIENTS` removed in Railway). It sends hashed patient contact data to a pixel Meta flagged as health data; watch Diagnostics for new warnings. Re-disable with `META_CAPI_DISABLED_CLIENTS=5`.
