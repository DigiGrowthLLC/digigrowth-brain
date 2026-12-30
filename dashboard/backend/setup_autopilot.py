"""Service delivery autopilot (Dylan, 2026-12-03).

One click ("Set up service delivery" on the client's Setup tab, or "set up
service delivery for X" to the onboarding agent) and the whole Marketing Setup
checklist (setup_steps.py) runs itself:

- Every step has a handler below. API first (Meta Graph via meta_setup.py,
  Google Calendar, Make, Retell, Twilio, our own DB); anything with no API
  becomes a **browser job** (setup_browser_jobs) that Dylan's PC worker runs
  unattended in his signed-in Chrome (apptset-agent/sms_setter_worker.py,
  skill onboarding-agent/.claude/skills/setup-browser-jobs). A stuck browser
  job (login, 2FA, captcha) is the only thing that puts a To-Do on Dylan.
- run() is idempotent: the scheduler calls run_all() every 15 minutes for
  every client with autopilot on, and each run moves every step as far as
  it can, then records a state per step:
    done      proven by real data (setup_steps.signals) or ticked
    working   the autopilot just did something / waits on its own job
    browser   a browser job is queued or running on the PC
    client    waiting on the client (their ask is in the portal)
    waiting   waiting on time (Meta ad review, DNS propagation)
    approval  ready; switches on at Approve launch
    dylan     needs Dylan (the campaign build, or something stuck)
    error     the last try failed (detail says why; retried next run)
- Nothing outward-facing goes live before Approve launch: voice + DM agents
  on, ad spend cap start, campaign publish, voice-consent stamp, the
  go-live email to the client. Dylan approves from the launch review page
  (launch_review_html.py, /launch-review/<slug>), which lists everything the
  autopilot did and every judgment call it made.
- Judgment calls (matched a Page by name, ad cap from the first payment,
  campaign goal read from client-context.md, AI review findings) are stored
  per step in autopilot["notes"] and shown first in the launch review.

State lives in client_marketing_config.autopilot (JSONB).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from db import get_pool

REPO = Path(__file__).resolve().parents[2]
ET = ZoneInfo("America/New_York")

# Steps that must be done (or waiting only on Approve launch) before launch can
# be approved. Everything else (own domains, lists, reviews, organic) can
# finish after launch without hurting it.
BLOCKING = {"autobuild", "a2p", "meta_access", "calendar", "booking", "lead_form", "pixel",
            "campaign", "campaign_goal", "ad_cap", "test", "review"}
# Steps that only switch on at Approve launch.
AT_APPROVAL = {"review", "voice", "social", "golive", "reactivation"}

TEST_WAIT = timedelta(minutes=4)


# ---------------------------------------------------------------- schema

async def ensure_schema(conn) -> None:
    await conn.execute("""
        ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS autopilot JSONB NOT NULL DEFAULT '{}';
        ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS autopilot_on BOOLEAN NOT NULL DEFAULT false;
        ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS launch_review_slug TEXT;
        ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS launch_approved_at TIMESTAMPTZ;
        ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS meta_campaign_id TEXT;
        CREATE UNIQUE INDEX IF NOT EXISTS idx_cmc_launch_review_slug
            ON client_marketing_config(launch_review_slug) WHERE launch_review_slug IS NOT NULL;

        -- Browser jobs for steps with no API, run by Dylan's PC worker in his
        -- signed-in Chrome (setup_autopilot.py). status: queued -> running ->
        -- done | failed | stuck (stuck = needs Dylan: login, 2FA, captcha).
        CREATE TABLE IF NOT EXISTS setup_browser_jobs (
            id          SERIAL PRIMARY KEY,
            client_id   INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
            kind        TEXT NOT NULL,
            payload     JSONB NOT NULL DEFAULT '{}',
            status      TEXT NOT NULL DEFAULT 'queued',
            result      JSONB,
            error       TEXT,
            attempts    INTEGER NOT NULL DEFAULT 0,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            started_at  TIMESTAMPTZ,
            finished_at TIMESTAMPTZ
        );
        CREATE INDEX IF NOT EXISTS idx_setup_browser_jobs_open ON setup_browser_jobs(status, created_at);
    """)


# ---------------------------------------------------------------- helpers

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None = None) -> str:
    return (dt or _now()).isoformat()


def _decode(v, default):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return default
    return v if v is not None else default


async def _load_ap(conn, client_id: int) -> dict:
    ap = _decode(await conn.fetchval("SELECT autopilot FROM client_marketing_config WHERE client_id = $1", client_id), {})
    ap.setdefault("steps", {})
    ap.setdefault("notes", {})
    ap.setdefault("log", [])
    ap.setdefault("data", {})
    return ap


async def _save_ap(conn, client_id: int, ap: dict) -> None:
    ap["log"] = ap["log"][-150:]
    await conn.execute("UPDATE client_marketing_config SET autopilot = $2::jsonb WHERE client_id = $1",
                       client_id, json.dumps(ap, default=str))


def _log(ap: dict, step: str, text: str) -> None:
    ap["log"].append({"at": _iso(), "step": step, "text": text})
    print(f"[autopilot] {step}: {text}", flush=True)


def _note(ap: dict, step: str, text: str, level: str = "judgment") -> None:
    """A judgment call / assumption for the launch review. level: judgment | fix | info."""
    notes = ap["notes"].setdefault(step, [])
    if not any(n["text"] == text for n in notes):
        notes.append({"text": text, "level": level, "at": _iso()})


def _clear_notes(ap: dict, step: str) -> None:
    ap["notes"].pop(step, None)


async def _todo_once(conn, text: str, description: str) -> None:
    if await conn.fetchval("SELECT 1 FROM todos WHERE NOT done AND text = $1", text):
        return
    await conn.execute("INSERT INTO todos (text, description, due_date) VALUES ($1, $2, $3)",
                       text, description, datetime.now(ET).date())


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "client").lower()).strip("-")[:50] or "client"


def client_folder(name: str) -> Path | None:
    """media-buying-agent/clients/<slug>/ for this client, if it exists."""
    base = REPO / "media-buying-agent" / "clients"
    slug = _slugify(name)
    if (base / slug).is_dir():
        return base / slug
    if base.is_dir():
        words = set(slug.split("-")) - {"physical", "therapy", "pt", "the", "and"}
        for d in base.iterdir():
            if d.is_dir() and words and words <= set(d.name.split("-")):
                return d
    return None


# ---------------------------------------------------------------- browser jobs

async def queue_browser_job(conn, client_id: int, kind: str, payload: dict, retry_failed: bool = False) -> dict:
    """One open job per (client, kind). Returns the latest row."""
    last = await conn.fetchrow(
        "SELECT * FROM setup_browser_jobs WHERE client_id = $1 AND kind = $2 ORDER BY id DESC LIMIT 1",
        client_id, kind)
    if last and (last["status"] in ("queued", "running", "done", "stuck")
                 or (last["status"] == "failed" and not retry_failed)):
        return dict(last)
    row = await conn.fetchrow(
        "INSERT INTO setup_browser_jobs (client_id, kind, payload) VALUES ($1, $2, $3::jsonb) RETURNING *",
        client_id, kind, json.dumps(payload, default=str))
    return dict(row)


def _job_state(job: dict, label: str) -> tuple[str, str] | None:
    """(state, detail) while a job isn't finished successfully, else None."""
    st = job["status"]
    if st == "queued":
        return "browser", f"{label}: queued for the PC's browser (runs while your computer is on)"
    if st == "running":
        return "browser", f"{label}: running in Chrome on your PC"
    if st == "stuck":
        return "dylan", f"{label}: the browser got stuck ({job.get('error') or 'needs you'}). Fix it, then Retry"
    if st == "failed":
        return "error", f"{label} failed: {job.get('error') or 'unknown error'}"
    return None


