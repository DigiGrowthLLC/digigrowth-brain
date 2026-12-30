# Build Campaign Plan Skill

Produce a full Meta campaign plan for a client — offer, avatar, budget/campaign settings, ad
concepts, and measurement plan — grounded in that client's real portal files, their live ad
account's actual results, deep voice-of-customer research on the target segment
(`deep-research`), and live Meta Ad Library research, not generic advice. It runs step by step,
with Dylan approving each stage. This is the one
place in this agent where budget/targeting/campaign-structure recommendations are in scope as a
written plan for Dylan to enter into Ads Manager. The Meta Ads MCP connector is used to **read** the
account (step 2); creating or editing live campaigns stays manual (see `CLAUDE.md`).

---

## Trigger

A request for a media buying plan, campaign plan, or "everything I need to launch ads" for a
specific client — as opposed to a single ad (`generate-ad` skill) or a principles-extraction task.

---

## How this skill runs: step by step with Dylan (2026-10-08)

Dylan wants to be looped into every campaign build, not handed a finished plan from a fully
automated run. The work is split into stages, and **each stage ends at a GATE**:

| Gate | After step | Dylan reviews |
|---|---|---|
| G1 | 1. Client record + portal | Client snapshot: offer, avatar(s), voice rules, assets, hard limits |
| G2 | 2. Live account data + 2B. other clients' campaigns | Diagnosis: what worked, what failed, with numbers; what's working for Dylan's other clients and what transfers |
| G3 | 3. Deep research | Runs `deep-research`'s own gates R1 (brief), R2 (raw quotes), R3 (dossier) |
| G4 | 4. Competitor ads | The 20+ proven ads shortlist and the patterns drawn from them |
| G5 | 5. Offer | Runs `build-offer`'s own gates O1 (audit + audience), O2 (3 candidates), O3 (one-pager for the client) |
| G6 | 6A. Strategy | Blockers, budget math, campaign settings |
| G7 | 5B. Content audit + 6B. Concepts | The client's full content inventory, then the 10 concept briefs built on it, one by one if he wants |
| G8 | 6C. Full plan | The assembled plan, before finalizing and publishing |

At every gate:
1. Post a short summary in chat: what you did, what you found, what you propose next. Lead with
   the decisions he needs to make, not the process.
2. Ask with `AskUserQuestion`: **Approve** / **Edit** (he says what) / **Redo or dig deeper**.
   Offer concrete choices where they exist (e.g. which segment to prioritize, which budget
   trade-off).
3. **Stop and wait for the answer.** Don't start the next stage early, don't merge two gates into
   one question, and don't fill gaps with assumptions. If something is unclear, ask at the gate.
4. Record the decision in `outputs/campaign-<client-slug>-<YYYY-MM-DD>/progress.md` (gate, date,
   approved or changed, what he said). A later session resumes from the last approved gate,
   instead of starting over.

