"""Pre-visit video builder: the per-client state machine behind the "Pre-visit video" Marketing Setup step.

Pipeline (the heavy work runs on Dylan's PC through setup_browser_jobs, see
onboarding-agent/previsit-video/ and the previsit-video skill):

  none -> drafting -> script_ready -> building -> preview_ready -> attached
                \\__________ failed (error shown, Retry) __________/

Human gates (one-way doors: this edits the client's live texts):
  1. script_ready: Dylan reads / edits the script, then clicks Approve script (starts the build)
  2. preview_ready: Dylan watches the video, then clicks Approve and attach, which only then
     points previsit_videos at the file and adds {video_line} to the client's confirmation +
     24h reminder texts (previsit_video.py does the sending, holdout and tracking).

Jobs: kind 'previsit_draft' (Claude writes spec.json from the client's real context and photos)
and 'previsit_build' (build.py: narration, compose, render, upload to R2).
"""
from __future__ import annotations

import json

import r2_storage
from db import get_pool

CONFIRM_STEP_SQL = ("SELECT id, body FROM client_sequence_steps WHERE client_id = $1 AND sequence_key = "
                    "'appointment_reminder' AND channel = 'sms' AND step_order < 0 AND enabled ORDER BY step_order LIMIT 1")
REMINDER_STEP_SQL = ("SELECT id, body FROM client_sequence_steps WHERE client_id = $1 AND sequence_key = "
                     "'appointment_reminder' AND channel = 'sms' AND step_order = 0 AND enabled LIMIT 1")
JOB_KINDS = ("previsit_draft", "previsit_build")


def _decode(v, default):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return default
    return v if v is not None else default


def with_video_line(body: str, kind: str) -> str:
    """Add {video_line} to a template body (idempotent). Confirmation: right before {contact} when the
    template has one, else at the end. Reminder: at the end."""
    if "{video_line}" in body:
        return body
    if kind == "confirm" and "{contact}" in body:
        return body.replace("{contact}", "{video_line} {contact}", 1)
    return f"{body.rstrip()} {{video_line}}"


async def _set(conn, client_id: int, **cols) -> None:
    sets = ", ".join(f"{k} = ${i + 2}" + ("::jsonb" if k == "spec" else "") for i, k in enumerate(cols))
    vals = [json.dumps(v) if k == "spec" else v for k, v in cols.items()]
    await conn.execute(
        f"INSERT INTO previsit_video_builds (client_id) VALUES ($1) ON CONFLICT (client_id) DO NOTHING", client_id)
    await conn.execute(f"UPDATE previsit_video_builds SET {sets}, updated_at = now() WHERE client_id = $1", client_id, *vals)


async def _queue(conn, client_id: int, kind: str, payload: dict) -> None:
    open_job = await conn.fetchval(
        "SELECT 1 FROM setup_browser_jobs WHERE client_id = $1 AND kind = ANY($2) AND status IN ('queued','running')",
        client_id, list(JOB_KINDS))
    if open_job:
        raise ValueError("A pre-visit video job is already running for this client")
    await conn.execute("INSERT INTO setup_browser_jobs (client_id, kind, payload) VALUES ($1, $2, $3::jsonb)",
                       client_id, kind, json.dumps(payload, default=str))


async def get_state(client_id: int) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM previsit_video_builds WHERE client_id = $1", client_id)
        live = await conn.fetchrow("SELECT r2_key, title FROM previsit_videos WHERE client_id = $1", client_id)
        confirm = await conn.fetchrow(CONFIRM_STEP_SQL, client_id)
        reminder = await conn.fetchrow(REMINDER_STEP_SQL, client_id)
    st = dict(row) if row else {"stage": "none", "spec": None, "preview_key": None, "error": None, "workdir": None}
    if st["stage"] in ("drafting", "building"):
        async with pool.acquire() as conn:
            alive = await conn.fetchval(
                "SELECT 1 FROM setup_browser_jobs WHERE client_id = $1 AND kind = ANY($2) AND status IN ('queued','running')",
                client_id, list(JOB_KINDS))
            if not alive:  # the job ended without reporting (PC died, job cancelled)
                st["stage"], st["error"] = "failed", st.get("error") or "The PC job ended without a result. Try again."
                await _set(conn, client_id, stage="failed", error=st["error"])
    preview_url = None
    if st.get("preview_key") and r2_storage.is_configured():
        preview_url = r2_storage.presign_get(st["preview_key"])
    return {
        "stage": st["stage"],
        "spec": _decode(st.get("spec"), None),
        "preview_url": preview_url,
        "error": st.get("error"),
        "attached": bool(live),
        "confirm_has_line": bool(confirm and "{video_line}" in confirm["body"]),
        "reminder_has_line": bool(reminder and "{video_line}" in reminder["body"]),
        "has_confirm_step": bool(confirm),
        "has_reminder_step": bool(reminder),
        "confirm_after": with_video_line(confirm["body"], "confirm") if confirm else None,
        "reminder_after": with_video_line(reminder["body"], "reminder") if reminder else None,
    }


