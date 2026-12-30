"""
Serves every client's funnel on their own subdomain (funnel_domain on the
Marketing Setup tab, e.g. go.advantagetherapy.vegas) through ONE Vercel
project, "client-funnels". It doesn't copy the page: host-matched rewrites
proxy / to pages.digigrowthllc.com/lp/<slug> and pass /lp/... (book, chat,
images) and the view beacon through, so booking, chat and Website stats keep
working and edits in the OS show up immediately. Railway's plan caps custom
domains per service, hence Vercel.

Also serves each client's booking page on its own host (booking_domain on
the Marketing Setup tab, e.g. book.advantagetherapy.vegas): / proxies to
/book/<booking_slug> and /api/... to /book/<booking_slug>/api/... (the page
calls its API relative to its own path). guide_autocheck.py ticks the step
and switches every booking link to that host once it serves the page.

Rebuilds client-funnels/vercel.json from the dashboard, deploys it to
production and adds any new domain to the project. Then the DNS host needs a
CNAME: host = the label ("go" / "book"), value = cname.vercel-dns.com.

  doppler run --project digigrowth --config prd -- python onboarding-agent/scripts/deploy_client_funnels.py
"""
import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from service_delivery_status import api  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
PROJECT_DIR = ROOT / "client-funnels"
PROJECT = "client-funnels"
SCOPE = "digi-growth"


def bare_host(value: str) -> str:
    return re.sub(r"^https?://", "", (value or "").strip().lower()).split("/")[0].split(":")[0]


def funnels() -> dict[str, str]:
    """{funnel host: landing page slug} for every client with a funnel_domain."""
    hosts = {}
    for client in api("GET", "/api/clients"):
        cfg = api("GET", f"/api/clients/{client['id']}/marketing-config") or {}
        host = bare_host(cfg.get("funnel_domain") or "")
        m = re.search(r"/lp/([^/?#]+)", cfg.get("landing_page_url") or "")
        slug = m.group(1) if m else None
        if host and not slug:
            # landing_page_url can be just the client's own host (Pinnacle: https://go.pinnacledpt.com), so fall
            # back to the client's real funnel page: its landing_pages row (funnel-vsl-build reports its slug).
            # Without this a re-deploy would drop the host's rewrite and take the live funnel down (2026-12-30).
            slug = (api("GET", f"/api/clients/{client['id']}/funnel-vsl-build") or {}).get("funnel_slug")
        if host and slug:
            hosts[host] = slug
        elif host:
            print(f"! {client['name']}: funnel_domain {host} set but landing_page_url has no /lp/<slug>, skipped")
    return hosts


def booking_hosts() -> dict[str, str]:
    """{booking host: booking_slug} for every client with a booking_domain."""
    slugs = {c["id"]: c.get("booking_slug") for c in (api("GET", "/api/booking/overview") or {}).get("clients", [])}
    hosts = {}
    for client in api("GET", "/api/clients"):
        cfg = api("GET", f"/api/clients/{client['id']}/marketing-config") or {}
        host = bare_host(cfg.get("booking_domain") or "")
        if host and slugs.get(client["id"]):
            hosts[host] = slugs[client["id"]]
        elif host:
            print(f"! {client['name']}: booking_domain {host} set but no booking page yet (run AUTOFILL), skipped")
    return hosts


def vercel(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["vercel", *args, "--scope", SCOPE], cwd=PROJECT_DIR,
                          capture_output=True, text=True, shell=os.name == "nt")


def main():
    pages = (os.environ.get("LANDING_PAGES_URL") or "https://pages.digigrowthllc.com").rstrip("/")
    hosts = funnels()
    books = booking_hosts()
    if not hosts and not books:
        sys.exit("No client has a funnel_domain or booking_domain saved yet.")

    rewrites = [
        {"source": "/", "has": [{"type": "host", "value": host}], "destination": f"{pages}/lp/{slug}"}
        for host, slug in sorted(hosts.items())
    ] + [
        rule
        for host, slug in sorted(books.items())
        for rule in (
            {"source": "/", "has": [{"type": "host", "value": host}], "destination": f"{pages}/book/{slug}"},
            {"source": "/api/:path*", "has": [{"type": "host", "value": host}],
             "destination": f"{pages}/book/{slug}/api/:path*"},
            # Pre-visit video page + file on the client's own host (previsit_video.video_url)
            {"source": "/booking/:token/video", "has": [{"type": "host", "value": host}],
             "destination": f"{pages}/booking/:token/video"},
            {"source": "/booking/:token/video/file", "has": [{"type": "host", "value": host}],
             "destination": f"{pages}/booking/:token/video/file"},
        )
    ] + [
        {"source": "/lp/:path*", "destination": f"{pages}/lp/:path*"},
        {"source": "/track/view-event", "destination": f"{pages}/track/view-event"},
    ]
    PROJECT_DIR.mkdir(exist_ok=True)
    (PROJECT_DIR / "vercel.json").write_text(json.dumps({"rewrites": rewrites}, indent=2) + "\n", encoding="utf-8")
    for host, slug in sorted(hosts.items()):
        print(f"{host} -> {pages}/lp/{slug}")
    for host, slug in sorted(books.items()):
        print(f"{host} -> {pages}/book/{slug}")

    if not (PROJECT_DIR / ".vercel" / "project.json").exists():
        r = vercel("link", "--yes", "--project", PROJECT)
        if r.returncode:
            sys.exit(r.stderr)
    # `vercel link` inside this repo connects the project to GitHub, and the next
    # push then deploys the WHOLE repo as static files (happened 2026-10-26).
    # Deploys only ever come from this script.
    vercel("git", "disconnect", "--yes")
    r = vercel("deploy", "--prod", "--yes")
    if r.returncode:
        sys.exit(r.stderr)
    print("deployed:", r.stdout.strip().splitlines()[-1])

    for host in sorted(set(hosts) | set(books)):
        r = vercel("domains", "add", host, PROJECT)
        out = (r.stdout + r.stderr).strip()
        if r.returncode and "already" not in out.lower():
            print(f"! {host}: {out.splitlines()[-1] if out else 'domains add failed'}")
        else:
            print(f"{host}: on {PROJECT}. DNS: CNAME {host.split('.')[0]} -> cname.vercel-dns.com")


if __name__ == "__main__":
    main()
