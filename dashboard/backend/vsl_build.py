"""Funnel VSL builder: per-client state machine behind the "Funnel VSL" Marketing Setup step.

Same pipeline and gates as previsit_build.py (heavy work on Dylan's PC via setup_browser_jobs):

  none -> drafting -> script_ready -> building -> preview_ready -> attached      (or failed, Retry)

  vsl_draft job: `claude -p` writes spec.json (kind "vsl") from the client's OWN portal answers (visit
                 description, offers, notes: visit_facts.py), real photos, real reviews, client-context.md
  vsl_build job: onboarding-agent/previsit-video/build.py renders it (Retell Kate narration, Hyperframes)

Gates (one-way doors: it goes live on the client's funnel): Approve script (starts the build), then
Approve and put on the funnel (`attach` -> funnel_vsl.attach). `detach` takes it off at once.
Auto-draft: when a client submits portal intake (client_portal), `maybe_auto_draft` queues the draft; it
only ever produces a script for Dylan to read, nothing publishes.
"""
from __future__ import annotations

import json

import funnel_vsl
import r2_storage
from db import get_pool

JOB_KINDS = ("vsl_draft", "vsl_build")


def _decode(v, default):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return default
    return v if v is not None else default


async def _set(conn, client_id: int, **cols) -> None:
    sets = ", ".join(f"{k} = ${i + 2}" + ("::jsonb" if k == "spec" else "") for i, k in enumerate(cols))
    vals = [json.dumps(v) if k == "spec" else v for k, v in cols.items()]
    await conn.execute("INSERT INTO funnel_vsl_builds (client_id) VALUES ($1) ON CONFLICT (client_id) DO NOTHING", client_id)
    await conn.execute(f"UPDATE funnel_vsl_builds SET {sets}, updated_at = now() WHERE client_id = $1", client_id, *vals)


async def _queue(conn, client_id: int, kind: str, payload: dict) -> None:
    if await conn.fetchval(
            "SELECT 1 FROM setup_browser_jobs WHERE client_id = $1 AND kind = ANY($2) AND status IN ('queued','running')",
            client_id, list(JOB_KINDS)):
        raise ValueError("A funnel VSL job is already running for this client")
    await conn.execute("INSERT INTO setup_browser_jobs (client_id, kind, payload) VALUES ($1, $2, $3::jsonb)",
                       client_id, kind, json.dumps(payload, default=str))


async def get_state(client_id: int) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM funnel_vsl_builds WHERE client_id = $1", client_id)
        slug = await conn.fetchval("SELECT slug FROM landing_pages WHERE client_id = $1 ORDER BY created_at LIMIT 1", client_id)
    live = await funnel_vsl.get(client_id)
    st = dict(row) if row else {"stage": "none", "spec": None, "preview_key": None, "error": None, "workdir": None}
    if st["stage"] in ("drafting", "building"):
        async with pool.acquire() as conn:
            alive = await conn.fetchval(
                "SELECT 1 FROM setup_browser_jobs WHERE client_id = $1 AND kind = ANY($2) AND status IN ('queued','running')",
                client_id, list(JOB_KINDS))
            if not alive:
                st["stage"], st["error"] = "failed", st.get("error") or "The PC job ended without a result. Try again."
                await _set(conn, client_id, stage="failed", error=st["error"])
    preview_url = r2_storage.presign_get(st["preview_key"]) if st.get("preview_key") and r2_storage.is_configured() else None
    return {"stage": st["stage"], "spec": _decode(st.get("spec"), None), "preview_url": preview_url, "error": st.get("error"),
            "attached": bool(live and live["enabled"]), "has_funnel": bool(slug), "funnel_slug": slug}


async def start_draft(client_id: int) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _queue(conn, client_id, "vsl_draft", {})
        await _set(conn, client_id, stage="drafting", error=None)


