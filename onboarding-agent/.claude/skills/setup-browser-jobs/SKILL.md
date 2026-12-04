---
name: setup-browser-jobs
description: Recipes for the service delivery autopilot's browser jobs (setup steps with no API), run unattended by Dylan's PC worker in his signed-in Chrome via `claude -p --chrome`, or by hand when Dylan says "run the setup browser jobs" / "retry the <kind> job for <client>". Kinds: google_reviews, dns_records, page_inbox_automations, make_reauthorize, form_screenshots.
---

# Setup browser jobs

The setup autopilot (`dashboard/backend/setup_autopilot.py`) does every setup step it can through
APIs. The few with no API become a **job** in `setup_browser_jobs`; Dylan's PC worker
(`apptset-agent/sms_setter_worker.py`, setup thread) claims one, runs `claude -p --chrome` with this
skill, and reports back. Each job has `kind`, `client` {id, name, email} and `payload`.

## Rules for every job

- **Nobody is watching.** Don't ask questions. Finish with exactly one status:
  - `done` + the `result` fields the kind names below,
  - `failed` + `error` (a real error you couldn't get past, e.g. the page changed),
  - `stuck` + `error` saying **exactly** what Dylan has to do (that text becomes his To-Do).
- **Stuck, never around it:** a login screen, 2FA / "confirm it's you", a captcha, a permission
  only the account owner can grant, or anything asking for a password or card. Never type a
  password, never enter payment details, never accept terms on Dylan's behalf.
- Work in a **new tab** in Dylan's Chrome (his sign-ins are there) and close your tabs at the end.
  Never touch other tabs.
- Change only what the job is for. In DNS: never edit or delete the root `@` or `www` records,
  MX or TXT records.
- Dashboard API calls: `doppler run --project digigrowth --config prd -- python ...` (credentials
  come from Doppler; never type the password).
- Scratch files go in a temp folder, never the repo.

## google_reviews

Put every 5-star Google review the clinic has on its booking page. Payload: `place_id` (may be
null), `business`, `city`, `website`, `rating`, `count`.

1. No `place_id`: open `https://www.google.com/maps/search/<business> <city>` and take the listing
   that matches the website. Its place ID: open the listing, then `javascript_tool`
   `document.querySelector('[data-pid]')?.dataset.pid` or read it from the share link; if you can't
   get the ID, work from the open listing directly.
2. `https://www.google.com/maps/place/?q=place_id:<PLACE_ID>&hl=en` → **Reviews** tab. Note the
   rating + total review count.
3. With `javascript_tool`: scroll the reviews pane (the scrollable ancestor of `div.jftiEf`) to the
   bottom repeatedly until the count of `div.jftiEf` stops growing; click every button inside a
   `div.jftiEf` whose text is "More" (skip ones inside owner replies, `.CDe7pd`); collect
   `{name: .d4r55, stars: span[role=img][aria-label*=star], text: .wiI7pd}`; keep only "5 stars"
   with text.
4. Tool output caps around 1,000 characters and clipboard/download writes from page JS hang, so:
   replace the page body with one `<article>` holding `@@<n>|<name>|<text with newlines as " ¶ ">`
   per line plus a final `@@END`, click the page, press ctrl+a, ctrl+c (real key presses), then save
   the clipboard with PowerShell `Get-Clipboard -Raw | Out-File -Encoding utf8 <tempfile>`.
5. `doppler run --project digigrowth --config prd -- python onboarding-agent/scripts/import_google_reviews.py <client id> <file> --count <total> --rating <rating> --dry-run`,
   check the output looks right (real names, whole texts, no duplicates), then run it without `--dry-run`.
   Real reviews only, word for word: never edit a review's text.

Result: `{"imported": <n added>, "on_file": <n total on the page>, "google_count": <total>, "rating": <r>}`.
No Google listing at all: `done` with `{"imported": 0, "note": "no Google listing"}`.

## dns_records

Put the funnel on `go.<domain>` and the booking page on `book.<domain>`. Payload: `domain`,
`records` (list of `{type: CNAME, host, value}`), `dns_host` (what Resources detected, may be null),
`funnel_domain`, `booking_domain`.

0. `domain` is `digigrowthllc.com` (or any subdomain of it) or the client is a test client: `failed`
   with "own domain", touching nothing. DigiGrowth's own DNS is never changed by a job.
1. Deploy the proxy first (safe to re-run):
   `doppler run --project digigrowth --config prd -- python onboarding-agent/scripts/deploy_client_funnels.py`.
2. Find where DNS is really edited: `nslookup -type=NS <domain> 8.8.8.8` (Cloudflare, GoDaddy
   `domaincontrol.com`, Wix, Squarespace, Namecheap `registrar-servers.com`, Google, etc.). It's the
   nameserver host, not necessarily the registrar.
3. Already done? `nslookup -type=CNAME <host>.<domain> 8.8.8.8` for each record. If every record
   already points at `cname.vercel-dns.com`: `done`.
4. Open that provider's DNS page in Chrome. If Dylan's account has access to the domain (it's
   listed, or a delegate/co-owner invite was accepted), add each missing CNAME (host = `go`/`book`,
   value = `cname.vercel-dns.com`, TTL default). A conflicting `go`/`book` record of another type:
   `stuck` (don't delete it). Wix needs Admin (Co-Owner) on the site; GoDaddy delegate invites expire
   in 48 h and can't be accepted from the same GoDaddy login.
5. Dylan has no access there: don't ask anyone. Return `done` with
   `{"needs_client": true, "message": "Add these records where your domain's DNS is managed (<provider>): CNAME go -> cname.vercel-dns.com, CNAME book -> cname.vercel-dns.com"}`
   (only the records still missing). The autopilot shows it in the client ask.

Result: `{"provider": "...", "added": ["go", "book"], "already": [...]}` (or the `needs_client` form).
Propagation is checked by the autopilot afterwards; don't wait for it.

## page_inbox_automations

Stop Meta's own auto-replies so they don't answer DMs alongside our agent. Payload: `page_id`, `page_name`.

1. `https://business.facebook.com/latest/inbox/automations?asset_id=<page_id>`. Check the top-left
   switcher shows `page_name`; if it doesn't and you can't switch to it, `stuck` ("Dylan has no
   Business Suite access to <page>").
2. For **Facebook and Instagram** both: turn **off** Instant reply, Away message, and every
   Frequently asked questions / keyword / custom automation that sends a reply. Leave anything
   that doesn't reply (e.g. labels) alone.
3. Reload and confirm each one shows Off.

Result: `{"turned_off": ["Instant reply (FB)", ...], "already_off": [...]}`.

## make_reauthorize

The lead relay can't see the client's Page through Make's Facebook login. Payload: `page_id`,
`page_name`, `error`.

1. `https://us2.make.com/2119565/connections` → the **DigiGrowth FB** connection → **Reauthorize**.
2. In the Facebook dialog: continue as Dylan, **Edit previous settings** / choose Pages, and make
   sure `page_name` is ticked (keep every Page that was already ticked), then finish.
3. Business Settings for the client's portfolio → Integrations → **Leads Access**: if Make isn't
   allowed for the Page and you can change it, allow it; if only the client can, `stuck` with
   "<client> has to allow Make under Business Settings → Integrations → Leads access".
4. Reconnect: `doppler run --project digigrowth --config prd -- python -c "import os,base64,json,urllib.request as u;r=u.Request(os.environ['DASHBOARD_URL'].rstrip('/')+'/api/clients/<client id>/marketing-config/connect-lead-ads',method='POST',data=b'{}',headers={'Content-Type':'application/json','Authorization':'Basic '+base64.b64encode(('admin:'+os.environ['DASHBOARD_PASSWORD']).encode()).decode()});print(u.urlopen(r).read().decode())"`.
   An error in the reply: `failed` with it.

Result: `{"reauthorized": true, "relay": "<reply>"}`.

## form_screenshots

Real pictures of the client's Instant Form for the launch review page (Meta has no API that
renders a form). Payload: `form_id`, `page_id`, `page_name`, `upload_url`. Change nothing in
Meta: this job only looks and takes pictures.

1. Open the form's preview in Meta (new tab): Meta Business Suite for `page_name` → All tools →
   **Instant Forms** (or `https://business.facebook.com/latest/instant_forms?asset_id=<page_id>`),
   find the form whose ID is `form_id` (the ID shows in the form's details; the newest form named
   like "<client> - New Patient (DigiGrowth ...)" is usually it) and open its **Preview**. Don't
   edit, duplicate, archive or publish anything.
2. Make the phone preview as large and clean as you can (close side panels, zoom the page if that
   helps), then take one screenshot per screen as you step through the preview: the intro, the
   questions (a second shot if they don't fit), the review / privacy screen, and the thank-you
   screen. If your screenshot tool can zoom into just the phone preview, use that.
3. Open `upload_url` in another tab. It has one file input per screen: `intro`, `questions`,
   `questions_2`, `review`, `thank_you`. Upload each screenshot to its input with the image
   upload tool and wait for "Saved" next to it. Skip inputs for screens the form doesn't have.
4. Close your tabs.

`stuck` on a login / "confirm it's you". `failed` if the form or its preview can't be found.
Result: `{"screens": ["intro", "questions", "thank_you", ...]}`.