Only skip gates if Dylan explicitly says so in the current conversation ("just run it end to
end"). An earlier session's permission doesn't carry over.

---

## Inputs Needed

Ask if not already given:
1. **Which client** (by name — match against the dashboard's Clients list, not guesswork).
2. **Budget and timeframe.**
3. **The success metric** (e.g. "10 booked consults in 4 weeks") — this is what the whole plan
   optimizes toward, not CPL or CTR in isolation.

---

## Steps

### 0. Read the client's own context file first

If `clients/<client-slug>/client-context.md` exists, read it before anything else. It holds rules
that are specific to that one client (e.g. which service to lead with, age limits, how their leads
flow), and they override this skill's general defaults wherever the two disagree. Don't copy
client-specific rules into this skill; add new ones to that client's file instead.

Before writing anything about what the visit includes, refresh the client's own description:
`doppler run --project digigrowth --config prd -- python media-buying-agent/tools/pull_visit_facts.py <client id> <slug>`.
It writes "## Visit details (client's own words)" into `client-context.md` from the portal intake. That section is
the **source of truth for what the visit is**: use only what it states (no invented tests, treatment, results,
duration or price; nothing it marks off-limits; only offers it lists as OK). No section = intake not answered: say so and ask Dylan.


### 1. Pull the client's real record and portal uploads

Never build a plan from the funnel page alone — the client portal almost always has more (a full
testimonial library beyond what's on the page, raw video, professional photos, education content).

Fetch via the dashboard API using `doppler run` so the password is never typed or echoed literally
in a command (materializing a raw secret string gets blocked by the permission classifier):

```bash
doppler run --project digigrowth --config prd -- bash -c \
  'curl -s -u "admin:$DASHBOARD_PASSWORD" "$DASHBOARD_URL/api/clients"'
```

Find the client's `id`, then:
- `GET /api/clients/{id}` — full record, and **read the whole `onboarding` object, not just
  `linked_contact`** (`linked_contact.business` can reveal geo info not stated elsewhere, like a
  "| Austin" suffix, but the real payload is in `onboarding`: `differentiation_voice.answers.avoid`
  is the client's own brand-voice rules — banned claims, tone, formatting quirks like "no em
  dashes" — and is binding on every line of ad copy written afterward; `ideal_patient.answers` gives
  the avatar in the client's own words plus the real reason people drop off (often cost, not
  interest); `offer_economics.answers` gives real pricing/LTV context worth citing to Dylan even if
  it never appears in the ad copy itself). Skipping this and building only from the deployed page +
  uploads list produces copy that can violate the client's own stated rules.
- `GET /api/clients/{id}/websites` and `GET /api/clients/{id}/marketing-config` — check
  `landing_page_url` / the websites list before assuming a funnel isn't live; a page can go from
  "pending deploy" to live between one session and the next.
- `GET /api/clients/{id}/uploads` — list every file (`id`, `file_name`, `file_type`, `file_size`).
- `GET /api/clients/{id}/uploads/{upload_id}/download` — returns `{"url": "<presigned R2 URL>"}` —
  note the path is `/download`, not `/download-url`. Download docs directly from that URL with curl.
- If a funnel URL turns up, `WebFetch` it to confirm it's actually live and check what the real CTA
  points to (a booking link can change between sessions too) — don't take a prior session's "pending
  deploy" note as still true.

Route Windows paths through the session's scratchpad directory, not `/tmp` (Git Bash's `/tmp` isn't
visible to the Windows Python interpreter used for parsing JSON/docx — use the Windows-style path
for anything Python touches).

**Extract text from any `.docx` without installing a dependency** — it's a zip of XML:
```python
import zipfile, re
with zipfile.ZipFile(path) as z:
    xml = z.read('word/document.xml').decode('utf-8')
text = re.sub('<[^>]+>', '', xml.replace('</w:p>', '\n'))
```

Read every testimonial/education doc found this way — the full set is usually much richer than
what's already been surfaced in a previous deployed page or prior output, and often reveals avatar
segments (occupations, recurring differentiators like "he comes to your home") that weren't visible
anywhere else.

**Check what any raw video actually is before treating it as ad-ready.** Real client-portal footage
is a strong asset, but "real footage exists" isn't the same as "real ad exists" — a clip of the
practitioner explaining a topic to camera is educational content, not an ad, if it has no hook, no
on-screen offer, no testimonial, and no CTA. Don't default video to the launch creative just because
it's authentic; if it's raw/educational, plan static image + text-overlay ads (real photo + a real
attributed testimonial quote + a condition checklist + one CTA) as the fast, genuinely ad-shaped
launch creative, and note the video as a Phase 2 item that needs an edit pass (title-card hook +
checklist + closing CTA card, via `talking-head-recut` or `embedded-captions`) before it's usable.

**GATE G1: client snapshot.** Show the offer and lead service, the avatar(s) in the client's own
words, the brand-voice rules from `differentiation_voice`, hard limits (age, geo), the funnel and
where the CTA goes (landing page vs. Instant Form), and an asset inventory (usable vs. needs work).
Dylan confirms that's right and names the target segment(s) for this campaign before you continue.

### 2. Pull the live ad account's real results (required when the client has any spend history)

A plan revision written without this repeats the last campaign's mistakes. Use the Meta Ads MCP
connector (`mcp__meta-ads__*`, load via ToolSearch). Find the account with `ads_get_ad_accounts` if
it isn't in the client's context file, then pull, all with `date_preset: "maximum"`:

1. **Per ad** (`ads_get_ad_entities`, `level: "ad"`): spend, impressions, reach, frequency, clicks,
   CTR, CPC, CPM, results, cost per result, status. Which ad and which angle actually produced
   results, not just clicks?
2. **Per ad set** (`level: "adset"`, plus `targeting`, `optimization_goal`, `daily_budget`): what was
   really set. Check whether age/gender are hard limits or Advantage+ *suggestions*
   (`targeting_automation.individual_setting`); a suggestion lets Meta spend outside the range.
3. **Breakdowns** at `level: "campaign"`: `["age", "gender"]` and
   `["publisher_platform", "platform_position"]`. Look for spend going to an age group the client
   can't serve, and for junk placements (Audience Network inflating cheap clicks, a placement eating
   a large share of budget with zero results).
