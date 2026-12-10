# Onboarding Agent

Kicks off new-client onboarding the moment a rep marks a discovery call "Closed" (won) in the dialer — sends the client a welcome email with next steps and the Onboarding Call booking link. First piece of a broader onboarding pipeline Dylan plans to expand (a client-facing dashboard, contracts, kickoff docs, etc.).

**Managed by:** Dylan's Executive Assistant — see `.claude/skills/manage-onboarding-agent/SKILL.md` in the `digigrowth-brain` repo
**Run via:** Not a standalone process — logic lives in the dashboard backend and fires automatically. No manual invocation needed; editable copy is managed from the dashboard UI (Business Resources → Outreach Templates → Onboarding Kickoff).

## Skills

| Skill | Use |
|---|---|
| `.claude/skills/setup-browser-jobs/` | Recipes for the setup autopilot's browser jobs (Google reviews, DNS records, Page inbox auto-replies, Make reauthorize), run unattended by the PC worker via `claude -p --chrome` |
| `.claude/skills/previsit-video/` | Pre-visit video for a client (script + real photos, then `previsit-video/build.py`: Retell Kate narration, Hyperframes render); the `previsit_video` Marketing Setup step. Details in `docs/systems.md` |
| `.claude/skills/service-delivery-setup/` | Since 2026-12-03: starts the setup autopilot (`--start`), reports, steps in only where it's stuck, hands Dylan the launch review link. Fallback: "Help me set up service delivery for <client>": scans the client's Marketing Setup checklist (`scripts/service_delivery_status.py`), walks Dylan through the remaining launch-prep steps one at a time, and ticks each off as it's verified. Campaign build comes last, via media-buying-agent. |

## File Roles

| File | Purpose |
|---|---|
| `dashboard/backend/onboarding_sequence.py` | Welcome email default copy, `dialer_settings` template lookup, `send_kickoff()` |
| `dashboard/backend/routers/appointments.py` | PATCH `/appointment-reminders/{id}` — fires `send_kickoff()` when `outcome_close` transitions to `"closed"` |
| `dashboard/backend/routers/dialer.py` | GET/PUT `/dialer/onboarding-template` — editable copy endpoints |
| `dashboard/backend/integrations.py` | `ONBOARDING_CALENDLY_URL` — placeholder constant, Dylan fills this in once the 1-hour Onboarding Call event type exists |
| `scripts/service_delivery_status.py` | Client status for the service-delivery-setup skill: runs autocheck, prints the Setup checklist (from `dashboard/backend/setup_steps.py`) with proofs, the outstanding client ask, portal action items, onboarding progress, resources; `--tick <step id>` marks manual steps done |
| `scripts/import_google_reviews.py` | Loads every 5-star Google review (copied from Google Maps in Dylan's signed-in Chrome) onto a client's booking page, merged with what's on file; the `reviews` Setup step. Steps in the service-delivery-setup skill |
| `context/a2p-registration-sop.md` | Twilio A2P 10DLC Brand + Campaign SOP: order (opt-in proof before the campaign), consent wording, form fields, rejection handling |
| `dashboard/backend/setup_steps.py` | The Marketing Setup checklist (steps, phases, live done-proofs, client ask); `guide_autocheck.py` adds network-proven ticks every 10 min |
| `dashboard/frontend/src/panels/SOPsPanel.jsx` | `OnboardingKickoffEditor` — dashboard UI for editing the welcome email copy |

## Security

No credentials live in this directory. Gmail auth is handled by the shared dashboard backend (`integrations.py`) — nothing here to keep out of commits.

## Future Scope

Not built yet, but this is where it'll live as Dylan grows the agent:
- Client-facing dashboard (campaign stats, onboarding progress) — not designed yet.
- Contracts, kickoff docs, intake form.
