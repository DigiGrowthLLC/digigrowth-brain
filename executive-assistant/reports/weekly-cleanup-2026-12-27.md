# Weekly Cleanup — 2026-12-27

## Auto-Fixed
- Nothing auto-fixed this week. Every detection hit was either a verified false positive or a recurring judgment call that needs your decision (details below). The only real unused imports in the backend were already removed last week (`timezone` in `ad_kill_check.py`, `shutil` in `previsit-video/build.py`), and no new behavior-neutral, high-confidence fix surfaced in the files changed since the last run.

## Needs Approval
All three items below are recurring — they were in last week's report too, with the same recommendations. None were touched because each would change an API surface, remove real content, or require a reviewed refactor that can't be verified unattended.

- **Four zero-caller functions (recurring since 2026-11-15).** Each has exactly one occurrence in the repo (its own definition), confirmed across `.py`/`.jsx`/`.js`/`.json`:
  - `dashboard/backend/booking_engine.py` → `is_enabled_for_landing_page()` — thin public async predicate wrapping `resolve_public(slug, True)`; reads as intentional/reserved integration surface.
  - `dashboard/backend/setup_steps.py` → `retell_configured()` — small config predicate (`bool(RETELL_API_KEY)`); reads as a reserved setup-checklist gate.
  - `dashboard/backend/calendly_integration.py` → `unregister_webhook()` and `list_available_times()` — part of the code CLAUDE.md marks "only for clients still on it."
  - **Recommendation:** keep unless you confirm they're leftover scaffolding. The Calendly pair especially is worth a conscious keep/drop decision as clients migrate off Calendly. Left untouched because deleting a public helper changes the module's API — not behavior-neutral enough for an unattended run.

- **`mindset-coach/CLAUDE.md` lists two knowledge files that don't exist and never have** (no git history for either): `knowledge/marcus-stadden-master-your-mind.md` and `knowledge/marcus-stadden-neural-priming.md`. The other two listed files (`marcus-stadden-self-sabotage.md`, `marcus-stadden-identity.md`) do exist, and the transcripts folder only covers those two. Not auto-fixed because the two bullets carry detailed inline summaries (first principles + the DISARM protocol; the 30-day neural-priming protocol) that the coach reads as context — so deleting the bullets removes knowledge, not just a dead path. **Recommendation:** either create the two files via the `add-source` skill, or trim the bullets to a short note. Your call.

- **Byte-identical duplicated helpers across backend modules.** Candidates for a reviewed consolidation PR: `_get_templates` (across `client_booking_notification.py`, `cancel_sequence.py`, `email_handoff_sequence.py`, `dm_followup_sequence.py`, `no_show_sequence.py`, `onboarding_sequence.py`), `_safe_slug` (`routers/watch.py`, `routers/landing_pages.py`), `_fill` (`cancel_sequence.py`, `no_show_sequence.py`), plus `_decode`, `_tz`, `_todo_once`, `_set_setting`, `_looks_like_bounce`, `_row_to_draft`. Not auto-consolidated: it means a new shared module + rewiring imports in a FastAPI app that can't be fully booted/verified in this sandbox (circular-import risk), so it exceeds the "behavior-neutral and high-confidence" bar for an unattended run. **Explicitly excluded** from any consolidation: `doppler_secret` (duplicated across 8 content/design tool scripts — secrets-adjacent, leave alone) and the `still_clip`/`white_logo`/`q` dups under `design-agent/outputs/blueprints/*/scripts/` (per-blueprint generated artifacts, meant to stay independent).

_Reviewed and cleared as false positives (no action needed):_ all 27 "unused import" hits were `from __future__ import annotations` (removing it changes annotation evaluation — not behavior-neutral); all 26 `test_*` "zero-caller" hits are pytest tests invoked by the runner; and the broken-doc-reference hits all pointed outside this repo or to intentional paths — `content-agent/raw/headcam-master.mp4` (raw video, synced via Google Drive, deliberately never in the repo), `claude-user/settings.json` (Drive-sync path inside a dated historical note in `docs/claude-sync.md`), `src/components/AISection.jsx` and `digigrowth-website/src/content/blog-posts.json` (the external marketing-website repo), `content-agent/CLAUDE.md`'s `outputs/*.md` (file-naming examples ending in "- etc.", not real references), and `content-agent/memory.md`'s `blog-*.json` entries (a historical log of already-processed approvals). Broken-reference hits inside old report files (e.g. `weekly-cleanup-2026-12-20.md`) were left alone and archived by Phase 3.

## Archived
Archived 12 reports older than 7 days (cutoff 2026-12-21) into `executive-assistant/archives/reports-2026-12/`, each committed:

- `cold-calling-resync-2026-12-14.md`
- `daily-briefing-2026-12-14.md` through `daily-briefing-2026-12-18.md` (5 files)
- `sheets-digest-2026-12-14.md` through `sheets-digest-2026-12-18.md` (5 files)
- `weekly-cleanup-2026-12-20.md`

Reports dated 2026-12-21 and later were kept.

## Flagged Stale Projects
Nothing flagged this week. (`executive-assistant/projects/ai-process-integration` has recent git activity, within the 60-day window.)