4. **Daily trend** (`object_ids` = the campaign, `time_increment: "1"`): is CPM climbing as a small
   audience wears out? When did results actually happen?
5. **Tracking sanity check:** clicks with zero results on a website-conversion campaign usually
   means the pixel/lead event isn't firing, not that nobody converted. Say which it is.
6. **Lead quality, not just lead count:** for Instant Form leads, read what actually happened after
   the form. Pull the client's SMS threads (`GET /api/clients/{id}/sms-messages`, via `doppler run`
   as in step 1) and check how many leads replied, booked, asked about insurance, or were out of
   area. A cheap lead that can't book isn't a win.

Follow any `next_actions` the connector returns before moving on. Summarize this as a "what went
wrong / what's working" section at the top of the plan, with the numbers.

**Creative gap table.** List the client's current and past ads (`ads_get_creatives` /
`ads_get_ad_entities` at ad level) and tag each by static or video format (infographic, headliner,
callouts, comparison, transformation, grid, text-only, AI UGC, founder), awareness stage, persona
and pillar. Show what's covered and what's **missing**. The missing formats, stages and personas
are the first candidates for step 6B. For a client with no ad history, the whole table is open.

**GATE G2: account diagnosis.** Show the what-worked / what-failed summary with numbers, the
creative gap table, and what
you'd carry forward or drop. Dylan often knows context the numbers don't show (a client pause, a
form change). Skip this gate only for a client with no spend history.

### 2B. Learn from Dylan's other clients' campaigns (always; Dylan, 2026-11-05)

Before research and concepts, check what has actually worked in DigiGrowth's other client
accounts, since that's the most relevant evidence there is (same offer type, same funnel, same
text agent). For every other client folder in `clients/` (and each one's ad account ID from its
`client-context.md`, or `ads_get_ad_accounts`), pull lifetime ad-level results with the Meta Ads
MCP (`ads_get_ad_entities`, `level: "ad"`, `date_preset: "maximum"`): spend, CTR, CPC, leads/
results, cost per result, plus hook rate and hold rate for video. Then check lead quality the
same way as step 2 item 6 (that client's SMS threads: replied, booked, paid).

Write a short "What's working for other clients" table: client, ad/concept, format (AI UGC,
static, founder video...), hook, angle, cost per lead, booked/paid, verdict. Then say, concept
by concept, which techniques **transfer** to this client (format, hook structure, offer framing,
proof style, lead-form setup) and which don't (different avatar, age, geo, service, or a
client-specific asset). Carry the winners into step 6B as the first candidates, and note the
source ("worked for CrosaCore: $X CPL"). Never reuse another client's testimonials, photos,
name or results claims in this client's ads; reuse structure and generic footage only.

