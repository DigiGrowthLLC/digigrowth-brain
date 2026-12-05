"""Email Handoff — 3-touch email sequence, fired once a contact's status is
set to "email-handoff". Mirrors dm_followup_sequence.py's touch-chaining
shape (24h / +48h / +4d) but as a single ONE-SHOT sequence rather than a
restart-on-new-silence-cycle loop — a contact only ever gets enrolled once,
since "email-handoff" is a terminal channel switch (either the automatic
3-day-no-SMS-reply trigger in email_followup_trigger.py, or a rep manually
flipping status for a gatekeeper-redirect case), not something that resets.

Entry point: enroll() is called from routers/crm.py's _fire_email_handoff,
which fires at every status-transition site that sets EMAIL_HANDOFF_STATUS
(PATCH /contacts/{id}, disposition, bulk set_status, create/import) — same
sites HANDOFF_STATUS/sms-handoff already uses. enroll() used to send
immediately (a single opener email); it now just stamps
email_handoff_state.enrolled_at = now() and starts the 24h clock, matching
dm_followup_sequence's cadence. This is an intentional behavior change from
"send instantly" for the manual gatekeeper-flip case too.

send_due_touches() is the APScheduler entrypoint (main.py, 5-min poll):
  - Touch 1 fires 24h after enrolled_at for the automatic 3-day trigger,
    or right away (send_immediately) for a manual enrollment — status or
    "Email Handoff" tag set by hand, or + Add Prospect. Still waits for the
    prospect's {loom} video and the 10-minute campaign spacing.
  - Touch 2 fires 48h after touch1_sent_at (not the anchor) — chaining off
    the previous touch's real send, same reasoning as dm_followup_sequence.py
    (a touch that's slightly late due to poll cadence doesn't compress the
    remaining schedule).
  - Touch 3 fires 4 days after touch2_sent_at.
  - Touches 2 and 3 only go to prospects registered as having watched the
    video Touch 1 emailed them (_played_video); everyone else stops after
    Touch 1 unless they watch later, which un-holds Touch 2. Ticking Email
    Engaged (positive reply) skips Touch 2 but still sends Touch 3 (see
    send_due_touches); ticking Interested stops both.
  - Reply detection is computed LIVE each poll from email_messages
    (direction='inbound' for this contact_id) rather than trusted from
    stage_replied alone — a rep manually clearing the checkbox must never
    fool this into sending to someone who genuinely replied. A reply at any
    point permanently stops all remaining touches (no restart — unlike
    DM Follow-Up, there's no "went quiet again" re-entry for this sequence).
    Out-of-office autoresponders (email_messages.is_auto_reply) don't count
    as a reply; a rep's manual Replied tick in the Inbox does stop sends.
  - Sends are spaced campaign-wide (one touch at a time, MIN_SEND_SPACING
    apart), capped per identity (DAILY_CAP_PER_IDENTITY per calendar day,
    Eastern, ramping up after activation), weekdays only, never before 8am
    Eastern (overflow queues to the next
    morning), and skip contacts who clicked the unsubscribe footer link.
  - Merge fields: {first_name}, {full_name}, {business} (alias {company}),
    {opener}, {link}, and {loom} (alias {loom_link}); single or double
    braces, any case. A touch with an unrecognised {token} is never sent.
  - Each filled touch gets a light per-prospect rewrite (~10%) right before
    delivery so no two emails are byte-identical — email_personalize.py,
    which falls back to the template text if the rewrite fails its checks.
    Also: {loom}
    (the prospect's personalized video, built by outreach_video.py when
    they enroll — a touch using {loom} waits until it's ready).

Sending routes through email_identities.pick_identity() — MX-detects
whether the lead's domain is Google- or Microsoft-hosted (cached on
contacts.email_provider) and sends from a matching, warmed-up
email_send_identities row. Touch 1 picks whichever identity is chosen that
poll and stamps it on email_handoff_state.identity_id; touches 2/3 reuse
that same identity for thread continuity rather than re-picking each time.
If zero active identities exist for the matched provider (including no
active identities anywhere), the touch is skipped and retried next poll —
see email_identities.pick_identity()'s docstring.

Each touch's subject/body is independently editable from Business Resources
-> Outreach Templates -> Email Handoff. Templates support {first_name} and
{link} ({link} resolves to integrations.CALENDLY_URL), same convention as
dm_followup_sequence.py.
"""
import os
import re
from datetime import datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