async def next_browser_job() -> dict | None:
    """Claimed by the PC worker. A job running for over 90 min is treated as dead."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE setup_browser_jobs SET status = 'queued' WHERE status = 'running' "
            "AND started_at < now() - interval '90 minutes' AND attempts < 3")
        row = await conn.fetchrow(
            """UPDATE setup_browser_jobs SET status = 'running', started_at = now(), attempts = attempts + 1
               WHERE id = (SELECT id FROM setup_browser_jobs WHERE status = 'queued' ORDER BY id LIMIT 1
                           FOR UPDATE SKIP LOCKED)
               RETURNING *""")
        if not row:
            return None
        client = await conn.fetchrow("SELECT id, name, email FROM clients WHERE id = $1", row["client_id"])
    job = dict(row)
    job["payload"] = _decode(job["payload"], {})
    job["client"] = dict(client) if client else {}
    return job


async def finish_browser_job(job_id: int, status: str, result: dict | None, error: str | None) -> dict:
    if status not in ("done", "failed", "stuck"):
        raise ValueError("status must be done, failed or stuck")
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE setup_browser_jobs SET status = $2, result = $3::jsonb, error = $4, finished_at = now() "
            "WHERE id = $1 RETURNING *", job_id, status, json.dumps(result or {}, default=str), error)
        if not row:
            raise ValueError("job not found")
        name = await conn.fetchval("SELECT name FROM clients WHERE id = $1", row["client_id"])
        if status == "stuck":
            await _todo_once(conn, f"{name}: setup browser step stuck ({row['kind'].replace('_', ' ')})",
                             f"{error or 'The PC browser job needs you.'}\n\nFix it in Chrome, then click Retry on "
                             f"the client's Setup tab (or say 'retry setup for {name}' to the onboarding agent).")
    if row["kind"].startswith("previsit_"):
        import previsit_build
        await previsit_build.on_job_finished(dict(row), status, result, error)
        return dict(row)  # the video builder has its own gates; it doesn't feed the launch autopilot
    if row["kind"].startswith("vsl_"):
        import vsl_build
        await vsl_build.on_job_finished(dict(row), status, result, error)
        return dict(row)  # gated by Dylan like the pre-visit video; not part of the launch autopilot
    kick(row["client_id"], delay=5)
    return dict(row)


async def retry_browser_job(client_id: int, kind: str) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        last = await conn.fetchrow(
            "SELECT * FROM setup_browser_jobs WHERE client_id = $1 AND kind = $2 ORDER BY id DESC LIMIT 1",
            client_id, kind)
        if not last:
            raise ValueError("No job of that kind for this client")
        row = await conn.fetchrow(
            "INSERT INTO setup_browser_jobs (client_id, kind, payload) VALUES ($1, $2, $3::jsonb) RETURNING *",
            client_id, kind, json.dumps({k: v for k, v in _decode(last["payload"], {}).items() if k != "shots"}))
    return dict(row)


# ---------------------------------------------------------------- context

class Ctx:
    """Everything one run needs, loaded once."""

    def __init__(self, client_id: int):
        self.id = client_id

    async def load(self, conn) -> None:
        import setup_steps
        self.client = dict(await conn.fetchrow("SELECT * FROM clients WHERE id = $1", self.id))
        self.cfg = dict(await conn.fetchrow("SELECT * FROM client_marketing_config WHERE client_id = $1", self.id))
        self.anchor = dict(await conn.fetchrow(
            "SELECT id, business, owner, email, website, city, state, phone FROM contacts "
            "WHERE client_id = $1 AND is_client_anchor LIMIT 1", self.id) or {})
        bs = await conn.fetchrow("SELECT * FROM booking_settings WHERE client_id = $1", self.id)
        self.bs = dict(bs) if bs else None
        self.status = await setup_steps.status(self.id)
        self.steps = {s["id"]: s for s in self.status.get("steps", [])}
        website = (self.anchor.get("website") or "").strip()
        self.website = website if not website or website.startswith("http") else "https://" + website
        self.name = self.client["name"]

    def done(self, step: str) -> bool:
        s = self.steps.get(step)
        return s is None or bool(s["done"])

    def shown(self, step: str) -> bool:
        return step in self.steps


async def _set_cfg(conn, client_id: int, **fields) -> None:
    sets = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(fields))
    await conn.execute(f"UPDATE client_marketing_config SET {sets}, updated_at = now() WHERE client_id = $1",
                       client_id, *fields.values())


# ---------------------------------------------------------------- step handlers
# Each: async (ctx, ap, conn) -> (state, detail). Only called for steps that
# apply to this client and aren't done yet.

async def h_autobuild(ctx: Ctx, ap: dict, conn):
    import client_autosetup
    auto = ctx.status.get("autosetup") or {}
    state = auto.get("state")
    if state == "running":
        return "working", "Auto-Setup is building the portal, funnel, number, agents and messages"
    if not state:
        client_autosetup.kick_off(ctx.id)
        _log(ap, "autobuild", "Started Auto-Setup")
        return "working", "Auto-Setup started"
    if not ap["data"].get("autobuild_rerun"):
        ap["data"]["autobuild_rerun"] = _iso()
        client_autosetup.kick_off(ctx.id, force=True)
        _log(ap, "autobuild", "Re-ran Auto-Setup to fill the missing pieces")
        return "working", "Re-running Auto-Setup to fill gaps"
    errs = [f"{k}: {v.get('detail')}" for k, v in (auto.get("steps") or {}).items() if v.get("status") == "error"]
    return "error", "Auto-Setup left gaps: " + ("; ".join(errs)[:400] or "check the funnel, number, agent and messages")


async def h_a2p(ctx: Ctx, ap: dict, conn):
    import shared_number
    try:
        await shared_number.join(ctx.id)
        _log(ap, "a2p", "Moved the client onto the shared, A2P-registered number")
        return "working", "Joined the shared number"
    except Exception as e:
        return "error", f"Couldn't join the shared number: {e}"


async def h_meta_access(ctx: Ctx, ap: dict, conn):
    import meta_setup
    page_id = (ctx.cfg.get("meta_page_id") or "").strip()
    account = (ctx.cfg.get("meta_ad_account_id") or "").strip()
    if not page_id or not account:
        found = await meta_setup.find_shared_assets(ctx.name, ctx.website)
        if not page_id and found["page"]:
            page_id = found["page"]["id"]
            await _set_cfg(conn, ctx.id, meta_page_id=page_id)
            _log(ap, "meta_access", f"Found the shared Page \"{found['page']['name']}\" ({page_id}) and saved it")
            if found["page"]["score"] < 1:
                _note(ap, "meta_access", f"Matched the Facebook Page \"{found['page']['name']}\" to {ctx.name} by name. "
                                         "Check it's theirs.")
        if not account and found["ad_account"]:
            account = found["ad_account"]["id"].removeprefix("act_")
            await _set_cfg(conn, ctx.id, meta_ad_account_id=account)
            _log(ap, "meta_access", f"Found the shared ad account \"{found['ad_account']['name']}\" ({account}) and saved it")
            _note(ap, "meta_access", f"Matched the ad account \"{found['ad_account']['name']}\" to {ctx.name} by name. "
                                     "Check it's the one with their spend history.")
    if not page_id and not ap["data"].get("page_access_requested"):
        guess = await meta_setup.page_id_from_website(ctx.website)
        if guess:
            try:
                res = await meta_setup.request_page_access(guess)
                ap["data"]["page_access_requested"] = {"page_id": guess, "at": _iso(), "result": res}
                _log(ap, "meta_access", f"Asked the client's Page ({guess}, from their website) for partner access")
            except meta_setup.MetaSetupError as e:
                _log(ap, "meta_access", f"Requesting Page access failed: {e}")
    if not page_id or not account:
        missing = " and ".join(x for x, v in (("Page", page_id), ("ad account", account)) if not v)
        asked = " (we sent a Page access request: they approve it in Business Settings → Requests)" \
            if ap["data"].get("page_access_requested") and not page_id else ""
        return "client", f"Waiting on the client to share their {missing} with DigiGrowth{asked}"

    assigned = await meta_setup.assign_assets(page_id, account)
    ap["data"]["meta_assign"] = assigned
    for k, v in assigned.items():
        if v == "assigned":
            _log(ap, "meta_access", f"Assigned {k.replace('_', ' ')}")
    page = await meta_setup.page_check(page_id)
    acct = await meta_setup.ad_account_check(account)
    ap["data"]["meta_page"] = page
    ap["data"]["meta_ad_account"] = acct
    if not page["ok"]:
        return "error", f"Page saved, but the system user can't act on it yet: {page['error']}"
    if not acct.get("name"):
        return "error", f"Ad account saved, but it can't be read: {acct.get('error')}"
    if not acct.get("has_payment"):
        _note(ap, "meta_access", "The ad account has no payment method. Pilot clients run on your card: add it in "
                                 "Ads Manager → Billing (the autopilot never enters card details).", "fix")
    return "working", "Page and ad account connected"


async def _find_calendar(candidates: list[str], domain: str) -> dict | None:
    """Sync: the clinic's shared calendar, added to the booking account's list."""
    import booking_engine
    svc = booking_engine._gcal()
    items, page = [], None
    while True:
        res = svc.calendarList().list(pageToken=page, maxResults=250).execute()
        items += res.get("items", [])
        page = res.get("nextPageToken")
        if not page:
            break
    have = {c["id"].lower(): c for c in items}
    for cid in candidates:
        c = have.get(cid.lower())
        if c and c.get("accessRole") in ("owner", "writer"):
            return {"id": c["id"], "name": c.get("summaryOverride") or c.get("summary"), "role": c["accessRole"]}
    if domain:
        for c in items:
            if c["id"].lower().endswith("@" + domain) and c.get("accessRole") in ("owner", "writer") and not c.get("primary"):
                return {"id": c["id"], "name": c.get("summary"), "role": c["accessRole"]}
    for cid in candidates:  # shared with us but not added to our list yet
        try:
            c = svc.calendarList().insert(body={"id": cid}).execute()
        except Exception:
            continue
        if c.get("accessRole") in ("owner", "writer"):
            return {"id": c["id"], "name": c.get("summary"), "role": c["accessRole"], "added": True}
    return None


async def h_calendar(ctx: Ctx, ap: dict, conn):
    import meta_setup
    if not ctx.bs:
        import setup_automation
        await setup_automation.autosetup_booking(ctx.id)
        _log(ap, "calendar", "Drafted the booking setup (hours, visit type, page details)")
        return "working", "Booking setup drafted"
    if not ctx.bs.get("calendar_id"):
        emails = [ctx.client.get("email"), ctx.anchor.get("email"), *(ctx.client.get("portal_emails") or [])]
        rows = await conn.fetch("SELECT DISTINCT email FROM contacts WHERE client_id = $1 AND is_client_anchor "
                                "AND email IS NOT NULL", ctx.id)
        emails += [r["email"] for r in rows]
        cands = list(dict.fromkeys(e.strip().lower() for e in emails if e and "@" in e))
        try:
            cal = await asyncio.to_thread(_find_calendar, cands, meta_setup.domain_of(ctx.website))
        except Exception as e:
            return "error", f"Couldn't read the booking Google account's calendars: {e}"
        if not cal:
            return "client", "Waiting on the client to share their Google Calendar with dylanrg@digigrowthllc.com"
        await conn.execute("UPDATE booking_settings SET calendar_id = $2 WHERE client_id = $1", ctx.id, cal["id"])
        _log(ap, "calendar", f"Found the shared calendar \"{cal['name']}\" ({cal['id']}) and picked it for bookings")
        _note(ap, "calendar", f"Bookings go into \"{cal['name']}\" ({cal['id']}). Check it's the calendar they book "
                              "new patients on.")
        ctx.bs["calendar_id"] = cal["id"]
        # A clinic with a real schedule always has busy time in two weeks. None usually means their
        # scheduling software (PT Everywhere etc.) lives on a separate calendar that isn't shared (Pinnacle, 2026-12).
        try:
            import booking_engine
            now = datetime.now(timezone.utc)
            busy = await asyncio.to_thread(booking_engine._gcal_busy, [cal["id"]], now, now + timedelta(days=14))
            if not busy:
                _note(ap, "calendar",
                      "No busy time on this calendar in the next 14 days. Ask which scheduling software they use: if it "
                      "syncs to Google it probably has its own calendar under \"Other calendars\" that also needs "
                      "sharing with dylanrg@digigrowthllc.com (view access is fine; its support can share it if the "
                      "option is greyed out). Then tick it under \"Also block times that are busy on…\" in Booking Links.",
                      level="judgment")
        except Exception as e:
            _log(ap, "calendar", f"Couldn't run the busy-time check: {e}")
    paid = await conn.fetchval(
        "SELECT 1 FROM booking_event_types WHERE client_id = $1 AND active AND price_cents > 0 LIMIT 1", ctx.id)
    if paid and not ctx.bs.get("stripe_charges_enabled"):
        return "client", "Calendar picked. Waiting on the client to connect Stripe in their portal (paid visit)"
    return "working", "Calendar picked"


async def h_booking(ctx: Ctx, ap: dict, conn):
    if not ctx.bs:
        return "working", "Waiting on the booking draft (calendar step)"
    if not ctx.bs.get("calendar_id"):
        return "client", "Turns on once the client's calendar is shared"
    ev = await conn.fetch("SELECT name, price_cents, duration_min FROM booking_event_types "
                          "WHERE client_id = $1 AND active", ctx.id)
    if not ev:
        return "error", "No active visit type: re-run the booking autofill"
    if any(e["price_cents"] for e in ev) and not ctx.bs.get("stripe_charges_enabled"):
        return "client", "Paid visit: waiting on Stripe"
    await conn.execute("UPDATE booking_settings SET enabled = true WHERE client_id = $1", ctx.id)
    _log(ap, "booking", "Turned DigiGrowth Booking on (" + ", ".join(e["name"] for e in ev) + ")")
    _note(ap, "booking", "Booking is on with the AI-drafted hours and visit type. Check them in the launch review.", "info")
    return "working", "Booking turned on"


async def h_reviews(ctx: Ctx, ap: dict, conn):
    if not ctx.bs:
        return "working", "Needs the booking page first"
    job = await queue_browser_job(conn, ctx.id, "google_reviews", {
        "place_id": ctx.bs.get("google_place_id"), "business": ctx.name, "website": ctx.website,
        "city": ", ".join(x for x in [ctx.anchor.get("city"), ctx.anchor.get("state")] if x),
        "rating": float(ctx.bs["review_rating"]) if ctx.bs.get("review_rating") else None,
        "count": ctx.bs.get("review_count"),
    })
    st = _job_state(job, "Copying every 5-star Google review")
    if st:
        return st
    # The job imported every 5-star review the clinic has (can be under 20).
    import setup_steps
    await setup_steps.set_tick(ctx.id, "reviews", True)
    res = _decode(job.get("result"), {}) or {}
    n = res.get("imported")
    if not n and res.get("note"):
        _log(ap, "reviews", f"Google reviews: {res['note']}, nothing imported")
        return "done", f"Nothing to import ({res['note']})"
    _log(ap, "reviews", f"Imported every 5-star Google review onto the booking page ({n if n is not None else 'all'})")
    return "done", "Every 5-star Google review is on the booking page"


async def _default_domains(ctx: Ctx, ap: dict, conn) -> str | None:
    import meta_setup
    dom = meta_setup.domain_of(ctx.website)
    if not dom or _own_domain(dom) or ctx.client.get("is_test"):
        return None
    updates = {}
    if ctx.shown("dns") and not ctx.cfg.get("funnel_domain"):
        updates["funnel_domain"] = f"go.{dom}"
    if ctx.shown("booking_domain") and not ctx.cfg.get("booking_domain"):
        updates["booking_domain"] = f"book.{dom}"
    if updates:
        await _set_cfg(conn, ctx.id, **updates)
        ctx.cfg.update(updates)
        _log(ap, "dns", "Set " + " and ".join(updates.values()) + " as their own-domain addresses")
    return dom


OWN_DOMAINS = ("digigrowthllc.com",)


def _own_domain(dom: str) -> bool:
    dom = (dom or "").lower()
    return any(dom == d or dom.endswith("." + d) for d in OWN_DOMAINS)


async def h_dns(ctx: Ctx, ap: dict, conn):
    import meta_setup
    site = meta_setup.domain_of(ctx.website)
    if ctx.client.get("is_test") or _own_domain(site):
        # Never touch DNS for a test client or for DigiGrowth's own domain.
        return "client", "Test client / DigiGrowth's own domain: no own-domain funnel, the hosted links are used"
    dom = await _default_domains(ctx, ap, conn)
    if not dom:
        return "client", "No website on file, so there's no domain to put the funnel on"
    job = await queue_browser_job(conn, ctx.id, "dns_records", {
        "domain": dom, "records": [{"type": "CNAME", "host": h, "value": "cname.vercel-dns.com"}
                                   for h, k in (("go", "funnel_domain"), ("book", "booking_domain")) if ctx.cfg.get(k)],
        "dns_host": ctx.client.get("registrar_resource") or ctx.client.get("hosting_resource"),
        "funnel_domain": ctx.cfg.get("funnel_domain"), "booking_domain": ctx.cfg.get("booking_domain"),
    })
    st = _job_state(job, "Adding the go/book DNS records + deploying the domain proxy")
    if st:
        return st
    res = _decode(job.get("result"), {})
    if res.get("needs_client"):
        return "client", res.get("message") or "The client has to add the DNS records (it's in their ask)"
    import guide_autocheck
    await guide_autocheck.autocheck(ctx.id, booking=True)
    return "waiting", "Records added. Waiting for DNS to propagate (checks every run)"


async def h_booking_domain(ctx: Ctx, ap: dict, conn):
    if not ctx.bs:
        return "working", "Needs the booking page first"
    return await h_dns(ctx, ap, conn)


async def h_lists(ctx: Ctx, ap: dict, conn):
    return "client", "Waiting on the client's past patient + old inquiry exports (their portal asks for them)"


async def h_lead_form(ctx: Ctx, ap: dict, conn):
    import setup_automation
    page = ap["data"].get("meta_page") or {}
    if not ctx.cfg.get("meta_page_id") or not page.get("ok"):
        return "working", "Needs the client's Page connected first"
    funnel_live = ctx.done("dns") and ctx.cfg.get("funnel_domain")
    want_url = f"https://{ctx.cfg['funnel_domain']}" if funnel_live else None
    built_for = ap["data"].get("form_built_for")
    # Rebuild only a form the autopilot made itself, and only before launch:
    # a hand-built form or one live ads already use is never replaced.
    # A form built on an own domain that isn't proven live points at a dead host: rebuild it on the hosted funnel.
    from urllib.parse import urlparse
    stale = bool(built_for and not funnel_live and (ap["data"].get("form_own_domain")
                 or (urlparse(built_for).hostname or "").startswith("go.")))
    rebuild = bool(built_for and not ctx.cfg.get("launch_approved_at")
                   and ((want_url and built_for != want_url) or stale))
    if not ctx.cfg.get("meta_form_id") or rebuild:
        res = await setup_automation.create_instant_form(ctx.id, own_domain=bool(funnel_live))
        ap["data"]["form_built_for"] = res.get("booking_url")
        ap["data"]["form_own_domain"] = bool(funnel_live)
        _log(ap, "lead_form", f"Built the Instant Form {res['form_id']} (thank-you button → {res['booking_url']})")
        if not funnel_live:
            _note(ap, "lead_form", "The form's thank-you button points at the hosted funnel for now; the autopilot "
                                   "rebuilds it on go.<their domain> once DNS is live (re-point the ads if it does).", "info")
    if not ctx.cfg.get("make_scenario_id") or ctx.cfg.get("lead_ads_error"):
        from routers.client_marketing import _connect_lead_ads
        err = await _connect_lead_ads(ctx.id)
        if err and any(k in str(err).lower() for k in ("402", "active scenarios", "plan limit", "operations limit")):
            # A Make plan limit, not a login problem: reauthorizing would only
            # disturb the shared FB connection every client's relay uses.
            return ("dylan", "Make plan limit hit (" + str(err)[:160] + "). Turn off an unused "
                             "scenario or upgrade Make, then press Retry.")
        if err:
            job = await queue_browser_job(conn, ctx.id, "make_reauthorize", {
                "page_id": ctx.cfg["meta_page_id"], "page_name": page.get("name"), "error": err})
            st = _job_state(job, "Re-authorizing Make's Facebook login for this Page")
            if st:
                return st
            if job["status"] == "done" and not ap["data"].get("relay_retried_after_job"):
                ap["data"]["relay_retried_after_job"] = job["id"]
                return "working", "Make re-authorized; reconnecting the lead relay"
            return "error", f"Lead relay: {err}"
        _log(ap, "lead_form", "Connected the Make lead relay (new leads → CRM + text agent)")
    return "working", "Form and relay built"


async def h_pixel(ctx: Ctx, ap: dict, conn):
    import meta_setup
    account = (ctx.cfg.get("meta_ad_account_id") or "").strip()
    if not account or not (ap["data"].get("meta_ad_account") or {}).get("name"):
        return "working", "Needs the ad account connected first"
    px = await meta_setup.ensure_pixel(account, ctx.name)
    await _set_cfg(conn, ctx.id, meta_pixel_id=px["id"])
    _log(ap, "pixel", ("Created" if px["created"] else "Found") + f" pixel {px['id']} and loaded it on the funnel + booking page")
    return "working", f"Pixel {px['id']} saved"


async def h_voice(ctx: Ctx, ap: dict, conn):
    if not ctx.cfg.get("retell_agent_id"):
        import setup_automation
        status, detail = await setup_automation.autosetup_voice(ctx.id)
        _log(ap, "voice", f"Voice agent build: {detail}")
    return "approval", "Built and tested; calls new leads once you approve launch"


async def h_social(ctx: Ctx, ap: dict, conn):
    import client_dm_agent
    page = ap["data"].get("meta_page") or {}
    if not page.get("ok"):
        return "working", "Needs the client's Page connected first"
    if not ctx.cfg.get("dm_connected_at") or ctx.cfg.get("dm_connect_error") or not ctx.cfg.get("instagram_account_id"):
        res = await client_dm_agent.connect(ctx.id)
        if not res["ok"]:
            return "error", f"Connecting DMs failed: {res['error']}"
        _log(ap, "social", "Subscribed the Page to messages" + (f" (Instagram {res['instagram_account_id']})"
                                                                if res["instagram_account_id"] else ""))
        if not res["instagram_account_id"]:
            return "client", "Facebook DMs connected. Instagram isn't linked to the Page yet (client ask)"
    job = await queue_browser_job(conn, ctx.id, "page_inbox_automations", {
        "page_id": ctx.cfg["meta_page_id"], "page_name": page.get("name")})
    st = _job_state(job, "Turning off Meta's own auto-replies in the Page inbox")
    if st:
        return st
    return "approval", "Connected; the DM agent switches on at Approve launch"


async def h_organic_access(ctx: Ctx, ap: dict, conn):
    import setup_steps
    assigned = ap["data"].get("meta_assign") or {}
    page = ap["data"].get("meta_page") or {}
    if not page.get("ok"):
        return "working", "Needs the client's Page connected first"
    if not page.get("instagram_id"):
        return "client", "Instagram isn't linked to their Page yet (client ask)"
    if str(assigned.get("page_system_user", "")).startswith("error"):
        return "error", f"Couldn't give the system user the Page: {assigned['page_system_user']}"
    await setup_steps.set_tick(ctx.id, "organic_access", True)
    _log(ap, "organic_access", "Posting access confirmed (Page + linked Instagram on the system user)")
    return "done", "OS can post to their Page + Instagram"


async def _signed_amount(conn, client_id: int) -> float | None:
    """The client's first payment: Stripe revenue matched to them (finance_auto
    writes it to `transactions`), else income entered by hand on their ledger."""
    v = await conn.fetchval(
        """SELECT amount FROM (
             SELECT date, amount FROM transactions WHERE client_id = $1 AND is_income AND amount > 0
               AND category = 'Client Revenue'
             UNION ALL
             SELECT date, amount FROM client_transactions WHERE client_id = $1 AND is_income AND amount > 0
           ) x ORDER BY date LIMIT 1""", client_id)
    return float(v) if v is not None else None


async def _unmatched_payments(conn) -> list[str]:
    """Recent Stripe payments nobody's been matched to, for the ad cap's ask."""
    rows = await conn.fetch(
        "SELECT date, amount, description FROM transactions WHERE source = 'stripe' AND is_income AND client_id IS NULL "
        "AND needs_review AND date >= current_date - 45 ORDER BY date DESC LIMIT 3")
    return [f"${float(r['amount']):,.0f} on {r['date']:%b %d} ({r['description']})" for r in rows]


async def h_ad_cap(ctx: Ctx, ap: dict, conn):
    import ad_spend_caps
    if not ctx.cfg.get("meta_ad_account_id"):
        return "working", "Needs the ad account first"
    row = await conn.fetchrow("SELECT * FROM ad_spend_caps WHERE client_id = $1", ctx.id)
    if not row:
        amount = await _signed_amount(conn, ctx.id)
        if not amount or amount <= 100:
            loose = await _unmatched_payments(conn)
            if loose:
                return "dylan", ("No payment is matched to this client yet. Unmatched Stripe payments: " + "; ".join(loose)
                                 + ". If one is theirs, pick the client on it in Finances (Needs a look) and the cap sets itself")
            return "dylan", "No payment from this client on file yet, so the cap (signed budget − $100) can't be worked out. " \
                            "Enter it on the Setup tab's Ad spend cap step"
        cap = round(amount - 100, 2)
        await conn.execute(
            "INSERT INTO ad_spend_caps (client_id, cap, start_date, campaign_ids, enabled) VALUES ($1, $2, $3, '{}', true) "
            "ON CONFLICT (client_id) DO NOTHING", ctx.id, cap, datetime.now(ET).date())
        _log(ap, "ad_cap", f"Set the ad spend cap to ${cap:,.0f} (first payment ${amount:,.0f} − $100)")
        _note(ap, "ad_cap", f"Ad spend cap ${cap:,.0f}, from their first payment of ${amount:,.0f} minus $100 for "
                            "software. The start date moves to launch day when you approve.")
    try:
        await ad_spend_caps.check_client(ctx.id)
    except Exception as e:
        return "error", f"Cap saved but the spend check failed: {e}"
    return "working", "Cap set and checked"


async def _goal_from_context(ctx: Ctx) -> dict | None:
    folder = client_folder(ctx.name)
    text = ""
    if folder and (folder / "client-context.md").is_file():
        text = (folder / "client-context.md").read_text(encoding="utf-8")[:20000]
    if not text:
        return None
    import anthropic
    import ai_usage
    api = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resp = await asyncio.to_thread(
        api.messages.create, model="claude-haiku-5-5", max_tokens=400,
        system="From this client context, extract the campaign promise DigiGrowth made: how many bookings, what "
               "they count (e.g. 'visits'), and the length in days if one is stated. Reply with JSON only: "
               '{"goal": int|null, "label": str|null, "length_days": int|null, "quote": "the sentence you used"}',
        messages=[{"role": "user", "content": text}])
    await ai_usage.record(resp, "setup_autopilot", ctx.id)
    m = re.search(r"\{.*\}", "".join(getattr(b, "text", "") for b in resp.content), re.S)
    return json.loads(m.group(0)) if m else None


async def h_campaign_goal(ctx: Ctx, ap: dict, conn):
    tried = ap["data"].get("goal_tried_at")
    if tried and _now() - datetime.fromisoformat(tried) < timedelta(hours=24):
        return "dylan", "No booking promise found in the client's context. Enter the goal on the Setup tab"
    ap["data"]["goal_tried_at"] = _iso()
    try:
        g = await _goal_from_context(ctx)
    except Exception as e:
        g = None
        _log(ap, "campaign_goal", f"Reading the goal failed: {e}")
    if not g or not g.get("goal"):
        return "dylan", "No booking promise found in the client's context. Enter the goal on the Setup tab"
    await _set_cfg(conn, ctx.id, campaign_booking_goal=int(g["goal"]),
                   campaign_goal_label=(g.get("label") or "bookings")[:40],
                   **({"campaign_length_days": int(g["length_days"])} if g.get("length_days") else {}))
    _log(ap, "campaign_goal", f"Set the goal to {g['goal']} {g.get('label') or 'bookings'}"
                              + (f" in {g['length_days']} days" if g.get("length_days") else ""))
    _note(ap, "campaign_goal", f"Campaign goal {g['goal']} {g.get('label') or 'bookings'}"
                               + (f" in {g['length_days']} days" if g.get("length_days") else ", ending at the ad budget")
                               + f", read from client-context.md: \"{(g.get('quote') or '')[:200]}\"")
    return "working", "Goal saved"


async def h_campaign(ctx: Ctx, ap: dict, conn):
    import meta_setup
    import setup_steps
    cid = (ctx.cfg.get("meta_campaign_id") or "").strip()
    if not cid:
        return "dylan", "Your part: build the campaign with build-campaign-plan. After you approve the ads it's " \
                        "uploaded paused and the autopilot takes it from there"
    try:
        summary = await meta_setup.campaign_summary(cid)
    except Exception as e:
        return "error", f"Can't read campaign {cid}: {e}"
    ap["data"]["campaign"] = summary
    form = ctx.cfg.get("meta_form_id")
    off_form = [a["name"] for a in summary["ads"] if a.get("form_id") and form and a["form_id"] != form]
    if off_form:
        _note(ap, "campaign", "These ads use a different Instant Form than the one the autopilot built: "
                              + ", ".join(off_form), "fix")
    ok, why = meta_setup.campaign_ready(summary)
    if not ok:
        return ("error" if "rejected" in why.lower() else "waiting"), why
    await setup_steps.set_tick(ctx.id, "campaign", True)
    _log(ap, "campaign", f"Campaign \"{summary['name']}\" uploaded and every ad approved by Meta")
    return "done", why


async def h_organic(ctx: Ctx, ap: dict, conn):
    import setup_steps
    n = await conn.fetchval("SELECT count(*) FROM organic_posts WHERE client_id = $1 AND status IN ('queued','posted')", ctx.id)
    if n:
        await setup_steps.set_tick(ctx.id, "organic", True)
        _log(ap, "organic", f"{n} organic posts scheduled")
        return "done", f"{n} posts scheduled"
    return "dylan", "Queued at the end of build-campaign-plan from the approved creatives"


async def h_test(ctx: Ctx, ap: dict, conn):
    import setup_automation
    if not (ctx.done("autobuild") and ctx.done("booking")):
        return "working", "Runs once the agent and booking are ready"
    test = _decode(ctx.cfg.get("setup_test"), {})
    t = ap["data"].get("test") or {}
    if t.get("failed_at"):
        # Never re-run on its own (it texts your test number): Retry test on the Setup tab.
        return "error", f"Test failed ({len((t.get('texts') or []))} text(s) arrived). Fix, then Retry test"
    if not t.get("ran_at"):
        if test.get("ran_at") and not test.get("cleaned_at"):
            await setup_automation.cleanup_test(ctx.id)
        t["alert_was"] = bool(ctx.client.get("booking_notification_enabled"))
        await conn.execute("UPDATE clients SET booking_notification_enabled = false WHERE id = $1", ctx.id)
        res = await setup_automation.run_test(ctx.id)
        t.update(ran_at=res["ran_at"], steps=res["steps"], payment=res.get("payment"))
        ap["data"]["test"] = t
        _log(ap, "test", "Ran the end-to-end test on your test number: " + " / ".join(res["steps"]))
        return "working", "Test running (opener text + booking confirmation to your test number)"
    ran = datetime.fromisoformat(t["ran_at"])
    if _now() - ran < TEST_WAIT:
        return "working", "Waiting a few minutes for the test texts"
    msgs = await conn.fetch(
        "SELECT body, stage, created_at FROM client_sms_messages WHERE client_id = $1 AND direction = 'outbound' "
        "AND right(regexp_replace(to_number, '\\D', '', 'g'), 10) = $2 AND created_at >= $3 ORDER BY created_at",
        ctx.id, setup_automation.TEST_PHONE[-10:], ran)
    t["texts"] = [{"body": m["body"], "stage": m["stage"], "at": m["created_at"].isoformat()} for m in msgs]
    booked = any("Booked" in s for s in t.get("steps", []))
    pay = t.get("payment")  # paid visit: the pay-link check (setup_automation._test_pay_link)
    texts_ok = bool(msgs) and (not booked or len(msgs) >= 2)
    t["passed"] = texts_ok and (not pay or bool(pay.get("ok")))
    await setup_automation.cleanup_test(ctx.id)
    await conn.execute("UPDATE clients SET booking_notification_enabled = $2 WHERE id = $1", ctx.id, t.get("alert_was", True))
    ap["data"]["test"] = t
    _log(ap, "test", f"Test {'passed' if t['passed'] else 'FAILED'}: {len(msgs)} text(s) reached the test number"
                     + (f"; pay link {'OK' if pay.get('ok') else 'FAILED'}" if pay else "") + "; cleaned up")
    if not t["passed"]:
        if not texts_ok:
            _note(ap, "test", "The end-to-end test didn't get the expected texts to your test number. See the test "
                              "section. Re-run it from the Setup tab once fixed.", "fix")
        if pay and not pay.get("ok"):
            _note(ap, "test", f"Paid booking test: {pay.get('detail')}. Patients couldn't pay for the visit. "
                              "Fix it, then Retry test.", "fix")
        ap["data"]["test"] = {**t, "failed_at": _iso()}
        return "error", (f"Only {len(msgs)} text(s) arrived" if not texts_ok else f"Pay link: {pay.get('detail')}")
    return "done", "Tested and cleaned up"


async def h_reactivation(ctx: Ctx, ap: dict, conn):
    if (ctx.client.get("service_package") or "growth") == "growth":
        return "approval", "Starts itself at the first ad dollar (check-ins) and at the cap (last call)"
    if not ctx.done("lists"):
        return "client", "Foundations: starts once their lists are imported"
    return "approval", "Foundations: starts at Approve launch"


async def h_review(ctx: Ctx, ap: dict, conn):
    if not ctx.done("autobuild"):
        return "working", "Runs once Auto-Setup is done"
    if not ap["data"].get("ai_review"):
        try:
            r = await ai_review(ctx, conn)
        except Exception as e:
            return "error", f"AI review failed: {e}"
        _log(ap, "review", f"AI reviewed the funnel, agent and messages: {len(r.get('findings', []))} finding(s)")
        fixed: list[str] = []
        # Fix what can be fixed safely, then review again: Dylan only sees what's left (Dylan, 2026-12-03).
        fixes = [f for f in r.get("findings", []) if f.get("severity") == "fix"]
        if fixes and not ap["data"].get("autofix_at") and not ctx.cfg.get("launch_approved_at"):
            ap["data"]["autofix_at"] = _iso()
            try:
                res = await autofix(ctx, conn, fixes)
            except Exception as e:
                res = None
                _log(ap, "review", f"Auto-fix failed, leaving the findings for you: {e}")
            if res and res["applied"]:
                ap["data"]["autofix"] = {"at": _iso(), "applied": res["applied"], "before": res["before"],
                                         "not_fixed": res["not_fixed"]}
                fixed = res["fixed"]
                _log(ap, "review", f"Fixed {len(res['applied'])} thing(s) automatically: " + "; ".join(res["applied"])[:900])
                await ctx.load(conn)
                try:
                    r = await ai_review(ctx, conn)
                    _log(ap, "review", f"Re-reviewed after the fixes: {len(r.get('findings', []))} finding(s) left")
                except Exception as e:
                    _log(ap, "review", f"Re-review failed ({e}); showing the first review")
        ap["data"]["ai_review"] = r
        _clear_notes(ap, "review")
        for line in fixed:
            _note(ap, "review", line, "info")
        for f in r.get("findings", []):
            _note(ap, "review", f"{f.get('area')}: {f.get('text')}", "fix" if f.get("severity") == "fix" else "judgment")
    return "approval", "Reviewed by AI; you sign off at Approve launch"


async def h_golive(ctx: Ctx, ap: dict, conn):
    return "approval", "Publishes when you approve launch and Meta has approved the ads"


HANDLERS = {
    "autobuild": h_autobuild, "a2p": h_a2p, "meta_access": h_meta_access, "calendar": h_calendar,
    "booking": h_booking, "reviews": h_reviews, "dns": h_dns, "booking_domain": h_booking_domain,
    "lists": h_lists, "lead_form": h_lead_form, "pixel": h_pixel, "voice": h_voice, "social": h_social,
    "organic_access": h_organic_access, "ad_cap": h_ad_cap, "campaign_goal": h_campaign_goal,
    "campaign": h_campaign, "organic": h_organic, "test": h_test, "reactivation": h_reactivation,
    "review": h_review, "golive": h_golive,
}
# Run order: access first (everything else hangs off it), the test after the
# things it tests, the review last so it sees the final build.
ORDER = ["autobuild", "a2p", "meta_access", "calendar", "booking", "dns", "booking_domain", "lead_form", "pixel",
         "social", "organic_access", "voice", "ad_cap", "campaign_goal", "reviews", "lists", "campaign", "organic",
         "test", "reactivation", "golive", "review"]


# ---------------------------------------------------------------- AI review

_REVIEW_SYSTEM = """You review what DigiGrowth's Auto-Setup built for a physical therapy clinic before its patient
ads launch: the funnel page text, the AI text agent's context and rules, every automated text message, and the
booking setup. Check them against the client's own context (their offer, how they work, what they don't do).