Show it at **GATE G2** (together with this client's own account diagnosis, or on its own when
the client has no spend history). Dylan often knows why something worked or flopped.

### 3. Deep research into the niche and target segment

Run the `deep-research` skill for the client and the segment(s) approved at G1. It has its own
three gates (R1 research brief, R2 raw quotes, R3 dossier), and those together are **GATE G3**.
If `clients/<slug>/deep-research.md` already covers this segment and is less than ~3 months old,
show Dylan what's there and ask whether to reuse it, top it up or redo it.

The approved dossier and `clients/<slug>/customer-language.md` feed everything after this: the
offer in step 5 is built around its objections and dream outcome, the angles in step 6B come from
its angle candidates, and the hooks use its language bank.

### 4. Research the live Meta Ad Library for the vertical

Run the `research-competitors` skill for this client's vertical + geo (pass the client so it can
cross-check findings against their `onboarding.differentiation_voice` rules). **It must return at
least 20 proven ads** (still active, running 6+ months) with their verbatim copy, saved to
`context/proven-ads/<vertical-slug>.md` as P1, P2, ... Don't move on to writing concepts with fewer
than 20; if research-competitors reports it couldn't find 20, tell Dylan before continuing. It browses the live Ad
Library via `playwright`, cross-checks with `WebSearch`, and separates structural patterns worth
borrowing from tone that needs to match the client — don't duplicate that process here.

`research-competitors` also appends its findings to `context/ad-creative-principles.md` itself.
Confirm the new dated section landed, but don't re-append.

**GATE G4: proven ads.** Show the 20+ proven ads as a table (P#, advertiser, months running,
format, hook) plus the patterns they share, and which ones fit the client's tone. Dylan can strike
ads he doesn't want concepts built on, or ask for more. Note each proven ad's offer too: step 5
uses them.

### 5. Build the offer

Run the `build-offer` skill for this client. It uses the approved deep-research (step 3) and the
offers in the proven ads (step 4). Its three gates (O1 audit + audience, O2 three candidates, O3
final one-pager) together are **GATE G5**. If `client-context.md` already has an approved
"## Offer" section, show it and ask Dylan whether to keep it or rebuild it.

The approved offer is what every concept, ad and CTA in this campaign sells. If the client hasn't
signed off yet, continue with the flag "offer pending client approval" and list it as a blocker
before spend. If the offer needs payment and leads come through an Instant Form, that's a blocker
too (an Instant Form can't take payment).

**Instant Form type = Pinnacle's (Dylan, 2026-12-02).** Every Instant Form is **Higher intent**
(a review screen before submit, to keep bots and accidental taps out), never "More volume", with an
intro card stating the offer, one qualifying question ("What's bothering you most?") and then name,
phone, email. Marketing Setup's "Create Instant Form" (`setup_automation.create_instant_form`) builds
exactly this; spec it the same way in plans and when building a form by hand.

**Instant Form consent line (growth package, Dylan 2026-11-16).** Every new campaign's Instant Form
carries the call consent from day one, so the AI voice agent can call its leads without swapping
forms mid-campaign (a published form can't be edited, and switching live ads to a new form means
re-review). Put this in the plan's form spec, in the form's custom disclaimer next to the text
consent: "By submitting, you agree to be contacted by <Practice> by phone, including automated
calls, and by text, about your request. Consent isn't required to receive care. Msg & data rates
may apply. Reply STOP to opt out." At launch, stamp it live (Agents → Voice Agent → CONSENT LINE IS
LIVE NOW). Foundations clients have no voice agent: text consent only.

### 5B. Audit every piece of client content before the concepts (always; Dylan, 2026-11-05)

