# Weekly Cleanup — 2026-11-29

## Auto-Fixed
- `dashboard/backend/csm_extras.py`: removed unused `import os` (zero references anywhere in the file; verified by grep). Behavior-neutral; `py_compile` passes.
- `dashboard/backend/blueprint_voice.py`: removed unused `from zoneinfo import ZoneInfo` (`ZoneInfo`/`zoneinfo` appear only on the import line). Behavior-neutral; `py_compile` passes.
- `dashboard/backend/finance_auto.py`: removed unused `import hashlib` (no references elsewhere in the file). Behavior-neutral; `py_compile` passes.
- `dashboard/backend/routers/clients.py`: removed unused `from routers import client_finance` — `client_finance` is never referenced in `clients.py`; its router is imported and mounted independently in `main.py` (line 26 + `app.include_router(client_finance.router, ...)`), so removal does not affect route registration. Behavior-neutral; `py_compile` passes.
- `dashboard/backend/routers/client_portal.py`: removed unused `import os` (zero references anywhere in the file). Behavior-neutral; `py_compile` passes.
- `dashboard/backend/routers/personal_booking.py`: dropped the unused `timedelta` from `from datetime import date, datetime, timedelta, timezone` (the other three names are used; `timedelta` is not). Behavior-neutral; `py_compile` passes.

Note on skipped import candidates: the static scan also flagged ~16 `from __future__ import annotations` lines as "unused." These are **false positives** — that import is a functional directive (PEP 563 deferred annotation evaluation), never textually referenced, and removing it can change annotation behavior. Left untouched on all files.

## Needs Approval
Nothing new requires a decision this week. The static scan re-surfaced the same recurring judgment-call items that prior runs reviewed and recommended keeping; no behavior-changing edits are proposed:

- `dashboard/backend/calendly_integration.py` — `unregister_webhook()` and `list_available_times()`: zero callers in the repo, but both are external-Calendly-API integration helpers (webhook teardown / availability lookup). Recurring finding (2026-09-20 through 2026-11-01). Falls under the "external API" approval rule. Recommendation: keep as reserved webhook-lifecycle utilities unless Dylan confirms they are dead.
- `dashboard/backend/booking_engine.py` — `is_enabled_for_landing_page(slug)`: zero callers, but reads as an intentional thin public predicate (reserved integration surface). Recurring since 2026-11-15. Recommendation: keep.
- `dashboard/backend/setup_steps.py` — `retell_configured()`: zero callers; a small config predicate that reads as reserved surface. Recommendation: keep unless Dylan confirms it is leftover scaffolding.
- Duplicate-helper candidates (e.g. `doppler_secret` across `design-agent/tools/*` and `content-agent/tools/*`, per-module `_get_templates` / `_tz` / `_fill` / `_safe_slug` / `_row_to_draft` / `_looks_like_bounce`): these are deliberately self-contained copies so each standalone tool script runs independently via `claude -p`. Consolidating them would add cross-module coupling and risk circular imports — a behavior-risk refactor, not a byte-neutral cleanup. Left untouched.
- Broken-doc-reference candidates: all inspected cases are either runtime-relative example paths inside SKILL.md files (e.g. `out/page.html`, `raw/youtube.md`) that resolve against each skill's execution cwd, or historical references inside generated `outputs/` artifacts and `content-agent/memory.md`. None are actionable stale docs; editing generated artifacts or the agent memory log would be pointless or behavior-affecting. Left untouched.

## Archived
Archived 18 report files older than 7 days from `executive-assistant/reports/` into `executive-assistant/archives/reports-2026-11/`:
- cold-calling-resync-2026-11-16.md
- daily-briefing-2026-11-10.md, -11, -12, -13, -16, -17, -19, -20.md
- sheets-digest-2026-11-10.md, -11, -12, -13, -16, -17, -19, -20.md
- weekly-cleanup-2026-11-15.md

(Moves committed locally this run; the shared `github_sync` API push was a no-op here — no `GIT_TOKEN` in the sandbox — so the final `git push` persists them.)

## Flagged Stale Projects
Nothing flagged this week. No `executive-assistant/projects/` entry has gone 60+ days without git activity.