Flag only real problems a patient or the clinic would notice:
- facts that contradict the client context (price, offer name, location, hours, insurance, services)
- promises the clinic didn't make, or "give us a call" when they don't take calls
- broken merge fields, placeholder text, wrong clinic/owner name, another clinic's details
- SMS bodies with em dashes, curly quotes or emoji (they double the SMS cost)
- the booking visit length/price/name not matching the offer (paid visits are called "New Patient Visit")
- anything explaining HOW the service works (ads, AI, funnels) to patients

Reply with JSON only:
{"summary": "one sentence verdict", "findings": [{"severity": "fix"|"judgment", "area": "Funnel"|"Text agent"|"Messages"|"Booking", "text": "what is wrong and the exact fix"}]}
Use "fix" for something that is wrong, "judgment" for a choice Dylan should confirm. No findings is a fine answer."""


async def ai_review(ctx: Ctx, conn) -> dict:
    import anthropic
    import ai_usage
    folder = client_folder(ctx.name)
    context = (folder / "client-context.md").read_text(encoding="utf-8")[:15000] \
        if folder and (folder / "client-context.md").is_file() else "(no client-context.md on file)"
    lp = await conn.fetchval("SELECT html FROM landing_pages WHERE client_id = $1 ORDER BY created_at DESC LIMIT 1", ctx.id)
    funnel = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", lp or "")))[:12000]
    seq = await conn.fetch("SELECT * FROM client_sequence_steps WHERE client_id = $1 ORDER BY 1", ctx.id)
    messages = [{k: v for k, v in dict(r).items() if k in ("sequence_key", "step_order", "label", "channel", "body")}
                for r in seq]
    ev = await conn.fetch("SELECT name, price_cents, anchor_price_cents, duration_min, description, location_text "
                          "FROM booking_event_types WHERE client_id = $1 AND active", ctx.id)
    hours = await conn.fetch("SELECT weekday, start_time, end_time FROM booking_hours WHERE client_id = $1 "
                             "ORDER BY weekday, start_time", ctx.id)
    payload = {
        "client_context": context,
        "funnel_text": funnel,
        "text_agent_context": (ctx.cfg.get("response_ai_context") or "")[:12000],
        "text_agent_rules": ctx.cfg.get("response_ai_rules") or ctx.cfg.get("response_ai_instructions"),
        "messages": messages,
        "booking": {"visit_types": [dict(e) for e in ev],
                    "hours (weekday 0 = Monday)": [dict(h) for h in hours],
                    "page": {k: (ctx.bs or {}).get(k) for k in ("provider_name", "provider_title", "what_to_expect",
                                                                 "contact_phone", "contact_email")}},
    }
    api = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resp = await asyncio.to_thread(
        api.messages.create, model=os.environ.get("AUTOPILOT_REVIEW_MODEL", "claude-opus-5-5"), max_tokens=4000,
        system=_REVIEW_SYSTEM,
        messages=[{"role": "user", "content": json.dumps(payload, default=str)}])
    await ai_usage.record(resp, "setup_autopilot_review", ctx.id)
    m = re.search(r"\{.*\}", "".join(getattr(b, "text", "") for b in resp.content), re.S)
    out = json.loads(m.group(0)) if m else {"summary": "No verdict", "findings": []}
    out["at"] = _iso()
    return out


# ---------------------------------------------------------------- auto-fix

_FIX_SYSTEM = """You fix problems an AI review found in what DigiGrowth's Auto-Setup built for a physical therapy
clinic, before its ads launch. You get numbered findings, the current content, and the only sources of facts: the
client context and the clinic's own onboarding answers.

