"""Pull what the clinic wrote about their visit (portal intake) into clients/<slug>/client-context.md.

  doppler run --project digigrowth --config prd -- python media-buying-agent/tools/pull_visit_facts.py <client id> <slug> [--dry-run]

Writes (or replaces) the section "## Visit details (client's own words)" in client-context.md. The ad skills
(build-offer, build-campaign-plan, generate-ad) treat it as the source of truth for what the visit includes, so
no ad promises more than the clinic delivers. Clients from before the intake have no answer: nothing is written.
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

CLIENTS = Path(__file__).resolve().parents[1] / "clients"
HEADING = "## Visit details (client's own words)"


def api(path: str):
    req = urllib.request.Request(os.environ["DASHBOARD_URL"].rstrip("/") + path)
    req.add_header("Authorization", "Basic " + base64.b64encode(f"admin:{os.environ['DASHBOARD_PASSWORD']}".encode()).decode())
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or "null")


def section(facts: dict) -> str:
    lines = [HEADING, "",
             f"Pulled from the client's portal intake on {date.today().isoformat()} (`pull_visit_facts.py`). "
             "**Source of truth for what a patient gets at the visit.** Ads, hooks, offers and landing copy may describe the "
             "visit only with what is written here: no extra service, test, treatment, result, duration or price, and nothing "
             "listed as off-limits. If a part is vague, the ad stays vague.", "",
             "> " + facts["description"].strip().replace("\n", "\n> ")]
    if facts.get("offers_ok"):
        lines += ["", "Offers the clinic is OK running: " + "; ".join(facts["offers_ok"])]
    if facts.get("notes"):
        lines += ["", "Their notes on offers / off-limits:", "", "> " + facts["notes"].strip().replace("\n", "\n> ")]
    return "\n".join(lines) + "\n"


def merge(text: str, new: str) -> str:
    """Replace the existing Visit details section in text, or append one."""
    pat = re.compile(re.escape(HEADING) + r".*?(?=\n## |\Z)", re.S)
    if pat.search(text):
        return pat.sub(lambda _m: new.rstrip("\n") + "\n", text, count=1)
    return text.rstrip("\n") + "\n\n" + new


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("client_id", type=int)
    ap.add_argument("slug")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    try:
        facts = api(f"/api/clients/{args.client_id}/visit-facts")
    except KeyError as e:
        print(f"Missing env var {e}: run through `doppler run --project digigrowth --config prd -- ...`")
        return 1
    except Exception as e:  # HTTP 404 = wrong client id
        print(f"Couldn't read visit facts for client {args.client_id}: {e}")
        return 1
    if not facts.get("description"):
        print("No visit description on file for this client (intake not answered). Nothing written.")
        return 0
    path = CLIENTS / args.slug / "client-context.md"
    if not path.exists():
        print(f"{path} does not exist; create the client folder first.")
        return 1
    text = path.read_text(encoding="utf-8")
    new = section(facts)
    text = merge(text, new)
    if args.dry_run:
        print(new)
        return 0
    path.write_text(text, encoding="utf-8")
    print(f"Updated {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
