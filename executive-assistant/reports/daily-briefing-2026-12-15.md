# Morning Briefing — Tuesday, December 15

## Emails

- **Retell** *(digigrowthllc.com)* — [Action required] Update your Retell API integration · 3 notices (`12/14`): legacy `POST /v2/list-calls` (`7` requests), `GET /list-agents` (`3`), and `POST /v2/create-web-call` (`3`, client **digigrowth-narration**) have been removed and requests to them now fail. The last deprecated use was `12/10`, `5:43 PM UTC`. The repo's create-web-call code (`blueprint_voice.py`, `previsit-video/record.mjs`) already calls `/v3`. Retell says no action is needed if the migration was done after `12/10`. **[ACTION]** *Check that no local script still calls the legacy list endpoints.*
- **Brian Berbati** *(digigrowthllc.com, Email Handoff lead reply)* — Re: Question for Brian · He asked if the cold email was "part of the preview for our service delivery call." You replied that he was added to the campaign by accident and you'd remove him. He answered "No worries! I like seeing the cold email sauce!" Thread closed. *Still to do: confirm he's actually removed from the sequence.*
- **You → Brian (Pinnacle PT) and Aaron (Boulder Body Solutions)** *(digigrowthllc.com, sent)* — Week 2 campaign reports · Both went out `12/14`, around `10:00 AM`. No replies yet.

## Domain Health

- `digigrowthllc.com` — DMARC pass `100%` of `436` msgs (*Postmark, Dec 6–13*). No unknown sources. `9` msgs came via forwarders: SPF failed, DKIM passed. Policy is quarantine at `25%`.

*Full detail in OS → Email Identities → Domain Health.*

## Schedule

- `12:00 PM` **$10K/mo AI Marketing Agency Blueprint** *(Charlie Morgan webinar)* — *1h* · Zoom (link in calendar invite)
- `2:00 PM` **Tattoo Consultation** — *1h*

Committed: `2h 0m` · Free: `11h 0m` *(`7:00 AM–8:00 PM`)*

## Outreach This Week

**Cold calling (Drive tracker):** No cold calling tracker found in Drive. The latest one is "September 2026 DigiGrowth Cold Calling Metrics". If a separate file tracks calls made or contacts reached, confirm the file name.

**SMS (OS, last 7 days, snapshot exported `12/14`):** `0` new messages sent · `4` contacted · `3` replied (reply rate `75.0%`) · interested `3` (`75.0%`) · booked `1` (ABR `25.0%`) *(all-time: `3,821` sent · reply rate `36.1%` · `27` booked)*
- Last 30 days, for context: `196` messages sent · reply rate `36.3%` · `13` interested · `4` booked
- **No new SMS outreach in the last 7 days.** All-time sends are still `3,821`, the same as the `12/10` snapshot.

*Fetch note: this run started at `5:03 AM`, before Railway's `5:50 AM` export, so these are yesterday's numbers. The live fetch from Railway was blocked by the sandbox's network proxy (HTTP `403`).*

## Yesterday's Performance

No data logged for yesterday. *(`12/14` has no row in the December Daily Input Tracker. The last logged row is `12/10`. Before that, rows exist only for `12/03`, `12/07` and `12/09`.)*

## Sales This Week

- **Shows**: `0` *(vs. `15` all-time)*
- **Closes**: `0` *(vs. `1` all-time)*
- **Discovery calls**: `0` *(vs. `25` all-time)*
- **Revenue**: `$0` *(vs. `$0` all-time)*

*The Sales Performance Tracker hasn't been modified since `9/25`, so the diff against the `12/08` snapshot is zero.*

**Follow-up candidates:** none in the sales tracker. Every showed row is marked Lost or Won. *(This cloud session can't reach `crm_list_followups`, so the dialer's manual follow-up list wasn't checked.)*

*Snapshot: shows=15, closes=1, discovery_calls=25, total_revenue=0*

## How to Use Your Day

- **Morning block (`7:00 AM–12:00 PM`, 5h).** One option is an SMS & email outreach block. The OS shows `0` new SMS sends in the last 7 days, and **SMS & Email** is unchecked on every December tracker row.
- **Midday gap (`1:00–2:00 PM`, 1h).** One option is working the `3` interested SMS leads from the last 7 days in the OS inbox.
- **Afternoon block (`3:00–8:00 PM`, 5h).** One option is reviewing open leads for follow-up, plus a quick check that nothing still calls the removed Retell endpoints.

*Daily briefing — Tuesday, December 15*