Fix every finding you safely can, changing only what that finding is about. Hard rules:
- Every fact you write must come from the sources. Never invent a price, address, hours, policy, name or claim. If a
  fix needs a fact the sources don't have, don't fix it: put it in not_fixed and say what's missing.
- Messages are SMS: plain text, no em or en dashes, no curly quotes, no emoji. Keep every merge field ({first_name},
  {business}, {date}, {time}, {link}, ...) exactly as that message has it; add none, drop none. Same voice, same
  job, short.
- Never state the visit length in patient-facing copy. Paid visits are called "New Patient Visit".
- Never explain to patients how the service works (ads, AI, funnels).
- Text agent context / rules: return the full new text only when it needs changing, keeping everything that isn't
  wrong. Otherwise null.
- Funnel: small exact text edits only. Each "find" is a short phrase copied character for character from
  funnel_text and appearing once; "replace" is the new phrase. If the page is wrong throughout (wrong business,
  wrong offer everywhere), don't patch it: not_fixed with "the landing page needs a rebuild".
- Booking: you may change a visit type's name, description and location_text, and the page's what_to_expect.
- Ignore findings you weren't given ("judgment" calls are the owner's).

Reply with JSON only:
{"messages": [{"id": 0, "body": "..."}],
 "text_agent": {"context": null, "rules": null},
 "booking": {"event_types": [{"id": 0, "name": "...", "description": "...", "location_text": "..."}], "what_to_expect": null},
 "funnel": [{"find": "...", "replace": "..."}],
 "fixed": [{"finding": 1, "change": "one short line: what you changed"}],
 "not_fixed": [{"finding": 2, "why": "..."}]}