async def maybe_auto_draft(client_id: int) -> bool:
    """After portal intake: queue the script draft for a client that has a funnel and no VSL work yet.
    Never raises into the intake submit."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            stage = await conn.fetchval("SELECT stage FROM funnel_vsl_builds WHERE client_id = $1", client_id)
            services = await conn.fetchval("SELECT services FROM clients WHERE id = $1", client_id)
        svc = _decode(services, []) or []
        if stage not in (None, "none") or "paid_ads" not in svc:
            return False
        await start_draft(client_id)
        return True
    except Exception as e:
        print(f"[vsl_build] auto draft skipped for client {client_id}: {e}")
        return False


def _check_spec(spec) -> None:
    if not isinstance(spec, dict) or not isinstance(spec.get("beats"), list) or spec.get("kind") != "vsl":
        raise ValueError("spec needs kind 'vsl' and a beats list")


async def save_spec(client_id: int, spec: dict) -> None:
    _check_spec(spec)
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT stage, spec FROM funnel_vsl_builds WHERE client_id = $1", client_id)
        if not row or row["stage"] not in ("script_ready", "preview_ready", "failed"):
            raise ValueError("The script can only be edited once it is drafted")
        if _decode(row["spec"], None) == spec:
            return
        await _set(conn, client_id, spec=spec, stage="script_ready", preview_key=None)


async def approve_script(client_id: int) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT stage, spec, workdir FROM funnel_vsl_builds WHERE client_id = $1", client_id)
        if not row or row["stage"] not in ("script_ready", "preview_ready", "failed") or not row["spec"]:
            raise ValueError("Draft the script first")
        await _queue(conn, client_id, "vsl_build", {"spec": _decode(row["spec"], {}), "workdir": row["workdir"]})
        await _set(conn, client_id, stage="building", error=None)


async def reset(client_id: int) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE setup_browser_jobs SET status = 'failed', error = 'cancelled in the OS', finished_at = now() "
            "WHERE client_id = $1 AND kind = ANY($2) AND status IN ('queued','running')", client_id, list(JOB_KINDS))
        await _set(conn, client_id, stage="failed", error="Cancelled")


async def attach(client_id: int) -> dict:
    """Gate 2: Dylan watched the preview: put it in the funnel hero."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT stage, preview_key FROM funnel_vsl_builds WHERE client_id = $1", client_id)
        slug = await conn.fetchval("SELECT slug FROM landing_pages WHERE client_id = $1 ORDER BY created_at LIMIT 1", client_id)
        if not row or not row["preview_key"] or row["stage"] not in ("preview_ready", "attached"):
            raise ValueError("Build and watch the video first")
        if not slug:
            raise ValueError("This client has no funnel page yet")
        await funnel_vsl.attach(client_id, row["preview_key"])
        await _set(conn, client_id, stage="attached")
    return {"slug": slug}


async def detach(client_id: int) -> None:
    await funnel_vsl.detach(client_id)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE funnel_vsl_builds SET stage = 'preview_ready', updated_at = now() "
                           "WHERE client_id = $1 AND stage = 'attached'", client_id)


async def on_job_finished(job: dict, status: str, result: dict | None, error: str | None) -> None:
    cid, kind = job["client_id"], job["kind"]
    pool = await get_pool()
    async with pool.acquire() as conn:
        if status != "done":
            await _set(conn, cid, stage="failed", error=error or f"{kind} {status}")
            return
        result = result or {}
        if kind == "vsl_draft":
            try:
                _check_spec(result.get("spec"))
            except ValueError:
                await _set(conn, cid, stage="failed", error="Draft finished without a script")
                return
            if not result.get("workdir"):
                await _set(conn, cid, stage="failed", error="Draft finished without its work folder (photos)")
                return
            await _set(conn, cid, stage="script_ready", spec=result["spec"], workdir=result["workdir"], error=None)
        elif kind == "vsl_build":
            key = result.get("r2_key") or ""
            if not key.startswith(f"clients/{cid}/"):
                await _set(conn, cid, stage="failed", error="Build finished without an uploaded video")
                return
            await _set(conn, cid, stage="preview_ready", preview_key=key, error=None)
