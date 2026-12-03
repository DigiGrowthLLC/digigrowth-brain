# Patient Acquisition Blueprint — End Range Performance & Recovery — 2026-12-02

Slug: end-range-performance-recovery-blueprint
URL: https://pages.digigrowthllc.com/lp/end-range-performance-recovery-blueprint
Chat: tested live (yes): insurance + knee question came back as two texts from her facts (no insurance billing, PPO superbill, HSA/FSA, then "Want me to find a time for your $49 New Patient Assessment?"); "can I book this week?" offered two times.
Sent to prospect: no

Auto-run after Dylan marked a two-call close on Dr. Lindsey Meeks' first sales call (contact `5ba4fed1-6328-4f52-96ca-6e588d64c1f7`). Source: `blueprints/end-range-performance-recovery-blueprint/`.

## Practice facts used
- Site (endrangeperformance.com, custom site, dark theme, teal `#00b5c5` buttons with black text): cash-based, one-on-one, no aides; inside Symmetry Fitness & Performance (1226 NE 8th Ave, Fort Lauderdale, FL 33304), "used by professional fighters and NFL athletes"; FL direct access; PPO superbills, HSA/FSA; $60 late-cancel/no-show fee.
- Jane (endrange.janeapp.com): $175 New Client PT Evaluation (75 min), $150 follow-up (60 min), $80 focused session (30 min), $125/session membership (4/month), $100 online consult. Funnel anchor = $175, SAVE $126.
- Google Places (`ChIJ3_2royG12YgRORl0wKsevUs`): 5.0, 40 reviews, Mon-Fri 8am-6pm. Review link `search.google.com/local/writereview?placeid=ChIJ3_2royG12YgRORl0wKsevUs`.
- Reviews: Places returned Kara, James, Tammy, Daniel, Mike (Google). Her site's carousel (`site.js` REVIEWS) adds Mike C., Sadhu, Alan, Leslie, Gregory, Aida (not confirmed on Google via Places).

## Ads
**Own content (Instagram only, no YouTube/TikTok; 14 posts found by loading the profile in headless Chromium, 12 reels downloaded with yt-dlp, no login; most are music-only exercise demos, so per Dylan's Evolve feedback the three ads use three different formats):**
- `own-meniscus` (26.8s): reel `DXasSbJgZ8y` (her at home, "at-home trick for meniscus problems"), cuts 6.45-24.40 + 36.85-42.10 ("If anybody has a flap or a small tear in their meniscus... That just happened to me right now" + "You should not push through that or you shouldn't try to crank that and just get past it"). Her burned-in story text kept (top), word captions added at the bottom (her text isn't a transcript), hook card "Knee catching or locking up? Don't push through it.", name lower-third, $175 → $49 end card. Her "send me a DM" text (~88s) is cut.
- `own-tour` (19.9s): reel `DWbh_JkAY3X` 8.0s + 24.6s (End Range sign, dry needling) + 6 website photos, one-line kinetic captions ("This isn't a typical PT clinic." / "It's inside a training gym." / "Dry needling." / "Cupping." / "Hands-on work." / "Real strength training." / "A full hour, one-on-one."), name card on her headshot. Music = audio of reel `Dcl7TamhhVc`.
- `own-reviews` (21.6s): title band "What her patients say / 5.0 on Google · Fort Lauderdale", review cards Sadhu (neck, MMA), Tammy (meniscus, hip, back), Mike C. (powerlifter) over dimmed photos. Music = audio of reel `DdxBR3-slnV`.
- Music beds are Instagram audio: swap for licensed audio before running.

**Default AI ads:**
- `static_review.jpg`: library photo `female-shoulder.jpg` ($0). Quote from Gregory's site review, condensed: "A bad shoulder awaiting replacement. After just one session, I felt so much better." No reviewer name on the image.
- **fal.ai was out of credit** (403 "User is locked. Reason: Exhausted balance"), so both UGCs were built without new footage (`scripts/ugc_nofal.py`):
  - `ugc-thursday` (15.2s): generic "Back by Thursday?" line + Kara's Google review card + end card.
  - `ugc-square-one` (19.4s): generic line + the cached "First visit's 49 bucks right now. Only 10 spots a month." take (match 100%) + Daniel's Google review card + end card.
  - Full versions after a top-up: `doppler run ... python design-agent/tools/default_ai_ads.py blueprint.json --generate` makes th-t2 ("Turns out there's a PT in Fort Lauderdale who works one-on-one the whole visit."), sq-t2 ("So there's a PT in Fort Lauderdale, Doctor Meeks, one-on-one start to finish.") and th-t3 ("Normally a hundred seventy-five, right now it's forty-nine. And there's only ten spots a month."). That's ~$3.60, since the $175 anchor isn't the cached $150 take. Copy `references/default-ads/takes/sq-offer.mp4` to `ai_ads_work/takes/sq-t3.mp4` first so Square One's offer line stays free.
- **fal spend this run: $0.**

## Funnel + booking page
- Funnel = Evolve's Pinnacle-style funnel restyled (dark header like her site, teal buttons with black text). Hero "Don't push through the pain. Get back to training." (matches the knee ad), hero photo = her hands-on knee photo. Review wall: Kara, Daniel, Tammy, Sadhu, Gregory, Mike C. FAQ: cost ($175 → $49, 10/month), insurance, referral, location + parking.
- Booking page: `booking.digigrowthllc.com/end-range` (simulated), 10 reviews (first names), New Patient Assessment 60 min at "Inside Symmetry Fitness, Fort Lauderdale", $49 normally $175, 10 spots, America/New_York.

## Chat context gaps
- Assessment length: her site says 75 min (services) and 60 min (FAQ); the chat context doesn't state it.
- Nothing on Medicare, weekend hours or how far ahead she books.

## Other
- Outcomes mock lead: Jess R. from the "Knee locking up?" video ad, 8 follow-up visits × $150 = $1,200.
- Voice timeline says "Redial, then a text." (no voicemails since 2026-12-02).
- Not sent to the prospect.
