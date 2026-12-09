# Boulder Body Solutions: client context

Dr. Aaron Shaver, DPT, Advanced MAT (Muscle Activation Techniques). Solo practitioner: he sees every patient himself, one-on-one, for the whole visit. 2935 Baseline Rd, Suite 200, Boulder, CO 80303. Cash pay. Dashboard client id 6. Books in Carepatron. Calls: 303-819-7036. Ranked #1 BusinessRate award (June 2026); DPT from Washington University in St. Louis.

These rules override the media-buying skills' defaults for this client.

## Rules (Dylan, 2026-11-09, campaign build gates G1-R3)

- **Segments:** (A) active adults who keep getting pulled out of their sport (run, ski, climb, ride, lift) and (B) chronic pain, tried everything. Not prehab/post-surgery and not elite athletes this campaign, although Aaron serves both.
- **Budget and goal:** $30/day for 30 days, aiming for 7-10 paid $49 assessments in 30 days.
- **Lead path:** Meta Instant Form, then the AI text agent ("Maya") texts the $49 booking link (paid-offer flow, the patient pays at booking). Not the landing page as the ad destination.
- **Offer on the funnel:** $49 one-on-one 60-min assessment, "normally $120", paid at booking, limited spots each month. Ongoing session prices are never quoted in ads or texts.
- **Name MAT in hooks** (Dylan, R3): "MAT" / "Muscle Activation Techniques" can be the curiosity hook. Explain it only in plain words ("finds the muscles that stopped doing their job"), never as a technical walkthrough.
- **Testimonials:** Aaron's own patients only, first name only (Max, Amie, Annette, Sando, Lisa, Gabby, Helen, Nicolene, Marc). Research quotes from Reddit/YouTube/forums are language input, never shown as testimonials. Helen's review is pre-surgery (TKR): fine as skeptic proof, but the campaign doesn't target prehab.
- **Don't compete on reviews:** every top Boulder PT clinic is rated 4.9-5.0 with 140-717 reviews. Lead with the different promise (one therapist, the whole hour; for people regular PT didn't fix), never with a star count.
- **Never promise "no more visits":** Aaron's model is weekly for about 6 weeks, then monthly maintenance ($800-5,000 per patient).
- **Imaging (Aaron, 2026-11-10):** many of his patients have degeneration / "wear and tear" on their MRI and still do well. Never imply a *normal* scan is needed or that degeneration rules anyone out. Imaging angles speak to both ("normal" or "wear and tear") and say a scan can't show which muscles are switching on.
- **Words to avoid:** "root cause", "get back to doing what you love", "unlock your body's potential", "holistic".

## Targets (Dylan, 2026-12-09; read by the daily ad check)

- **Target cost per lead: $15.** **Target cost per booked visit: $90** ($900/month ÷ the 10-visit guarantee). Reset the CPL target from the real lead-to-booking rate after about 2 weeks. The daily ad check (`dashboard/backend/ad_kill_check.py`) uses these to flag ads to pause. Change the number in `CLIENTS` there when it changes here.

## Offer (approved 2026-11-09, Dylan + Aaron)

**The Why-It-Keeps-Coming-Back Assessment.** $49, normally $120 (his real 60-min session price), paid at booking via the link the AI text agent sends. Overrides the free-consult default for this client: ads, the AI agent and the funnel all sell this offer, with the price included.
- **Included:** 60 minutes one-on-one with Dr. Aaron Shaver, DPT, the whole time · his full story and everything he's tried · a muscle-by-muscle Muscle Activation Techniques (MAT) test to find the muscles that stopped doing their job · hands-on work on what it finds, then a re-test, so he sees and feels what changed in the same visit · a clear plan.
- **No guarantee, no free option, no bonus** (Dylan, O1). Never promise a health outcome; "see what changed" describes the re-test, not a cure.
- **Urgency (real capacity):** "Dr. Aaron sees every patient himself, so there are only 10 new-patient spots a month." Goes in every ad CTA, one headline per ad, the end card, the Instant Form, the AI agent brief and the booking-invite texts; not in reminders. No countdowns or "only N left".
- **Standard CTA:** "Only 10 new-patient spots a month. Book your $49 Why-It-Keeps-Coming-Back Assessment."
- **Ski season** is an ad angle for Segment A ("before the lifts open"), not an offer deadline.
- Objections it answers and evidence: see campaign-plan.md section 3 and deep-research.md.

## Social proof (verified 2026-11-09, real numbers only)
- 5.0 on Google (9 reviews) and the "Ranked #1, BusinessRate, June 2026" award (his plaque). Used on every end card and static as "5.0 on Google · Ranked #1, BusinessRate 2026" with 5 stars, and in each ad's first text. Never quote a review count higher than the real one.
- Scarcity/urgency: "Only 10 new-patient spots this month" (monthly cap is real, resets each month). Ski season only on C4. No countdowns.
- AI B-roll in `creatives/_build/broll/` (hands-only tests, runner, skier, climber, sore-neck): never presented as Aaron or as his patients; Aaron's real photo stays wherever he's named.

