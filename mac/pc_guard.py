"""
PC-first guard for the laptop's copies of the PC's background jobs (2026-12-10).

The PC's SMS setter worker checks in with the OS every 60 seconds. The server
reports pc_online while its last check-in is under 10 minutes old (GET
/api/sms-setter/mode, see dashboard/backend/sms_setter_ai.worker_status). The
laptop's jobs call pc_online() first and do nothing while it's true, so when
both machines are on, the PC always wins.

The PC's worker stands in for "the PC is on": its send-info and scrape tasks
aren't checked separately (all start at logon / on a schedule on the same PC).
For the send-info queue the server's atomic claim (send_info_queue.complete)
is the backstop: an entry is never texted/emailed twice.

Fails closed: if the check errors, or the server is too old to report
pc_online, the answer is "the PC might be on", and the laptop stands by.

Also the shared bits of the Mac runners: dashboard credentials from Doppler,
and a claude env with ANTHROPIC_API_KEY removed so `claude -p` bills the
Claude subscription, not the API.
"""
import base64
import json
import os
import subprocess
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def secret(name: str) -> str:
    if os.environ.get(name):
        return os.environ[name]
    return subprocess.run(
        ["doppler", "secrets", "get", name, "--project", "digigrowth", "--config", "prd", "--plain"],
        capture_output=True, text=True, check=True, timeout=60,
    ).stdout.strip()


def api(method: str, path: str) -> object:
    base = secret("DASHBOARD_URL").rstrip("/")
    auth = base64.b64encode(f"admin:{secret('DASHBOARD_PASSWORD')}".encode()).decode()
    req = urllib.request.Request(base + path, method=method, headers={"Authorization": f"Basic {auth}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def pc_online() -> tuple[bool, str]:
    """(True, why) when the laptop must stand by."""
    try:
        status = api("GET", "/api/sms-setter/mode")
    except Exception as e:
        return True, f"couldn't check whether the PC is online ({type(e).__name__}: {e})"
    if status.get("pc_online") is False:
        return False, f"PC offline (last check-in {status.get('pc_last_seen') or 'never'})"
    if status.get("pc_online"):
        return True, f"PC is online (last check-in {status.get('pc_last_seen')})"
    return True, "server doesn't report pc_online yet"


def claude_env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}


if __name__ == "__main__":
    standby, why = pc_online()
    print(f"{'stand by' if standby else 'run'}: {why}")
