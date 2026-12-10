---
name: previsit-video
description: Pre-visit video for a client (shown after booking, texted with the Booking Confirmation + 24h reminder to raise show-up rate). Draft the script and gather real photos for a client (the PC worker's previsit_draft job), or build/retry one by hand when Dylan says "make the pre-visit video for <client>". Not the VSL.
---

# Pre-visit video

A ~55 second portrait video in the phone agent's voice (Retell `11labs-Kate`), built from the Boulder
Body Solutions pilot (2026-12-09). **Not a sales video**: the patient already booked. Job: lower
no-shows, calm first-visit nerves, prime them for the plan.

Pipeline (all in `onboarding-agent/previsit-video/`, runs on Dylan's PC): `previsit_draft` job (this
skill) writes `spec.json` + gathers photos -> Dylan approves the script in the OS -> `previsit_build`
job runs `build.py` (voice -> `compose.py` -> Hyperframes render -> upload) -> Dylan watches it and
approves -> `previsit_build.attach()` adds the link to their texts. Backend: `dashboard/backend/previsit_build.py`.
The Marketing Setup step is `previsit_video`.

## previsit_draft (drafting section)

Nobody is watching. Finish with one status: `done` with `result = {"spec": <spec object>, "workdir": "<abs path>"}`,
or `failed` + `error`, or `stuck` + `error` saying exactly what Dylan must provide (e.g. "no real photo of the
provider anywhere: upload one on the client's portal").

1. **Read everything real** about the client. Nothing invented:
   - `media-buying-agent/clients/<slug>/client-context.md` (offer, voice rules, banned words; **client rules there override this skill**), `customer-language.md`, `deep-research.md` if present.
   - `GET /api/clients/<id>` and `/api/clients/<id>/marketing-config`, `/booking-settings` style data through `doppler run --project digigrowth --config prd -- python ...` (never type the password): clinic name, address, phone, provider name + credentials, visit type name, hours, in-person vs virtual.
   - Real reviews: the booking page's `reviews` (booking_settings) or Google reviews on file. First names only.
   - What the visit actually involves: the client's website / blueprint (`design-agent/outputs/blueprints/<slug>-blueprint/`) and their own words. If the visit flow is unclear, keep it generic and true ("tell your story, get examined, start care, leave with a plan"); never guess a method.
2. **Gather photos** into `<workdir>/assets/`, where `<workdir>` = `%TEMP%/previsit/<client_id>/` (create it; reuse if present). Real only: the provider, the clinic, hands-on care, the logo, an award/plaque if one exists. Sources, best first: client portal uploads (`GET /api/clients/<id>/uploads`, download via the admin download endpoint), the blueprint folder's photos, the client's website. **Never AI images of the provider or patients.** Crop with ffmpeg to these frames (keep faces/hands inside):
   - hero 920x860 (provider portrait or clinic), talk 920x760 (provider with a patient/at work), method 920x520 (hands-on close-up), badge 200x250 (plaque/award, optional).
   - logo: transparent PNG; `logo_close` a mark-only version if there is one (else omit, logo is reused).
3. **Write `spec.json`** exactly like `onboarding-agent/previsit-video/spec.example.json` (read it and `compose.py`'s `LIMITS`; text over the limits fails the build). Fill:
   - `brand` colors from the client's logo/site (ink dark, bg a light tint of the accent, panel near white, line a mid tint). Check contrast.
   - `trail`: four short labels for the visit's stops that fit THIS clinic (Boulder: Story, Test, Work, Plan). `method.steps` + `plan.chips` use the same words.
   - **Narration (`say` lines)**: the narrator is in the third person ("Dr. Aaron sees every patient himself"), so nothing impersonates the provider. Plain words, short sentences, ~150 spoken words in total. Each reveal on screen starts with its own line: talk = 2 lines (who + your story), method = 3 lines (intro, step 2, step 3), proof = lead-in + one line per review + a badge line, close = 2 lines.
   - Order of beats: welcome (who you're seeing, what to expect) -> one on one -> how the visit works -> clear plan -> real reviews -> address -> reschedule + see you soon.
   - Proof: 1-2 real reviews, verbatim, short (<=150 characters), first name only. Badge only if true (rating, award).
4. **Hard rules** (also check `client-context.md`): never state the visit's length; no price, spots/urgency, guarantee, "free" or refund line (urgency is not for reminders); no outcome promise ("see and feel what changed" is fine, "you'll be pain free" is not); no imaging/diagnosis claims; never explain DigiGrowth, ads, AI or how the service works; respect the client's banned words (Boulder: root cause, get back to doing what you love, holistic, unlock). If the visit is virtual, say so and drop the address scene text to "Your link is in your confirmation text"; if parking/door/arrival details aren't known, leave them out, don't invent.
5. Run `python onboarding-agent/previsit-video/compose.py` is NOT needed here; validate with
   `python -c "import json,sys; sys.path.insert(0,'onboarding-agent/previsit-video'); import compose; compose._check(json.load(open(r'<workdir>/spec.json')))"` and fix every length error.
6. Return the spec in the result. Do not record voice or render here (those cost time/money and wait for approval).

## By hand

`doppler run --project digigrowth --config prd -- python onboarding-agent/previsit-video/build.py <workdir>`
(`--stage voice|compose|render` to re-run part; delete `<workdir>/voice/<clip>.wav` to re-record one line).
It prints `RESULT {...}` with `preview.mp4` (720x1280) and `full.mp4`. Needs node, ffmpeg, Chrome, internet (Hyperframes via npx, GSAP CDN).
Upload + attach by hand: `POST /api/clients/<id>/previsit-video/presign`, PUT the file, then the OS step's approve button (or `PUT /api/clients/<id>/previsit-video`, plus `{video_line}` in the confirmation and 24h reminder texts).

## Gotchas

- Narration is recorded through a temporary Retell agent (no TTS endpoint). `record.mjs` always deletes the temp agent + LLM; if a run is killed, delete leftovers named "TEMP narration recorder" in Retell.
- Voice is the phone agent's stock Kate. Change it only if the client's phone agent uses a different voice (edit `record.mjs`).
- A second build re-records every line (the worker clears `voice/`); about $0.05 and 5 minutes.
- `hyperframes inspect` failing = text too long for a card; shorten the copy, don't suppress the check.