async def start_draft(client_id: int) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _queue(conn, client_id, "previsit_draft", {})
        await _set(conn, client_id, stage="drafting", error=None)


async def save_spec(client_id: int, spec: dict) -> None:
    if not isinstance(spec, dict) or not isinstance(spec.get("scenes"), dict):
        raise ValueError("spec needs a scenes object")
    pool = await get_pool()
    async with pool.acquire() as conn:
        stage = await conn.fetchval("SELECT stage FROM previsit_video_builds WHERE client_id = $1", client_id)
        if stage not in ("script_ready", "preview_ready", "failed"):
            raise ValueError("The script can only be edited once it is drafted")
        prev = await conn.fetchrow("SELECT spec, preview_key FROM previsit_video_builds WHERE client_id = $1", client_id)
        if prev and _decode(prev["spec"], None) == spec:
            return  # nothing changed: keep the built preview
        await _set(conn, client_id, spec=spec, stage="script_ready", preview_key=None)


async def approve_script(client_id: int) -> None:
    """Gate 1: Dylan approved the script; build the video."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT stage, spec, workdir FROM previsit_video_builds WHERE client_id = $1", client_id)
        if not row or row["stage"] not in ("script_ready", "preview_ready", "failed") or not row["spec"]:
            raise ValueError("Draft the script first")
        await _queue(conn, client_id, "previsit_build",
                     {"spec": _decode(row["spec"], {}), "workdir": row["workdir"]})
        await _set(conn, client_id, stage="building", error=None)


async def reset(client_id: int) -> None:
    """Cancel a draft/build that is stuck or no longer wanted."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE setup_browser_jobs SET status = 'failed', error = 'cancelled in the OS', finished_at = now() "
            "WHERE client_id = $1 AND kind = ANY($2) AND status IN ('queued','running')", client_id, list(JOB_KINDS))
        await _set(conn, client_id, stage="failed", error="Cancelled")


async def attach(client_id: int) -> dict:
    """Gate 2: Dylan watched the preview. Go live: point the client at the file + add {video_line}
    to the confirmation and 24h reminder texts."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT stage, preview_key FROM previsit_video_builds WHERE client_id = $1", client_id)
        if not row or not row["preview_key"] or row["stage"] not in ("preview_ready", "attached"):
            raise ValueError("Build and watch the video first")
        if not row["preview_key"].startswith(f"clients/{client_id}/"):
            raise ValueError("The video isn't under this client's folder")
        confirm = await conn.fetchrow(CONFIRM_STEP_SQL, client_id)
        reminder = await conn.fetchrow(REMINDER_STEP_SQL, client_id)
        if not confirm:
            raise ValueError("This client has no enabled Booking Confirmation text to carry the link")
        async with conn.transaction():
            await conn.execute(
                "INSERT INTO previsit_videos (client_id, r2_key, title) VALUES ($1, $2, 'Before your visit') "
                "ON CONFLICT (client_id) DO UPDATE SET r2_key = $2, title = 'Before your visit', updated_at = now()",
                client_id, row["preview_key"])
            for step, kind in ((confirm, "confirm"), (reminder, "reminder")):
                if step:
                    await conn.execute("UPDATE client_sequence_steps SET body = $2 WHERE id = $1",
                                       step["id"], with_video_line(step["body"], kind))
            await _set(conn, client_id, stage="attached")
    return {"confirmation": bool(confirm), "reminder": bool(reminder)}


async def detach(client_id: int) -> None:
    """Texts stop carrying the link at once (video_line() returns '' without the previsit_videos row)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM previsit_videos WHERE client_id = $1", client_id)
        await conn.execute("UPDATE previsit_video_builds SET stage = 'preview_ready', updated_at = now() "
                           "WHERE client_id = $1 AND stage = 'attached'", client_id)


async def on_job_finished(job: dict, status: str, result: dict | None, error: str | None) -> None:
    """Called by setup_autopilot.finish_browser_job for previsit_* jobs."""
    cid, kind = job["client_id"], job["kind"]
    pool = await get_pool()
    async with pool.acquire() as conn:
        if status != "done":
            await _set(conn, cid, stage="failed", error=error or f"{kind} {status}")
            return
        result = result or {}
        if kind == "previsit_draft":
            if not isinstance(result.get("spec"), dict):
                await _set(conn, cid, stage="failed", error="Draft finished without a script")
                return
            if not result.get("workdir"):
                await _set(conn, cid, stage="failed", error="Draft finished without its work folder (photos)")
                return
            await _set(conn, cid, stage="script_ready", spec=result["spec"], workdir=result["workdir"], error=None)
        elif kind == "previsit_build":
            key = result.get("r2_key") or ""
            if not key.startswith(f"clients/{cid}/"):
                await _set(conn, cid, stage="failed", error="Build finished without an uploaded video")
                return
            await _set(conn, cid, stage="preview_ready", preview_key=key, error=None)
