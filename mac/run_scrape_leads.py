"""
Mac (laptop) port of leadgen-agent/run-scrape-leads.ps1: same loop, one
`claude -p` process per city until the run's lead target is met. Read that
script's comments for the why behind each guard (backgrounding watchdog,
session-limit wait, stall guard, Sonnet by default).

Installed by `mac/install-launchd.sh scrape-leads` (weekdays 6pm), but not
switched on unless Dylan asks. Before starting it runs the PC-first guard
(mac/pc_guard.py), so it never runs while the PC is online.

Manual run: .venv/bin/python mac/run_scrape_leads.py manual
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pc_guard import REPO_ROOT, claude_env, pc_online  # noqa: E402

LEADGEN = REPO_ROOT / "leadgen-agent"
LOG_DIR = LEADGEN / "logs"
WORK_DIR = LEADGEN / "work"
PYTHON = sys.executable
BACKGROUNDING = re.compile(
    r"waiting on the background|i'll\W+(\w+\W+){0,3}wait|i will\W+(\w+\W+){0,3}wait|will resume (once|when)"
    r"|check back on the background|kicked this off and will check back|instead of polling",
    re.I,
)
SESSION_LIMIT = re.compile(r"hit your (session|usage) limit", re.I)
MAX_ATTEMPTS_PER_CITY = 2
MAX_SESSION_LIMIT_WAITS = 3
MAX_SESSION_LIMIT_WAIT_HOURS = 4


def session_reset_time(text: str) -> datetime | None:
    """'resets 9:10pm (America/New_York)' -> that time, +2 min, in local time."""
    m = re.search(r"resets\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)(?:\s*\(([^)]+)\))?", text, re.I)
    if not m:
        return None
    hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "pm" else 0)
    try:
        tz = ZoneInfo(m.group(4)) if m.group(4) else None
    except Exception:
        tz = None
    now = datetime.now(tz) if tz else datetime.now()
    reset = now.replace(hour=hour, minute=int(m.group(2) or 0), second=0, microsecond=0)
    if reset < now - timedelta(minutes=5):
        reset += timedelta(days=1)
    reset += timedelta(minutes=2)
    return reset.astimezone().replace(tzinfo=None) if tz else reset


def lib(*args: str) -> dict:
    out = subprocess.run([PYTHON, str(LEADGEN / "lib.py"), *args], cwd=REPO_ROOT,
                         capture_output=True, text=True, encoding="utf-8").stdout
    return json.loads(out)


def main() -> None:
    source = sys.argv[1] if len(sys.argv) > 1 else "scheduled"
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"scrape-leads-mac_{datetime.now():%Y-%m-%d_%H-%M-%S}.log"

    def log(msg: str) -> None:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(msg + "\n")

    try:
        standby, why = pc_online()
        if standby:
            log(f"Standing by: {why}")
            return
        log(why)

        if WORK_DIR.exists():
            for p in WORK_DIR.iterdir():
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
        else:
            WORK_DIR.mkdir()

        config = json.loads((LEADGEN / "config.json").read_text(encoding="utf-8"))
        if not config.get("enabled"):
            log("leadgen disabled in config.json -- exiting.")
            return

        run = lib("run-start", source)
        run_id, target = run["run_id"], run["target"]
        log(f"run_id: {run_id} (target: {target} qualified leads this run)")

        model = os.environ.get("SCRAPE_LEADS_MODEL", "sonnet")
        prompt = (
            "Run the scrape-leads skill (leadgen-agent/.claude/skills/scrape-leads/SKILL.md) for exactly one city, "
            "resuming from wherever leadgen-agent/city_coverage.json's cursor (via 'python lib.py city-next') says "
            "to. Follow it exactly, including pushing any qualified leads to the DigiGrowth OS. This is an "
            "unattended run with nobody available to answer questions. Finish all 4 search terms for this one city "
            "(per the skill's step 2), then stop -- do not move on to a second city yourself, this wrapper script "
            f"decides that between processes. This run's run_id is {run_id} -- do NOT call run-start; pass this "
            "run_id to every city-record-progress call and use it for run-tally."
        )
        last_cursor, limit_waits, city = None, 0, 0
        while True:
            city += 1
            tally = lib("run-tally", str(run_id))
            if tally.get("qualified", 0) >= target:
                log(f"\n--- lead_target_per_run ({target}) met (this run's qualified: {tally['qualified']}) "
                    f"-- stopping before city {city}. ---\n")
                break
            # Between cities: if the PC came online, hand back to it.
            standby, why = pc_online()
            if standby:
                log(f"\n--- {why} -- stopping here, the PC takes over. ---\n")
                break
            nxt = lib("city-next")
            if nxt.get("done"):
                log("\n--- city-next reports nothing due -- stopping. ---\n")
                break
            cursor = f"{nxt['city']}|{nxt['state']}|{nxt['term_index']}"
            if cursor == last_cursor:
                log(f"\n--- No progress on {nxt['city']}, {nxt['state']} since the last process "
                    f"(still term_index={nxt['term_index']}) -- stopping run. ---\n")
                break
            last_cursor = cursor
            log(f"\n=== City {city}: {nxt['city']}, {nxt['state']} (term_index={nxt['term_index']}) ===\n")

            attempt, stop = 1, False
            while attempt <= MAX_ATTEMPTS_PER_CITY:
                if attempt > 1:
                    log(f"\n--- RETRY {attempt}: previous attempt appears to have backgrounded the scrape and "
                        "died early. Resuming from city_coverage.json cursor. ---\n")
                proc = subprocess.run(
                    ["claude", "-p", prompt, "--model", model, "--dangerously-skip-permissions",
                     "--strict-mcp-config", "--mcp-config", str(LEADGEN / "mcp-playwright.json")],
                    cwd=REPO_ROOT, env=claude_env(), capture_output=True, text=True, encoding="utf-8",
                )
                out = proc.stdout + proc.stderr
                log(out)
                if SESSION_LIMIT.search(out):
                    wait_until = session_reset_time(out)
                    hours = (wait_until - datetime.now()).total_seconds() / 3600 if wait_until else None
                    if limit_waits >= MAX_SESSION_LIMIT_WAITS or hours is None or hours > MAX_SESSION_LIMIT_WAIT_HOURS:
                        log(f"\n--- Session limit hit and reset is unparseable, more than "
                            f"{MAX_SESSION_LIMIT_WAIT_HOURS} h away, or already waited {limit_waits} time(s) "
                            "-- stopping run. ---\n")
                        stop = True
                        break
                    limit_waits += 1
                    log(f"\n--- Session limit hit -- sleeping until {wait_until:%H:%M} then retrying "
                        f"{nxt['city']}, {nxt['state']}. ---\n")
                    time.sleep(max(0, hours * 3600))
                    continue
                if not BACKGROUNDING.search(out):
                    break
                attempt += 1
            if stop:
                break
    finally:
        logs = sorted(LOG_DIR.glob("scrape-leads-mac_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in logs[30:]:
            old.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