import email_identities
import email_personalize
import email_verify
import integrations
from db import get_pool
from merge_fields import first_name_from_owner

EMAIL_HANDOFF_STATUS = "email-handoff"

# (touch number, sent-at column, reference column to count the delay from —
# None means "enrolled_at"; otherwise the previous touch's own sent-at
# column) — see module docstring for why chaining off real sends matters.
_TOUCHES = [
    (1, "touch1_sent_at", None, timedelta(hours=24)),
    (2, "touch2_sent_at", "touch1_sent_at", timedelta(hours=48)),
    (3, "touch3_sent_at", "touch2_sent_at", timedelta(days=4)),
]

_TOUCH1_SUBJECT_DEFAULT = "Quick question, {business}"
_TOUCH1_BODY_DEFAULT = (
    "Hey {first_name}, tried reaching you by text but figured I'd follow up here too. "
    "I'm running a small case-study cohort right now, offering our services free to a "
    "few independent practices in exchange for a testimonial once we hit results. "
    "Worth a quick look? {link}"
)
_TOUCH2_SUBJECT_DEFAULT = "Following up, {business}"
_TOUCH2_BODY_DEFAULT = (
    "{first_name} — still happy to walk you through how this would work for your "
    "practice, no pressure either way. Here's my calendar if you want to grab 10 "
    "minutes: {link}"
)
_TOUCH3_SUBJECT_DEFAULT = "Last check-in, {business}"
_TOUCH3_BODY_DEFAULT = (
    "{first_name} — going to close this out unless I hear back. No hard feelings, "
    "just didn't want it to fall through the cracks: {link}"
)

# Deliverability throttle: the whole Email Handoff campaign sends at most one
# touch every MIN_SEND_SPACING (across all identities/prospects — Dylan's
# rule, 2026-09-24), and each identity at most DAILY_CAP_PER_IDENTITY per
# calendar day in SEND_TZ (raised from 20/rolling-24h on 2026-10-20). Nothing
# sends before SEND_DAY_START_HOUR, so whatever didn't fit under yesterday's
# cap is a queue that drains, oldest enrollment first, from 8am the next day.
# Lowered 25 -> 20 and weekday-only on 2026-10-29 (deliverability SOP,
# context/cold-email-deliverability.md: <=20/day per mailbox, no weekend
# sends). A newly activated identity also ramps up to the cap instead of
# jumping straight to it: RAMP_START on its first business day as 'active',
# +RAMP_STEP each business day after.
MIN_SEND_SPACING = timedelta(minutes=10)
DAILY_CAP_PER_IDENTITY = 20
RAMP_START = 8
RAMP_STEP = 2
SEND_TZ = ZoneInfo("America/New_York")
SEND_DAY_START_HOUR = 8


def is_send_day() -> bool:
    """Cold outreach goes out Mon-Fri only (Eastern)."""
    return datetime.now(SEND_TZ).weekday() < 5


def daily_cap(identity: dict) -> int:
    """Today's send cap for an identity: ramps from RAMP_START by RAMP_STEP
    per business day since it was activated, up to DAILY_CAP_PER_IDENTITY."""
    activated = identity.get("activated_at")
    if not activated:
        return RAMP_START
    start = activated.astimezone(SEND_TZ).date()
    today = datetime.now(SEND_TZ).date()
    business_days = sum(
        1 for n in range((today - start).days)
        if (start + timedelta(days=n + 1)).weekday() < 5
    )
    return min(DAILY_CAP_PER_IDENTITY, RAMP_START + RAMP_STEP * business_days)


# Auto-throttle (Dylan, 2026-12-05; mirrors Instantly's rule): a mailbox whose
# most recent send day (before today, ET) had >= THROTTLE_BOUNCE_PCT bounces
# sends THROTTLE_FACTOR of its normal cap today. It recovers by itself once a
# later send day comes in under the threshold. Needs THROTTLE_MIN_SENDS that
# day so a tiny day can't trip it. The slower bounce/health demotion in
# identity_warmup.run_health_check still applies on top.
THROTTLE_BOUNCE_PCT = 5.0  # raised from Instantly's 2%: at ~20 sends/day one bounce = 5%, 2% is noise
THROTTLE_MIN_BOUNCES = 2   # a single bounce never throttles; the 8% health-check demotion stays the hard stop
THROTTLE_FACTOR = 0.5
THROTTLE_MIN_SENDS = 8