Leave out any key you don't change."""

_MERGE = re.compile(r"\{[a-z_]+\}")
_NOT_GSM = re.compile(r"[^\x0a\x0d\x20-\x7e£¥èéùìòÇØøÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ¡ÄÖÑÜ§¿äöñüà€]")


def _sms_plain(text: str) -> str:
    text = re.sub(r"\s*[—–]\s*", ", ", text or "")
    return text.translate(str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})).strip()


def _html_variants(s: str) -> list[str]:
    import html as _h
    e = _h.escape(s, quote=False)
    return list(dict.fromkeys([s, e, e.replace("'", "&#x27;"), e.replace("'", "&#39;"), e.replace("'", "&rsquo;")]))


async def autofix(ctx: Ctx, conn, findings: list[dict]) -> dict:
    """One Claude pass that fixes the review's "fix" findings it safely can,
    applied with guards. Returns {applied, fixed (note lines), not_fixed, before}."""
    import anthropic
    import ai_usage
    import html as _h
    folder = client_folder(ctx.name)
    context = (folder / "client-context.md").read_text(encoding="utf-8")[:15000] \
        if folder and (folder / "client-context.md").is_file() else "(no client-context.md on file)"
    intake = {r["section"]: _decode(r["answers"], {}) for r in await conn.fetch(
        "SELECT section, answers FROM client_onboarding_responses WHERE client_id = $1", ctx.id)}
    lp = await conn.fetchrow("SELECT slug, html FROM landing_pages WHERE client_id = $1 ORDER BY created_at DESC LIMIT 1", ctx.id)
    page_html = (lp["html"] if lp else "") or ""
    funnel_text = re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", re.sub(
        r"(?is)<(script|style)[^>]*>.*?</\1>", " ", page_html))))[:12000]
    seq = {r["id"]: dict(r) for r in await conn.fetch(
        "SELECT id, sequence_key, label, channel, body FROM client_sequence_steps WHERE client_id = $1", ctx.id)}
    evs = {r["id"]: dict(r) for r in await conn.fetch(
        "SELECT id, name, description, location_text, location_type, price_cents FROM booking_event_types "
        "WHERE client_id = $1 AND active", ctx.id)}
    rules_col = "response_ai_rules" if "response_ai_rules" in ctx.cfg else None
    payload = {
        "findings": [{"n": i + 1, "area": f.get("area"), "text": f.get("text")} for i, f in enumerate(findings)],
        "sources": {"client_context": context, "onboarding_answers": intake},
        "current": {
            "funnel_text": funnel_text,
            "text_agent_context": ctx.cfg.get("response_ai_context") or "",
            "text_agent_rules": ctx.cfg.get(rules_col) if rules_col else None,
            "messages": [{"id": k, "sequence": v["sequence_key"], "label": v["label"], "channel": v["channel"],
                          "body": v["body"]} for k, v in seq.items()],
            "booking": {"event_types": list(evs.values()), "what_to_expect": (ctx.bs or {}).get("what_to_expect")},
        },
    }
    api = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resp = await asyncio.to_thread(
        api.messages.create, model=os.environ.get("AUTOPILOT_REVIEW_MODEL", "claude-opus-5-5"), max_tokens=16000,
        system=_FIX_SYSTEM, messages=[{"role": "user", "content": json.dumps(payload, default=str)}])
    await ai_usage.record(resp, "setup_autopilot_autofix", ctx.id)
    m = re.search(r"\{.*\}", "".join(getattr(b, "text", "") for b in resp.content), re.S)
    plan = json.loads(m.group(0)) if m else {}

    applied: list[str] = []
    before: dict = {"messages": {}, "event_types": {}}
    # Messages: same merge fields, SMS-safe characters, or the original stays.
    for item in plan.get("messages") or []:
        orig = seq.get(item.get("id"))
        body = item.get("body") or ""
        if orig and orig["channel"] == "sms":
            body = _sms_plain(body)
        if not orig or not body.strip() or body == orig["body"]:
            continue
        if set(_MERGE.findall(body)) != set(_MERGE.findall(orig["body"])):
            continue
        if orig["channel"] == "sms" and _NOT_GSM.search(body):
            continue
        await conn.execute("UPDATE client_sequence_steps SET body = $1 WHERE id = $2 AND client_id = $3",
                           body, orig["id"], ctx.id)
        before["messages"][orig["id"]] = orig["body"]
        applied.append(f"rewrote the \"{orig['label']}\" text")
    # Text agent.
    ta = plan.get("text_agent") or {}
    if isinstance(ta.get("context"), str) and ta["context"].strip() and ta["context"] != ctx.cfg.get("response_ai_context"):
        before["text_agent_context"] = ctx.cfg.get("response_ai_context")
        await _set_cfg(conn, ctx.id, response_ai_context=ta["context"].strip()[:20000])
        applied.append("updated what the text agent knows")
    if rules_col and isinstance(ta.get("rules"), str) and ta["rules"].strip() and ta["rules"] != ctx.cfg.get(rules_col):
        before["text_agent_rules"] = ctx.cfg.get(rules_col)
        await _set_cfg(conn, ctx.id, **{rules_col: ta["rules"].strip()[:8000]})
        applied.append("updated the text agent's rules")
    # Booking.
    bk = plan.get("booking") or {}
    for e in bk.get("event_types") or []:
        orig = evs.get(e.get("id"))
        if not orig:
            continue
        changes = {k: str(e[k]).strip() for k in ("name", "description", "location_text")
                   if isinstance(e.get(k), str) and e[k].strip() and e[k].strip() != (orig.get(k) or "")}
        if changes:
            sets = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(changes))
            await conn.execute(f"UPDATE booking_event_types SET {sets} WHERE id = $1", orig["id"], *changes.values())
            before["event_types"][orig["id"]] = {k: orig.get(k) for k in changes}
            applied.append(f"changed the visit's {', '.join(k.replace('_text', '') for k in changes)}")
    wte = bk.get("what_to_expect")
    if isinstance(wte, str) and wte.strip() and wte.strip() != ((ctx.bs or {}).get("what_to_expect") or ""):
        before["what_to_expect"] = (ctx.bs or {}).get("what_to_expect")
        await conn.execute("UPDATE booking_settings SET what_to_expect = $2 WHERE client_id = $1", ctx.id, wte.strip())
        applied.append("rewrote the booking page's \"what to expect\"")
    # Funnel: exact, unique, text-only swaps.
    if lp and plan.get("funnel"):
        new_html, swaps = page_html, []
        for ed in plan["funnel"][:20]:
            find, rep = (ed.get("find") or "").strip(), (ed.get("replace") or "").strip()
            if not find or not rep or len(find) > 400 or "<" in find + rep or ">" in find + rep:
                continue
            for v in _html_variants(find):
                if new_html.count(v) == 1:
                    new_html = new_html.replace(v, _h.escape(rep, quote=False) if v != find else rep)
                    swaps.append({"find": find, "replace": rep})
                    break
        if swaps:
            await conn.execute("UPDATE landing_pages SET html = $2 WHERE slug = $1", lp["slug"], new_html)
            before["funnel"] = {"slug": lp["slug"], "swaps": swaps}
            applied.append(f"made {len(swaps)} text edit(s) on the landing page")

    fixed_lines = []
    if applied:
        for fx in plan.get("fixed") or []:
            n = fx.get("finding")
            if isinstance(n, int) and 1 <= n <= len(findings) and fx.get("change"):
                fixed_lines.append(f"{findings[n - 1].get('area')}: Fixed automatically: {fx['change']}")
    not_fixed = [{"finding": findings[x["finding"] - 1].get("text") if isinstance(x.get("finding"), int)
                  and 1 <= x["finding"] <= len(findings) else None, "why": x.get("why")} for x in plan.get("not_fixed") or []]
    return {"applied": applied, "fixed": fixed_lines, "not_fixed": not_fixed, "before": before}


