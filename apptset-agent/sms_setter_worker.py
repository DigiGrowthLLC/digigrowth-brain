"""
Local worker for the SMS setter — runs on Dylan's PC, drafts (or in auto
mode, sends) replies to his cold SMS prospects using his Claude
SUBSCRIPTION via `claude -p`, not the API. Because it runs here, the setter
is only active while this machine is on and logged in; when it's off,
replies just wait in the Inbox like before.

Loop (every POLL_SECONDS):
  1. GET  /api/sms-setter/worker/queue  (also the heartbeat the Inbox shows
     as online/offline) -> system prompt, output schema, threads to draft
  2. for each thread: `claude -p` with that prompt -> structured draft
  3. POST /api/sms-setter/worker/submit -> the server stores it, and in auto
     mode sends it (see dashboard/backend/sms_setter_ai.py for guardrails)
  4. for each lesson in the queue (a reply Dylan typed himself instead of
     the draft): `claude -p` distills it -> POST /api/sms-setter/worker/lesson.
     Active lessons come back inside the system prompt from step 1
  5. in auto mode: POST /api/sms-setter/worker/flush -> sends drafts that
     were held until business hours
  6. the same loop for the EMAIL setter (dashboard/backend/email_setter_ai.py):
     /api/email-setter/worker/queue -> claude -> /worker/submit (+ /worker/flush
     in its own auto mode). One worker, two setters, each with its own mode.

Blueprint thread (its own loop, every BLUEPRINT_POLL_SECONDS, so a long run
never holds up the setters): when Dylan marks a two-call close in
Appointments, dashboard/backend/sales_tracking.py queues a Patient
Acquisition Blueprint job. This thread claims it
(GET /api/sales/blueprint-jobs/worker/next), runs the
patient-acquisition-blueprint skill through `claude -p` from the repo root
with tools on (Playwright, yt-dlp, ffmpeg, fal all live on this PC), and
posts the published URL back (/worker/result). One run at a time.

Setup thread (2026-12-03): claims the service delivery autopilot's browser
jobs (GET /api/setup-autopilot/browser-jobs/worker/next): steps with no API
(Google reviews, Page inbox auto-replies, DNS records, Make reauthorize),
runs each through `claude -p --chrome` in Dylan's signed-in Chrome following
onboarding-agent/.claude/skills/setup-browser-jobs/SKILL.md, and reports
done / failed / stuck back. One at a time.

Started at logon by the DigiGrowth-SMSSetter scheduled task
(register-sms-setter-task.ps1), under `doppler run` for DASHBOARD_URL /
DASHBOARD_PASSWORD. ANTHROPIC_API_KEY (also in that Doppler config) is
stripped before launching claude, otherwise Claude Code would bill the API
key instead of the subscription.

Two machines (2026-12-10): the PC runs this with the default --machine pc.
The laptop runs it with --machine laptop (started by mac/install-launchd.sh),
and before every draft, submit, flush and job claim it asks the server whether
the PC checked in during the last 10 minutes (GET /api/sms-setter/mode ->
pc_online). If so, or if it can't tell, it stands by and does nothing: the PC
always wins. Both machines check in every 60s from a heartbeat thread.

Manual run (foreground, logs to console too):
  doppler run --project digigrowth --config prd -- python apptset-agent/sms_setter_worker.py --console
  ... --once     one pass, then exit
"""
import argparse
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

POLL_SECONDS = 60
CLAUDE_TIMEOUT_SECONDS = 300
MODEL = os.environ.get("SMS_SETTER_MODEL", "opus")
EFFORT = os.environ.get("SMS_SETTER_EFFORT", "medium")
_LOCK_PORT = 47614   # single-instance guard: a second copy can't bind it and exits
BLUEPRINT_POLL_SECONDS = 300
BLUEPRINT_TIMEOUT_SECONDS = 3 * 60 * 60   # server retries a 'running' job after 4h
BLUEPRINT_MODEL = os.environ.get("BLUEPRINT_MODEL", "opus")
BLUEPRINT_EFFORT = os.environ.get("BLUEPRINT_EFFORT", "high")
REPO_ROOT = Path(__file__).resolve().parent.parent
# Setup browser jobs (setup_autopilot.py, 2026-12-03): steps with no API, run in
# Dylan's signed-in Chrome through Claude in Chrome (`claude -p --chrome`).
SETUP_POLL_SECONDS = 120
SETUP_TIMEOUT_SECONDS = 75 * 60   # server re-queues a 'running' job after 90 min
SETUP_MODEL = os.environ.get("SETUP_BROWSER_MODEL", "opus")
SETUP_SKILL = "onboarding-agent/.claude/skills/setup-browser-jobs/SKILL.md"
SETUP_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "failed", "stuck"]},
        "result": {"type": "object"},
        "error": {"type": "string"},
    },
    "required": ["status"],
}

