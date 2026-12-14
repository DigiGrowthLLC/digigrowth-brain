# Weekly Cleanup — 2026-12-13

## Auto-Fixed
- `dashboard/backend/ad_kill_check.py`: removed the unused `timezone` name from `from datetime import date, datetime, timezone` (now `from datetime import date, datetime`). Verified `timezone` appears only on that import line while `date` and `datetime` are still used; `py_compile` passes. Behavior-neutral.
- `onboarding-agent/previsit-video/build.py`: removed the unused `import shutil` (zero references anywhere in the file); `py_compile` passes. Behavior-neutral.

(Detection also flagged ~27 `annotations` "unused imports" — these are all `from __future__ import annotations`, which is intentional and must not be removed, so they were correctly skipped. The broken-doc-reference scan's remaining hits were verified as false positives and left alone: `content-agent/raw/headcam-master.mp4` (raw video synced via Google Drive, never in the repo), the 16 `content-agent/pending_approvals/blog-*.json` entries in `memory.md` (transient approval files logged as history), external-repo paths `src/components/AISection.jsx` and `digigrowth-website/src/content/blog-posts.json`, the `outputs/ad-copy-vet-lead-gen.md` / `outputs/email-sequence-cold-outreach.md` naming-convention *examples* in `content-agent/CLAUDE.md`, the Drive-synced config paths `claude-user/settings.json` and `executive-assistant/.claude/settings.json` (kept out of the public repo on purpose), and historical report files. None are genuine broken references.)

## Needs Approval
- `mindset-coach/CLAUDE.md` + `mindset-coach/memory.md` — both reference two knowledge files, `knowledge/marcus-stadden-master-your-mind.md` and `knowledge/marcus-stadden-neural-priming.md`, that **were never committed to the repo** (git has no history of either), even though the 2026-12-03 `memory.md` entry says they were added via the `add-source` skill. The two companion files (`marcus-stadden-self-sabotage.md`, `marcus-stadden-identity.md`) exist and are tracked, so these two were most likely lost in a machine switch or an interrupted `add-source` run. The content (the DISARM protocol, 5 levers, the 30-day neural-priming morning protocol) is real and intended, so the right fix is **recovery**, not deleting the doc bullets. **Recommendation:** check the other machine / Google Drive for these two `.md` files and re-commit them. I did not auto-edit — deleting the references would erase the record of intended knowledge. (If they're truly gone for good, then removing the two CLAUDE.md bullets + the memory line is the fallback — your call.)
- Four zero-caller functions (recurring every run since 2026-09-20; all re-verified this week with zero callers across `.py`/`.jsx`/`.js`):
  - `dashboard/backend/calendly_integration.py` — `list_available_times()` and `unregister_webhook()`: both talk to the external Calendly API (availability lookup / webhook teardown). Fall under the external-API approval rule and read as reserved webhook-lifecycle surface. **Recommendation:** keep unless you confirm the `sms_setter_ai` availability path is gone for good and webhook teardown will never be wired in.
  - `dashboard/backend/booking_engine.py` — `is_enabled_for_landing_page(slug)`: a thin public async predicate wrapping `resolve_public(slug, True)`. Reads as intentional integration surface. **Recommendation:** keep unless you confirm nothing is planned to use it.
  - `dashboard/backend/setup_steps.py` — `retell_configured()`: one-line config predicate returning `bool(os.environ.get("RETELL_API_KEY"))`. **Recommendation:** keep unless you confirm no setup-checklist gate will use it.
  - These were left untouched (deleting a feature whose necessity can't be proven zero is an approval item). If you confirm any are dead, say so and next week's run will remove them.
- Duplicate-helper consolidation (deferred, low priority — not a bug, just tidiness): several byte-identical small helpers exist across backend modules — `_get_templates` (6 sequence files: `client_booking_notification.py`, `cancel_sequence.py`, `email_handoff_sequence.py`, `dm_followup_sequence.py`, `no_show_sequence.py`, `onboarding_sequence.py`), plus pairs like `_decode`, `_tz`, `_fill`, `_todo_once`, `_set_setting`, `_looks_like_bounce`, `_row_to_draft`, `_safe_slug`. Consolidating them would touch many live runtime files and rewire the import graph (circular-import / behavior risk), the detector's signal is noisy (it flagged `client_sms._master_client` vs `routers/sms._twilio` as "duplicate" despite different names and purposes), and the 8 `doppler_secret` copies are excluded under the secrets rule. **Recommendation:** leave as-is unless you want a deliberate refactor into a shared util module — not worth the behavior risk on an unsupervised run.

## Archived
Moved 12 reports older than 7 days into `executive-assistant/archives/`. (The helper's `push_file`/`delete_file` printed "no GIT_TOKEN set" — that's the GitHub-REST fallback talking; the file moves were committed locally via the git CLI instead, which is what matters here.)
- cold-calling-resync-2026-11-30.md → archives/reports-2026-11/
- daily-briefing-2026-11-30.md → archives/reports-2026-11/
- daily-briefing-2026-12-01.md → archives/reports-2026-12/
- daily-briefing-2026-12-02.md → archives/reports-2026-12/
- daily-briefing-2026-12-03.md → archives/reports-2026-12/
- daily-briefing-2026-12-04.md → archives/reports-2026-12/
- sheets-digest-2026-11-30.md → archives/reports-2026-11/
- sheets-digest-2026-12-01.md → archives/reports-2026-12/
- sheets-digest-2026-12-02.md → archives/reports-2026-12/
- sheets-digest-2026-12-03.md → archives/reports-2026-12/
- sheets-digest-2026-12-04.md → archives/reports-2026-12/
- weekly-cleanup-2026-12-06.md → archives/reports-2026-12/

## Flagged Stale Projects
Nothing flagged this week.

---
**Delivery note:** this run committed and pushed to the development branch `claude/zen-johnson-3hhz1b`, not `main` — this session's environment policy requires development on that branch and forbids pushing to `main` without explicit permission (and this run fired automatically, with no live approval). The Railway relay job polls `main` for this report, so it will **not** pick it up automatically until someone merges `claude/zen-johnson-3hhz1b` into `main`. No `pending_approvals` Approve/Decline card was produced this week: the card mechanism also depends on a `main`-branch push, and this week's judgment items (a file *recovery*, and *keep-or-confirm-dead* calls on reserved functions) don't map to safe pre-baked file writes/deletes an Approve button could apply.
