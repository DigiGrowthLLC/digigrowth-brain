"""
Mac (laptop) port of content-agent/run-send-info-queue.ps1, started every 20
minutes by launchd (mac/install-launchd.sh send-info-queue).

Before anything else it runs the PC-first guard (mac/pc_guard.py): while the
PC is online the PC's own scheduled task handles the queue, so this exits.
It also exits if the headcam master clip isn't on this machine, since the
outreach-video skill can't make a video without it.
"""
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pc_guard import REPO_ROOT, api, claude_env, pc_online  # noqa: E402

LOG_DIR = REPO_ROOT / "content-agent" / "logs"
HEADCAM = REPO_ROOT / "content-agent" / "raw" / "headcam-master.mp4"
PROMPT = (
    "Run the outreach-video skill's Send Info Queue Mode (content-agent/.claude/skills/outreach-video/SKILL.md) "
    "in full. Process every pending entry from GET {DASHBOARD_URL}/api/send-info-queue, one at a time in the "
    "foreground, reporting each as it completes (sent or failed + why). This is an unattended run with nobody "
    "available to answer questions -- if the queue is empty, say so and stop; otherwise keep working through "
    "every pending entry without pausing to ask."
)
BACKGROUNDING = re.compile(
    r"waiting on the background|i'll\W+(\w+\W+){0,3}wait|i will\W+(\w+\W+){0,3}wait|will resume (once|when)"
    r"|check back on the background|kicked this off and will check back|instead of polling",
    re.I,
)


def main() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"send-info-queue-mac_{datetime.now():%Y-%m-%d_%H-%M-%S}.log"

    def log(msg: str) -> None:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(msg + "\n")

    try:
        standby, why = pc_online()
        if standby:
            log(f"Standing by: {why}")
            return
        if not HEADCAM.exists():
            log(f"{HEADCAM} isn't on this machine -- can't make videos here, skipping.")
            return
        try:
            pending = api("GET", "/api/send-info-queue?status=pending")
            if not pending:
                log("Queue empty (pre-check) -- skipping claude -p launch.")
                return
            log(f"{why}. Pre-check found {len(pending)} pending entr(y/ies) -- launching claude -p.")
        except Exception as e:
            log(f"Pre-check failed ({e}) -- running claude -p anyway to be safe.")

        for attempt in (1, 2):
            if attempt > 1:
                log("\n--- RETRY 2: previous attempt appears to have backgrounded the run and died early. "
                    "Re-running -- already-completed entries are done, not resent. ---\n")
            proc = subprocess.run(
                ["claude", "-p", PROMPT, "--dangerously-skip-permissions"],
                cwd=REPO_ROOT, env=claude_env(), capture_output=True, text=True, encoding="utf-8",
            )
            out = proc.stdout + proc.stderr
            log(out)
            if not BACKGROUNDING.search(out):
                break
    finally:
        logs = sorted(LOG_DIR.glob("send-info-queue-mac_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in logs[30:]:
            old.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