LOG_DIR = Path(__file__).parent / "logs"
_console = False
MACHINE = "pc"            # --machine; anything but "pc" stands by while the PC is online
_standby_state = {"on": None}
_standby_lock = threading.Lock()


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    LOG_DIR.mkdir(exist_ok=True)
    with open(LOG_DIR / f"sms-setter_{datetime.now():%Y-%m-%d}.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")
    if _console:
        print(line, flush=True)


# ── Dashboard API ─────────────────────────────────────────────────────────────

def _api(method: str, path: str, body: dict | None = None) -> dict:
    base = os.environ["DASHBOARD_URL"].rstrip("/")
    auth = base64.b64encode(f"admin:{os.environ['DASHBOARD_PASSWORD']}".encode()).decode()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={
        "Authorization": f"Basic {auth}", "Content-Type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read() or b"{}")


def standing_by() -> bool:
    """True when this isn't the PC and the PC's worker is online, so this
    copy must do nothing. Fails closed: if the check errors, or the server
    is too old to report pc_online, stand by."""
    if MACHINE == "pc":
        return False
    try:
        pc_online = _api("GET", "/api/sms-setter/mode").get("pc_online")
        standby = pc_online is not False
        why = "PC is online" if pc_online else "server doesn't report pc_online yet"
    except Exception as e:
        standby, why = True, f"couldn't check whether the PC is online ({type(e).__name__})"
    with _standby_lock:
        if standby != _standby_state["on"]:
            log(f"standing by: {why}" if standby else "PC is offline: this machine is taking over")
            _standby_state["on"] = standby
    return standby


# ── Claude Code (subscription) ────────────────────────────────────────────────

def _claude_exe() -> str:
    """The real claude.exe behind npm's claude.cmd shim — calling the .cmd
    would route the JSON-schema argument through cmd.exe's quoting rules."""
    shim = shutil.which("claude.cmd") or shutil.which("claude")
    if not shim:
        raise RuntimeError("claude CLI not found on PATH")
    exe = Path(shim).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    return str(exe) if exe.exists() else shim


def run_claude(system_prompt: str, prompt: str, schema: dict) -> dict | None:
    """One draft through `claude -p` on the subscription. No tools, no
    project/user settings, no MCP servers, no saved session — just the
    prompt in and schema-validated JSON out. Returns the structured output
    or None."""
    workdir = Path(tempfile.gettempdir()) / "sms-setter-claude"
    workdir.mkdir(exist_ok=True)
    sys_file = workdir / "system_prompt.md"
    sys_file.write_text(system_prompt, encoding="utf-8")

    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    cmd = [
        _claude_exe(), "-p",
        "--model", MODEL, "--effort", EFFORT,
        "--output-format", "json",
        "--json-schema", json.dumps(schema),
        "--system-prompt-file", str(sys_file),
        "--tools", "",
        "--strict-mcp-config",
        "--setting-sources", "",
        "--no-session-persistence",
    ]
    proc = subprocess.run(
        cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=workdir, env=env,
        timeout=CLAUDE_TIMEOUT_SECONDS, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        log(f"claude returned non-JSON (exit {proc.returncode}): {proc.stdout[:300]} {proc.stderr[:300]}")
        return None
    if out.get("is_error") or not isinstance(out.get("structured_output"), dict):
        log(f"claude error: subtype={out.get('subtype')} result={str(out.get('result'))[:300]}")
        return None
    if out.get("apiKeySource"):
        # Should never happen (the key is stripped above) — but if it does,
        # this is billing the API, not the subscription. Say so loudly.
        log(f"WARNING: claude used an API key ({out['apiKeySource']}), not the subscription")
    return out["structured_output"]


# ── Loop ──────────────────────────────────────────────────────────────────────

HEARTBEAT_SECONDS = 60


def heartbeat_loop() -> None:
    """Checks in every minute on its own timer, so a long pass (several
    claude calls) or a blueprint run never makes this machine look offline.
    The laptop relies on the PC's check-ins to know it must stand by."""
    while True:
        try:
            _api("POST", f"/api/sms-setter/worker/heartbeat?machine={MACHINE}", {})
        except Exception as e:
            log(f"heartbeat failed: {type(e).__name__}: {e}")
        time.sleep(HEARTBEAT_SECONDS)


def one_pass() -> None:
    if standing_by():
        return
    q = _api("GET", f"/api/sms-setter/worker/queue?machine={MACHINE}")
    items = q.get("items", [])
    if items:
        log(f"mode={q['mode']} drafting {len(items)} thread(s)")
    for item in items:
        if standing_by():
            return
        started = time.time()
        try:
            result = run_claude(q["system_prompt"], item["prompt"], q["schema"])
        except subprocess.TimeoutExpired:
            log(f"{item['business']}: claude timed out")
            continue
        if not result:
            continue
        if standing_by():   # the PC came back mid-draft: it drafts this one, drop ours
            return
        resp = _api("POST", "/api/sms-setter/worker/submit", {
            "phone": item["phone"], "last_inbound_at": item["last_inbound_at"],
            "result": result, "model": f"claude-code:{MODEL}",
        })
        log(f"{item['business']}: {result.get('action')} ({time.time() - started:.0f}s) -> {resp}")
    for lesson in q.get("lessons") or []:
        if standing_by():
            return
        try:
            result = run_claude(q["lesson_system_prompt"], lesson["prompt"], q["lesson_schema"])
        except subprocess.TimeoutExpired:
            log(f"lesson {lesson['id']}: claude timed out")
            continue
        if not result:
            continue
        resp = _api("POST", "/api/sms-setter/worker/lesson", {"id": lesson["id"], "result": result})
        learned = f"learned \"{result.get('situation')}\"" if result.get("useful") else "nothing reusable"
        log(f"lesson {lesson['id']}: {learned} -> {resp}")
    if standing_by():
        return
    if q.get("mode") == "auto":
        flushed = _api("POST", "/api/sms-setter/worker/flush", {})
        if flushed.get("sent"):
            log(f"sent {flushed['sent']} held draft(s)")
    if not standing_by():
        email_pass()


def email_pass() -> None:
    """The email setter (dashboard/backend/email_setter_ai.py): same loop,
    its own queue. A 404 just means the server predates it."""
    try:
        q = _api("GET", f"/api/email-setter/worker/queue?machine={MACHINE}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            log(f"email queue failed: HTTP {e.code}")
        return
    items = q.get("items", [])
    if items:
        log(f"email mode={q['mode']} drafting {len(items)} thread(s)")
    for item in items:
        if standing_by():
            return
        started = time.time()
        try:
            result = run_claude(q["system_prompt"], item["prompt"], q["schema"])
        except subprocess.TimeoutExpired:
            log(f"email {item['business']}: claude timed out")
            continue
        if not result or standing_by():
            continue
        resp = _api("POST", "/api/email-setter/worker/submit", {
            "thread_id": item["thread_id"], "last_inbound_at": item["last_inbound_at"],
            "result": result, "model": f"claude-code:{MODEL}",
        })
        log(f"email {item['business']}: {result.get('action')} ({time.time() - started:.0f}s) -> {resp}")
    if q.get("mode") == "auto" and not standing_by():
        flushed = _api("POST", "/api/email-setter/worker/flush", {})
        if flushed.get("sent"):
            log(f"sent {flushed['sent']} held email draft(s)")


def run_blueprint(job: dict) -> dict:
    """One full blueprint build through `claude -p` on the subscription.
    Unlike run_claude, this is an agentic run: repo root as cwd (CLAUDE.md,
    skills, tools), project settings + MCP servers loaded, permissions
    bypassed because nobody is there to approve tool calls."""
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    cmd = [
        _claude_exe(), "-p",
        "--model", BLUEPRINT_MODEL, "--effort", BLUEPRINT_EFFORT,
        "--output-format", "json",
        "--json-schema", json.dumps(job["schema"]),
        "--permission-mode", "bypassPermissions",
        "--no-session-persistence",
    ]
    try:
        proc = subprocess.run(
            cmd, input=job["prompt"], capture_output=True, text=True, encoding="utf-8", cwd=REPO_ROOT, env=env,
            timeout=BLUEPRINT_TIMEOUT_SECONDS, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"The blueprint run timed out after {BLUEPRINT_TIMEOUT_SECONDS // 3600}h."}
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"ok": False, "error": f"claude returned non-JSON (exit {proc.returncode}): {(proc.stdout or proc.stderr)[-400:]}"}
    if out.get("apiKeySource"):
        log(f"WARNING: blueprint run used an API key ({out['apiKeySource']}), not the subscription")
    if out.get("is_error") or not isinstance(out.get("structured_output"), dict):
        # The page may still have been published; the server looks it up by contact.
        return {"ok": True, "error": f"run ended with {out.get('subtype')}: {str(out.get('result'))[:300]}"}
    return out["structured_output"]


def blueprint_loop() -> None:
    while True:
        if standing_by():
            time.sleep(BLUEPRINT_POLL_SECONDS)
            continue
        try:
            job = (_api("GET", "/api/sales/blueprint-jobs/worker/next") or {}).get("job")
        except urllib.error.HTTPError as e:
            if e.code != 404:   # 404 = server predates blueprint jobs
                log(f"blueprint queue failed: HTTP {e.code}")
            job = None
        except Exception as e:
            log(f"blueprint queue failed: {type(e).__name__}: {e}")
            job = None
        if job:
            started = time.time()
            log(f"blueprint job {job['id']} ({job.get('label')}): starting")
            result = run_blueprint(job)
            try:
                resp = _api("POST", f"/api/sales/blueprint-jobs/{job['id']}/worker/result", result)
            except Exception as e:
                resp = f"report failed: {e}"
            log(f"blueprint job {job['id']}: {resp} ({(time.time() - started) / 60:.0f} min)")
            continue
        time.sleep(BLUEPRINT_POLL_SECONDS)


PREVISIT_SKILL = "onboarding-agent/.claude/skills/previsit-video/SKILL.md"
VSL_SKILL = "onboarding-agent/.claude/skills/funnel-vsl/SKILL.md"
PREVISIT_BUILD = REPO_ROOT / "onboarding-agent" / "previsit-video" / "build.py"


def run_previsit_build(job: dict) -> dict:
    """Pre-visit video build: spec.json -> narration (Retell Kate) -> Hyperframes render -> upload the
    preview to R2. The video is NOT attached to any text here; Dylan's second approval does that."""
    cid = job["client_id"]
    pl = job.get("payload") or {}
    vsl = job["kind"] == "vsl_build"  # funnel VSL: same builder (spec kind "vsl"), other presign route
    wd = Path(pl.get("workdir") or Path(tempfile.gettempdir()) / ("vsl" if vsl else "previsit") / str(cid))
    if not (wd / "assets").is_dir():
        return {"status": "failed", "error": f"work folder {wd} has no assets/ (the PC that drafted the script must build it)"}
    (wd / "spec.json").write_text(json.dumps(pl["spec"], indent=2), encoding="utf-8")
    for stale in ("voice", "voice_raw", "timings.json"):   # the script may have been edited
        p = wd / stale
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    cmd = ["doppler", "run", "--project", "digigrowth", "--config", "prd", "--",
           sys.executable, str(PREVISIT_BUILD), str(wd)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              cwd=REPO_ROOT, timeout=SETUP_TIMEOUT_SECONDS,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return {"status": "failed", "error": f"build timed out after {SETUP_TIMEOUT_SECONDS // 60} min"}
    if proc.returncode != 0:
        return {"status": "failed", "error": (proc.stderr or proc.stdout)[-500:]}
    line = next((l for l in reversed(proc.stdout.splitlines()) if l.startswith("RESULT ")), None)
    if not line:
        return {"status": "failed", "error": "build printed no RESULT line"}
    built = json.loads(line[7:])
    try:
        ps = _api("POST", f"/api/clients/{cid}/{'funnel-vsl' if vsl else 'previsit-video'}/presign")
        data = Path(built["preview"]).read_bytes()
        req = urllib.request.Request(ps["upload_url"], data=data, method="PUT", headers={"Content-Type": "video/mp4"})
        urllib.request.urlopen(req, timeout=300).close()
    except Exception as e:
        return {"status": "failed", "error": f"upload failed: {type(e).__name__}: {e}"}
    return {"status": "done", "result": {"r2_key": ps["r2_key"], "seconds": built["seconds"], "bytes": built["bytes"]}}


def run_setup_job(job: dict) -> dict:
    """One setup browser job: `claude -p --chrome` from the repo root, following
    the setup-browser-jobs skill for job['kind']. Returns {status, result, error}."""
    if job["kind"] in ("previsit_build", "vsl_build"):
        return run_previsit_build(job)
    draft = job["kind"] in ("previsit_draft", "vsl_draft")
    skill_path = (VSL_SKILL if job["kind"] == "vsl_draft" else PREVISIT_SKILL) if draft else SETUP_SKILL
    section = "its drafting section" if draft else f"the section for kind '{job['kind']}'"
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    prompt = (
        f"You are running one unattended setup job for DigiGrowth's service delivery autopilot. "
        f"Nobody is watching. Read {skill_path} first and follow {section} exactly.\n\n"
        f"Job: {json.dumps({k: job.get(k) for k in ('id', 'kind', 'client_id', 'payload', 'client')}, default=str)}\n\n"
        "End with status done (with the result fields the skill names), failed (a real error, with error), or "
        "stuck (needs Dylan: a login, 2FA, captcha or a permission only he can grant; say exactly what in error)."
    )
    cmd = [
        _claude_exe(), "-p", *([] if draft else ["--chrome"]),
        "--model", SETUP_MODEL,
        "--output-format", "json",
        "--json-schema", json.dumps(SETUP_SCHEMA),
        "--permission-mode", "bypassPermissions",
        "--no-session-persistence",
    ]
    try:
        proc = subprocess.run(
            cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=REPO_ROOT, env=env,
            timeout=SETUP_TIMEOUT_SECONDS, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {"status": "failed", "error": f"timed out after {SETUP_TIMEOUT_SECONDS // 60} min"}
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"status": "failed", "error": f"claude returned non-JSON (exit {proc.returncode}): {(proc.stdout or proc.stderr)[-400:]}"}
    if out.get("apiKeySource"):
        log(f"WARNING: setup job used an API key ({out['apiKeySource']}), not the subscription")
    so = out.get("structured_output")
    if out.get("is_error") or not isinstance(so, dict):
        return {"status": "failed", "error": f"run ended with {out.get('subtype')}: {str(out.get('result'))[:300]}"}
    return so


def setup_loop() -> None:
    while True:
        if standing_by():
            time.sleep(SETUP_POLL_SECONDS)
            continue
        try:
            job = (_api("GET", "/api/setup-autopilot/browser-jobs/worker/next") or {}).get("job")
        except urllib.error.HTTPError as e:
            if e.code != 404:   # 404 = server predates the autopilot
                log(f"setup job queue failed: HTTP {e.code}")
            job = None
        except Exception as e:
            log(f"setup job queue failed: {type(e).__name__}: {e}")
            job = None
        if job:
            started = time.time()
            log(f"setup job {job['id']} ({job['kind']}, {job.get('client', {}).get('name')}): starting")
            result = run_setup_job(job)
            try:
                resp = _api("POST", f"/api/setup-autopilot/browser-jobs/{job['id']}/worker/result", result)
            except Exception as e:
                resp = f"report failed: {e}"
            log(f"setup job {job['id']}: {result.get('status')} {resp} ({(time.time() - started) / 60:.0f} min)")
            continue
        time.sleep(SETUP_POLL_SECONDS)


def main() -> None:
    global _console, MACHINE
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--console", action="store_true")
    ap.add_argument("--machine", default="pc", choices=["pc", "laptop"],
                    help="laptop = stand by whenever the PC's worker is online")
    args = ap.parse_args()
    _console = args.console
    MACHINE = args.machine

    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        lock.bind(("127.0.0.1", _LOCK_PORT))
    except OSError:
        log("another sms_setter_worker is already running, exiting")
        return

    log(f"worker started (machine={MACHINE}, model={MODEL}, effort={EFFORT}, claude={_claude_exe()})")
    if not args.once:
        threading.Thread(target=heartbeat_loop, name="heartbeat", daemon=True).start()
        threading.Thread(target=blueprint_loop, name="blueprint", daemon=True).start()
        threading.Thread(target=setup_loop, name="setup-browser", daemon=True).start()
    while True:
        try:
            one_pass()
        except urllib.error.URLError as e:
            log(f"dashboard unreachable: {e}")
        except Exception as e:
            log(f"pass failed: {type(e).__name__}: {e}")
        if args.once:
            return
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
