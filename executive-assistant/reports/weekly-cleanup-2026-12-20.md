# Weekly Cleanup — 2026-12-20

## Auto-Fixed
- `dashboard/backend/ad_kill_check.py`: removed unused `timezone` from `from datetime import date, datetime, timezone`. Verified the only occurrence of `timezone` in the file was the import line itself (`date` and `datetime` are still used); behavior-neutral, `py_compile` clean.
- `onboarding-agent/previsit-video/build.py`: removed the unused `import shutil`. Verified zero references anywhere in the file; behavior-neutral, `py_compile` clean.

## Needs Approval
- **Four zero-caller functions (don't want to silently drop a feature).** Each has exactly one occurrence in the repo (its own definition), confirmed across `.py`/`.jsx`/`.js`/`.json`:
  - `dashboard/backend/booking_engine.py` → `is_enabled_for_landing_page()`
  - `dashboard/backend/setup_steps.py` → `retell_configured()`
  - `dashboard/backend/calendly_integration.py` → `unregister_webhook()` and `list_available_times()`
  - Left untouched because removing a public helper changes the module's API, and the two Calendly helpers are plausibly part of the code CLAUDE.md says is "only for clients still on it." **Recommendation:** if these are genuinely orphaned, delete them; the Calendly pair especially is worth a conscious keep/drop decision as clients migrate off Calendly.
- **`mindset-coach/CLAUDE.md` lists two knowledge files that don't exist and never have** (no git history for either): `knowledge/marcus-stadden-master-your-mind.md` and `knowledge/marcus-stadden-neural-priming.md`. The other two listed files do exist. Not auto-fixed because the bullets carry detailed inline summaries (first principles, the DISARM protocol, the 30-day neural-priming protocol) that the coach actually reads as context — so deleting the bullets would remove knowledge, not just a dead path. **Recommendation:** either create the two files via the `add-source` skill, or trim the bullets to a short note — your call.
- **Byte-identical duplicated helpers across backend modules.** Candidates worth a reviewed consolidation PR: `_get_templates` (duplicated across `client_booking_notification.py`, `cancel_sequence.py`, `email_handoff_sequence.py`, `dm_followup_sequence.py`, `no_show_sequence.py`, `onboarding_sequence.py`), `_safe_slug` (`routers/watch.py`, `routers/landing_pages.py`), `_fill` (`cancel_sequence.py`, `no_show_sequence.py`), `_decode`, `_tz`, `_todo_once`, `_set_setting`, `_looks_like_bounce`, `_row_to_draft`. Not auto-consolidated: it means a new shared module + rewiring imports in a FastAPI app that can't be fully booted/verified in this sandbox (circular-import risk), so it exceeds the "behavior-neutral and high-confidence" bar for an unattended run. **Explicitly excluded** from any consolidation: `doppler_secret` (duplicated across 8 content/design tool scripts — secrets-adjacent, leave alone) and the `still_clip`/`white_logo`/`q` dups under `design-agent/outputs/blueprints/*/scripts/` (per-blueprint generated artifacts, meant to stay independent).

_Reviewed and cleared as false positives (no action needed):_ 27 of the 29 "unused import" hits were `from __future__ import annotations` (removing it changes annotation evaluation — not behavior-neutral); all 28 `test_*` "zero-caller" hits are pytest tests invoked by the runner; and the broken-doc-reference hits all pointed outside this repo or to intentional paths — `content-agent/raw/headcam-master.mp4` (raw video, synced via Google Drive, deliberately never in the repo), `claude-user/settings.json` (Drive-sync path inside a dated historical note in `docs/claude-sync.md`), `src/components/AISection.jsx` and `digigrowth-website/src/content/blog-posts.json` (the external marketing-website repo), `content-agent/CLAUDE.md` `outputs/*.md` (file-naming examples, not real references), and `content-agent/memory.md`'s `blog-*.json` entries (a historical log of already-processed approvals). Old reports flagged (e.g. `weekly-cleanup-2026-12-06.md`) were left alone and archived by Phase 3.

## Archived
Archived 23 reports older than 7 days (cutoff 2026-12-14) into `executive-assistant/archives/reports-YYYY-MM/`, each committed and pushed:

- `cold-calling-resync-2026-11-30.md`, `cold-calling-resync-2026-12-07.md`
- `daily-briefing-2026-11-30.md` through `daily-briefing-2026-12-11.md` (11 files: 11-30, 12-01..04, 12-07..11)
- `sheets-digest-2026-11-30.md` through `sheets-digest-2026-12-11.md` (11 files: 11-30, 12-01..04, 12-07..11)
- `weekly-cleanup-2026-12-06.md`

Reports dated 2026-12-14 and later were kept.

## Flagged Stale Projects
Nothing flagged this week.
