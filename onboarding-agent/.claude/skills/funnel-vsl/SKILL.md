---
name: funnel-vsl
description: Funnel VSL for a client (a ~45-60s AI-narrated vertical video in the hero of their funnel page). Use when Dylan says "make the VSL for <client>". Script is approved first, then built with previsit-video/build.py (spec kind "vsl"), then Dylan watches it before it goes live.
---

# Funnel VSL

Sales video above the book button of a client's funnel (hero, optional play: muted autoplay, tap for sound). Same pipeline and look as the pre-visit video (`onboarding-agent/previsit-video/`), different composer: `compose_vsl.py` (generic beats: photo, steps, review, cta). Pilot: Pinnacle, 2026-12-30 (work dir example: spec in `docs/systems.md` "Funnel VSL").

## vsl_draft (drafting section: the PC worker runs this by itself after the clinic's portal intake)

Nobody is watching. Finish with one status: `done` with `result = {"spec": <spec object, kind "vsl">, "workdir": "<abs path>"}`, or `failed` + `error`, or `stuck` + `error` saying exactly what Dylan must provide (e.g. "no real photo of the provider: upload one on the client's portal").
Do steps 1-3 below without waiting for approval: the OS shows Dylan the script and he approves it there (that is the script gate). Context to read, in this order of authority:
- the clinic's own portal answers: `GET /api/clients/<id>/visit-facts` (visit description, offers they're OK running, off-limits notes; via `doppler run --project digigrowth --config prd -- python ...`, never type the password). **The visit description is the source of truth for the "visit" beat; never add a service, test or perk it doesn't state.**
- `media-buying-agent/clients/<slug>/client-context.md` (run `media-buying-agent/tools/pull_visit_facts.py <id> <slug>` first), `customer-language.md`, their real reviews, provider name and credentials, address.
- Work folder `<workdir>` = `%TEMP%/vsl/<client_id>/` with `assets/` (photos cropped by ffmpeg, logo with the white made transparent). Photos real only, from client uploads first.
Beats: hook (a real review that speaks to "tried PT, it didn't stick"), the usual way, who, difference, the visit (3 steps from their description), 1-2 proof reviews, cta. Offer words follow the client's own offer (free consult / paid visit: never state a price, "free", spots, guarantee).

## Steps (gated, by hand)
1. **Script gate**: read `media-buying-agent/clients/<slug>/client-context.md` (its rules override this skill), `customer-language.md`, the visit description (`visit_facts`) and real reviews. Write the beat table (hook review, problem, who, difference, visit steps, 1-2 proof reviews, cta) and get Dylan's approval BEFORE spending anything.
2. **Assets**: real photos only (client uploads: `GET /api/clients/<id>/uploads`, then `/uploads/<uid>/download` returns a presigned URL). Logo with white made transparent. Never AI images of people. If the visit is a consult, no hands-on photos.
3. **spec.json** (`"kind": "vsl"`, see `compose_vsl.py` header; limits enforced by `_check`, under 230 spoken words, first names only on reviews, last beat type `cta`).
4. **Build**: `doppler run --project digigrowth --config prd -- python onboarding-agent/previsit-video/build.py <workdir>` (Retell Kate narration, about $0.05; Mac needs `CHROME_EXE`). Output `preview.mp4` 720x1280.
5. **Video gate**: Dylan watches `preview.mp4`. Only then: `POST /api/clients/<id>/funnel-vsl/presign`, PUT the file, `PUT /api/clients/<id>/funnel-vsl {"r2_key": ...}` turns it on. `DELETE /api/clients/<id>/funnel-vsl` turns it off at once.

## Hard rules
No price, "free", spots/urgency, guarantee, visit length or outcome promise; never explain DigiGrowth, ads or AI; client voice rules apply; consult visits never show or say hands-on treatment; don't mention a separate paid service of the client's. Narration is third person (Kate), so nothing impersonates the provider.