async def effective_cap(conn, identity: dict) -> int:
    """daily_cap(), halved (min 1) when this identity's last send day bounced
    at THROTTLE_BOUNCE_PCT or more. Test sends are ignored."""
    cap = daily_cap(identity)
    row = await conn.fetchrow(
        """SELECT count(*) AS n, count(*) FILTER (WHERE bounced_at IS NOT NULL) AS bounced
           FROM email_messages
           WHERE direction = 'outbound' AND COALESCE(is_test, false) = false AND thread_id LIKE $1
             AND (sent_at AT TIME ZONE 'America/New_York')::date = (
                 SELECT max((sent_at AT TIME ZONE 'America/New_York')::date) FROM email_messages
                 WHERE direction = 'outbound' AND COALESCE(is_test, false) = false AND thread_id LIKE $1
                   AND (sent_at AT TIME ZONE 'America/New_York')::date < (now() AT TIME ZONE 'America/New_York')::date)""",
        f"identity-{identity['id']}-%",
    )
    if (row and row["n"] >= THROTTLE_MIN_SENDS and row["bounced"] >= THROTTLE_MIN_BOUNCES
            and 100.0 * row["bounced"] / row["n"] >= THROTTLE_BOUNCE_PCT):
        throttled = max(1, int(cap * THROTTLE_FACTOR))
        print(f"[email_handoff_sequence] auto-throttle: identity {identity['id']} bounced "
              f"{row['bounced']}/{row['n']} last send day -> cap {cap} -> {throttled}")
        return throttled
    return cap

# {loom} is the prospect's personalized outreach video (outreach_video.py,
# generated server-side at enrollment). A touch whose template uses {loom}
# waits for the video; after LOOM_MAX_ATTEMPTS failed generations it sends
# with the booking link in its place rather than stalling forever.
LOOM_MAX_ATTEMPTS = 3

# instance -> (subject default, body default). dialer.py's GET/PUT
# /dialer/email-handoff-template iterates this dict generically, so
# adding/renaming a touch here is the only backend change needed.
TEMPLATE_INSTANCES = {
    "touch1": (_TOUCH1_SUBJECT_DEFAULT, _TOUCH1_BODY_DEFAULT),
    "touch2": (_TOUCH2_SUBJECT_DEFAULT, _TOUCH2_BODY_DEFAULT),
    "touch3": (_TOUCH3_SUBJECT_DEFAULT, _TOUCH3_BODY_DEFAULT),
}

# dialer_settings key -> hardcoded fallback, shared by GET /dialer/email-handoff-template
# and the templated sends below.
TEMPLATE_DEFAULTS = {}
for _instance, (_subject, _body) in TEMPLATE_INSTANCES.items():
    TEMPLATE_DEFAULTS[f"email_handoff_{_instance}_subject"] = _subject
    TEMPLATE_DEFAULTS[f"email_handoff_{_instance}_body"] = _body


async def _get_templates() -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT key, value FROM dialer_settings WHERE key = ANY($1)",
            list(TEMPLATE_DEFAULTS.keys()),
        )
    values = {r["key"]: r["value"] for r in rows if r["value"]}
    return {key: values.get(key, default) for key, default in TEMPLATE_DEFAULTS.items()}


def full_name(contact: dict) -> str:
    """Prospect's full name for {full_name} — the contact's owner as stored
    (e.g. "Blake Overmiller"), falling back to the business name when no
    owner is on file (same fallback the cold-email swipe file's subject-line
    formulas use)."""
    return (contact.get("owner") or "").strip() or (contact.get("business") or "").strip() or "there"