Before writing or approving the 10 concepts, inventory **everything the client already has**
that an ad could use, so concepts are built on real assets first and only fall back to AI or
new filming where nothing fits:
- **Portal uploads** (`GET /api/clients/{id}/uploads`): look at every photo and video, note
  quality and what it shows.
- **Their YouTube channel, all of it** (videos + Shorts): list with yt-dlp, no download needed:
  ```bash
  PYTHONIOENCODING=utf-8 python -m yt_dlp --flat-playlist --print "%(id)s|%(duration)s|%(view_count)s|%(title)s" "https://www.youtube.com/@<handle>/videos"
  PYTHONIOENCODING=utf-8 python -m yt_dlp --flat-playlist --print "%(id)s|%(duration)s|%(view_count)s|%(title)s" "https://www.youtube.com/@<handle>/shorts"
  ```
  Then pull `upload_date` and resolution (`--skip-download --print "%(upload_date)s|%(height)sp"`)
  for the candidates. Also check Instagram/TikTok/Facebook Page videos and the website.
- **Sort by usefulness**: patient testimonials (video beats text), the practitioner talking to
  camera on the campaign's exact angle, demo/treatment footage, local proof (clubs, events,
  media), offer explainers. Flag anything too old, low-res (under 720p), off-brand, or needing
  consent (public figures, minors).

Write a content table (video/photo, date, length, resolution, what it shows, which concept it
can carry, edit needed) into the plan's section 1. In 6B, every concept says which real asset it
uses; propose AI actors or new filming only for gaps, and say why. Show the table to Dylan
**with the concepts at GATE G7**, never after.

### 6. Write the plan (three gated passes)

Don't write the whole plan in one go. Build it in three passes, each ending at a gate:
- **6A. Strategy** = sections 0-6 below (account data, assets, research findings, proven ads, the
  offer, blockers, budget math, campaign settings) → **GATE G6.** Dylan approves the budget
  trade-off and the settings, and confirms the blockers list.
- **6B. Concepts** = section 7 → **GATE G7.** Every concept sells the offer approved in step 5. Start from `context/pt-ad-concept-library.md` (for
  PT clients): filter out concepts the client can't honestly run, match the rest to the
  deep-research segments by each concept's "best for", and say why each pick fits this client and
  demographic (and why notable ones were skipped). Show the 10 concepts as briefs (see section 7). Dylan
  approves, edits, swaps or kills each one. If he asks, go one concept at a time. Replace any
  killed concept and bring the replacement back to this gate.
- **6C. Full plan** = sections 8-9, then the whole document assembled → **GATE G8.** **Publish the
  assembled plan as a Claude Artifact for Dylan to read (Dylan, 2026-10-25: the artifact is the
  default way he reviews and receives plans, not the markdown file).** Revisions republish to the
  same artifact URL. After his approval, finalize (copy the markdown to the client folder, step 7).

Save to `outputs/campaign-<client-slug>-<YYYY-MM-DD>/campaign-plan.md` while drafting/revising.
**Once Dylan approves the plan**, copy it to `clients/<client-slug>/campaign-plan.md` (overwrite in
place — this is the one current plan, not a version history) and delete the working
`outputs/campaign-<client-slug>-<YYYY-MM-DD>/` folder. See `CLAUDE.md`'s "Output Files" section — the
same finalize-then-delete convention `generate-ad` uses for creative applies here. Structure that's
worked:

0. What the live account data shows (from step 2): what went wrong, what's working, with numbers.
   Skip only for a client with no spend history.
1. What's in the portal (asset inventory — this changes what's possible, e.g. real video means no
   AI-image fallback is needed).
2. What the full source material adds beyond what was already known (richer avatar segments), plus
   the deep-research headlines from step 3: top pains, what they've tried, objections, the
   emotional register to lead with, and the strongest verbatim phrases (link to
   `clients/<slug>/deep-research.md` for the rest).