# ---------------------------------------------------------------- run

def kick(client_id: int, delay: int = 1) -> None:
    """Run the autopilot for one client soon, on the app's event loop."""
    import scheduler_registry
    sched = scheduler_registry.get_scheduler()
    if sched is None:
        return
    sched.add_job(run, "date", run_date=_now() + timedelta(seconds=delay), args=[client_id],
                  id=f"autopilot-{client_id}", replace_existing=True, max_instances=1)


_locks: dict[int, asyncio.Lock] = {}


async def run(client_id: int) -> dict:
    lock = _locks.setdefault(client_id, asyncio.Lock())
    if lock.locked():
        return {}
    async with lock:
        import ai_usage
        with ai_usage.client(client_id):
            return await _run(client_id)


async def _run(client_id: int) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        ap = await _load_ap(conn, client_id)
        ctx = Ctx(client_id)
        await ctx.load(conn)
        await _refresh_meta(ctx, ap)
        for step in ORDER:
            if not ctx.shown(step):
                continue
            if ctx.done(step):
                proof = ctx.steps[step].get("proof") or "Done"
                prev = ap["steps"].get(step, {})
                if prev.get("state") != "done":
                    ap["steps"][step] = {"state": "done", "detail": proof, "at": _iso()}
                continue
            try:
                state, detail = await HANDLERS[step](ctx, ap, conn)
            except Exception as e:
                state, detail = "error", f"{type(e).__name__}: {str(e)[:300]}"
                print(f"[autopilot] client {client_id} step {step} failed: {detail}", flush=True)
            ap["steps"][step] = {"state": state, "detail": detail, "at": _iso()}
            # Anything this step changed (IDs saved, booking on...) feeds the next ones.
            await ctx.load(conn)
        ap["last_run_at"] = _iso()
        await _after_run(conn, ctx, ap)
        await _save_ap(conn, client_id, ap)
    import guide_autocheck
    await guide_autocheck.sync_launch_checklist(client_id)
    return ap