# Merge tokens: {x} or {{x}}, any case, spaces/underscores ignored — so
# {Loom_link}, {{company}}, {First Name} all resolve. Alias -> canonical field.
_TOKEN_RE = re.compile(r"\{\{?\s*([A-Za-z][A-Za-z _]{0,30}?)\s*\}?\}")
_TOKEN_ALIASES = {
    "firstname": "first_name",
    "fullname": "full_name", "name": "full_name",
    "business": "business", "businessname": "business", "company": "business", "companyname": "business",
    "opener": "opener", "customopener": "opener",
    "loom": "loom", "loomlink": "loom", "video": "loom", "videolink": "loom",
    "link": "link", "bookinglink": "link", "calendly": "link", "calendlylink": "link",
}
# Unresolved-token guard: anything still brace-wrapped after filling means a
# typo'd/unsupported field — never send that to a prospect.
_LEFTOVER_RE = re.compile(r"\{[^{}\n]{1,40}\}")


def _canonical(token: str) -> str | None:
    return _TOKEN_ALIASES.get(re.sub(r"[\s_]", "", token).lower())


def uses_loom(text: str) -> bool:
    return any(_canonical(m.group(1)) == "loom" for m in _TOKEN_RE.finditer(text or ""))


def unknown_tokens(text: str) -> list[str]:
    """Brace tokens in a template that don't map to any supported field."""
    return sorted({m.group(0) for m in _TOKEN_RE.finditer(text or "") if not _canonical(m.group(1))})


def _fill(template: str, contact: dict) -> str:
    values = {
        "first_name": first_name_from_owner(contact.get("owner")),
        "full_name": full_name(contact),
        "business": (contact.get("business") or "").strip(),
        # Every current prospect has one; the fallback just keeps the
        # sentence readable if one ever doesn't.
        "opener": (contact.get("opener") or "").strip() or "what you've built there",
        "loom": contact.get("loom_url") or integrations.booking_link("email"),
        "link": integrations.booking_link("email"),
    }

    def sub(m):
        field = _canonical(m.group(1))
        return values[field] if field else m.group(0)

    return _TOKEN_RE.sub(sub, template)


def _loom_pending(row: dict) -> bool:
    """True while this prospect's video is still being generated (or queued)
    and hasn't exhausted its retries — the touch should wait for it."""
    if row.get("loom_url"):
        return False
    return (row.get("loom_attempts") or 0) < LOOM_MAX_ATTEMPTS


