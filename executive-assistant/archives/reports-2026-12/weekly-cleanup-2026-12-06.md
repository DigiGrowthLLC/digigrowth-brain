# Weekly Cleanup — 2026-12-06

## Auto-Fixed
- Nothing auto-fixed this week.

Every candidate the static scan produced turned out to be a false positive, an untouchable historical log, or a judgment call (see below). Detail on why each category was left alone:

- **24 "unused import" hits — all `from __future__ import annotations`.** This is a compiler directive (PEP 563 lazy annotation evaluation), not a removable import. Removing it would change how type annotations are evaluated at runtime, so it fails the behavior-neutral bar. Skipped all 24.
- **Most "zero-caller function" hits are pytest test functions** (`test_*` in `dashboard/backend/tests/`). They are invoked by the test runner, not by name in the repo — not dead code. Skipped.
- **All "broken doc reference" hits were false positives or off-limits:** naming-convention examples under "Name files clearly" in `content-agent/CLAUDE.md` (`outputs/ad-copy-vet-lead-gen.md`, `outputs/email-sequence-cold-outreach.md`); descriptive prose about the external marketing-website component in `context/positioning.md` (`src/components/AISection.jsx`); cross-repo references to the separate `digigrowth-website` repo (`blog-posts.json`); a procedural edit target created on demand (`executive-assistant/.claude/settings.json`); and historical entries inside past/archived reports and `content-agent/memory.md`'s processed-approval log. None point at something this repo is wrong about today.
- **Duplicate-helper hits are intentional per-module helpers, not trivially mergeable.** The 6 identical `_get_templates()` bodies (`client_booking_notification`, `cancel_sequence`, `email_handoff_sequence`, `dm_followup_sequence`, `no_show_sequence`, `onboarding_sequence`) each close over a *module-specific* `TEMPLATE_DEFAULTS` constant, so consolidating would require changing the signature and every call site — a real refactor, not a behavior-neutral merge. The `doppler_secret` copies live in separate agent tool directories (`content-agent/tools/`, `design-agent/tools/`) that run as independent `claude -p` workers, so a shared import would not resolve at their runtime. The remaining pairs (`_tz`, `_fill`, `_set_setting`, `_safe_slug`, etc.) are small intra-module privates. Left as-is.

## Needs Approval
- **`dashboard/backend/calendly_integration.py` — `list_available_times()` (line 296) and `unregister_webhook()` (line 125):** both are public module-level functions with zero callers anywhere in the repo (verified by grep across `.py`/`.jsx`/`.js`). `list_available_times`'s own docstring says `sms_setter_ai.py` hands the whole slot spread to the model up front — but `sms_setter_ai.py` no longer calls it, so either the caller was refactored out (making this dead) or it's awaiting re-wiring. `unregister_webhook` is the cleanup counterpart to the live `register_webhook`. Calendly is a live integration for clients still on it, so I did not delete these unsupervised. **Recommendation:** if the `sms_setter_ai` path is confirmed gone and you don't plan to re-add webhook teardown, these are safe to remove — approve and I'll delete them next run.
- **`dashboard/backend/booking_engine.py` — `is_enabled_for_landing_page(slug)` (line 397):** one-line public helper wrapping `resolve_public(slug, True)`, zero callers. Looks orphaned but is part of the module's public surface. **Recommendation:** confirm nothing is planned to use it, then remove.
- **`dashboard/backend/setup_steps.py` — `retell_configured()` (line 457):** one-line public helper returning `bool(os.environ.get("RETELL_API_KEY"))`, zero callers. **Recommendation:** confirm no planned use (e.g. a setup-checklist gate), then remove.

(Low priority, optional — not recommended as worth the churn: the per-module `_get_templates()` duplication above could be collapsed into one `dialer_settings`-template helper that takes `TEMPLATE_DEFAULTS` as an argument. It would save ~40 lines but couples six sequence modules to a shared helper. Noting only for completeness.)

## Archived
Moved 12 reports older than 7 days (dated before 2026-11-30) into `executive-assistant/archives/reports-2026-11/`:
- cold-calling-resync-2026-11-23.md
- daily-briefing-2026-11-23.md
- daily-briefing-2026-11-24.md
- daily-briefing-2026-11-25.md
- daily-briefing-2026-11-26.md
- daily-briefing-2026-11-27.md
- sheets-digest-2026-11-23.md
- sheets-digest-2026-11-24.md
- sheets-digest-2026-11-25.md
- sheets-digest-2026-11-26.md
- sheets-digest-2026-11-27.md
- weekly-cleanup-2026-11-29.md

(The retention helper's own GitHub-REST push is a no-op in this session — no `GIT_TOKEN` — so the moves are persisted by this run's final `git push` instead.)

## Flagged Stale Projects
Nothing flagged this week. The only entry under `executive-assistant/projects/` (`ai-process-integration`) has git activity within the last 60 days.