async def _refresh_meta(ctx: Ctx, ap: dict) -> None:
    """Keep the Page / ad account checks fresh (other steps and the launch
    review read them), also for clients whose IDs were saved by hand."""
    import meta_setup
    page_id = (ctx.cfg.get("meta_page_id") or "").strip()
    account = (ctx.cfg.get("meta_ad_account_id") or "").strip()
    if not page_id and not account:
        return
    last = ap["data"].get("meta_checked_at")
    if last and _now() - datetime.fromisoformat(last) < timedelta(hours=3) and (ap["data"].get("meta_page") or {}).get("ok"):
        return
    try:
        if not ap["data"].get("meta_assign") or any(str(v).startswith("error") for v in ap["data"]["meta_assign"].values()):
            ap["data"]["meta_assign"] = await meta_setup.assign_assets(page_id or None, account or None)
        if page_id:
            ap["data"]["meta_page"] = await meta_setup.page_check(page_id)
        if account:
            ap["data"]["meta_ad_account"] = await meta_setup.ad_account_check(account)
        ap["data"]["meta_checked_at"] = _iso()
    except Exception as e:
        print(f"[autopilot] client {ctx.id}: meta refresh failed: {e}", flush=True)


async def retry(client_id: int, what: str) -> dict:
    """Retry one thing: a browser job kind, 'test', 'review' or 'campaign_goal'."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        ap = await _load_ap(conn, client_id)
        if what == "test":
            ap["data"].pop("test", None)
        elif what == "review":
            ap["data"].pop("ai_review", None)
            ap["data"].pop("autofix_at", None)  # a re-review gets one more auto-fix round
        elif what == "campaign_goal":
            ap["data"].pop("goal_tried_at", None)
        elif what == "meta":
            ap["data"].pop("meta_checked_at", None)
            ap["data"].pop("meta_assign", None)
        else:
            await _save_ap(conn, client_id, ap)
            await retry_browser_job(client_id, what)
            kick(client_id, delay=2)
            return {"ok": True}
        _clear_notes(ap, what)
        await _save_ap(conn, client_id, ap)
    kick(client_id, delay=2)
    return {"ok": True}


def blockers(ap: dict, ctx_steps: dict) -> list[dict]:
    """Blocking steps not yet done or waiting only on Approve launch."""
    out = []
    for sid in ORDER:
        if sid in BLOCKING and sid in ctx_steps and not ctx_steps[sid]["done"]:
            st = ap["steps"].get(sid, {})
            if st.get("state") != "approval":
                out.append({"id": sid, "title": ctx_steps[sid]["title"], **st})
    return out


async def _after_run(conn, ctx: Ctx, ap: dict) -> None:
    import meta_setup
    # Make sure there's a review page to open.
    if not ctx.cfg.get("launch_review_slug"):
        slug = f"{_slugify(ctx.name)}-{secrets.token_urlsafe(12).lower().replace('_', '').replace('-', '')[:16]}"
        await _set_cfg(conn, ctx.id, launch_review_slug=slug)
        ctx.cfg["launch_review_slug"] = slug
    await _queue_form_shots(conn, ctx, ap)
    left = blockers(ap, ctx.steps)
    ready = not left
    if ready and not ap.get("ready_at") and not ctx.cfg.get("launch_approved_at"):
        ap["ready_at"] = _iso()
        await _todo_once(conn, f"Launch review ready: {ctx.name}",
                         f"Everything for {ctx.name} is set up and tested. Read the launch review, then click "
                         f"Approve launch at the bottom:\n{review_url(ctx.cfg['launch_review_slug'])}")
    if not ready:
        ap.pop("ready_at", None)
    # After approval: publish once Meta has approved the ads.
    if ctx.cfg.get("launch_approved_at") and ap.get("publish_pending"):
        cid = ctx.cfg.get("meta_campaign_id")
        try:
            summary = await meta_setup.campaign_summary(cid)
            ok, why = meta_setup.campaign_ready(summary)
            if ok:
                await _publish(conn, ctx, ap)
            else:
                ap["publish_wait"] = why
        except Exception as e:
            ap["publish_wait"] = f"Can't read the campaign: {e}"


async def _queue_form_shots(conn, ctx: Ctx, ap: dict) -> None:
    """Real screenshots of the Instant Form for the launch review (Dylan,
    2026-12-03: "give actual photos of what it'll look like"). Meta has no API
    that renders a form, so the PC browser opens Meta's own form preview and
    uploads each screen to /setup-shots/<token> (routers/launch_review.py).
    One job per form: a rebuilt form gets a new one. Never blocks launch."""
    form_id, page_id = ctx.cfg.get("meta_form_id"), ctx.cfg.get("meta_page_id")
    if not form_id or not page_id:
        return
    last = await conn.fetchrow("SELECT status, payload FROM setup_browser_jobs WHERE client_id = $1 "
                               "AND kind = 'form_screenshots' ORDER BY id DESC LIMIT 1", ctx.id)
    if last and _decode(last["payload"], {}).get("form_id") == form_id and last["status"] != "failed":
        return
    if last and last["status"] == "failed" and _decode(last["payload"], {}).get("form_id") == form_id:
        return  # Retry from the Setup tab if it failed; don't loop.
    token = secrets.token_urlsafe(18)
    base = (os.environ.get("DASHBOARD_URL") or "https://os.digigrowthllc.com").rstrip("/")
    await conn.execute(
        "INSERT INTO setup_browser_jobs (client_id, kind, payload) VALUES ($1, 'form_screenshots', $2::jsonb)",
        ctx.id, json.dumps({"form_id": form_id, "page_id": page_id,
                            "page_name": (ap["data"].get("meta_page") or {}).get("name") or "", "token": token,
                            "upload_url": f"{base}/setup-shots/{token}"}))


def review_url(slug: str) -> str:
    base = (os.environ.get("DASHBOARD_URL") or "https://os.digigrowthllc.com").rstrip("/")
    return f"{base}/launch-review/{slug}"


# ---------------------------------------------------------------- start / approve

async def start(client_id: int) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        ap = await _load_ap(conn, client_id)
        ap.setdefault("started_at", _iso())
        await conn.execute("UPDATE client_marketing_config SET autopilot_on = true WHERE client_id = $1", client_id)
        _log(ap, "autopilot", "Service delivery autopilot started")
        await _save_ap(conn, client_id, ap)
    return await run(client_id)


async def stop(client_id: int) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE client_marketing_config SET autopilot_on = false WHERE client_id = $1", client_id)


async def run_all() -> None:
    """Every 15 min: every client with autopilot on that isn't fully live."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        ids = [r["client_id"] for r in await conn.fetch(
            "SELECT cmc.client_id FROM client_marketing_config cmc JOIN clients c ON c.id = cmc.client_id "
            "WHERE cmc.autopilot_on AND c.status <> 'archived'")]
    for cid in ids:
        try:
            await run(cid)
        except Exception as e:
            print(f"[autopilot] client {cid} run failed: {e}", flush=True)