async def enroll(contact: dict, immediate: bool = False):
    """Called from routers/crm.py's _fire_email_handoff the moment a
    contact's status transitions to "email-handoff". Upserts the sequence
    state row and (re)stamps enrolled_at — a contact re-flipped to
    email-handoff after having been moved elsewhere restarts the 24h clock,
    same as re-checking DM Reached re-stamps dm_followup_enrolled_at."""
    contact_id = contact.get("id")
    if not contact_id:
        return
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO email_handoff_state (contact_id, enrolled_at, send_immediately, updated_at)
            VALUES ($1, now(), $2, now())
            ON CONFLICT (contact_id) DO UPDATE SET
                enrolled_at = now(), send_immediately = $2, stopped_at = NULL,
                touch1_sent_at = NULL, touch2_sent_at = NULL,
                touch3_sent_at = NULL, stage_replied = false, stage_replied_manual = false,
                stage_replied_at = NULL, updated_at = now()
            """,
            contact_id, immediate,
        )


async def _has_replied(conn, contact_id: str, since: datetime | None = None) -> bool:
    """Out-of-office/autoresponder messages don't count — see
    email_identities._is_auto_reply. `since` = only replies after then."""
    return bool(await conn.fetchval(
        "SELECT 1 FROM email_messages WHERE contact_id = $1 AND direction = 'inbound' "
        "AND NOT is_auto_reply AND ($2::timestamptz IS NULL OR sent_at > $2) LIMIT 1",
        contact_id, since,
    ))


async def _played_video(conn, row: dict) -> bool:
    """Touch 2/3 qualifier (Dylan, 2026-10-20): only prospects registered as
    having watched the video Touch 1 emailed them get follow-ups. A bare
    page load ('view') doesn't count, since email link scanners and
    previews fire those without a human ever watching; the in-page 'play'
    beacon needs a real click and already skips excluded (Dylan's own) IPs.
    Matched on that video's slug and only after Touch 1 went out, so a
    "-test" preview or a play before the send never qualifies anyone. Same
    rule as Email analytics' video play rate (analytics.py::_email_metrics)."""
    slug = (row.get("loom_url") or "").rstrip("/").rsplit("/", 1)[-1]
    if not slug or not row.get("touch1_sent_at"):
        return False
    return bool(await conn.fetchval(
        "SELECT 1 FROM content_view_events WHERE source = 'outreach_video' AND content_key = $1 "
        "AND event_type IN ('play', 'progress_25', 'progress_50', 'progress_75', 'complete') "
        "AND occurred_at >= $2 LIMIT 1",
        slug, row["touch1_sent_at"],
    ))


async def _sent_today(conn, identity_id: int) -> int:
    """Outbound sends from this identity since midnight SEND_TZ."""
    midnight = datetime.now(SEND_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return await conn.fetchval(
        "SELECT COUNT(*) FROM email_messages WHERE direction = 'outbound' AND thread_id LIKE $1 "
        "AND sent_at >= $2",
        f"identity-{identity_id}-%", midnight,
    )


def _unsubscribe_url(contact_id: str) -> str:
    """On the branded video domain when it's configured (main.py's
    watch_host_router maps /unsubscribe/<id> there), so every link in the
    email is on digigrowthllc.com — otherwise the dashboard's own URL."""
    public = os.environ.get("PUBLIC_VIDEO_BASE", "").strip().rstrip("/")
    if public:
        return f"{public}/unsubscribe/{contact_id}"
    base = os.environ.get("DASHBOARD_URL", "https://digigrowth-brain-production.up.railway.app").rstrip("/")
    return f"{base}/api/email/unsubscribe/{contact_id}"


# **bold** in a template -> <b> in the HTML part, plain text in the text part.
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*", re.S)


def _strip_bold(text: str) -> str:
    return _BOLD_RE.sub(r"\1", text)


_URL_RE = re.compile(r"(https?://[^\s<]+[^\s<.,;:!?)\]'\"])")


# Opt-out line appended to every touch in place of a visible unsubscribe
# link (removed 2026-09-27 — a link in a first cold email is a spam signal,
# and at this volume Gmail/Yahoo's bulk-sender one-click rule doesn't
# apply). A reply is a valid CAN-SPAM opt-out, and any real reply already
# stops the sequence (send_due_touches' _has_replied check). The
# List-Unsubscribe header stays — it's invisible and only helps.
_OPT_OUT_LINE = "P.S. If this isn't relevant, just reply \"no\" and I won't follow up."


def _to_html(body: str) -> str:
    """Minimal HTML twin of the plain-text body, shaped like a message typed
    in Gmail (<div dir="ltr">, <br> line breaks, links as <a>) — no styling,
    images, or tracking. Exists because Gmail hard-wraps text/plain-only
    mail at ~70 chars (the narrow column Dylan saw)."""
    import html as html_lib

    escaped = html_lib.escape(body)
    linked = _URL_RE.sub(lambda m: f'<a href="{m.group(1)}">{m.group(1)}</a>', escaped)
    linked = _BOLD_RE.sub(r"<b>\1</b>", linked)
    return '<div dir="ltr">' + linked.replace("\n", "<br>\n") + "</div>"


async def _record_outbound(conn, contact_id: str, identity_id: int, email: str, subject: str, body: str,
                           message_id: str, tracking_token: str | None = None, is_automated: bool = True,
                           is_test: bool = False):
    """Mirrors email_identities.sync_identity_inbox's thread_id scheme
    (identity-{identity_id}-{contact_id}) so an inbound reply later lands in
    the same conversation this outbound touch created."""
    thread_id = f"identity-{identity_id}-{contact_id}"
    conv = await conn.fetchrow("SELECT id FROM email_conversations WHERE thread_id = $1", thread_id)
    if not conv:
        await conn.execute(
            """INSERT INTO email_conversations (contact_id, thread_id, email, subject, status)
               VALUES ($1, $2, $3, $4, 'active')""",
            contact_id, thread_id, email, subject,
        )
    if not message_id:
        # Microsoft Graph's sendMail returns no message id synchronously
        # (unlike Gmail's send API) — synthesize a unique one so
        # gmail_message_id's UNIQUE NOT NULL constraint is always satisfied.
        import uuid
        message_id = f"graph-{uuid.uuid4().hex}"
    await conn.execute(
        """INSERT INTO email_messages (contact_id, thread_id, email, direction, subject, body, gmail_message_id, sent_at,
                                       tracking_token, is_automated, is_test)
           VALUES ($1, $2, $3, 'outbound', $4, $5, $6, now(), $7, $8, $9)
           ON CONFLICT (gmail_message_id) DO NOTHING""",
        contact_id, thread_id, email, subject, body, message_id, tracking_token, is_automated, is_test,
    )


async def _deliver(conn, identity: dict, contact_id: str, email: str, subject: str, body: str,
                   is_automated: bool, is_test: bool = False) -> bool:
    """Sends one handoff email from `identity` and records it: plain text +
    a bare Gmail-style HTML twin (_to_html) — no open-tracking pixel
    (dropped 2026-09-24; the campaign is judged on reply / positive-reply
    rate). Reply-to-opt-out line (_OPT_OUT_LINE) instead of a visible
    unsubscribe link, plus List-Unsubscribe for Gmail/Yahoo's one-click
    opt-out (Gmail identities only — Graph rejects that header)."""
    tracking_token = None
    unsubscribe_url = _unsubscribe_url(contact_id)
    plain = _strip_bold(body)
    try:
        message_id = await email_identities.send_from_identity(
            identity, email, _strip_bold(subject),
            f"{plain}\n\n{_OPT_OUT_LINE}",
            html=_to_html(f"{body}\n\n{_OPT_OUT_LINE}"),
            headers={"List-Unsubscribe": f"<{unsubscribe_url}>"},
        )
    except Exception as e:
        print(f"[email_handoff_sequence] send failed for {email} via {identity['mailbox_email']}: {e}")
        return False
    await _record_outbound(
        conn, contact_id, identity["id"], email, _strip_bold(subject), plain, message_id,
        tracking_token=tracking_token, is_automated=is_automated, is_test=is_test,
    )
    return True


async def send_test(contact_id: str, instance: str = "touch1",
                    subject_override: str | None = None, body_override: str | None = None,
                    to_override: str | None = None) -> dict:
    """Sends one Email Handoff touch to a contact RIGHT NOW as a test —
    backs POST /api/dialer/email-handoff-test/{contact_id}. Builds the
    contact's {loom} video on the spot if the text uses it (reusing one
    already made), then sends through the real path (_deliver: live identity
    mailbox, pixel, unsubscribe footer). Deliberately does NOT enroll the
    contact, change their status, stamp any touch, or apply the 10-minute
    spacing; the message is recorded is_test so analytics ignore it.
    Overrides let a draft be previewed before it's saved to the template;
    to_override sends that contact's version to another address instead
    (seed / inbox-placement tests, mail-tester.com)."""
    import outreach_video

    if instance not in TEMPLATE_INSTANCES:
        raise ValueError(f"touch must be one of {list(TEMPLATE_INSTANCES)}")
    templates = await _get_templates()
    raw_subject = subject_override or templates[f"email_handoff_{instance}_subject"]
    raw_body = body_override or templates[f"email_handoff_{instance}_body"]

    pool = await get_pool()
    async with pool.acquire() as conn:
        c = await conn.fetchrow(
            """SELECT c.*, ehs.loom_url FROM contacts c
               LEFT JOIN email_handoff_state ehs ON ehs.contact_id = c.id WHERE c.id = $1""",
            contact_id,
        )
    if not c:
        raise ValueError("contact not found")
    contact = dict(c)
    email = (to_override or contact.get("email") or "").strip()
    if not email:
        raise ValueError("contact has no email on file")

    loom_seconds, loom_mode = None, None
    if uses_loom(raw_subject + raw_body) and not contact.get("loom_url"):
        started = datetime.now(dt_timezone.utc)
        contact["loom_url"], loom_mode = await outreach_video.generate(contact, track=False)
        loom_seconds = round((datetime.now(dt_timezone.utc) - started).total_seconds(), 1)

    subject, body = _fill(raw_subject, contact), _fill(raw_body, contact)
    leftover = _LEFTOVER_RE.findall(subject + body)
    if leftover:
        raise ValueError(f"unsupported merge field(s): {', '.join(leftover)}")
    body = await email_personalize.personalize(body, contact)
    async with pool.acquire() as conn:
        if to_override:
            provider = await email_identities.detect_provider(email)
        else:
            provider = await email_identities.get_cached_provider(conn, contact)
        identity = await email_identities.pick_identity(conn, provider)
        if not identity:
            raise RuntimeError("no active sending identity")
        ok = await _deliver(conn, identity, contact_id, email, subject, body, is_automated=True, is_test=True)
    return {
        "sent": ok, "to": email, "from": identity["mailbox_email"], "subject": subject, "body": body,
        "loom_url": contact.get("loom_url"), "loom_mode": loom_mode, "loom_generation_seconds": loom_seconds,
    }


async def _send_touch(conn, row: dict, instance: str, templates: dict) -> bool:
    email = (row.get("email") or "").strip()
    contact_id = row["contact_id"]
    if not email:
        print(f"[email_handoff_sequence] no email on file for contact {contact_id} — skipping")
        return False

    raw_subject = templates[f"email_handoff_{instance}_subject"]
    raw_body = templates[f"email_handoff_{instance}_body"]
    if uses_loom(raw_subject + raw_body) and _loom_pending(row):
        return False  # video still generating — retried next poll
    subject = _fill(raw_subject, row)
    body = _fill(raw_body, row)
    if not subject.strip() or not body.strip():
        print(f"[email_handoff_sequence] {instance} template is blank — skipping")
        return False
    leftover = _LEFTOVER_RE.findall(subject + body)
    if leftover:
        print(f"[email_handoff_sequence] {instance} has unsupported merge field(s) {leftover} — NOT sending; fix the template")
        return False

    if instance == "touch1":
        problem = await email_verify.check(conn, contact_id, email)
        if problem:
            print(f"[email_handoff_sequence] not emailing {email}: {problem}")
            await conn.execute(
                "UPDATE email_handoff_state SET stopped_at = now(), skip_reason = $2, updated_at = now() "
                "WHERE contact_id = $1",
                contact_id, problem,
            )
            return False

    identity_id = row.get("identity_id")
    if identity_id:
        identity = await conn.fetchrow("SELECT * FROM email_send_identities WHERE id = $1", identity_id)
        identity = dict(identity) if identity else None
        if identity and identity["status"] != "active" and not (
            identity["status"] == "warming" and identity.get("demoted_at")
        ):
            # Sticky identity was paused or manually sent back to warming —
            # hold its Touch 2/3 follow-ups too. One the health check pulled
            # (demoted_at) still finishes its follow-ups, per the SOP.
            return False
    else:
        provider = await email_identities.get_cached_provider(conn, row)
        identity = await email_identities.pick_identity(conn, provider)

    if not identity:
        print(f"[email_handoff_sequence] no active identity available for {email} — will retry next poll")
        return False
    if await _sent_today(conn, identity["id"]) >= await effective_cap(conn, identity):
        return False  # today's cap hit — queued until 8am tomorrow
    body = await email_personalize.personalize(body, row)

    # Only Touch 1 is fresh outreach — it counts toward the Email Outreach
    # card's Sent/Open Rate. Touches 2/3 are follow-ups (is_automated),
    # reported in the Email Handoff funnel only.
    if not await _deliver(conn, identity, contact_id, email, subject, body, is_automated=(instance != "touch1")):
        return False
    if instance == "touch1":
        # Email Outreach campaign attribution (analytics.py::_email_metrics'
        # campaign view): whichever email campaign is active right now, or
        # a CRM-assigned pending one for this contact.
        from routers.campaigns import resolve_send_campaign
        campaign_id = await resolve_send_campaign(conn, "email", contact_id)
        if campaign_id:
            await conn.execute(
                "UPDATE email_handoff_state SET campaign_id = $2 WHERE contact_id = $1", contact_id, campaign_id,
            )
    if not row.get("identity_id"):
        await conn.execute(
            "UPDATE email_handoff_state SET identity_id = $2, updated_at = now() WHERE contact_id = $1",
            contact_id, identity["id"],
        )
    return True


async def send_due_touches():
    """Poll enrolled contacts and send whichever touch is next due — at most
    one send per contact per poll. See module docstring for the algorithm."""
    if not is_send_day() or datetime.now(SEND_TZ).hour < SEND_DAY_START_HOUR:
        return  # weekdays only; the day's queue starts draining at 8am
    pool = await get_pool()
    now = datetime.now(dt_timezone.utc)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT ehs.*, c.id, c.email, c.owner, c.business, c.opener, c.status,
                   c.city, c.state, c.website, c.email_provider, c.email_provider_checked_at,
                   coalesce(s.stage_engaged, false) AS email_engaged, s.stage_engaged_at AS email_engaged_at,
                   coalesce(s.stage_interested, false) AS email_interested
            FROM email_handoff_state ehs
            JOIN contacts c ON c.id = ehs.contact_id
            LEFT JOIN email_contact_stages s ON s.contact_id = ehs.contact_id
            WHERE c.status = $1 AND NOT c.email_opted_out AND ehs.stopped_at IS NULL
              -- never a client's own lead (their patient), however it got enrolled
              AND (c.client_id IS NULL OR c.is_client_anchor)
            ORDER BY ehs.enrolled_at
            """,
            EMAIL_HANDOFF_STATUS,
        )
        if not rows:
            return

        templates = await _get_templates()
        # Campaign-wide spacing: nothing sends if any touch went out within
        # MIN_SEND_SPACING, and at most one touch sends per poll.
        last_send = await conn.fetchval(
            "SELECT MAX(GREATEST(touch1_sent_at, touch2_sent_at, touch3_sent_at)) FROM email_handoff_state"
        )
        spacing_blocked = last_send is not None and now - last_send < MIN_SEND_SPACING
        for record in rows:
            row = dict(record)
            contact_id = row["contact_id"]

            if row["email_interested"]:
                continue  # Email Interested ticked — stop sends
            if row["email_engaged"]:
                # Email Engaged (= a positive reply, Dylan 2026-10-20): Touch 2
                # is skipped but Touch 3 still goes, 4 days after Touch 2 (or
                # after the Engaged tick, if Touch 2 never went out) — the
                # reply that made them Engaged doesn't stop it, a newer one
                # does. Still only to prospects who watched the video.
                engaged_at = row["email_engaged_at"] or now
                if row["touch1_sent_at"] is None or row["touch3_sent_at"] is not None:
                    continue
                if await _has_replied(conn, contact_id, since=engaged_at):
                    continue
                if (now >= (row["touch2_sent_at"] or engaged_at) + _TOUCHES[2][3] and not spacing_blocked
                        and await _played_video(conn, row)):
                    if await _send_touch(conn, row, "touch3", templates):
                        await conn.execute(
                            "UPDATE email_handoff_state SET touch3_sent_at = now(), updated_at = now() "
                            "WHERE contact_id = $1",
                            contact_id,
                        )
                        spacing_blocked = True
                continue

            if await _has_replied(conn, contact_id):
                if not row["stage_replied"]:
                    await conn.execute(
                        "UPDATE email_handoff_state SET stage_replied = true, stage_replied_at = now(), "
                        "updated_at = now() WHERE contact_id = $1",
                        contact_id,
                    )
                continue
            if row["stage_replied"] and row["stage_replied_manual"]:
                continue  # rep ticked Replied in the Inbox (e.g. they answered by phone) — stop sends
            if row["stage_replied"]:
                # Auto-flagged earlier on what turned out to be an
                # out-of-office — clear it so the funnel stays accurate.
                await conn.execute(
                    "UPDATE email_handoff_state SET stage_replied = false, stage_replied_at = NULL, "
                    "updated_at = now() WHERE contact_id = $1",
                    contact_id,
                )

            for touch_num, sent_col, ref_col, delay in _TOUCHES:
                if row[sent_col] is not None:
                    continue
                reference = row["enrolled_at"] if ref_col is None else row[ref_col]
                if touch_num == 1 and row.get("send_immediately"):
                    delay = timedelta(0)  # manual enrollment — Touch 1 goes out right away
                if (reference is not None and now >= reference + delay and not spacing_blocked
                        and (touch_num == 1 or await _played_video(conn, row))):
                    sent = await _send_touch(conn, row, f"touch{touch_num}", templates)
                    if sent:
                        await conn.execute(
                            f"UPDATE email_handoff_state SET {sent_col} = now(), updated_at = now() "
                            "WHERE contact_id = $1",
                            contact_id,
                        )
                        spacing_blocked = True  # one send per poll, next one 10+ min later
                break