3. Ad Library findings and how they apply (with the tone/structure caveat from step 4): the 20+
   proven ads as a table (P#, advertiser, months running, format, hook, copy structure), then the
   patterns they share. Then **the offer** from step 5: name, what's included, price or free, risk
   reversal, real capacity, the objections it answers, and whether the client has signed off.
4. Blockers to clear before spending anything (undeployed landing page, missing Meta Pixel, missing
   Conversions API, no Meta Business Portfolio set up, geo unknown) — see the "Meta Ads Beginner
   Fundamentals" source in `ad-creative-principles.md` for why each of these has to be confirmed
   before the first ad, not fixed after spend has already started.
   Also list **account-restriction risk** (Meta restricted many ad accounts, business managers, pages
   and pixels in 2026): confirm the client owns their Business Portfolio with admin access for Dylan,
   a second admin on file, pixel + CAPI data also kept in our OS, and ad assets/plan saved in
   `clients/<slug>/`. A restricted account is a lead-flow outage, so say what the fallback is.
4a. **Target cost per lead (required, Dylan 2026-12-09).** State one number per client, derived from what a booked visit is worth and the share of leads that book, and get Dylan's approval at G6. Write it into `clients/<slug>/client-context.md` "## Targets" and add the client to `CLIENTS` in `dashboard/backend/ad_kill_check.py`. No campaign launches (step 8) until this is set: the daily ad check and every kill decision depend on it.
5. Budget-reality math: check the requested budget/timeframe against the house format's **$25/day
   minimum** (see 6). If the client's budget can't sustain $25/day for the whole timeframe, say so
   explicitly and give the trade-off (run $25/day and finish early, or extend the timeframe) rather
   than quietly dropping below the minimum. Then do the actual arithmetic (budget ÷ target CPL ÷
   assumed lead→result conversion rate) to show whether the stated goal is realistic, tight, or a
   stretch on the stated budget.
6. Campaign settings table (objective, budget, ad set, audience, geo, placements, ad count). **House
   format (Dylan, 2026-10-06), the default for every client:**
   - **1 campaign, 1 ad set, about 6-8 active ads (launch with up to 10, then let the ad check trim).**
     Budget on the campaign or ad set (same thing with one ad set), **minimum $25/day**. Meta's
     delivery decides which ads get spend; don't split into per-concept, per-format or per-audience
     ad sets. **Why (Dylan + research, 2026-12-09):** Meta wants about 50 conversions per ad set per
     week to stabilize, which is about $750/week ($107/day) at a $15 CPL. A $30/day client makes about
     8-13 leads a week, so even one ad set is under it, and every extra ad set makes it worse. Sources
     are practitioner blogs, not controlled tests (see `ad-creative-principles.md`, 2026-12-09).
   - **Rotation, not new ad sets.** Every 2 weeks the daily ad check (`ad_kill_check.py`) cuts clear
     losers and 2-3 new concepts go into the same ad set beside the winners. Never edit or pause a
     profitable ad. New batches are added to the live ad set, not a new "test" ad set.
   - **Only split ad sets at about $75-100/day or more**, and then as proven winners vs. new tests,
     not by concept. Raising budget is the real lever for faster reads; at a fixed budget, run fewer
     ads so each gets more of the same money.
   - **Heavily video:** at least 7 of the 10 ads are video (AI UGC via `generate-ad`'s "AI UGC Video
     Ads" loop, or edited client footage); statics fill the rest. This deliberately overrides the
     older "segment statics and video into separate ad sets" and "ad set trio" guidance (the $30/day source) in
     `ad-creative-principles.md`: with statics kept to a small minority, the risk of cheap-CPM images
     starving the videos is small, and one ad set concentrates learning instead of splitting it.
   - Audience broad within the client's hard limits (geo, and any age/gender rules in their
     `client-context.md`), set as hard limits, not Advantage+ suggestions.
   - Note the format explicitly in the plan rather than assuming the reader knows why.
   - **Measurement + optimization stages (Dylan, 2026-12-09), the default for every client.** Every
     campaign starts at **Stage 1: optimize for Lead (Instant Form)**; the server-side Conversions API
     (`meta_capi.py`) feeds booked/paid events from day one, so history builds for later. Never start a
     new client on optimize-for-booking: a new pixel has no booking history and Instant Form bookings
     are slow and rare. **Stage 2** (qualified-lead / "conversion leads" optimization) and **Stage 3**
     (optimize for the `Schedule` event, about 50 per week per ad set) are Approve/Edit/Redo steps, only
     after the volume exists. Judge ads by **cost per booking** (`GET /api/clients/{id}/ads-by-booking`
     joined with Meta spend), not cost per lead, once leads carry an `ad_id`.
   - **When 1-2 ads take 65%+ of spend and the hog converts worse than another ad** (seen on Boulder
     and Pinnacle, 2026-12-09), raise it with Dylan as a restructure option: one ad set per creative
     concept (2-3 ads each, ad-set budgets) instead of the one-ad-set default. Don't switch on your own.
7. Ad concepts — **exactly 10, and every one a genuinely different concept or a very different
   variation**: a different avatar, angle/reason to buy, format (UGC selfie, talking-head, POV text,
   static quote card, etc.), actor, or hook + script. A new headline or thumbnail on the same ad does
   not count as one of the 10. **Each concept is built on one proven ad** from step 4: it borrows
   that ad's structure (hook type, copy flow, format, proof style) and adapts it to the client's
   real offer, avatar and assets, **and on one deep-research angle** from step 3: its hook and
   callout use the segment's own words from `customer-language.md` (cite the quote it came from).
   Use a different proven ad for each concept where possible, and never base two concepts on the
   same one with only cosmetic changes. Write each concept as a **brief** (the six fields from the
   Creative Don section of `ad-creative-principles.md`): concept, creative type, angle, headline,
   CTA, visual direction, plus the lead element (Attention / Curiosity / Emotion / Connection) and
   core emotion. **Spread the 10 across the awareness ladder and the three pillars** (AdsMastery
   2027 section of `ad-creative-principles.md`): about 3 unaware/problem-aware, 4 solution-aware and
   3 product/most-aware; about a third each AI UGC actor video, AI static/scene, and in-house
   (founder story or clinic footage, when the client has it. Otherwise fill with AI and say so).
   For one avatar, that usually means 2-3 angles, each shown through different formats (review,
   benefit, founder, educate, problem, offer), not variants of one format. Include **one
   full-structure video** (~40-60s, the 6-beat hook → story → why-we-work → risk reversal →
   testimonials → CTA, see `generate-ad`), usually at the solution-aware stage. Lay them out as a table
   (concept, proven reference P#, what's borrowed, research quote, awareness stage, pillar,
   creative type, format, avatar, angle, hook, lead element) so the spread is visible. No
   two concepts share a creative type and angle, and flag any two that are too close. Each names which actual client file or
   generated asset it uses (video/photo filename, specific testimonial), not a hypothetical asset.
   Check every line of copy
   against the client's own brand-voice rules from `onboarding.differentiation_voice` before
   finalizing (banned claims, tone, formatting quirks) — attribute strong testimonial outcomes as a
   direct quote from the patient rather than restating them as the business's own promise, which is
   usually how a "no guarantees" rule gets violated by accident.
8. Measurement plan (north-star metric, target cost/result, weekly checkpoint questions). Include
   the **spend-spread check**: healthy = spend reaching most of the 10 ads. If spend is stuck in
   2-3 ads, the next batch adds new *formats*, not variants. Kill rule: judge the ad set by cost per
   booked consult. Don't kill an ad only because its own cost per lead is worse while it's getting
   spend. Do kill policy problems, and ads with zero results past the minimum-spend threshold. The
   read window: **no read, win or loss, before 3 days** (day-1 "pity traffic" is misleading), and
   judge the ad set over 7+ days. Spend goes **deeper per concept, not wider**: when a concept needs
   more testing, add creatives to it, don't launch more concepts. **Plateau levers** when a winner hits
   its cap, after fatigue is ruled out: a better offer (`build-offer`), a better funnel/booking page
   (run as its own gated test, never mid-test), faster follow-up. Never touch a profitable ad; add new
   concepts beside it. Judge new concepts by the client's own **concept hit rate** (log it in
   `client-context.md`); the aim is better concept thinking, not more ads. The
   scaling path: when the first avatar plateaus, open the next `deep-research` segment
   (personification), not more variants. For video, read **hook rate** (3-second views ÷
   impressions) and **hold rate** (ThruPlays or average watch time) together. Low hook rate = fix
   the first frame. Good hook, low hold = fix the body. Good hook and hold with few leads = the
   ending isn't handling objections, so fix the CTA.