GO_LIVE_EMAIL = """Hi {first},

Your campaign is live as of today.

What's running now:
{items}

New leads get a text from your clinic's number within minutes{call_line}. Bookings land straight on your calendar, and you can see every lead, conversation and booking in your portal:
{portal}

I'll send you a short report every Monday. If anything looks off, just reply to this email.

Dylan
DigiGrowth"""


async def go_live_email(conn, ctx: Ctx) -> dict:
    services = set(ctx.status.get("services") or [])
    items = ["- Your Facebook and Instagram ads"]
    items.append("- Your AI assistant texting every new lead and booking them in")
    if ctx.shown("voice"):
        items.append("- Your AI assistant calling new leads who asked for a call")
    if ctx.shown("social"):
        items.append("- Your AI assistant answering Facebook and Instagram messages")
    if ctx.shown("reactivation"):
        items.append("- Check-in texts to your past patients and old inquiries")
    if ctx.shown("organic"):
        items.append("- Posts on your Facebook and Instagram every few days")
    import portal_links
    try:
        portal = await portal_links.link_for_client(conn, ctx.id)
    except Exception:
        portal = "your portal"
    first = (ctx.client.get("contact_name") or "").split(" ")[0] or "there"
    body = GO_LIVE_EMAIL.format(first=first, items="\n".join(items), portal=portal,
                                call_line=" (and a call, for those who asked for one)" if ctx.shown("voice") else "")
    return {"to": ctx.client.get("email"), "subject": f"{ctx.name}: your campaign is live", "body": body,
            "services": sorted(services)}


async def _publish(conn, ctx: Ctx, ap: dict) -> None:
    import integrations
    import meta_setup
    cid = ctx.cfg["meta_campaign_id"]
    res = await meta_setup.publish_campaign(cid)
    _log(ap, "golive", f"Published the campaign ({res['ads']} ads in {res['adsets']} ad sets)")
    if ctx.shown("voice"):
        await conn.execute("UPDATE client_marketing_config SET voice_consent_meta_since = now() WHERE client_id = $1",
                           ctx.id)
        _log(ap, "golive", "Stamped the Instant Form's AI-call consent as live (voice agent may call new Meta leads)")
    await conn.execute("UPDATE ad_spend_caps SET start_date = $2, enabled = true WHERE client_id = $1",
                       ctx.id, datetime.now(ET).date())
    mail = await go_live_email(conn, ctx)
    if mail["to"]:
        await asyncio.to_thread(integrations.gmail_send, mail["to"], mail["subject"], mail["body"], False, True)
        _log(ap, "golive", f"Emailed {mail['to']} that the campaign is live")
    ap["publish_pending"] = False
    ap["published_at"] = _iso()
    ap.pop("publish_wait", None)


async def approve(client_id: int, notes: str | None = None, force: bool = False) -> dict:
    """Dylan's Approve launch: switch everything on, publish (now, or as soon
    as Meta approves the ads)."""
    import setup_steps
    pool = await get_pool()
    async with pool.acquire() as conn:
        ap = await _load_ap(conn, client_id)
        ctx = Ctx(client_id)
        await ctx.load(conn)
        left = blockers(ap, ctx.steps)
        # The campaign may still be in Meta review: approving queues the publish.
        hard = [b for b in left if b["id"] != "campaign" or not ctx.cfg.get("meta_campaign_id")]
        if hard and not force:
            raise ValueError("Not ready: " + "; ".join(f"{b['title']} ({b.get('detail') or b.get('state')})" for b in hard))
        await setup_steps.set_tick(client_id, "review", True)
        await conn.execute("UPDATE client_marketing_config SET launch_approved_at = now() WHERE client_id = $1", client_id)
        _log(ap, "approve", "Launch approved" + (f": {notes}" if notes else ""))
        if ctx.shown("voice"):
            await conn.execute("UPDATE client_marketing_config SET voice_agent_enabled = true WHERE client_id = $1", client_id)
            _log(ap, "voice", "Voice agent switched on")
        if ctx.shown("social") and ctx.cfg.get("dm_connected_at") and not ctx.cfg.get("dm_connect_error"):
            await conn.execute("UPDATE client_marketing_config SET dm_agent_enabled = true WHERE client_id = $1", client_id)
            _log(ap, "social", "DM agent switched on")
        if ctx.shown("reactivation") and (ctx.client.get("service_package") or "growth") == "foundations" and ctx.done("lists"):
            import client_reactivation
            camp = await conn.fetchval("SELECT id FROM reactivation_campaigns WHERE client_id = $1 AND started_at IS NULL "
                                       "ORDER BY id LIMIT 1", client_id)
            if not camp:
                camp = await client_reactivation._create_campaign(conn, client_id, "checkin", "Check-in", "launch_approved")
            added = await client_reactivation.start_campaign(camp)
            _log(ap, "reactivation", f"Started database reactivation ({added} contacts)")
        if ctx.cfg.get("meta_campaign_id"):
            ap["publish_pending"] = True
        await _save_ap(conn, client_id, ap)
    kick(client_id, delay=2)
    return {"ok": True, "publish_pending": bool(ap.get("publish_pending"))}


async def request_changes(client_id: int, notes: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        name = await conn.fetchval("SELECT name FROM clients WHERE id = $1", client_id)
        ap = await _load_ap(conn, client_id)
        _log(ap, "approve", f"Changes requested: {notes}")
        ap.setdefault("change_requests", []).append({"at": _iso(), "notes": notes})
        await _save_ap(conn, client_id, ap)
        await conn.execute("INSERT INTO todos (text, description, due_date) VALUES ($1, $2, $3)",
                           f"{name}: launch review changes", notes, datetime.now(ET).date())


async def get_state(client_id: int) -> dict:
    import setup_steps
    pool = await get_pool()
    async with pool.acquire() as conn:
        ap = await _load_ap(conn, client_id)
        row = await conn.fetchrow(
            "SELECT autopilot_on, launch_review_slug, launch_approved_at, meta_campaign_id "
            "FROM client_marketing_config WHERE client_id = $1", client_id)
        jobs = await conn.fetch(
            "SELECT DISTINCT ON (kind) id, kind, status, error, created_at, finished_at FROM setup_browser_jobs "
            "WHERE client_id = $1 ORDER BY kind, id DESC", client_id)
    st = await setup_steps.status(client_id)
    steps = {s["id"]: s for s in st.get("steps", [])}
    return {
        "on": bool(row and row["autopilot_on"]),
        "started_at": ap.get("started_at"), "last_run_at": ap.get("last_run_at"), "ready_at": ap.get("ready_at"),
        "approved_at": row["launch_approved_at"].isoformat() if row and row["launch_approved_at"] else None,
        "publish_pending": ap.get("publish_pending"), "publish_wait": ap.get("publish_wait"),
        "published_at": ap.get("published_at"),
        "review_url": review_url(row["launch_review_slug"]) if row and row["launch_review_slug"] else None,
        "steps": ap.get("steps", {}), "notes": ap.get("notes", {}), "log": ap.get("log", [])[-40:],
        "blockers": blockers(ap, steps),
        "jobs": [{**dict(j), "created_at": j["created_at"].isoformat(),
                  "finished_at": j["finished_at"].isoformat() if j["finished_at"] else None} for j in jobs],
    }