## Setup state (2026-11-30)
- Meta: Dylan built it all (Aaron had no Facebook presence). Page "Boulder Body Solutions" 1378814698659673 in DigiGrowth's portfolio; separate "Boulder Body Solutions" portfolio 1516240510364530 (DigiGrowth's hit its ad-account limit) owns ad account 2083221885721008 (Dylan's Mastercard *8301), shared to DigiGrowth with full access; pixel 1720968612750885; Instant Form 1177376617961383 (2026-12-01; thank-you button opens go.boulderbodysolutions.com; replaced 1463333075326455, which pointed at the railway booking URL; Lead Gen ToS accepted 2026-11-30). Funnel live on go.boulderbodysolutions.com, booking on book.boulderbodysolutions.com (Squarespace DNS CNAMEs, 2026-12-01). Instagram @boulderbodysolutionspt (IG 17841467892606905, login email dylanrg+boulder@digigrowthllc.com; created by Dylan 2026-11-30, briefly suspended, reinstated 2026-12-01): Business account, category Physiotherapist, logo-mark avatar (ig-profile-logo.png), linked to the Page and in DigiGrowth's portfolio; all C1-C10 ads use it as their Instagram identity (the Page-backed stand-in 17841438565536607 is retired). Website link (go.boulderbodysolutions.com) can only be added from the mobile app.
- Texting: on the shared number +12202262781 (shared_number.py); his own 970 number was released 2026-11-30.
- Booking: Aaron's Google calendar shared + picked, Stripe connected. Hours Mon-Thu 10:00-17:30 Mountain, read off his Carepatron booking page (Dylan, 2026-11-30). Booking live; event 3 = "$49 Why-It-Keeps-Coming-Back Assessment" (60 min blocked, 10 spots/month, 30-day window), free consult off. All 9 Google reviews on the page.
- Squarespace (DNS for go./book.): first invite went to the wrong email; Aaron asked 2026-11-30 to resend it to dylanrg@.
- Reactivation: only contact leads that carry his database-reactivation tag (Aaron, 2026-11-01).
- Offer name everywhere (Dylan, 2026-11-30): "Why-It-Keeps-Coming-Back Assessment", matching the ads (booking page, text + voice agents, reactivation texts). Visit length is never stated: removed from all 10 ads' copy, and "A full hour" cut out of C8's video.
- Voice agent ON (2026-11-30). Stamp CONSENT LINE IS LIVE (`POST /api/clients/6/voice-agent/consent-live`) when the ads launch.
- Meta campaign 120249205274290534 + ad set 120249205289790534 (Boulder 15mi, 28-65+, Advantage audience off, FB/IG/Messenger), both PAUSED. All 10 ads built in Ads Manager via Chrome 2026-11-30 as DRAFTS (unpublished): 4:5 feed + 9:16 Stories/Reels per video, 3 texts + 5 headlines, CTA Get offer, Instant Form, AI text/visual enhancements off. API route blocked while the DigiGrowth OS Meta app is in development mode (app review pending). Ad account has verified phone +17542485326.

## Open questions for Aaron
1. ~~Google review count~~ Checked 2026-11-09: 5.0 on Google, 9 reviews. Can his website-only reviews be used in ads?
2. Insurance: does he give superbills for out-of-network reimbursement?
3. What his first-visit test-retest looks like, so it can be filmed for an ad.
4. ~~Hours~~ Mon-Thu 10:00-17:30 MT from his Carepatron page (2026-11-30).

## Winning variables (read 2026-12-09, ~$263 spend, 17 form leads; small sample, directional)
Booking truth: 2 of 17 Meta form leads booked (~$135 per ad booking). The OS used to count reactivation bookings (fixed 2026-12-09). Ad-level booking attribution starts once ad_id is stored on leads (make relay, 2026-12-09).

| Variable | Source ad | Evidence | Status |
|---|---|---|---|
| Long first-person story (55s) + mechanism in plain words + 3 first-name reviews + offer | C8 managed-never-fixed | Best CPL ($8.24), 10 of 17 leads, 22% link click to lead | promising |
| Specific-moment hook with caption ("Knee that aches by the last run?", "MANAGED IT. NEVER FIXED IT.") | C4, C6, C8 | CTR 4.1-6.2% vs ~1% elsewhere | confirmed for clicks only |
| Curiosity or attention hook with no story or proof before the click | C4, C6 | High CTR but 1 lead each; low click to lead | lost as a standalone (don't optimize CTR) |
| Short 15s concrete hook (garage actor, "MRI") | C6 | Best retention (40/22/13% at 25/50/75) but 1 lead | retention only |
| Review-led checklist static | C9 | Cheapest feed CPM ($23); lead data thin | untested |
| Stories placement | C4, C6 | CPM $285-377 distorts the averages | placement effect, not creative |