9. Concrete next steps for Dylan, in priority order.

### 7. Publish as a Claude Artifact

Default for every campaign plan (Dylan, 2026-10-25). Use the `Artifact` tool to publish the plan as a
designed HTML page (load `artifact-design` first) at GATE G8, and republish to the same URL after any
edit, so Dylan reads, reviews and keeps it outside the terminal. This is the primary deliverable for
this skill, not the markdown file (the markdown file is the working save; the artifact is what gets
handed over). Put the artifact link in `clients/<slug>/campaign-plan.md` (top line) so a later
session updates the same artifact (`url`) instead of creating a new one.

---

## After Delivering

Ask whether to (a) generate the actual ad creative for the approved concepts (`generate-ad` writes
3 copy variations per ad, each modeled on a proven ad's copy from `context/proven-ads/`) (hand off to
`generate-ad` for anything needing an AI image, or to `content-agent`'s `embedded-captions` skill if
overlaying captions/CTA text onto existing raw client video), or (b) wait for a blocker (landing
page deploy, geo confirmation) to clear first.

Creative production runs gated too (see `generate-ad`'s "Review gates"): copy, then image or actor
still, then video, with Dylan approving each concept at each stage before money is spent on the
next one.

## 8. Hand the approved batch to the setup autopilot (Dylan, 2026-12-03)

Once Dylan has approved the **final** ad batch (the last gate), the rest is automatic. Don't ask
again, just do these two things and report the result:

1. **Upload the campaign, PAUSED.** Build it in the client's ad account exactly as the approved plan
   says (1 campaign, the ad sets, every approved ad with its approved copy, the **"Get offer"**
   button, the client's Instant Form = `meta_form_id` from `GET /api/clients/{id}/marketing-config`,
   their pixel, Advantage+ audience / geo as planned). Everything **PAUSED**: never activate
   anything yourself. Use the Meta connector (`ads_create_campaign` → `ads_create_ad_set` →
   media upload → `ads_create_creative` → `ads_create_ad`); if its media upload says "gradually
   rolled out", upload through the Graph API with `META_SYSTEM_USER_TOKEN` from Doppler
   (`/act_<id>/advideos`, `/act_<id>/adimages`) instead. Then register the campaign:
   `POST /api/clients/{id}/autopilot/campaign {"campaign_id": "<id>"}`.
   The autopilot watches Meta's review, flags rejected ads on the launch review page, and publishes
   only after Dylan clicks **Approve launch** there and every ad is approved.
2. **Queue the organic posts** (when the client has social media management): one caption per
   approved creative (the ad's hook and story without ad-only urgency, soft CTA, 3-5 local
   hashtags; plain characters, no emojis), saved as `posts.json`, then
   `doppler run --project digigrowth --config prd -- python media-buying-agent/tools/queue_organic_posts.py <client id> posts.json`
   (10 posts, one every 3 days from launch, Facebook + Instagram; the OS posts them itself).
   The captions show on the launch review page for Dylan to check before he approves.

Then tell Dylan the launch review link (`GET /api/clients/{id}/autopilot` → `review_url`).
