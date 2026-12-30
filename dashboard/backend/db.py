import os
import asyncpg

_pool = None

async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=2, max_size=10)
        await _create_schema(_pool)
    return _pool


async def _create_schema(pool: asyncpg.Pool):
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS contacts (
                id          TEXT PRIMARY KEY,
                business    TEXT,
                owner       TEXT,
                phone       TEXT UNIQUE,
                email       TEXT,
                website     TEXT,
                city        TEXT,
                state       TEXT,
                grade       TEXT,
                opener      TEXT,
                status      TEXT NOT NULL DEFAULT 'new',
                call_attempts INTEGER NOT NULL DEFAULT 0,
                last_called_at TIMESTAMPTZ,
                follow_up_at TIMESTAMPTZ,
                last_disposition TEXT,
                notes       TEXT,
                newsletter  BOOLEAN NOT NULL DEFAULT false,
                created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS call_logs (
                id           SERIAL PRIMARY KEY,
                contact_id   TEXT REFERENCES contacts(id) ON DELETE CASCADE,
                started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                duration_sec INTEGER,
                disposition  TEXT,
                notes        TEXT
            );

            CREATE TABLE IF NOT EXISTS sms_messages (
                id           SERIAL PRIMARY KEY,
                contact_id   TEXT REFERENCES contacts(id) ON DELETE CASCADE,
                phone        TEXT NOT NULL,
                direction    TEXT NOT NULL,
                body         TEXT NOT NULL,
                sent_at      TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS sms_conversations (
                id           SERIAL PRIMARY KEY,
                contact_id   TEXT REFERENCES contacts(id) ON DELETE CASCADE,
                phone        TEXT UNIQUE NOT NULL,
                messages     JSONB NOT NULL DEFAULT '[]',
                status       TEXT NOT NULL DEFAULT 'active',
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS email_messages (
                id               SERIAL PRIMARY KEY,
                contact_id       TEXT REFERENCES contacts(id) ON DELETE CASCADE,
                thread_id        TEXT NOT NULL,
                email            TEXT NOT NULL,
                direction        TEXT NOT NULL,
                subject          TEXT,
                body             TEXT NOT NULL,
                gmail_message_id TEXT UNIQUE NOT NULL,
                sent_at          TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS email_conversations (
                id           SERIAL PRIMARY KEY,
                contact_id   TEXT REFERENCES contacts(id) ON DELETE CASCADE,
                thread_id    TEXT UNIQUE NOT NULL,
                email        TEXT NOT NULL,
                subject      TEXT,
                status       TEXT NOT NULL DEFAULT 'active',
                disposition  TEXT,
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                last_read_at TIMESTAMPTZ
            );

            -- Email Handoff sequence state — one row per contact, stamped the
            -- moment a contact's status is set to "email-handoff" (see
            -- routers/crm.py's _fire_email_handoff, fired from every
            -- status-transition site, same as sms-handoff). Mirrors
            -- dm_followup_sequence.py's touch-chaining shape but as a single
            -- one-shot 3-touch sequence (no restart-on-new-silence-cycle
            -- logic — a contact only ever gets enrolled once). Reply
            -- detection for stopping remaining touches is computed live
            -- against email_messages/email_conversations, not trusted from
            -- stage_replied alone, same reasoning as the SMS sequence.
            CREATE TABLE IF NOT EXISTS email_handoff_state (
                contact_id            TEXT PRIMARY KEY REFERENCES contacts(id) ON DELETE CASCADE,
                enrolled_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
                touch1_sent_at        TIMESTAMPTZ,
                touch2_sent_at        TIMESTAMPTZ,
                touch3_sent_at        TIMESTAMPTZ,
                stage_replied         BOOLEAN NOT NULL DEFAULT false,
                stage_replied_manual  BOOLEAN NOT NULL DEFAULT false,
                stage_replied_at      TIMESTAMPTZ,
                updated_at            TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            -- Pictures Dylan texts to the OS number from his own phone
            -- (routers/owner_mms.py), e.g. his weekly work schedule for the
            -- executive-assistant morning planner.
            CREATE TABLE IF NOT EXISTS owner_mms (
                id           SERIAL PRIMARY KEY,
                received_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
                from_phone   TEXT NOT NULL,
                body         TEXT,
                content_type TEXT,
                media_url    TEXT,
                data         BYTEA,
                processed_at TIMESTAMPTZ,
                note         TEXT
            );

            CREATE TABLE IF NOT EXISTS todos (
                id         SERIAL PRIMARY KEY,
                text       TEXT NOT NULL,
                done       BOOLEAN NOT NULL DEFAULT false,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS agent_messages (
                id         SERIAL PRIMARY KEY,
                agent      TEXT NOT NULL,
                message    TEXT NOT NULL,
                read       BOOLEAN NOT NULL DEFAULT false,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS agent_chats (
                id         SERIAL PRIMARY KEY,
                agent_id   TEXT NOT NULL,
                role       TEXT NOT NULL,
                content    JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS recurring_transactions (
                id           SERIAL PRIMARY KEY,
                description  TEXT,
                amount       NUMERIC(10,2) NOT NULL,
                is_income    BOOLEAN NOT NULL DEFAULT false,
                category     TEXT DEFAULT 'Uncategorized',
                notes        TEXT,
                frequency    TEXT NOT NULL,
                start_date   DATE NOT NULL,
                end_date     DATE,
                last_applied DATE,
                active       BOOLEAN NOT NULL DEFAULT true,
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS transactions (
                id                   SERIAL PRIMARY KEY,
                plaid_transaction_id TEXT UNIQUE,
                date                 DATE NOT NULL,
                description          TEXT,
                amount               NUMERIC(10,2) NOT NULL,
                is_income            BOOLEAN NOT NULL DEFAULT false,
                category             TEXT DEFAULT 'Uncategorized',
                plaid_category       TEXT,
                notes                TEXT,
                recurring_id         INTEGER REFERENCES recurring_transactions(id) ON DELETE SET NULL,
                created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS plaid_config (
                id               SERIAL PRIMARY KEY,
                access_token     TEXT NOT NULL,
                item_id          TEXT NOT NULL UNIQUE,
                institution_name TEXT,
                cursor           TEXT,
                last_synced_at   TIMESTAMPTZ,
                created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE INDEX IF NOT EXISTS idx_contacts_status ON contacts(status);
            CREATE INDEX IF NOT EXISTS idx_contacts_grade ON contacts(grade);
            CREATE INDEX IF NOT EXISTS idx_contacts_phone ON contacts(phone);
            CREATE INDEX IF NOT EXISTS idx_call_logs_contact ON call_logs(contact_id);
            CREATE INDEX IF NOT EXISTS idx_sms_messages_contact ON sms_messages(contact_id);
            CREATE INDEX IF NOT EXISTS idx_email_messages_thread ON email_messages(thread_id);
            CREATE INDEX IF NOT EXISTS idx_email_messages_contact ON email_messages(contact_id);
            CREATE INDEX IF NOT EXISTS idx_agent_chats_agent ON agent_chats(agent_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_transactions_date ON transactions(date);

            CREATE TABLE IF NOT EXISTS sops (
                id           SERIAL PRIMARY KEY,
                title        TEXT NOT NULL,
                content      TEXT NOT NULL DEFAULT '',
                category     TEXT NOT NULL DEFAULT 'General',
                visibility   TEXT NOT NULL DEFAULT 'private',
                sort_order   INTEGER NOT NULL DEFAULT 0,
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_sops_visibility ON sops(visibility);

            CREATE TABLE IF NOT EXISTS dialer_settings (
                key        TEXT PRIMARY KEY,
                value      TEXT,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS sms_sequences (
                id                 SERIAL PRIMARY KEY,
                name               TEXT NOT NULL,
                category           TEXT NOT NULL DEFAULT 'General',
                is_default         BOOLEAN NOT NULL DEFAULT false,
                curiosity_opener   TEXT,
                relevance          TEXT,
                guarantee          TEXT,
                ask                TEXT,
                cta                TEXT,
                created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS cold_call_scripts (
                id         SERIAL PRIMARY KEY,
                name       TEXT NOT NULL,
                category   TEXT NOT NULL DEFAULT 'General',
                is_default BOOLEAN NOT NULL DEFAULT false,
                opener     TEXT,
                intro      TEXT,
                main_body  TEXT,
                close      TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS campaigns (
                id         SERIAL PRIMARY KEY,
                channel    TEXT NOT NULL,
                name       TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS campaign_periods (
                id          SERIAL PRIMARY KEY,
                campaign_id INTEGER NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
                started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
                ended_at    TIMESTAMPTZ
            );
            CREATE INDEX IF NOT EXISTS idx_campaigns_channel ON campaigns(channel);
            CREATE INDEX IF NOT EXISTS idx_campaign_periods_campaign ON campaign_periods(campaign_id);
            CREATE INDEX IF NOT EXISTS idx_campaign_periods_active ON campaign_periods(campaign_id) WHERE ended_at IS NULL;

            CREATE TABLE IF NOT EXISTS tags (
                id         SERIAL PRIMARY KEY,
                name       TEXT UNIQUE NOT NULL,
                color      TEXT NOT NULL DEFAULT '#3a7bd5',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS pending_approvals (
                id         SERIAL PRIMARY KEY,
                kind       TEXT NOT NULL,
                title      TEXT NOT NULL,
                summary    TEXT,
                payload    JSONB NOT NULL DEFAULT '{}',
                status     TEXT NOT NULL DEFAULT 'pending',
                result     TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                decided_at TIMESTAMPTZ
            );
            CREATE INDEX IF NOT EXISTS idx_pending_approvals_status ON pending_approvals(status);

            CREATE TABLE IF NOT EXISTS newsletter_send_queue (
                id          SERIAL PRIMARY KEY,
                approval_id INTEGER REFERENCES pending_approvals(id) ON DELETE SET NULL,
                contact_id  TEXT REFERENCES contacts(id) ON DELETE CASCADE,
                email       TEXT NOT NULL,
                subject     TEXT NOT NULL,
                html        TEXT NOT NULL,
                status      TEXT NOT NULL DEFAULT 'queued',
                error       TEXT,
                queued_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                sent_at     TIMESTAMPTZ
            );
            CREATE INDEX IF NOT EXISTS idx_newsletter_queue_status ON newsletter_send_queue(status);

            CREATE TABLE IF NOT EXISTS newsletter_queue_state (
                id     BOOLEAN PRIMARY KEY DEFAULT true CHECK (id),
                paused BOOLEAN NOT NULL DEFAULT false
            );
            INSERT INTO newsletter_queue_state (id, paused) VALUES (true, false) ON CONFLICT (id) DO NOTHING;

            CREATE TABLE IF NOT EXISTS appointment_reminders (
                id                   SERIAL PRIMARY KEY,
                contact_id           TEXT REFERENCES contacts(id) ON DELETE CASCADE,
                prospect_name        TEXT,
                prospect_phone       TEXT,
                prospect_email       TEXT,
                appointment_at       TIMESTAMPTZ NOT NULL,
                prospect_timezone    TEXT NOT NULL,
                status               TEXT NOT NULL DEFAULT 'scheduled',
                confirmation_sent_at TIMESTAMPTZ,
                reminder_24h_sent_at TIMESTAMPTZ,
                reminder_6h_sent_at  TIMESTAMPTZ,
                reminder_1h_sent_at  TIMESTAMPTZ,
                created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_appointment_reminders_at ON appointment_reminders(appointment_at);
            CREATE INDEX IF NOT EXISTS idx_appointment_reminders_status ON appointment_reminders(status);

            CREATE TABLE IF NOT EXISTS clients (
                id               SERIAL PRIMARY KEY,
                name             TEXT NOT NULL,
                contact_name     TEXT,
                email            TEXT,
                phone            TEXT,
                status           TEXT NOT NULL DEFAULT 'active',
                portal_token     TEXT UNIQUE NOT NULL,
                token_revoked_at TIMESTAMPTZ,
                notes            TEXT,
                created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_clients_portal_token ON clients(portal_token);

            CREATE TABLE IF NOT EXISTS client_onboarding_responses (
                id           SERIAL PRIMARY KEY,
                client_id    INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                section      TEXT NOT NULL,
                answers      JSONB NOT NULL DEFAULT '{}',
                completed_at TIMESTAMPTZ,
                updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE(client_id, section)
            );

            CREATE TABLE IF NOT EXISTS crm_custom_statuses (
                id          SERIAL PRIMARY KEY,
                key         TEXT UNIQUE NOT NULL,
                label       TEXT NOT NULL,
                color       TEXT NOT NULL DEFAULT '#3a7bd5',
                sort_order  INTEGER NOT NULL DEFAULT 0,
                created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS onboarding_videos (
                id          SERIAL PRIMARY KEY,
                title       TEXT NOT NULL,
                description TEXT,
                embed_url   TEXT NOT NULL,
                sort_order  INTEGER NOT NULL DEFAULT 0,
                active      BOOLEAN NOT NULL DEFAULT true,
                created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS ad_campaign_stats (
                id          SERIAL PRIMARY KEY,
                client_id   INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                platform    TEXT NOT NULL DEFAULT 'meta',
                stat_date   DATE NOT NULL,
                spend       NUMERIC(10,2),
                impressions INTEGER,
                clicks      INTEGER,
                leads       INTEGER,
                raw         JSONB,
                synced_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE(client_id, platform, stat_date)
            );

            CREATE TABLE IF NOT EXISTS onboarding_action_items (
                id          SERIAL PRIMARY KEY,
                title       TEXT NOT NULL,
                description TEXT,
                link_tab    TEXT,
                link_url    TEXT,
                sort_order  INTEGER NOT NULL DEFAULT 0,
                active      BOOLEAN NOT NULL DEFAULT true,
                created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS client_action_item_completions (
                id             SERIAL PRIMARY KEY,
                client_id      INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                action_item_id INTEGER NOT NULL REFERENCES onboarding_action_items(id) ON DELETE CASCADE,
                completed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE(client_id, action_item_id)
            );

            -- The agency's own launch-readiness checklist, shown read-only on
            -- the client portal's "To Do" tab (separate from the onboarding
            -- "Next Steps" checklist above, which the CLIENT completes).
            -- Completion here is set by DigiGrowth staff on a per-client
            -- basis (client_launch_checklist_status below), since these are
            -- tasks the agency does for the client, not tasks the client
            -- does themselves.
            CREATE TABLE IF NOT EXISTS launch_checklist_items (
                id          SERIAL PRIMARY KEY,
                title       TEXT NOT NULL,
                description TEXT,
                phase       TEXT NOT NULL DEFAULT 'prelaunch',
                sort_order  INTEGER NOT NULL DEFAULT 0,
                active      BOOLEAN NOT NULL DEFAULT true,
                created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            CREATE TABLE IF NOT EXISTS client_launch_checklist_status (
                id           SERIAL PRIMARY KEY,
                client_id    INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                item_id      INTEGER NOT NULL REFERENCES launch_checklist_items(id) ON DELETE CASCADE,
                completed_at TIMESTAMPTZ,
                UNIQUE(client_id, item_id)
            );

            CREATE TABLE IF NOT EXISTS watch_videos (
                id           SERIAL PRIMARY KEY,
                slug         TEXT UNIQUE NOT NULL,
                title        TEXT,
                github_path  TEXT NOT NULL,
                file_type    TEXT NOT NULL DEFAULT 'video/mp4',
                file_size    BIGINT,
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            -- Unified view-tracking log for both the website VSL (Vimeo) and
            -- self-hosted outreach ("loom") videos — see content_tracking.py.
            CREATE TABLE IF NOT EXISTS content_view_events (
                id          SERIAL PRIMARY KEY,
                source      TEXT NOT NULL,
                content_key TEXT NOT NULL,
                contact_id  TEXT REFERENCES contacts(id) ON DELETE SET NULL,
                session_id  TEXT,
                event_type  TEXT NOT NULL,
                occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            -- Personalized cold-outreach landing-page mockups (design-agent's
            -- landing-page-lead-magnet skill). HTML is stored directly (a rendered
            -- page is a few KB — unlike watch_videos, no R2 needed for it);
            -- the hero screenshot/mockup image still goes through R2 since it
            -- needs a real og:image URL for the rich link-preview card.
            CREATE TABLE IF NOT EXISTS landing_pages (
                slug         TEXT PRIMARY KEY,
                contact_id   TEXT REFERENCES contacts(id) ON DELETE SET NULL,
                business     TEXT,
                html         TEXT NOT NULL,
                hero_r2_key  TEXT,
                status       TEXT NOT NULL DEFAULT 'draft',
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                approved_at  TIMESTAMPTZ,
                sent_at      TIMESTAMPTZ
            );

            -- Per-client outreach copy (Appointment Reminder / No Show /
            -- Cancellation sequences) shown read-only on the client portal's
            -- Sequences tab, edited by DigiGrowth staff from the Clients
            -- admin panel. Not wired to any real SMS/email send yet — see
            -- routers/client_portal.py's Sequences endpoints.
            CREATE TABLE IF NOT EXISTS client_sequence_steps (
                id          SERIAL PRIMARY KEY,
                client_id   INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                sequence_key TEXT NOT NULL,
                step_order  INTEGER NOT NULL DEFAULT 0,
                label       TEXT NOT NULL,
                channel     TEXT NOT NULL,
                subject     TEXT,
                body        TEXT NOT NULL,
                updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            -- Free-text "please fix/do this" requests a client submits from
            -- their portal's To Do tab, surfaced to DigiGrowth staff in the
            -- Clients admin panel.
            CREATE TABLE IF NOT EXISTS client_requests (
                id           SERIAL PRIMARY KEY,
                client_id    INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                message      TEXT NOT NULL,
                status       TEXT NOT NULL DEFAULT 'open',
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                resolved_at  TIMESTAMPTZ
            );

            -- Metadata for files a client uploads via the portal's Upload
            -- tab. The bytes themselves never touch Railway — they go
            -- straight from the client's browser to Cloudflare R2 via a
            -- presigned URL (see r2_storage.py); this table only tracks
            -- what's there and where.
            CREATE TABLE IF NOT EXISTS client_uploads (
                id           SERIAL PRIMARY KEY,
                client_id    INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                file_name    TEXT NOT NULL,
                file_type    TEXT,
                file_size    BIGINT,
                r2_key       TEXT NOT NULL UNIQUE,
                notes        TEXT,
                uploaded_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );
        """)
        # Migrate existing deployments — no-op if column already exists
        await conn.execute("""
            ALTER TABLE transactions ADD COLUMN IF NOT EXISTS plaid_category TEXT;
            -- Patient Acquisition Blueprint pages: practice context for the
            -- page's live demo chat agent (see blueprint_chat.py).
            ALTER TABLE landing_pages ADD COLUMN IF NOT EXISTS chat_context TEXT;
            -- Blueprint pages: the live voice agent demo's Retell LLM + agent (blueprint_voice.py).
            ALTER TABLE landing_pages ADD COLUMN IF NOT EXISTS voice_llm_id TEXT;
            ALTER TABLE landing_pages ADD COLUMN IF NOT EXISTS voice_agent_id TEXT;
            ALTER TABLE landing_pages ADD COLUMN IF NOT EXISTS voice_ctx_hash TEXT;
            ALTER TABLE transactions ADD COLUMN IF NOT EXISTS recurring_id INTEGER REFERENCES recurring_transactions(id) ON DELETE SET NULL;
            ALTER TABLE todos ADD COLUMN IF NOT EXISTS due_date DATE;
            ALTER TABLE todos ADD COLUMN IF NOT EXISTS due_time TEXT;
            ALTER TABLE todos ADD COLUMN IF NOT EXISTS recurrence TEXT;
            ALTER TABLE todos ADD COLUMN IF NOT EXISTS description TEXT;
            ALTER TABLE sops ADD COLUMN IF NOT EXISTS doc_type TEXT NOT NULL DEFAULT 'sop';
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS tags TEXT[] NOT NULL DEFAULT '{}';
            -- Clinic calls its own new leads (self_call.py, 2026-12-30)
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS lead_call_mode TEXT NOT NULL DEFAULT 'ai';
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS lead_call_mode_since TIMESTAMPTZ;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS guarantee_forfeited_at TIMESTAMPTZ;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS guarantee_forfeit_reason TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS first_called_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS first_call_outcome TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS self_call_warned_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS forfeit_counted_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS call_attempts INTEGER NOT NULL DEFAULT 0;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS call_spoke_at TIMESTAMPTZ;
            CREATE TABLE IF NOT EXISTS lead_call_attempts (
                id SERIAL PRIMARY KEY, client_id INTEGER NOT NULL, contact_id TEXT NOT NULL,
                outcome TEXT NOT NULL, called_at TIMESTAMPTZ NOT NULL DEFAULT now());
            CREATE INDEX IF NOT EXISTS idx_lead_call_attempts_contact ON lead_call_attempts(contact_id);
            ALTER TABLE lead_call_attempts ADD COLUMN IF NOT EXISTS session_id INTEGER;
            ALTER TABLE lead_call_attempts ADD COLUMN IF NOT EXISTS duration_s INTEGER;
            ALTER TABLE lead_call_attempts ADD COLUMN IF NOT EXISTS auto BOOLEAN NOT NULL DEFAULT false;  -- placed through the bridge = verified
            -- Bridge calls (lead_call_bridge.py): clinic's phone rings first, then the lead
            CREATE TABLE IF NOT EXISTS lead_call_sessions (
                id SERIAL PRIMARY KEY, client_id INTEGER NOT NULL, contact_id TEXT NOT NULL,
                lead_phone TEXT NOT NULL, clinic_phone TEXT NOT NULL, caller_id TEXT, token TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ringing_clinic', outcome TEXT, duration_s INTEGER, twilio_sid TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now());
            CREATE INDEX IF NOT EXISTS idx_lead_call_sessions_contact ON lead_call_sessions(contact_id, created_at DESC);
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS caller_id_number TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS caller_id_verified_at TIMESTAMPTZ;
            -- Texts to the clinic about leads to call (lead_call_alerts.py)
            CREATE TABLE IF NOT EXISTS funnel_vsl_builds (
                client_id   INTEGER PRIMARY KEY REFERENCES clients(id) ON DELETE CASCADE,
                stage       TEXT NOT NULL DEFAULT 'none',
                spec        JSONB, workdir TEXT, preview_key TEXT, error TEXT,
                updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE TABLE IF NOT EXISTS funnel_vsls (
                client_id INTEGER PRIMARY KEY, r2_key TEXT NOT NULL, enabled BOOLEAN NOT NULL DEFAULT false,
                attached_at TIMESTAMPTZ);
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS lc_alert_new_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS lc_alert_4h_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS lc_alert_final_at TIMESTAMPTZ;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS lead_call_digest_on DATE;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS follow_up_at TIMESTAMPTZ;
            ALTER TABLE sops ADD COLUMN IF NOT EXISTS file_name TEXT;
            ALTER TABLE sops ADD COLUMN IF NOT EXISTS file_type TEXT;
            ALTER TABLE sops ADD COLUMN IF NOT EXISTS file_size BIGINT;
            ALTER TABLE sops ADD COLUMN IF NOT EXISTS file_data BYTEA;
            ALTER TABLE sops ADD COLUMN IF NOT EXISTS github_path TEXT;
            ALTER TABLE call_logs ADD COLUMN IF NOT EXISTS direction TEXT NOT NULL DEFAULT 'outbound';
            ALTER TABLE call_logs ADD COLUMN IF NOT EXISTS phone TEXT;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS last_read_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS disposition TEXT;
            ALTER TABLE sms_messages ADD COLUMN IF NOT EXISTS stage TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS email_opted_out BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS email_opted_out_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS newsletter_opted_out_at TIMESTAMPTZ;
            -- Cached MX-lookup result (see email_identities.detect_provider) so
            -- email_handoff_sequence.py doesn't re-query DNS every 5-min poll.
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS email_provider TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS email_provider_checked_at TIMESTAMPTZ;
            ALTER TABLE email_messages ADD COLUMN IF NOT EXISTS tracking_token TEXT;
            ALTER TABLE email_messages ADD COLUMN IF NOT EXISTS opened_at TIMESTAMPTZ;
            ALTER TABLE email_messages ADD COLUMN IF NOT EXISTS open_count INTEGER NOT NULL DEFAULT 0;
            ALTER TABLE email_messages ADD COLUMN IF NOT EXISTS bounced_at TIMESTAMPTZ;
            ALTER TABLE email_messages ADD COLUMN IF NOT EXISTS is_test BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_initial_outreach BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_initial_outreach_manual BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_replied BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_replied_manual BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_primed BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_primed_manual BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_engaged BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_engaged_manual BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_dm_reached BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_dm_reached_manual BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_interested BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_interested_manual BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS campaign_id INTEGER REFERENCES campaigns(id) ON DELETE SET NULL;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS dm_followup_enrolled_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS dm_followup_anchor_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS dm_followup_touch1_sent_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS dm_followup_touch2_sent_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS dm_followup_touch3_sent_at TIMESTAMPTZ;
            -- Permanent, never-cleared record of whether each touch has EVER
            -- been sent to this conversation -- unlike the *_sent_at columns
            -- above (which dm_followup_sequence.py resets to NULL every time
            -- a new silence cycle starts, so the cycle-relative send timing
            -- can restart), these three never get cleared. Lets a prospect
            -- re-enter the sequence (go quiet again after replying) without
            -- ever receiving the same touch twice. See dm_followup_sequence.py.
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS dm_followup_touch1_ever_sent_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS dm_followup_touch2_ever_sent_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS dm_followup_touch3_ever_sent_at TIMESTAMPTZ;
            ALTER TABLE email_conversations ADD COLUMN IF NOT EXISTS campaign_id INTEGER REFERENCES campaigns(id) ON DELETE SET NULL;
            ALTER TABLE sms_messages ADD COLUMN IF NOT EXISTS campaign_id INTEGER REFERENCES campaigns(id) ON DELETE SET NULL;
            -- Excludes automated sequence sends (no_show/cancel/dm_followup/
            -- reminder) from outreach-volume analytics -- those aren't fresh
            -- outreach, they're follow-up on an existing relationship. See
            -- routers/sms.py::_store_message and integrations.py::gmail_send.
            ALTER TABLE sms_messages ADD COLUMN IF NOT EXISTS is_automated BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE email_messages ADD COLUMN IF NOT EXISTS is_automated BOOLEAN NOT NULL DEFAULT false;
            -- When each stage checkbox was actually set (see
            -- email_inbox.py::set_contact_stage) -- lets analytics.py narrow
            -- these to a period accurately instead of the phone-was-contacted
            -- proxy it used before these existed.
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_replied_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_dm_reached_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_primed_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_engaged_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS stage_interested_at TIMESTAMPTZ;
            ALTER TABLE email_messages ADD COLUMN IF NOT EXISTS campaign_id INTEGER REFERENCES campaigns(id) ON DELETE SET NULL;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS pending_sms_campaign_id INTEGER REFERENCES campaigns(id) ON DELETE SET NULL;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS pending_email_campaign_id INTEGER REFERENCES campaigns(id) ON DELETE SET NULL;
            ALTER TABLE watch_videos ADD COLUMN IF NOT EXISTS campaign_id INTEGER REFERENCES campaigns(id) ON DELETE SET NULL;
            ALTER TABLE content_view_events ADD COLUMN IF NOT EXISTS campaign_id INTEGER REFERENCES campaigns(id) ON DELETE SET NULL;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS reminder_72h_sent_at TIMESTAMPTZ;  -- 3-day reminder, 2026-12-27
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS outcome_show TEXT;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS outcome_close TEXT;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS outcome_show_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS no_show_touch1_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS no_show_touch2_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS no_show_touch3_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS no_show_touch4_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS no_show_sequence_stopped_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS reminders_armed_at TIMESTAMPTZ NOT NULL DEFAULT now();
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS canceled_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS cancel_touch1_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS cancel_touch2_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS cancel_touch3_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS cancel_touch4_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS cancel_sequence_stopped_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS no_show_call_reminder_created_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS cancel_call_reminder_created_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS reminders_stopped_at TIMESTAMPTZ;
            -- The lead texted that they want to move this visit (response_ai.py).
            -- Holds every reminder until the visit is actually moved (Bill, Boulder, 2026-12-14).
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS reschedule_requested_at TIMESTAMPTZ;
            ALTER TABLE sms_sequences ADD COLUMN IF NOT EXISTS gatekeeper TEXT;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS outcome_close_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS outcome_notes TEXT;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS onboarding_kickoff_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS onboarding_followup_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS onboarding_nudge_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS client_booking_notification_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS client_no_show_sequence_sent_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS client_cancel_sequence_sent_at TIMESTAMPTZ;
            -- Per-step progress for the client-branded no_show/cancellation
            -- drips (client_appointment_sequence.py), same shape as
            -- reminder_steps_sent below — keyed by client_sequence_steps.
            -- step_order as a string. Replaces the single sent_at columns
            -- above (kept, unused going forward) now that these are real
            -- 3-touch drips instead of one-shot sends.
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS client_no_show_steps_sent JSONB NOT NULL DEFAULT '{}';
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS client_cancel_steps_sent JSONB NOT NULL DEFAULT '{}';
            UPDATE appointment_reminders SET client_no_show_steps_sent =
                jsonb_build_object('0', client_no_show_sequence_sent_at, '1', client_no_show_sequence_sent_at)
                WHERE client_no_show_sequence_sent_at IS NOT NULL AND client_no_show_steps_sent = '{}';
            UPDATE appointment_reminders SET client_cancel_steps_sent =
                jsonb_build_object('0', client_cancel_sequence_sent_at, '1', client_cancel_sequence_sent_at)
                WHERE client_cancel_sequence_sent_at IS NOT NULL AND client_cancel_steps_sent = '{}';
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES clients(id) ON DELETE SET NULL;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS is_client_anchor BOOLEAN NOT NULL DEFAULT false;
            -- Pay-in-person requests (pay_in_person.py): a patient asks to pay at the clinic;
            -- the client approves (booked, no online payment) or declines (pay link).
            CREATE TABLE IF NOT EXISTS pay_in_person_requests (
                id SERIAL PRIMARY KEY,
                client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                phone TEXT NOT NULL,
                name TEXT,
                start_at TIMESTAMPTZ NOT NULL,
                message TEXT,
                status TEXT NOT NULL DEFAULT 'pending',  -- pending / approved / declined / failed
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                resolved_at TIMESTAMPTZ
            );
            -- Care stage (care_stage.py): lead / booked / active / inactive / reactivated.
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS care_stage TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS care_stage_manual BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS care_stage_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS care_stage_by TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS care_end_pending BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS care_end_last_visit TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS care_end_answer TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS care_end_answered_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS care_end_date DATE;  -- 'ended': when care ended; 'still_in_care': until when
            -- Self-hosted onboarding videos (R2) with a thumbnail; when set, the
            -- portal plays these instead of embed_url.
            ALTER TABLE onboarding_videos ADD COLUMN IF NOT EXISTS video_r2_key TEXT;
            ALTER TABLE onboarding_videos ADD COLUMN IF NOT EXISTS thumbnail_r2_key TEXT;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES clients(id) ON DELETE SET NULL;
            ALTER TABLE email_conversations ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES clients(id) ON DELETE SET NULL;
            ALTER TABLE onboarding_action_items ADD COLUMN IF NOT EXISTS link_tab TEXT;
            ALTER TABLE onboarding_action_items ADD COLUMN IF NOT EXISTS link_url TEXT;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS is_test BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS calendly_url TEXT;
            -- Agency-level sales KPIs (Dylan's own pipeline only) -- entered
            -- on the appointment disposition screen alongside outcome_close,
            -- replacing the Google-Sheet-sourced sales_stats.json fields.
            -- See routers/appointments.py's PATCH handler and
            -- routers/analytics.py's OS-native sales computation.
            ALTER TABLE appointment_reminders DROP COLUMN IF EXISTS deal_value;
            ALTER TABLE appointment_reminders DROP COLUMN IF EXISTS is_strategy_session;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS pricing NUMERIC;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS call_length TEXT;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS booking_notification_enabled BOOLEAN NOT NULL DEFAULT true;
            -- First name the booking alert greets, when it's not the owner (e.g. the spouse who books)
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS booking_notification_name TEXT;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS ads_manager_resource TEXT;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS registrar_resource TEXT;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS hosting_resource TEXT;
            CREATE TABLE IF NOT EXISTS client_resources (
                id         SERIAL PRIMARY KEY,
                client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                label      TEXT NOT NULL,
                value      TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            -- Websites/funnels built for a client (e.g. a Meta-ads funnel
            -- deployed via the funnel-building skill) — shown in that
            -- client's own portal under a "Website" tab. View/conversion
            -- stats are read from content_view_events (source=
            -- 'client_website', content_key = this row's id as text) rather
            -- than a dedicated events table, reusing the same tracking
            -- pipeline the VSL/outreach-video funnels already use.
            CREATE TABLE IF NOT EXISTS client_websites (
                id         SERIAL PRIMARY KEY,
                client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                label      TEXT NOT NULL,
                url        TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            ALTER TABLE watch_videos ADD COLUMN IF NOT EXISTS contact_id TEXT REFERENCES contacts(id) ON DELETE SET NULL;
            ALTER TABLE watch_videos ALTER COLUMN github_path DROP NOT NULL;
            ALTER TABLE watch_videos ADD COLUMN IF NOT EXISTS r2_key TEXT;
            CREATE INDEX IF NOT EXISTS idx_content_view_events_lookup ON content_view_events (source, content_key, contact_id);
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS guide_progress JSONB NOT NULL DEFAULT '{}';
            -- Marketing Setup v2 (setup_steps.py, 2026-11-16): growth = ads,
            -- voice agent, DMs, organic; foundations = text agent,
            -- reactivation, follow-up + booking funnel, no ads.
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS service_package TEXT NOT NULL DEFAULT 'growth';
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS meta_form_id TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS setup_test JSONB NOT NULL DEFAULT '{}';
            -- Client's own funnel host (e.g. go.clientdomain.com), served by main.py's funnel_host_router
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS funnel_domain TEXT;
            -- Client's own booking-link host (e.g. book.clientdomain.com), proxied by the
            -- client-funnels Vercel project; live_at = guide_autocheck saw it serve their page.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS booking_domain TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS reminder_window_hours INTEGER[];
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS booking_domain_live_at TIMESTAMPTZ;
            -- Client's SMS Terms & Privacy page (A2P 10DLC), linked from the booking page's text-consent checkbox
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS sms_terms_url TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS response_ai_enabled BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS response_ai_context TEXT;
            -- Ordered array of short stage descriptions ("first text" through
            -- "fifth text" in the admin UI) — a loose conversational arc the
            -- agent tries to progress through, not a rigid state machine (it
            -- still answers off-script questions first). See response_ai.py.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS response_ai_sequence JSONB NOT NULL DEFAULT '[]';
            -- Guardrails: 0 delay / NULL max_words = no limit. response_ai_max_chars
            -- (character-based) was replaced by response_ai_max_words (word-based,
            -- reads more naturally for a length rule) before real use — left in
            -- place unused rather than dropped.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS response_ai_min_delay_seconds INTEGER NOT NULL DEFAULT 0;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS response_ai_max_chars INTEGER;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS response_ai_max_words INTEGER;
            -- Freeform "read these before every reply" guardrails, in the
            -- admin's own words — separate from response_ai_context (the
            -- business knowledge) so the two don't get muddled together.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS response_ai_rules TEXT;
            -- client_autosetup.py's per-step outcome of the automatic
            -- Marketing Setup run fired when a deal is marked Closed:
            -- {"state", "started_at", "finished_at", "steps": {key: {status, detail}}}.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS autosetup JSONB NOT NULL DEFAULT '{}';
            -- Auto-built client funnels (client_autosetup.py): the client whose
            -- Calendly the page's /lp/{slug}/book CTA redirects to.
            ALTER TABLE landing_pages ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES clients(id) ON DELETE SET NULL;
            -- Calendly Personal Access Token, generated by the client (or
            -- Dylan once added as an admin on their account) from their own
            -- Calendly settings — read-only use, see calendly_integration.py.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS calendly_api_token TEXT;
            -- The specific event type this client's agent should check —
            -- required, not inferred. A token generated by an admin who
            -- manages multiple clients' Calendly accounts (Dylan's own
            -- case: one token sees both his own event types and a client's)
            -- can see event types belonging to OTHER people entirely, so
            -- "just take whichever one comes back first" is unsafe once
            -- more than one client shares that ambiguity. Stores the
            -- client's actual scheduling_url (their public booking link,
            -- e.g. https://calendly.com/name/event-slug) rather than an
            -- opaque Calendly URI, since that's what an admin already has
            -- on hand and can visually verify is the right one.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS calendly_event_type_url TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS meta_pixel_id TEXT;
            -- Meta ad account (act_XXXXXXXXX, digits only stored here) and
            -- Facebook Page ID for this client — meta_ads.py's spend sync
            -- reads the former, routers/meta_lead_webhooks.py resolves an
            -- inbound Lead Ads webhook's page_id to a client via the latter.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS meta_ad_account_id TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS meta_page_id TEXT;
            -- Voice calling for the client portal's "Call" button
            -- (client_dialer.py) — a Twilio Access Token is scoped to one
            -- Account SID + one API Key + one TwiML App SID, none of which
            -- exist per-subaccount until provision_client_number() creates
            -- them (see client_sms.py).
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS twilio_twiml_app_sid TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS twilio_api_key_sid TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS twilio_api_key_secret TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_channel_last_read_at TIMESTAMPTZ;
            -- Per-step sent tracking for client_appointment_reminders.py's
            -- scheduled 24h/day-of reminder sends to a CLIENT's own lead
            -- (client_sequence_steps sequence_key='appointment_reminder'),
            -- keyed by that step's step_order as a string (e.g. {"0": "<ts>"}
            -- once the 24h step has gone out). A JSONB map rather than fixed
            -- named columns (unlike reminder_24h/6h/1h_sent_at above) since a
            -- client can have any number of appointment_reminder steps, not
            -- a fixed 3.
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS reminder_steps_sent JSONB NOT NULL DEFAULT '{}';
            -- The Calendly scheduled_event URI a booking came from (NULL for
            -- manually-entered/AI-booked appointments) — lets an inbound
            -- invitee.canceled webhook find and cancel the matching row
            -- instead of requiring a manual cancel. See
            -- routers/calendly_webhooks.py.
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS calendly_event_uri TEXT;
            -- Dylan's own sales-pipeline call artifacts (internal
            -- AppointmentsPanel only, never surfaced in the client portal):
            -- a pasted link to the call recording, and a link to the
            -- discovery/question form Dylan filled out for that specific
            -- prospect. Both free-text URLs, set manually from the outcome
            -- card alongside pricing/call_length.
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS call_recording_url TEXT;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS question_form_url TEXT;
            -- Which of Dylan's own Calendly links a booking came through:
            -- 'discovery' (sales call — the only type counted in sales
            -- analytics), 'onboarding' or 'launch' (client calls). Set by
            -- routers/calendly_webhooks.py from the event type's name;
            -- split into separate panels on the Appointments tab.
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS call_type TEXT NOT NULL DEFAULT 'discovery';
            -- Whether a content_view_events row (a client funnel's page view,
            -- or its eventual booking conversion) is attributable to Meta
            -- (Facebook/Instagram), so a client's Website tab can report
            -- "viewers/bookings from Meta" instead of just total traffic.
            -- 'view' rows get this straight from the browser (fbclid param
            -- or a facebook.com/instagram.com referrer, see the funnel
            -- page's tracking snippet); 'conversion' rows get it from
            -- Calendly's own tracking.utm_content echo, since the actual
            -- booking completes on Calendly's domain, not ours — see
            -- routers/calendly_webhooks.py's _handle_invitee_created.
            ALTER TABLE content_view_events ADD COLUMN IF NOT EXISTS from_meta BOOLEAN;
            -- Fourth single free-text resource field alongside ads_manager/
            -- registrar/hosting (see clients.py's "Per-client resources"
            -- comment) — the client's funnel/landing-page link, promoted
            -- out of the freeform "Other Resources" list into its own field
            -- since every client has at most one of these too.
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS funnel_resource TEXT;
            -- Fifth: the client's scheduling/booking software (link or
            -- login notes). Manual only, not touched by the autofill.
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS scheduling_resource TEXT;
            -- What client_resources_autofill.py last wrote into each of the
            -- four resource fields ({field: {value, priority, source, at}}),
            -- so it only ever rewrites a field still holding its own value
            -- and never a manual entry.
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS resource_autofill JSONB NOT NULL DEFAULT '{}';
            -- Per-message on/off for a client's sequences (Sequences tab, admin
            -- and portal). Every sender reads only enabled steps.
            ALTER TABLE client_sequence_steps ADD COLUMN IF NOT EXISTS enabled BOOLEAN NOT NULL DEFAULT true;
            -- Last authenticated GoHighLevel booking webhook for this client
            -- (routers/ghl_webhooks.py) — proof the GHL workflow is live.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS ghl_last_webhook_at TIMESTAMPTZ;
            -- GHL Private Integration token (ghl_integration.py): lets the client's
            -- AI agent see real open slots and book onto their GHL calendar.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS ghl_api_token TEXT;
        """)
        # One-time cleanup: an earlier deploy briefly seeded these 6 rows
        # into onboarding_action_items (the client-completed "Next Steps"
        # checklist) by mistake — they belong in launch_checklist_items (the
        # agency-completed "To Do" checklist) below instead. Matched by exact
        # title; harmless no-op once removed / if never present.
        await conn.execute(
            """
            DELETE FROM onboarding_action_items WHERE title IN (
                'Set up client portal', 'Set up email marketing', 'Set up SMS marketing',
                'Set up response AI', 'Create landing page', 'Create paid ad creatives'
            )
            """
        )
        # Seed the default Prelaunch launch checklist once, on a fresh table
        # only — never re-runs once any item exists, so it won't clobber
        # items an admin has since edited/deleted/reordered.
        await conn.execute(
            """
            INSERT INTO launch_checklist_items (title, phase, sort_order)
            SELECT title, 'prelaunch', ord FROM (VALUES
                ('Set up client portal', 0),
                ('Set up SMS marketing', 2),
                ('Set up response AI', 3),
                ('Create landing page', 4),
                ('Create paid ad creatives', 5)
            ) AS seed(title, ord)
            WHERE NOT EXISTS (SELECT 1 FROM launch_checklist_items)
            """
        )
        # Seed default consultation sequence copy for any client that has
        # none yet — covers both existing clients (first run after this
        # table shipped) and, going forward, routers/clients.py's
        # create_client() calls the same seed inline for brand-new ones.
        # Never touches a client that already has rows here, so admin edits
        # are never clobbered.
        await conn.execute(
            """
            INSERT INTO client_sequence_steps (client_id, sequence_key, step_order, label, channel, subject, body)
            SELECT c.id, s.sequence_key, s.step_order, s.label, s.channel, s.subject, s.body
            FROM clients c
            CROSS JOIN (VALUES
                ('appointment_reminder', 0, '24 Hour Reminder (SMS)', 'sms', NULL,
                 'Hi {first_name}, a friendly reminder about your free consultation with {business} tomorrow, {date} at {time}. We''ll call you at this number. Reply CONFIRM to confirm, or let us know if you need to reschedule.'),
                ('appointment_reminder', 2, '6 Hour Reminder (SMS)', 'sms', NULL,
                 'Hi {first_name}, just a reminder, your consultation with {business} is today at {time}. We''ll give you a call at this number. Talk soon!'),
                ('no_show', 0, 'Touch 1 (SMS)', 'sms', NULL,
                 'Hi {first_name}, sorry we missed you for your consultation with {business} today. No worries, these things happen! Reply here or give us a call and we''ll find a new time that works for you.'),
                ('cancellation', 0, 'Touch 1 (SMS)', 'sms', NULL,
                 'Hi {first_name}, we''ve canceled your consultation as requested. Whenever you''re ready, just reply here or give us a call to grab a new time.')
            ) AS s(sequence_key, step_order, label, channel, subject, body)
            WHERE NOT EXISTS (SELECT 1 FROM client_sequence_steps WHERE client_id = c.id)
            """
        )
        # Booking Confirmation (step_order -2) for every client that has
        # appointment reminders but no confirmation step yet (2026-11-16).
        await conn.execute(
            """
            INSERT INTO client_sequence_steps (client_id, sequence_key, step_order, label, channel, subject, body)
            SELECT c.id, 'appointment_reminder', -2, 'Booking Confirmation (SMS)', 'sms', NULL,
                   'Hi {first_name}, you''re booked with {business} on {date} at {time}. {contact}'
            FROM clients c
            WHERE EXISTS (SELECT 1 FROM client_sequence_steps WHERE client_id = c.id AND sequence_key = 'appointment_reminder')
            AND NOT EXISTS (SELECT 1 FROM client_sequence_steps WHERE client_id = c.id AND sequence_key = 'appointment_reminder' AND step_order < 0)
            """
        )
        # Backfill Touch 2/Touch 3 steps (step_order 2-5) for existing
        # clients whose no_show/cancellation sequences were seeded before
        # this build, back when they were one-shot (Touch 1 only). The
        # blanket seed above only fires for a client with zero rows, so it
        # never reaches these — this backfill is scoped per sequence_key
        # instead (WHERE NOT EXISTS a step_order=2 row for that specific
        # sequence), and never touches a client who already has Touch 2/3
        # rows (e.g. from an admin edit or a re-run).
        await conn.execute(
            """
            INSERT INTO client_sequence_steps (client_id, sequence_key, step_order, label, channel, subject, body)
            SELECT c.id, s.sequence_key, s.step_order, s.label, s.channel, s.subject, s.body
            FROM clients c
            CROSS JOIN (VALUES
                ('no_show', 2, 'Touch 2 (SMS)', 'sms', NULL,
                 'Hi {first_name}, still happy to get you back on the schedule at {business} whenever works for you — just reply here or give us a call.'),
                ('no_show', 4, 'Touch 3 (SMS)', 'sms', NULL,
                 '{first_name}, going to close out your file at {business} unless I hear back — no pressure either way, just let us know.'),
                ('cancellation', 2, 'Touch 2 (SMS)', 'sms', NULL,
                 'Hi {first_name}, if timing''s better now, still happy to get you a new time at {business} — just reply here or give us a call.'),
                ('cancellation', 4, 'Touch 3 (SMS)', 'sms', NULL,
                 '{first_name}, going to close out your file at {business} unless I hear back — no pressure either way, just let us know.')
            ) AS s(sequence_key, step_order, label, channel, subject, body)
            WHERE EXISTS (SELECT 1 FROM client_sequence_steps WHERE client_id = c.id AND sequence_key = s.sequence_key)
            AND NOT EXISTS (SELECT 1 FROM client_sequence_steps WHERE client_id = c.id AND sequence_key = s.sequence_key AND step_order = s.step_order)
            """
        )
        # Client no-show/cancellation touches were labeled Touch 1/3/4 (copied
        # from Dylan's own drips), which reads as a missing Touch 2 in the
        # client portal. Relabel from step_order (0-1 -> 1, 2-3 -> 2, 4-5 -> 3)
        # so it's idempotent; only touches labels still in the default
        # "Touch N (SMS|Email)" shape, never a custom label an admin wrote.
        await conn.execute(
            r"""
            UPDATE client_sequence_steps
            SET label = 'Touch ' || (step_order / 2 + 1) || CASE WHEN channel = 'sms' THEN ' (SMS)' ELSE ' (Email)' END
            WHERE sequence_key IN ('no_show', 'cancellation')
              AND label ~ '^Touch [0-9]+ \((SMS|Email)\)$'
              AND label <> 'Touch ' || (step_order / 2 + 1) || CASE WHEN channel = 'sms' THEN ' (SMS)' ELSE ' (Email)' END
            """
        )
        # Real clients' portals must never touch DigiGrowth's own shared
        # Twilio/Gmail credentials (real calling, real SMS/email send) — only
        # a client explicitly flagged is_test can. Backfill the one
        # pre-existing self-test client by name; idempotent (WHERE NOT
        # is_test), safe to run every startup.
        await conn.execute(
            "UPDATE clients SET is_test = true WHERE name = 'DigiGrowth Test' AND NOT is_test"
        )
        # Same "stub what needs real per-client credentials" pattern as
        # Twilio/Gmail: no real client has connected their own Calendly yet,
        # so calendly_url stays NULL for everyone except the self-test
        # client, which reuses Dylan's own booking page (the
        # same CALENDLY_URL the OS's BookingModal.jsx uses) since it's
        # Dylan's own account either way. Idempotent, safe every startup.
        await conn.execute(
            "UPDATE clients SET calendly_url = 'https://booking.digigrowthllc.com/discovery-call' "
            "WHERE name = 'DigiGrowth Test' AND calendly_url IS NULL"
        )
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_sms_messages_stage ON sms_messages(stage) WHERE stage IS NOT NULL;
            -- The Inbox list looks up each conversation's latest/unread message by
            -- phone (SMS) and thread_id (email); without these every 15s poll
            -- scanned the whole messages table once per conversation.
            CREATE INDEX IF NOT EXISTS idx_sms_messages_phone_sent ON sms_messages(phone, sent_at DESC);
            CREATE INDEX IF NOT EXISTS idx_email_messages_thread_sent ON email_messages(thread_id, sent_at DESC);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_email_messages_tracking_token ON email_messages(tracking_token) WHERE tracking_token IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS idx_sms_sequences_single_default ON sms_sequences (is_default) WHERE is_default;
            CREATE UNIQUE INDEX IF NOT EXISTS idx_cold_call_scripts_single_default ON cold_call_scripts (is_default) WHERE is_default;
            CREATE INDEX IF NOT EXISTS idx_contacts_client ON contacts(client_id) WHERE client_id IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_sms_conversations_client ON sms_conversations(client_id) WHERE client_id IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_email_conversations_client ON email_conversations(client_id) WHERE client_id IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_ad_campaign_stats_client ON ad_campaign_stats(client_id, stat_date);
        """)
        # One-time migration: the old single-value 'interested' disposition becomes
        # the new stage_interested checkbox (manually set, since a human set it).
        await conn.execute("""
            UPDATE sms_conversations
            SET stage_interested = true, stage_interested_manual = true, disposition = NULL
            WHERE disposition = 'interested'
        """)
        # One-time cleanup: the DM Follow-Up sequence's enrollment gate
        # (dm_followup_enrolled_at) shipped 12 minutes after the sequence
        # itself, so the ungated poller ran at least once and could have set
        # anchor/touch state (even sent Touch 1) on pre-existing DM-Reached
        # conversations that were never actually enrolled. Clear that leftover
        # state so a later legitimate re-enrollment (unchecking/rechecking DM
        # Reached) starts from a clean slate instead of inheriting stale
        # timestamps that could make Touch 2/3 fire early. Idempotent and
        # permanently safe to leave here — current code can never produce
        # anchor/touch state on an unenrolled row, so this only ever matches
        # that one historical window.
        await conn.execute("""
            UPDATE sms_conversations
            SET dm_followup_anchor_at = NULL, dm_followup_touch1_sent_at = NULL,
                dm_followup_touch2_sent_at = NULL, dm_followup_touch3_sent_at = NULL
            WHERE dm_followup_enrolled_at IS NULL AND dm_followup_anchor_at IS NOT NULL
        """)
        # One-time cleanup (2026-09-22): DM Follow-Up enrollment used to be
        # tied to the "DM Reached" analytics checkbox — checking/unchecking
        # it was the only way to start/stop the sequence, which forced reps
        # to corrupt analytics just to stop an unwanted cycle. Enrollment is
        # now its own control (POST /inbox/contact/{id}/dm-followup — see
        # dm_followup_sequence.py's module docstring) that refuses to enroll
        # anyone already dispositioned, but that guard only applies to NEW
        # enrollments going forward. Any contact already booked/not-interested
        # under the old coupled logic could still be sitting "enrolled" from
        # before this shipped — this clears that stale enrollment (and any
        # in-flight cycle) for every already-dispositioned row, once.
        await conn.execute("""
            UPDATE sms_conversations
            SET dm_followup_enrolled_at = NULL, dm_followup_anchor_at = NULL,
                dm_followup_touch1_sent_at = NULL, dm_followup_touch2_sent_at = NULL,
                dm_followup_touch3_sent_at = NULL
            WHERE disposition IS NOT NULL AND dm_followup_enrolled_at IS NOT NULL
        """)
        # One-time backfill (2026-09-22): assigning an SMS campaign from the
        # contact card used to only set contacts.pending_sms_campaign_id when
        # the contact had never been texted yet (no sms_conversations row) —
        # a value analytics.py's _sms_metrics never reads at all (it only
        # counts sms_conversations.campaign_id), so the assignment stayed
        # invisible to Analytics indefinitely despite the UI showing it as
        # assigned (labeled "(pending)"). routers/campaigns.py's
        # assign_contact_campaign() now creates that sms_conversations row
        # immediately instead, but only going forward — this backfill applies
        # the same fix to every contact already sitting in that stuck state:
        # for any contact with pending_sms_campaign_id set, a phone on file,
        # and still no sms_conversations row, create one now with campaign_id
        # already set (empty message history — a tracking record, not an
        # enrollment into any send sequence) and clear the pending marker.
        # A contact with pending_sms_campaign_id set but NO phone (e.g. a
        # phone-less Calendly self-booking) has no channel to create this
        # row against and is left as-is — assign_contact_campaign() now
        # refuses that case outright going forward rather than leaving it
        # silently pending, but there's nothing to backfill for one that's
        # already in that state.
        await conn.execute("""
            INSERT INTO sms_conversations (contact_id, phone, campaign_id)
            SELECT c.id, c.phone, c.pending_sms_campaign_id
            FROM contacts c
            WHERE c.pending_sms_campaign_id IS NOT NULL
              AND c.phone IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM sms_conversations sc WHERE sc.contact_id = c.id)
            ON CONFLICT (phone) DO UPDATE SET campaign_id = EXCLUDED.campaign_id, updated_at = now()
        """)
        await conn.execute("""
            UPDATE contacts SET pending_sms_campaign_id = NULL
            WHERE pending_sms_campaign_id IS NOT NULL AND phone IS NOT NULL
        """)
        # One-time backfill for the new "only ever send each touch once"
        # lifetime cap: the *_ever_sent_at columns didn't exist until now, so
        # any touch a prospect already received under the old (resettable)
        # behavior needs to be backfilled as "ever sent" -- otherwise the
        # very first new silence cycle after this ships would treat their
        # already-delivered touches as never-sent and send them again.
        # Idempotent -- only fills rows still NULL.
        await conn.execute("""
            UPDATE sms_conversations
            SET dm_followup_touch1_ever_sent_at = COALESCE(dm_followup_touch1_ever_sent_at, dm_followup_touch1_sent_at),
                dm_followup_touch2_ever_sent_at = COALESCE(dm_followup_touch2_ever_sent_at, dm_followup_touch2_sent_at),
                dm_followup_touch3_ever_sent_at = COALESCE(dm_followup_touch3_ever_sent_at, dm_followup_touch3_sent_at)
            WHERE dm_followup_touch1_sent_at IS NOT NULL OR dm_followup_touch2_sent_at IS NOT NULL
               OR dm_followup_touch3_sent_at IS NOT NULL
        """)
        # One-time backfill: is_automated didn't exist until every automated
        # sequence module already had weeks of send history, so every one of
        # those historical rows defaulted to is_automated=false and kept
        # inflating Total Outreach even after the exclusion shipped (a rep
        # correctly reported "still says 92" right after this went live).
        # Each sequence's stage tag is a reliable, already-unique fingerprint
        # for which rows are automated — see no_show_sequence.py/
        # cancel_sequence.py/dm_followup_sequence.py/reminder_engine.py's
        # _send_touch()/_send_instance() calls for the exact tag patterns.
        # Idempotent — only ever touches rows still (incorrectly) false.
        await conn.execute("""
            UPDATE sms_messages
            SET is_automated = true
            WHERE NOT is_automated AND (
                stage LIKE 'no_show_touch%' OR stage LIKE 'cancel_touch%' OR
                stage LIKE 'dm_followup_touch%' OR stage LIKE 'reminder_%' OR
                stage = 'reschedule_confirmation'
            )
        """)
        # One-time backfill: mark pre-existing /newsletter/test-send rows (sent
        # before is_test existed) so they retroactively drop out of analytics —
        # otherwise a self-opened diagnostic send keeps skewing open rate even
        # after the fix, since new rows alone wouldn't touch already-recorded ones.
        await conn.execute("""
            UPDATE email_messages em
            SET is_test = true
            FROM contacts c
            WHERE em.contact_id = c.id
              AND c.business = 'Newsletter Test' AND c.owner = 'Test Recipient'
              AND NOT em.is_test
        """)
        # Sync backfill: campaigns.py::assign_contact_campaign now backfills a
        # contact's whole outbound message history into a campaign at assign
        # time, but that only covers assignments made after that fix shipped —
        # conversations tagged before it (CRM campaign_id set, but messages
        # left untouched) need the same sync applied once here. Idempotent —
        # a no-op once every message already matches its conversation's tag.
        await conn.execute("""
            UPDATE sms_messages sm
            SET campaign_id = sc.campaign_id
            FROM sms_conversations sc
            WHERE sm.contact_id = sc.contact_id AND sc.campaign_id IS NOT NULL
              AND sm.direction = 'outbound' AND sm.campaign_id IS DISTINCT FROM sc.campaign_id
        """)
        await conn.execute("""
            UPDATE email_messages em
            SET campaign_id = ec.campaign_id
            FROM email_conversations ec
            WHERE em.contact_id = ec.contact_id AND ec.campaign_id IS NOT NULL
              AND em.direction = 'outbound' AND em.campaign_id IS DISTINCT FROM ec.campaign_id
        """)
        # One-time backfill: stage_initial_outreach didn't exist before this
        # migration, so every conversation that already has an outbound
        # message needs it retroactively set — otherwise campaign analytics
        # (which read this flag, not raw message counts — see
        # analytics.py::_sms_metrics) would show 0 initial outreach for every
        # prospect contacted before this column existed.
        await conn.execute("""
            UPDATE sms_conversations sc
            SET stage_initial_outreach = true
            WHERE NOT stage_initial_outreach
              AND EXISTS (
                  SELECT 1 FROM sms_messages sm
                  WHERE sm.contact_id = sc.contact_id AND sm.direction = 'outbound'
              )
        """)
        # One-time migration: SMS Sequence moved from a single global template
        # (dialer_settings seq_* keys) to the sms_sequences table (multiple
        # named sequences, one default at a time — see routers/sms_sequences.py).
        # Seed the user's existing sequence content as the first row so it
        # isn't lost. Guarded on sms_sequences being empty so this only ever
        # runs once, on first boot after this table was introduced; the old
        # dialer_settings seq_*/sequence_category rows are left in place
        # afterward (unused, harmless).
        existing_sequence_count = await conn.fetchval("SELECT count(*) FROM sms_sequences")
        if existing_sequence_count == 0:
            seq_rows = await conn.fetch(
                "SELECT key, value FROM dialer_settings WHERE key LIKE 'seq_%' OR key = 'sequence_category'"
            )
            seq_values = {r["key"]: r["value"] for r in seq_rows}
            if seq_values:
                await conn.execute(
                    """
                    INSERT INTO sms_sequences
                        (name, category, is_default, curiosity_opener, relevance, guarantee, ask, cta)
                    VALUES ('Default SMS Sequence', $1, true, $2, $3, $4, $5, $6)
                    """,
                    seq_values.get("sequence_category") or "General",
                    seq_values.get("seq_curiosity_opener") or "",
                    seq_values.get("seq_relevance") or "",
                    seq_values.get("seq_guarantee") or "",
                    seq_values.get("seq_ask") or "",
                    seq_values.get("seq_cta") or "",
                )
        # One-time migration: the dialer's Call Script moved from a single
        # global flat 'call_script' key (dialer_settings) to the
        # cold_call_scripts table (multiple named scripts, one default at a
        # time — see routers/cold_call_scripts.py). The old flat script had
        # no section structure, so it's seeded into main_body (the closest
        # fit) rather than split across opener/intro/close. Guarded on
        # cold_call_scripts being empty so this only ever runs once.
        existing_script_count = await conn.fetchval("SELECT count(*) FROM cold_call_scripts")
        if existing_script_count == 0:
            old_script = await conn.fetchval(
                "SELECT value FROM dialer_settings WHERE key = 'call_script'"
            )
            if old_script:
                await conn.execute(
                    """
                    INSERT INTO cold_call_scripts (name, category, is_default, main_body)
                    VALUES ('Default Call Script', 'General', true, $1)
                    """,
                    old_script,
                )
        # One-time seed: email stats reset floor, requested 2026-09-01 after
        # historical email data turned out to be unreliable — email analytics
        # (routers/analytics.py::_email_metrics) now clamp `since` to this
        # date, so "All Time" effectively means "since this date" going
        # forward instead of true all-time. ON CONFLICT DO NOTHING makes this
        # genuinely one-time: it sets the floor to "yesterday" the first time
        # this migration runs and is never overwritten by a later deploy.
        await conn.execute("""
            INSERT INTO dialer_settings (key, value, updated_at)
            VALUES ('email_stats_reset_at', to_char(date_trunc('day', now() - interval '1 day'), 'YYYY-MM-DD"T"HH24:MI:SS"Z"'), now())
            ON CONFLICT (key) DO NOTHING
        """)
        # Client marketing infrastructure — deliberately separate from
        # everything above. Everything above (contacts.client_id,
        # sms_conversations, email_messages, campaigns, etc.) is DigiGrowth's
        # own outreach machinery, gated so only an is_test client can touch
        # DigiGrowth's shared Twilio/Gmail credentials. This block is the
        # opposite: it provisions each real client's OWN Twilio number, own
        # self-built AI response agent
        # (response_ai.py), own landing page, and own ad creatives —
        # infrastructure that belongs to the client, not to DigiGrowth, and
        # must never share a table or a send credential with the internal
        # outreach system above.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS client_marketing_config (
                client_id              INTEGER PRIMARY KEY REFERENCES clients(id) ON DELETE CASCADE,
                twilio_subaccount_sid  TEXT,
                twilio_number          TEXT,
                landing_page_url       TEXT,
                meta_pixel_id          TEXT,
                ad_creative_status     JSONB NOT NULL DEFAULT '{}',
                updated_at             TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            -- The client's own outbound SMS sequence template, shaped like
            -- sms_sequences.py's stage model but intentionally a separate
            -- table — this is the client's message to their own prospects,
            -- never DigiGrowth's.
            CREATE TABLE IF NOT EXISTS client_sms_sequences (
                id                SERIAL PRIMARY KEY,
                client_id         INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                curiosity_opener  TEXT NOT NULL DEFAULT '',
                relevance         TEXT NOT NULL DEFAULT '',
                guarantee         TEXT NOT NULL DEFAULT '',
                ask               TEXT NOT NULL DEFAULT '',
                cta               TEXT NOT NULL DEFAULT '',
                updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE(client_id)
            );

            -- Internal (DigiGrowth-owned) cold-outreach email infrastructure
            -- — NOT client-owned, and deliberately separate from
            -- client_marketing_config. These are dedicated
            -- mailboxes on subdomains of digigrowthllc.com used to send the
            -- email_handoff_sequence.py 3-touch sequence, auto-routed per
            -- lead by MX-detecting whether the recipient is Google- or
            -- Microsoft-hosted (see email_identities.py). No fixed count —
            -- rows are added one at a time via the admin UI as mailboxes are
            -- provisioned.
            CREATE TABLE IF NOT EXISTS email_send_identities (
                id                  SERIAL PRIMARY KEY,
                provider            TEXT NOT NULL,              -- 'google' | 'microsoft'
                domain              TEXT NOT NULL,
                mailbox_email       TEXT NOT NULL UNIQUE,
                display_name        TEXT,
                oauth_refresh_token TEXT,
                ms_tenant_id        TEXT,                        -- Microsoft-only
                status              TEXT NOT NULL DEFAULT 'warming',  -- 'warming' | 'active' | 'paused' | 'partner' (warm-up receive/reply only, never cold-sends)
                activated_at        TIMESTAMPTZ,
                send_cursor         INTEGER NOT NULL DEFAULT 0,
                email_sync_last_ts  INTEGER NOT NULL DEFAULT 0,  -- inbox-poll cursor, mirrors client_marketing_config.email_sync_last_ts
                created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_email_send_identities_provider_status
                ON email_send_identities(provider, status);

            -- Per-identity warm-up ramp state: this engine cross-warms
            -- identities against EACH OTHER with real threaded opener+reply
            -- email exchanges — see identity_warmup.py.
            CREATE TABLE IF NOT EXISTS identity_warmup (
                identity_id     INTEGER PRIMARY KEY REFERENCES email_send_identities(id) ON DELETE CASCADE,
                status          TEXT NOT NULL DEFAULT 'not_started',  -- 'not_started' | 'running' | 'complete'
                started_at      TIMESTAMPTZ,
                completed_at    TIMESTAMPTZ,
                current_day     INTEGER NOT NULL DEFAULT 0,
                sent_today      INTEGER NOT NULL DEFAULT 0,
                replied_today   INTEGER NOT NULL DEFAULT 0,
                last_sent_date  DATE,
                last_sent_at    TIMESTAMPTZ,
                partner_cursor  INTEGER NOT NULL DEFAULT 0,
                updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE TABLE IF NOT EXISTS identity_warmup_log (
                id                   SERIAL PRIMARY KEY,
                from_identity_id     INTEGER NOT NULL REFERENCES email_send_identities(id) ON DELETE CASCADE,
                to_identity_id       INTEGER NOT NULL REFERENCES email_send_identities(id) ON DELETE CASCADE,
                day_number           INTEGER NOT NULL,
                direction            TEXT NOT NULL,               -- 'opener' | 'reply'
                thread_key           TEXT NOT NULL,
                provider_message_id  TEXT,
                sent_at              TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_identity_warmup_log_from ON identity_warmup_log(from_identity_id, sent_at DESC);
            CREATE INDEX IF NOT EXISTS idx_identity_warmup_log_thread ON identity_warmup_log(thread_key);
            -- Instantly-style warm-up (2026-10-29): per-message content,
            -- thread turn, and where it landed at the recipient (placement =
            -- 'inbox' | 'promotions' | 'spam'), which drives the health score.
            ALTER TABLE identity_warmup_log ADD COLUMN IF NOT EXISTS subject TEXT;
            ALTER TABLE identity_warmup_log ADD COLUMN IF NOT EXISTS body TEXT;
            ALTER TABLE identity_warmup_log ADD COLUMN IF NOT EXISTS turn INTEGER NOT NULL DEFAULT 1;
            ALTER TABLE identity_warmup_log ADD COLUMN IF NOT EXISTS planned_turns INTEGER;
            ALTER TABLE identity_warmup_log ADD COLUMN IF NOT EXISTS placement TEXT;
            ALTER TABLE identity_warmup_log ADD COLUMN IF NOT EXISTS received_at TIMESTAMPTZ;
            ALTER TABLE identity_warmup_log ADD COLUMN IF NOT EXISTS received_message_id TEXT;
            ALTER TABLE identity_warmup_log ADD COLUMN IF NOT EXISTS rescued BOOLEAN NOT NULL DEFAULT false;
            CREATE INDEX IF NOT EXISTS idx_identity_warmup_log_received ON identity_warmup_log(from_identity_id, received_at DESC);
            -- Pre-2026-10-29 replies were always the 2nd message of a thread.
            UPDATE identity_warmup_log SET turn = 2
                WHERE direction = 'reply' AND turn = 1 AND planned_turns IS NULL;
            -- Daily health check results (identity_warmup.run_health_check).
            ALTER TABLE email_send_identities ADD COLUMN IF NOT EXISTS health_score NUMERIC;
            ALTER TABLE email_send_identities ADD COLUMN IF NOT EXISTS health_samples INTEGER;
            ALTER TABLE email_send_identities ADD COLUMN IF NOT EXISTS promotions_rate NUMERIC;
            ALTER TABLE email_send_identities ADD COLUMN IF NOT EXISTS bounce_rate NUMERIC;
            ALTER TABLE email_send_identities ADD COLUMN IF NOT EXISTS health_checked_at TIMESTAMPTZ;
            ALTER TABLE email_send_identities ADD COLUMN IF NOT EXISTS demoted_at TIMESTAMPTZ;
            ALTER TABLE email_send_identities ADD COLUMN IF NOT EXISTS demoted_reason TEXT;
            -- Free pre-send address checks (email_verify.py): why a Touch 1
            -- was never sent.
            ALTER TABLE email_handoff_state ADD COLUMN IF NOT EXISTS skip_reason TEXT;

            -- DMARC report summaries for the outreach domains, parsed by the
            -- EA Daily Briefing out of the DMARC emails landing in
            -- dylanrg@digigrowthllc.com and relayed in via GitHub (see
            -- domain_health.py). One row per (domain, reporter, report
            -- window); re-ingesting the same report upserts.
            CREATE TABLE IF NOT EXISTS domain_health_reports (
                id              SERIAL PRIMARY KEY,
                domain          TEXT NOT NULL,
                reporter        TEXT NOT NULL,             -- e.g. 'Postmark', 'google.com', 'Outlook.com'
                period_start    DATE NOT NULL,
                period_end      DATE NOT NULL,
                total_messages  INTEGER,
                dmarc_pass      INTEGER,
                dmarc_fail      INTEGER,
                spf_pass        INTEGER,
                dkim_pass       INTEGER,
                sources         JSONB NOT NULL DEFAULT '[]',  -- [{source, count, spf, dkim, dmarc}]
                notes           TEXT,
                email_subject   TEXT,
                received_at     TIMESTAMPTZ,
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE(domain, reporter, period_start, period_end)
            );
            CREATE INDEX IF NOT EXISTS idx_domain_health_reports_domain ON domain_health_reports(domain, period_end DESC);

            -- Which identity touch1 sent from, so touch2/3 reuse it for
            -- thread continuity. Added here (not in the earlier ALTER
            -- block) since it references email_send_identities, created
            -- just above in this same statement.
            ALTER TABLE email_handoff_state ADD COLUMN IF NOT EXISTS identity_id INTEGER REFERENCES email_send_identities(id) ON DELETE SET NULL;

            -- Out-of-office/autoresponder inbound (see
            -- email_identities._is_auto_reply) — excluded from the Email
            -- Handoff reply-stop check so an OOO doesn't kill the sequence.
            -- The backfill UPDATE catches OOOs stored before this column
            -- existed; idempotent, cheap (inbound identity rows only).
            ALTER TABLE email_messages ADD COLUMN IF NOT EXISTS is_auto_reply BOOLEAN NOT NULL DEFAULT false;
            UPDATE email_messages SET is_auto_reply = true
            WHERE direction = 'inbound' AND NOT is_auto_reply AND thread_id LIKE 'identity-%'
              AND (subject ~* '^\\s*(automatic reply|auto[- ]?reply|autoreply|auto:|out of (the )?office)'
                   OR left(body, 600) ~* 'out of (the )?office|i am currently out|limited access to (my )?e-?mail');

            -- Set when a prospect is pulled out of the Email Handoff sequence
            -- from the Outreach Templates "View Active Prospects" queue
            -- (DELETE /api/dialer/email-handoff-active/{contact_id}).
            -- Re-enrolling clears it. See email_handoff_sequence.enroll().
            ALTER TABLE email_handoff_state ADD COLUMN IF NOT EXISTS stopped_at TIMESTAMPTZ;

            -- Personalized outreach video for the {loom} merge field, built
            -- server-side by outreach_video.py (site screenshot + headcam
            -- bubble -> R2 -> /watch/<slug>). loom_started_at doubles as a
            -- claim so a crashed run is retried after a timeout.
            ALTER TABLE email_handoff_state ADD COLUMN IF NOT EXISTS loom_url TEXT;
            ALTER TABLE email_handoff_state ADD COLUMN IF NOT EXISTS loom_attempts INTEGER NOT NULL DEFAULT 0;
            ALTER TABLE email_handoff_state ADD COLUMN IF NOT EXISTS loom_error TEXT;
            ALTER TABLE email_handoff_state ADD COLUMN IF NOT EXISTS loom_started_at TIMESTAMPTZ;
            -- Email campaign this prospect's Touch 1 was sent under (the
            -- Email Outreach campaign view reads this) — stamped at Touch 1
            -- send via campaigns.resolve_send_campaign.
            ALTER TABLE email_handoff_state ADD COLUMN IF NOT EXISTS campaign_id INTEGER REFERENCES campaigns(id) ON DELETE SET NULL;
            -- Sends Dylan doesn't want in Email Outreach analytics or any
            -- campaign (set by hand; first used for the 18 video-less Touch 1s
            -- that went out 2026-09-24 before {loom} existed).
            ALTER TABLE email_handoff_state ADD COLUMN IF NOT EXISTS exclude_from_analytics BOOLEAN NOT NULL DEFAULT false;
            -- Manual enrollments (status/tag set by hand, + Add Prospect) send
            -- Touch 1 right away; the automatic 3-day-no-SMS-reply trigger
            -- keeps the 24h delay. See email_handoff_sequence.enroll().
            ALTER TABLE email_handoff_state ADD COLUMN IF NOT EXISTS send_immediately BOOLEAN NOT NULL DEFAULT false;
            -- Tag that enrolls a contact in Email Handoff when applied
            -- (routers/crm.py, EMAIL_HANDOFF_TAG).
            INSERT INTO tags (name, color) VALUES ('Email Handoff', '#9b6bd8') ON CONFLICT (name) DO NOTHING;

            -- Email-channel funnel stages, per contact — the Inbox's stage
            -- menu shows these (instead of the SMS stage_* columns on
            -- sms_conversations) while the Email reply channel is selected.
            -- stage_replied NULL = automatic (a real, non-auto-reply inbound
            -- email exists); true/false = a rep's explicit tick. Engaged or
            -- Interested counts as a positive reply in Email analytics.
            CREATE TABLE IF NOT EXISTS email_contact_stages (
                contact_id           TEXT PRIMARY KEY REFERENCES contacts(id) ON DELETE CASCADE,
                stage_replied        BOOLEAN,
                stage_replied_at     TIMESTAMPTZ,
                stage_engaged        BOOLEAN NOT NULL DEFAULT false,
                stage_engaged_at     TIMESTAMPTZ,
                stage_interested     BOOLEAN NOT NULL DEFAULT false,
                stage_interested_at  TIMESTAMPTZ,
                updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
            );

            -- AI setter drafts for Dylan's own cold SMS threads (see
            -- sms_setter_ai.py). One pending draft per phone at a time — a
            -- newer inbound supersedes the old one. status: pending | sent |
            -- dismissed | superseded. sent_body is what Dylan actually sent,
            -- so sent_body = reply means "used unedited" (the edit-rate
            -- signal for moving from draft mode to auto-send).
            CREATE TABLE IF NOT EXISTS sms_ai_drafts (
                id              SERIAL PRIMARY KEY,
                phone           TEXT NOT NULL,
                contact_id      TEXT REFERENCES contacts(id) ON DELETE CASCADE,
                action          TEXT NOT NULL,
                reply           TEXT NOT NULL DEFAULT '',
                details         JSONB NOT NULL DEFAULT '{}',
                rationale       TEXT,
                model           TEXT,
                status          TEXT NOT NULL DEFAULT 'pending',
                sent_body       TEXT,
                last_inbound_at TIMESTAMPTZ,
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                decided_at      TIMESTAMPTZ
            );
            CREATE INDEX IF NOT EXISTS idx_sms_ai_drafts_phone_status ON sms_ai_drafts(phone, status);
            -- Email setter (email_setter_ai.py): same shape as sms_ai_drafts,
            -- keyed by email thread. status: pending | sent | edited |
            -- auto_sent | dismissed | superseded.
            CREATE TABLE IF NOT EXISTS email_ai_drafts (
                id              SERIAL PRIMARY KEY,
                thread_id       TEXT NOT NULL,
                contact_id      TEXT REFERENCES contacts(id) ON DELETE CASCADE,
                action          TEXT NOT NULL,
                reply           TEXT NOT NULL DEFAULT '',
                details         JSONB NOT NULL DEFAULT '{}',
                rationale       TEXT,
                model           TEXT,
                status          TEXT NOT NULL DEFAULT 'pending',
                sent_body       TEXT,
                last_inbound_at TIMESTAMPTZ,
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                decided_at      TIMESTAMPTZ
            );
            CREATE INDEX IF NOT EXISTS idx_email_ai_drafts_thread_status ON email_ai_drafts(thread_id, status);
            -- "Reply to X by email" to-dos the email setter creates; cleared
            -- when Dylan emails that thread from the Inbox.
            ALTER TABLE todos ADD COLUMN IF NOT EXISTS email_reply_thread TEXT;
            -- "Reply to X" to-dos the SMS setter creates when a prospect
            -- needs Dylan personally. Linked by phone so the to-do clears
            -- itself the moment Dylan texts that prospect (routers/sms.py's
            -- manual_send), and auto mode stays off that thread meanwhile.
            ALTER TABLE todos ADD COLUMN IF NOT EXISTS sms_reply_phone TEXT;
            -- SMS setter's scheduled check-in: when a prospect says "busy,
            -- check back later" the agent picks a time (theirs, or 24h by
            -- default) and the worker drafts/sends the check-in once it's
            -- due. While one is set the thread is kept out of the DM
            -- Follow-Up sequence. Cleared the moment the thread moves on.
            -- See sms_setter_ai.py's schedule_follow_up().
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS ai_followup_due_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS ai_followup_set_at TIMESTAMPTZ;
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS ai_followup_note TEXT;
            -- 'agent' (a "check back later" draft) or 'dylan' (scheduled by
            -- hand from the Inbox — the note is then his instructions).
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS ai_followup_by TEXT;

            -- What the SMS setter learns from Dylan's own replies (see
            -- sms_setter_ai.py's "Learning from Dylan" section). A row is
            -- opened when Dylan texts a thread himself instead of (or after
            -- editing) the setter's draft, collects his back-to-back texts,
            -- then the worker distills it into a reusable lesson that goes
            -- into every later prompt. status: collecting | active |
            -- skipped (nothing reusable) | disabled (by Dylan) | replaced
            -- (merged into a newer lesson).
            CREATE TABLE IF NOT EXISTS sms_setter_lessons (
                id           SERIAL PRIMARY KEY,
                phone        TEXT NOT NULL,
                draft_id     INTEGER,
                trigger      TEXT NOT NULL,
                ai_action    TEXT,
                ai_reply     TEXT,
                ai_rationale TEXT,
                transcript   TEXT NOT NULL DEFAULT '',
                dylan_reply  TEXT NOT NULL,
                situation    TEXT,
                lesson       TEXT,
                replaces_id  INTEGER,
                analysis_note TEXT,
                status      TEXT NOT NULL DEFAULT 'collecting',
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                analyzed_at  TIMESTAMPTZ
            );
            CREATE INDEX IF NOT EXISTS idx_sms_setter_lessons_status ON sms_setter_lessons(status);
            -- Set when Dylan turns DM Follow-Up off for a thread from the
            -- Inbox, cleared when he turns it back on. dm_followup_sequence's
            -- auto-enroll never re-adds a thread with this set.
            ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS dm_followup_stopped_at TIMESTAMPTZ;

            -- Daily 8am-ET "new" -> sms-handoff move (daily_sms_handoff.py).
            -- auto_handoff_at marks contacts moved by that job; its opener
            -- goes out later, paced and at 8am+ in the prospect's own time,
            -- and auto_handoff_opener_at records that it did — so a redeploy
            -- mid-morning can't drop or double-send an opener.
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS auto_handoff_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS auto_handoff_opener_at TIMESTAMPTZ;

            -- Inbound/outbound SMS sent through the CLIENT's own provisioned
            -- Twilio number (client_marketing_config.twilio_number) — kept
            -- separate from sms_messages, which is DigiGrowth's own number.
            CREATE TABLE IF NOT EXISTS client_sms_messages (
                id           SERIAL PRIMARY KEY,
                client_id    INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                from_number  TEXT NOT NULL,
                to_number    TEXT NOT NULL,
                direction    TEXT NOT NULL,
                body         TEXT NOT NULL,
                twilio_sid   TEXT,
                stage        TEXT,
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_client_sms_messages_client ON client_sms_messages(client_id, created_at DESC);

            -- response_ai.py's per-(client, lead phone) conversation state.
            -- client_sms_messages above is just a flat message log; this is
            -- what tracks whether the AI is still actively handling a thread
            -- ('ai_active'), has handed it to a human ('escalated', e.g. the
            -- lead asked for one or the model wasn't confident), or already
            -- booked the lead ('booked'). response_ai_enabled on
            -- client_marketing_config is the per-client kill switch that
            -- gates whether this whole path runs at all.
            CREATE TABLE IF NOT EXISTS client_lead_conversations (
                id              SERIAL PRIMARY KEY,
                client_id       INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                phone           TEXT NOT NULL,
                status          TEXT NOT NULL DEFAULT 'ai_active',
                last_message_at TIMESTAMPTZ,
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE(client_id, phone)
            );

            -- Per-client manual ledger, mirroring the shape of the agency-wide
            -- `transactions` table above but scoped to one client's own P&L:
            -- what it costs DigiGrowth to deliver/run the campaign (category
            -- 'Ad Spend' plus whatever else) against the revenue that client's
            -- own business generated from it, so client_finance.py can surface
            -- ROAS (revenue / ad spend) per client instead of only agency-wide
            -- income vs. expenses.
            CREATE TABLE IF NOT EXISTS client_transactions (
                id          SERIAL PRIMARY KEY,
                client_id   INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                date        DATE NOT NULL,
                description TEXT,
                amount      NUMERIC(10,2) NOT NULL,
                is_income   BOOLEAN NOT NULL DEFAULT false,
                category    TEXT NOT NULL DEFAULT 'Other',
                notes       TEXT,
                created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_client_transactions_client ON client_transactions(client_id, date);

            -- One row per (client, month) once client_finance.py has posted
            -- that month's default expense allocations (fal.ai, Twilio,
            -- Google Workspace, Meta ad spend), so the daily job never posts
            -- a month twice and a default entry the admin deletes stays deleted.
            CREATE TABLE IF NOT EXISTS client_default_expense_postings (
                client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                month      DATE NOT NULL,
                posted_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (client_id, month)
            );
        """)
        # Templatize the launch checklist itself: fill in the real,
        # step-by-step setup SOP for SMS/Response AI/Email as each item's
        # description, so "Set up SMS marketing" etc. isn't just a bare
        # checkbox — it's the repeatable playbook. Only fills a NULL/blank
        # description so an admin's later edit via the ClientsPanel editor
        # is never clobbered on a later deploy.
        await conn.execute(
            """
            UPDATE launch_checklist_items SET description = $2
            WHERE title = $1 AND (description IS NULL OR description = '')
            """,
            "Set up SMS marketing",
            "1) Marketing Setup tab -> Buy Number (provisions a dedicated Twilio "
            "subaccount + local number for this client). "
            "2) Register an A2P 10DLC Brand + Campaign for the client's "
            "subaccount in the Twilio console using their real business "
            "name/EIN -- unregistered numbers get filtered/blocked at volume. "
            "3) Confirm the inbound webhook (set automatically on purchase) "
            "points at /webhooks/client-sms/{client_id}. "
            "4) Send yourself a test text to/from the new number; confirm it "
            "shows up via GET /clients/{id}/sms-messages. "
            "5) Once Response AI is connected, confirm it's using this same "
            "number, not one of its own.",
        )
        await conn.execute(
            """
            UPDATE launch_checklist_items SET description = $2
            WHERE title = $1 AND (description IS NULL OR description = '')
            """,
            "Set up response AI",
            "1) Confirm SMS marketing is provisioned first -- this reuses the "
            "client's own Twilio number, it doesn't bring one. "
            "2) Open this client's Agent tab, enable the agent, and write or "
            "generate its context (business info, offer, tone, hours, FAQs, "
            "what to escalate). "
            "3) Fill in the SMS Sequence (5 stage goals) and Rules (reply "
            "delay, max words, freeform rules the agent reads before every "
            "reply). "
            "4) Optional: connect the client's Calendly Personal Access "
            "Token under Calendar so the agent checks real availability "
            "before proposing a time. "
            "5) Test: text the client's number, confirm the agent replies "
            "on-brand, booking a time creates a real appointment, and asking "
            "for a human stops it from auto-replying to that thread.",
        )
        # One-time fix: replace the stale Appointwise-era description on
        # existing installs even though it's already non-blank (the general
        # IS NULL/blank guard above only protects a manually-edited
        # description, and this specific text is now simply wrong, not a
        # customization worth preserving) — narrowly scoped to rows that
        # still contain the literal old text, so a real admin edit that
        # happens not to mention Appointwise is never touched.
        await conn.execute(
            """
            UPDATE launch_checklist_items SET description = $2
            WHERE title = $1 AND description LIKE '%Appointwise%'
            """,
            "Set up response AI",
            "1) Confirm SMS marketing is provisioned first -- this reuses the "
            "client's own Twilio number, it doesn't bring one. "
            "2) Open this client's Agent tab, enable the agent, and write or "
            "generate its context (business info, offer, tone, hours, FAQs, "
            "what to escalate). "
            "3) Fill in the SMS Sequence (5 stage goals) and Rules (reply "
            "delay, max words, freeform rules the agent reads before every "
            "reply). "
            "4) Optional: connect the client's Calendly Personal Access "
            "Token under Calendar so the agent checks real availability "
            "before proposing a time. "
            "5) Test: text the client's number, confirm the agent replies "
            "on-brand, booking a time creates a real appointment, and asking "
            "for a human stops it from auto-replying to that thread.",
        )
        # DigiGrowth stopped offering client email marketing (2026-10-28):
        # drop the item from every client's To Do (status rows cascade).
        await conn.execute("DELETE FROM launch_checklist_items WHERE title = 'Set up email marketing'")
        # One-time cleanup: a since-reverted change briefly seeded "Set up
        # SMS/email automations" / "Verify & hook up analytics" into this
        # (DigiGrowth-agency-run) launch checklist -- they belong as
        # MARKETING_STEPS/MARKETING_GUIDES entries on the client-scoped
        # Marketing Setup tab instead (ClientsPanel.jsx), not here. Removes
        # them if a deploy already ran the old seed; harmless no-op
        # otherwise/afterward.
        await conn.execute(
            "DELETE FROM launch_checklist_items WHERE title IN "
            "('Set up SMS/email automations', 'Verify & hook up analytics')"
        )
        # Replaces the old "give us calendar access" client Next Steps item
        # (asking the client to just hand over calendar access, no
        # instructions) with a clearer, self-service version: add DigiGrowth
        # as a Calendly ADMIN specifically (not a viewer). Matches the same
        # short-row + linked-guide-document pattern as the existing Meta Ads
        # Access item (link_url points at a published guide, not raw steps
        # crammed into description). Matched by the old title so this only
        # ever fires once per environment; once renamed, the old title no
        # longer matches and this becomes a permanent no-op. If no such item
        # exists yet (fresh install, or already renamed to the new title),
        # falls through to inserting it fresh instead.
        _calendly_admin_title = "Add DigiGrowth as a Calendly Admin"
        _calendly_admin_description = (
            "Add us as an Admin on your Calendly account so we can manage your "
            "booking pages and availability directly. Full steps and the exact "
            "link to invite are in the guide below."
        )
        _calendly_admin_guide_url = "https://claude.ai/code/artifact/80eef5cb-766b-4e3b-b539-f4ddfaf09e7b"
        _old_calendar_item = await conn.fetchval(
            "SELECT id FROM onboarding_action_items WHERE title ILIKE '%calendar access%' LIMIT 1"
        )
        if _old_calendar_item:
            await conn.execute(
                "UPDATE onboarding_action_items SET title = $2, description = $3, link_url = $4 WHERE id = $1",
                _old_calendar_item, _calendly_admin_title, _calendly_admin_description, _calendly_admin_guide_url,
            )
        else:
            # Also skip once the row has moved on to the 2026-11-06 Google
            # Calendar share step below, or this would re-insert the retired
            # Calendly-admin item on every deploy.
            _already_added = await conn.fetchval(
                "SELECT id FROM onboarding_action_items WHERE title IN ($1, 'Share Your Google Calendar with DigiGrowth')",
                _calendly_admin_title,
            )
            if not _already_added:
                await conn.execute(
                    "INSERT INTO onboarding_action_items (title, description, link_url, sort_order) "
                    "VALUES ($1, $2, $3, 0)",
                    _calendly_admin_title, _calendly_admin_description, _calendly_admin_guide_url,
                )
        # Corrective follow-up: the migration above initially shipped with a
        # long numbered description and a raw calendly.com/app link instead
        # of the short-row + linked-guide pattern above. Matched by that old
        # placeholder link so this is a genuine one-time fix for an
        # environment that already ran the pre-fix version; once corrected,
        # link_url no longer equals the old value and this is a permanent
        # no-op.
        await conn.execute(
            """
            UPDATE onboarding_action_items
            SET description = $2, link_url = $3
            WHERE title = $1 AND link_url = 'https://calendly.com/app'
            """,
            _calendly_admin_title, _calendly_admin_description, _calendly_admin_guide_url,
        )
        # 2026-11-06 process change: joining a client's Calendly organization
        # locks Dylan's Calendly account into that org, so he can't join any
        # other client's. Clients now share their Google Calendar with
        # DigiGrowth instead, and Dylan builds the booking links in his own
        # Calendly (connected to the shared calendar for conflicts + adding
        # events). Same row, same guide URL (the guide artifact itself was
        # republished with the new steps). Completions are cleared once so a
        # client who already ticked the old Calendly-admin version sees the
        # new step as open. Matched by the old title, so this only ever
        # fires once per environment.
        _gcal_share_title = "Share Your Google Calendar with DigiGrowth"
        _gcal_share_description = (
            "Share the Google Calendar you book patients on with "
            "dylanrg@digigrowthllc.com and set it to \"Make changes to events\". "
            "We build your booking link on our end, so new patients only book "
            "into times you're free and land right on your calendar. If your "
            "scheduling software (PT Everywhere, WebPT, etc.) syncs to Google, it "
            "may keep its own calendar under \"Other calendars\" on the left: share "
            "that one too (view access is fine). Takes about "
            "2 minutes; full steps are in the guide below."
        )
        _gcal_share_description_2026_11 = (
            "Share the Google Calendar you book patients on with "
            "dylanrg@digigrowthllc.com and set it to \"Make changes to events\". "
            "We build your booking link on our end, so new patients only book "
            "into times you're free and land right on your calendar. Takes about "
            "2 minutes; full steps are in the guide below."
        )
        _calendly_admin_row = await conn.fetchval(
            "SELECT id FROM onboarding_action_items WHERE title = $1", _calendly_admin_title
        )
        if _calendly_admin_row:
            await conn.execute(
                "UPDATE onboarding_action_items SET title = $2, description = $3, link_url = $4 WHERE id = $1",
                _calendly_admin_row, _gcal_share_title, _gcal_share_description, _calendly_admin_guide_url,
            )
            await conn.execute(
                "DELETE FROM client_action_item_completions WHERE action_item_id = $1", _calendly_admin_row,
            )
        # 2026-12-09: scheduling software (PT Everywhere etc.) keeps its own calendar under
        # "Other calendars"; sharing the main one misses it. Exact old text only, so it runs once
        # and never clobbers an edit.
        await conn.execute(
            "UPDATE onboarding_action_items SET description = $3 WHERE title = $1 AND description = $2",
            _gcal_share_title, _gcal_share_description_2026_11, _gcal_share_description,
        )
        # 2026-11-06: clinics with a paid visit connect their own Stripe from
        # the portal (routers/client_portal.py's /stripe/connect makes a fresh
        # onboarding link per click). The item hides itself for free-visit
        # clinics and ticks itself once Stripe says they can take payments.
        if not await conn.fetchval(
            "SELECT 1 FROM onboarding_action_items WHERE title = 'Connect Stripe to Get Paid'"
        ):
            await conn.execute(
                "INSERT INTO onboarding_action_items (title, description, link_url, sort_order) VALUES ($1, $2, $3, 1)",
                "Connect Stripe to Get Paid",
                "Your new patient visit is paid online when patients book, so connect Stripe and the money goes "
                "straight to your bank (DigiGrowth takes no cut). Click the link, sign in to Stripe or create a "
                "free account, and add your business and bank details. About 5 minutes. This step checks itself "
                "off once Stripe is ready.",
                "{portal_api}/stripe/connect",
            )

        # 2026-12-03: the setup autopilot (setup_autopilot.py / meta_setup.py)
        # only sees Meta assets shared with DigiGrowth's business as a PARTNER,
        # and accepts DNS either as records the client adds or as an invite.
        # The two guides (same links) were rewritten to match; these keep the
        # portal rows' text in step. Titles stay: they key the services map below.
        for _title, _desc in (
            ("Give Meta Ads Manager Access",
             "Share your Facebook Page, Instagram and ad account with DigiGrowth so we can run your ads. "
             "About 5 minutes."),
            ("Give Us Access to Your Domain Settings",
             "Connect your domain so your landing and booking pages show on your own web address. About 5 minutes."),
        ):
            await conn.execute(
                "UPDATE onboarding_action_items SET description = $2 WHERE title = $1 AND description IS DISTINCT FROM $2",
                _title, _desc,
            )

        # booked_at: a permanent record of "an appointment was booked from
        # this conversation", separate from `disposition`. Analytics'
        # Booked count used to read disposition='booked' directly, but
        # disposition is a single current-status field a rep can overwrite
        # later (e.g. closing a no-show thread as 'not_interested' after
        # the prospect ghosts) — which silently erased that conversation's
        # booked credit even though the appointment genuinely happened.
        # See routers/analytics.py's booked-count queries and
        # routers/appointments.py's booking handler, which now stamps this
        # column instead of relying on disposition alone.
        await conn.execute("ALTER TABLE sms_conversations ADD COLUMN IF NOT EXISTS booked_at TIMESTAMPTZ")
        await conn.execute("ALTER TABLE email_conversations ADD COLUMN IF NOT EXISTS booked_at TIMESTAMPTZ")
        # Backfill 0: link an orphaned appointment_reminders row (contact_id
        # NULL) back to the CRM contact it actually belongs to, by exact
        # phone or email match — mirrors the same matching rules
        # calendly_webhooks.py's _handle_invitee_created uses at booking
        # time (Dylan's own pipeline: client_id NULL or is_client_anchor,
        # so a client's own patient is never mis-claimed here). Needed
        # because that matching used to be phone-only; Calendly's default
        # booking form doesn't collect phone, so a known SMS lead who
        # booked without re-entering it got contact_id=NULL forever, with
        # zero way for a later, unrelated app request to fix it after the
        # fact. Runs unconditionally (contact_id IS NULL is naturally
        # idempotent) so it also catches any future case where the phone
        # genuinely wasn't available but the email later gets added to
        # the contact. Caught live 2026-09-19: Blake Overmiller (Precision
        # PT, V.1.4 campaign) booked via Calendly with only his email, and
        # his real, already-texting-with-us contact never got linked.
        await conn.execute(
            """
            UPDATE appointment_reminders ar SET contact_id = c.id
            FROM contacts c
            WHERE ar.contact_id IS NULL
              AND (c.client_id IS NULL OR c.is_client_anchor)
              AND (
                (ar.prospect_phone IS NOT NULL AND ar.prospect_phone <> '' AND c.phone = ar.prospect_phone)
                OR (ar.prospect_email IS NOT NULL AND ar.prospect_email <> '' AND c.email = ar.prospect_email)
              )
            """
        )
        # Backfill 1: conversations currently sitting at disposition='booked'
        # — updated_at is the closest proxy for when that happened, matching
        # how the old disposition-based query was already windowed.
        await conn.execute(
            "UPDATE sms_conversations SET booked_at = updated_at WHERE disposition = 'booked' AND booked_at IS NULL"
        )
        await conn.execute(
            "UPDATE email_conversations SET booked_at = updated_at WHERE disposition = 'booked' AND booked_at IS NULL"
        )
        # (A corrective that cleared booked_at for contacts whose only
        # appointments are canceled lived here from 2026-09-14 — it undid
        # the old backfill 2's credit for the "Outcome Verification Test"
        # contact. Removed 2026-10-16: canceling now clears the 'booked'
        # disposition (routers/appointments.py's cancel_appointment), and
        # this would then have wiped every canceled booking's real credit.)
        # Same rule for cancellations from before that: a 'booked' thread
        # whose contact's appointments are all canceled isn't booked.
        for table in ("sms_conversations", "email_conversations"):
            await conn.execute(
                f"""
                UPDATE {table} t SET disposition = NULL
                WHERE disposition = 'booked'
                  AND EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = t.contact_id)
                  AND NOT EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = t.contact_id AND ar.status != 'canceled')
                """
            )
        await conn.execute(
            """
            UPDATE contacts c SET status = 'manual-followup', updated_at = now()
            WHERE status = 'appointment-booked' AND (client_id IS NULL OR is_client_anchor)
              AND EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = c.id)
              AND NOT EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = c.id AND ar.status != 'canceled')
            """
        )
        # Backfill 2 (REMOVED 2026-09-17): used to recover booked_at for any
        # conversation whose contact had a real appointment, regardless of
        # which channel actually booked it. appointment_reminders has no
        # channel column (create_appointment_row() only knows the channel at
        # request time, via payload.get("channel") — it's never persisted),
        # so this blindly stamped BOTH sms_conversations.booked_at AND
        # email_conversations.booked_at for a contact any time either table's
        # row wasn't already 'booked' — crediting appointments booked by
        # phone/Dialer/CRM (channel=None) to whichever conversation threads
        # happened to exist for that contact. Reported live 2026-09-17: email
        # outreach showed 5 "booked" appointments that were never booked
        # through email.
        #
        # Backfill 3 (REPLACED 2026-09-22): tried to avoid backfill 2's
        # mis-credit by only recovering booked_at when the channel was
        # "unambiguous" — contact has a conversation row on exactly one of
        # sms/email — and by requiring disposition == 'booked' or this same
        # unambiguous-appointment evidence before keeping any booked_at. That
        # correctly stopped guessing between two *untagged* channels, but it
        # kept leaving real, campaign-tagged bookings uncredited any time a
        # contact simply had threads on both channels (common — most
        # prospects get both an SMS and an email touch), which is what
        # backfill 2's removal was actually trying to prevent, not a reason
        # to withhold credit. Reported live 2026-09-22 (third time this
        # exact complaint has come up): V.1.4's Analytics count was two
        # appointments short.
        #
        # The rule that actually matches what "campaign booked" should mean:
        # credit is a per-channel fact, not a single either/or guess. Any
        # sms_conversations/email_conversations row that (a) is already
        # tagged with a campaign_id — i.e. the contact card genuinely shows
        # that channel's campaign — and (b) belongs to a contact with a
        # real, non-canceled appointment gets booked_at stamped, full stop.
        # No requirement that the OTHER channel be empty, and no requirement
        # that the thread still be open (a closed thread's booking still
        # really happened — see the 2026-09-19 Louis Walker case below).
        # Runs unconditionally (not "IS NULL"-guarded to a one-shot) so a
        # later real, non-canceled appointment for an already-tracked
        # contact still gets picked up on the next deploy.
        #
        # Deliberately does NOT touch `disposition` — a contact who no-showed
        # and was later dispositioned 'not_interested' keeps that as their
        # current status (that's still true and shouldn't be overwritten
        # back to 'booked'), while booked_at (which Analytics' Booked count
        # actually reads — see routers/analytics.py) still credits the real
        # booking that happened. Caught live 2026-09-19: Louis Walker (Elite
        # Performance PT, V.1.4 campaign) booked, no-showed, was dispositioned
        # not_interested afterward, and lost his booked credit entirely under
        # the old all-or-nothing guard — this stays fixed under the new rule.
        await conn.execute(
            """
            UPDATE sms_conversations sc SET booked_at = COALESCE(booked_at, (
                SELECT MIN(ar.created_at) FROM appointment_reminders ar
                WHERE ar.contact_id = sc.contact_id AND ar.status != 'canceled'
            ))
            WHERE booked_at IS NULL
              AND sc.campaign_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = sc.contact_id AND ar.status != 'canceled')
            """
        )
        await conn.execute(
            """
            UPDATE email_conversations ec SET booked_at = COALESCE(booked_at, (
                SELECT MIN(ar.created_at) FROM appointment_reminders ar
                WHERE ar.contact_id = ec.contact_id AND ar.status != 'canceled'
            ))
            WHERE booked_at IS NULL
              AND ec.campaign_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = ec.contact_id AND ar.status != 'canceled')
            """
        )
        # Corrective guard: clears booked_at whenever disposition isn't
        # 'booked' UNLESS the backfill above just justified it with real,
        # campaign-tagged appointment evidence — same condition as that
        # backfill's WHERE clause, so this never undoes what it just did,
        # only genuine phantom credits left over from the old backfill 2 (or
        # any other unexplained booked_at, e.g. a campaign_id later cleared
        # by contacts/{id}/campaigns' DELETE endpoint after credit was given).
        # A canceled appointment also justifies it: canceling clears the
        # 'booked' disposition (2026-10-16), but the booking still happened.
        await conn.execute(
            """
            UPDATE sms_conversations sc SET booked_at = NULL
            WHERE disposition IS DISTINCT FROM 'booked'
              AND booked_at IS NOT NULL
              AND NOT (
                sc.campaign_id IS NOT NULL
                AND EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = sc.contact_id AND ar.status != 'canceled')
              )
              AND NOT EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = sc.contact_id AND ar.status = 'canceled')
            """
        )
        await conn.execute(
            """
            UPDATE email_conversations ec SET booked_at = NULL
            WHERE disposition IS DISTINCT FROM 'booked'
              AND booked_at IS NOT NULL
              AND NOT (
                ec.campaign_id IS NOT NULL
                AND EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = ec.contact_id AND ar.status != 'canceled')
              )
              AND NOT EXISTS (SELECT 1 FROM appointment_reminders ar WHERE ar.contact_id = ec.contact_id AND ar.status = 'canceled')
            """
        )

        # Calendly webhook subscription — real bookings on a Calendly link
        # (Dylan's own, or a client's) push invitee.created events here
        # instead of a rep having to notice the booking and manually create
        # the appointment_reminders row (see routers/calendly_webhooks.py).
        # signing_key is what Calendly hands back at subscription-creation
        # time, used to verify every inbound payload is really from them;
        # webhook_uri is the subscription's own resource URI, kept so it can
        # be looked up/torn down (a client re-clicking "Connect" shouldn't
        # pile up duplicate subscriptions on their Calendly account).
        await conn.execute("ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS calendly_webhook_uri TEXT")
        await conn.execute("ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS calendly_webhook_signing_key TEXT")

        # Make.com Lead Ads relay per client (make_leadgen.py) — ids of the
        # Make webhook + scenario that forward this client's Page's leads to
        # /webhooks/make-leadgen, and the last connect failure (shown in the
        # Response AI guide) so an automatic connect attempt on saving
        # meta_page_id never fails silently.
        await conn.execute("ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS make_hook_id BIGINT")
        await conn.execute("ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS make_scenario_id BIGINT")
        await conn.execute("ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS lead_ads_connected_page_id TEXT")
        await conn.execute("ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS lead_ads_error TEXT")

        # Where calls to the client's Twilio number are forwarded
        # (routers/client_voice_webhooks.py incoming_call); NULL falls back
        # to clients.phone.
        await conn.execute("ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS call_forward_number TEXT")
        # Last failed automatic Calendly webhook registration (on saving
        # calendly_api_token) — shown next to the CONNECT WEBHOOK button.
        await conn.execute("ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS calendly_webhook_error TEXT")

        # Queued first texts for new Meta leads (response_ai.initiate_conversation
        # -> send_due_openers). Durable instead of an in-memory APScheduler job
        # so a deploy/restart inside the booking grace period can't drop one.
        # status: pending -> sending -> sent | skipped_booked | skipped_disabled
        # | no_reply | failed | expired.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS meta_lead_openers (
                id           SERIAL PRIMARY KEY,
                client_id    INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                phone        TEXT NOT NULL,
                lead_name    TEXT,
                lead_email   TEXT,
                run_at       TIMESTAMPTZ NOT NULL,
                status       TEXT NOT NULL DEFAULT 'pending',
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                processed_at TIMESTAMPTZ
            )
        """)
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_meta_lead_openers_due ON meta_lead_openers(run_at) WHERE status = 'pending'"
        )

        # Client prospect follow-up (client_followup_sequence.py) — the
        # client-portal port of dm_followup_sequence.py's 3-touch "gone quiet"
        # nudge, for a CLIENT's own leads on the client's own Twilio number.
        # State lives on the lead's contacts row (client leads have no
        # sms_conversations row). Same column shape as sms_conversations'
        # dm_followup_* columns; see that module for the algorithm.
        await conn.execute("""
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_followup_enrolled_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_followup_anchor_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_followup_touch1_sent_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_followup_touch2_sent_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_followup_touch3_sent_at TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_followup_touch4_sent_at TIMESTAMPTZ;
            CREATE INDEX IF NOT EXISTS idx_contacts_client_followup
                ON contacts(client_id) WHERE client_followup_enrolled_at IS NOT NULL;
            -- The lead asked to be texted at a specific time ("try me
            -- Thursday"): response_ai's schedule_followup tool sets these and
            -- the sequence holds every touch until then, then sends one
            -- check-in written from the thread.
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_followup_snooze_until TIMESTAMPTZ;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_followup_snooze_note TEXT;
            -- Who booked the check-in: 'ai' (schedule_followup) or 'team' (portal inbox).
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS client_followup_set_by TEXT;
        """)
        # Why/when the client's response AI handed a thread to a human
        # (escalate_to_human), shown in the portal inbox with a "Hand back
        # to AI" button.
        await conn.execute("""
            ALTER TABLE client_lead_conversations ADD COLUMN IF NOT EXISTS escalation_reason TEXT;
            ALTER TABLE client_lead_conversations ADD COLUMN IF NOT EXISTS escalated_at TIMESTAMPTZ;
            -- When the response AI last finished handling this lead's texts.
            -- An inbound text newer than this went unanswered (API outage,
            -- crash, redeploy) and response_ai.retry_unanswered picks it up.
            ALTER TABLE client_lead_conversations ADD COLUMN IF NOT EXISTS ai_handled_at TIMESTAMPTZ;
        """)
        # What a client's response AI learns from the humans who text its
        # threads by hand (client_ai_lessons.py), the client-side port of
        # sms_setter_lessons. A lesson only reaches the prompt once Dylan
        # approves it. status: collecting (gathering the human's back-to-back
        # texts) | pending (awaiting Dylan) | active | skipped (nothing
        # reusable) | disabled.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS client_ai_lessons (
                id            SERIAL PRIMARY KEY,
                client_id     INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                phone         TEXT NOT NULL,
                transcript    TEXT NOT NULL DEFAULT '',
                human_reply   TEXT NOT NULL,
                situation     TEXT,
                lesson        TEXT,
                analysis_note TEXT,
                status        TEXT NOT NULL DEFAULT 'collecting',
                created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
                analyzed_at   TIMESTAMPTZ
            );
            CREATE INDEX IF NOT EXISTS idx_client_ai_lessons_client ON client_ai_lessons(client_id, status);
        """)
        # Default copy for it — one SMS per touch (step_order 0/2/4). Seeded
        # per sequence_key, so it reaches existing clients without touching
        # any copy they already have. Same values as routers/clients.py's
        # _DEFAULT_SEQUENCE_STEPS (duplicated there for brand-new clients).
        await conn.execute(
            """
            INSERT INTO client_sequence_steps (client_id, sequence_key, step_order, label, channel, subject, body)
            SELECT c.id, s.sequence_key, s.step_order, s.label, s.channel, s.subject, s.body
            FROM clients c
            CROSS JOIN (VALUES
                ('prospect_followup', 0, 'Touch 1 (SMS)', 'sms', NULL,
                 'Hey {first_name}, just following up, checking you got that last message?'),
                ('prospect_followup', 2, 'Touch 2 (SMS)', 'sms', NULL,
                 '{first_name}, still got a couple slots for our free consultation this month. You got 15 minutes?'),
                ('prospect_followup', 4, 'Touch 3 (SMS)', 'sms', NULL,
                 '{first_name}, last one from me. Not sure if there''ll be any slots left, but feel free to check in whenever you''re free: {link}')
            ) AS s(sequence_key, step_order, label, channel, subject, body)
            WHERE NOT EXISTS (SELECT 1 FROM client_sequence_steps WHERE client_id = c.id AND sequence_key = s.sequence_key)
            """
        )

        # Prospect follow-up + appointment reminders use the even step_order of
        # each touch's pair (0, 2, 4, 6), same as no-show/cancellation. The
        # odd slots were the email half, gone since DigiGrowth stopped
        # offering client email (2026-10-28) — delete the leftover email rows
        # so no client sequence carries email copy anymore. Nothing is seeded
        # as email, so this only ever matches legacy rows.
        await conn.execute("DELETE FROM client_sequence_steps WHERE channel = 'email'")
        await conn.execute(
            """
            UPDATE client_sequence_steps SET label = CASE
                WHEN label = '24 Hour Reminder' THEN '24 Hour Reminder (SMS)'
                WHEN label = 'Day-Of Reminder' AND step_order = 2 THEN '6 Hour Reminder (SMS)'
                ELSE label END
            WHERE sequence_key = 'appointment_reminder' AND label IN ('24 Hour Reminder', 'Day-Of Reminder')
            """
        )
        await conn.execute(
            """
            INSERT INTO client_sequence_steps (client_id, sequence_key, step_order, label, channel, subject, body)
            SELECT c.id, s.sequence_key, s.step_order, s.label, s.channel, s.subject, s.body
            FROM clients c
            CROSS JOIN (VALUES
                ('prospect_followup', 6, 'Touch 4 (SMS)', 'sms', NULL,
                 '{first_name}, last one from me. Not sure if there''ll be any slots left, but feel free to check in whenever you''re free: {link}'),
                ('appointment_reminder', 4, '1 Hour Reminder (SMS)', 'sms', NULL,
                 'Hi {first_name}, your consultation with {business} starts in about an hour, at {time}. Talk soon!')
            ) AS s(sequence_key, step_order, label, channel, subject, body)
            WHERE EXISTS (SELECT 1 FROM client_sequence_steps WHERE client_id = c.id AND sequence_key = s.sequence_key)
            AND NOT EXISTS (SELECT 1 FROM client_sequence_steps WHERE client_id = c.id AND sequence_key = s.sequence_key AND step_order = s.step_order)
            """
        )
        # 3-day appointment reminder (Dylan, 2026-12-27): step_order 20 = 72h before,
        # for every client that has appointment reminders and no 3-day window of its
        # own (Boulder's [72, 24] override already reaches 3 days). Never overwrites.
        await conn.execute(
            """
            INSERT INTO client_sequence_steps (client_id, sequence_key, step_order, label, channel, subject, body)
            SELECT c.id, 'appointment_reminder', 20, '3 Day Reminder (SMS)', 'sms', NULL,
                   'Hi {first_name}, a reminder that your visit with {business} is coming up on {date} at {time}. Reply CONFIRM to confirm, or let us know if you need to reschedule.'
            FROM clients c
            WHERE EXISTS (SELECT 1 FROM client_sequence_steps WHERE client_id = c.id AND sequence_key = 'appointment_reminder')
            AND NOT EXISTS (SELECT 1 FROM client_sequence_steps WHERE client_id = c.id AND sequence_key = 'appointment_reminder' AND step_order = 20)
            AND NOT EXISTS (SELECT 1 FROM client_marketing_config m WHERE m.client_id = c.id
                            AND m.reminder_window_hours IS NOT NULL AND 72 <= ANY(m.reminder_window_hours))
            """
        )
        # Prospect follow-up gained a Touch 4 (+7 days, step_order 6-7) on
        # 2026-10-06; the insert above adds its default rows. Touch 3's default
        # copy said "last one from me", so a client still on that exact default
        # gets the Touch 3 default instead (the breakup text moves to Touch 4). Edited
        # copy is never touched.
        await conn.execute(
            """
            UPDATE client_sequence_steps SET body = 'Hey {first_name}, we''re almost out of slots this week. Just wanted to let you know so you don''t miss out. Let me know and I can get you set up whenever the timing works for you.'
            WHERE sequence_key = 'prospect_followup' AND step_order = 4 AND channel = 'sms'
              AND body = '{first_name}, last one from me. Not sure if there''ll be any slots left, but feel free to check in whenever you''re free: {link}'
            """
        )
        # Touch 3 became a scarcity nudge (2026-10-06, right after a brief
        # check-in version shipped). Clients still on that exact check-in default
        # move to the scarcity copy; edited copy is never touched.
        await conn.execute(
            """
            UPDATE client_sequence_steps SET body = 'Hey {first_name}, we''re almost out of slots this week. Just wanted to let you know so you don''t miss out. Let me know and I can get you set up whenever the timing works for you.'
            WHERE sequence_key = 'prospect_followup' AND step_order = 4 AND channel = 'sms'
              AND body = '{first_name}, just checking in. Still happy to get you set up with a free consult whenever the timing works for you.'
            """
        )
        # Appointments already mid-reminders when the pairing shipped got their
        # 24h text under the old numbering ("0") — mark the new 24h email ("1")
        # skipped so it doesn't go out late. Only legacy rows match: the new
        # engine always records both steps of a window together.
        await conn.execute(
            """
            UPDATE appointment_reminders SET reminder_steps_sent = reminder_steps_sent || '{"1": "skipped"}'::jsonb
            WHERE status = 'scheduled' AND appointment_at > now()
              AND reminder_steps_sent ? '0' AND NOT reminder_steps_sent ? '1'
            """
        )

        # Seed the two auto-applied lead-source tags calendly_webhooks.py
        # stamps onto a client's leads (ads-lead vs organic-lead, based on
        # the ?utm_source=paid_ad marker on the ad-funnel page's Calendly
        # link) so they render with real colors in the portal's tag chips
        # from the first booking on, instead of falling back to the default
        # blue the first time each name is used.
        await conn.execute("INSERT INTO tags (name, color) VALUES ('ads-lead', '#f5a623') ON CONFLICT (name) DO NOTHING")
        await conn.execute("INSERT INTO tags (name, color) VALUES ('organic-lead', '#4ade80') ON CONFLICT (name) DO NOTHING")

        # Starter tag catalog for database-reactivation imports — a client
        # importing an old/lapsed patient list (not fresh ad leads) tags them
        # on the way in so they can be segmented later, same tags table/UI
        # ads-lead/organic-lead already use above.
        for _tag_name, _tag_color in [
            ("Previous Patient", "#6ab0ff"), ("Never Followed Up", "#f5a623"),
            ("No-Show History", "#dc3c3c"), ("Cancelled Appointment", "#e08ad0"),
            ("Lost to Insurance", "#8a6fd8"), ("Price Objection", "#c2c24a"),
            ("Referral", "#4ade80"), ("Cold / Unresponsive", "#5a6f8f"),
            # Applied by the response AI's mark_unqualified tool; blocks all
            # automated messaging to the lead (lead_flags.py).
            ("Unqualified", "#9aa3b2"),
            # Stamped when a lead finishes the prospect follow-up, no-show or
            # cancellation sequence with no reply (lead_flags.py).
            ("Database Reactivation", "#3a7bd5"),
            # Stamped when a lead texts STOP to the client's number; blocks
            # automated texts to them (lead_flags.py).
            ("SMS Opted Out", "#7a2a2a"),
        ]:
            await conn.execute("INSERT INTO tags (name, color) VALUES ($1, $2) ON CONFLICT (name) DO NOTHING", _tag_name, _tag_color)

        # Where a client's lead came from, so every agent can talk to them in
        # the right context (response_ai._ORIGIN_NOTES): meta_form, funnel,
        # website, inbound_sms, manual, past_patient, old_inquiry, import.
        # Set once, when the lead first lands (COALESCE on every later
        # write); source_detail is free text (their condition, last visit,
        # the reason they reached out) the agent can reference.
        await conn.execute("""
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS lead_source TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS source_detail TEXT;
        """)
        # Answers to a Meta Lead Ads form's own questions (what they've tried,
        # where it hurts...) beyond name/phone/email — [{question, answer}],
        # shown on the lead's contact card in the client portal. Written by
        # routers/meta_lead_webhooks.py; the latest submission wins.
        await conn.execute("ALTER TABLE contacts ADD COLUMN IF NOT EXISTS form_answers JSONB")
        # Where a Meta lead filled out the form: 'facebook' / 'instagram' (Meta's lead
        # `platform`), so the reactivation voice agent can say "our Instagram lead form".
        await conn.execute("ALTER TABLE contacts ADD COLUMN IF NOT EXISTS lead_platform TEXT")
        # Which Meta ad / ad set / campaign produced a Meta lead (from the Make relay),
        # so bookings can be traced back to an ad. Kept out of source_detail, which
        # the AI agents read as context about the lead.
        await conn.execute("""
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS ad_id TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS ad_name TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS adset_name TEXT;
            ALTER TABLE contacts ADD COLUMN IF NOT EXISTS campaign_name TEXT;
        """)
        # Conversions API: capi_events log/dedup table + the Instant Form lead id.
        import meta_capi
        await meta_capi.ensure_schema(conn)
        # Backfill from the tags older leads already carry. Only touches rows
        # with no source yet, so it's a one-time fill that never overwrites.
        await conn.execute("""
            UPDATE contacts SET lead_source = CASE
                WHEN 'meta_lead' = ANY(tags) THEN 'meta_form'
                WHEN 'ads-lead' = ANY(tags) THEN 'funnel'
                WHEN 'organic-lead' = ANY(tags) THEN 'website'
                WHEN 'Previous Patient' = ANY(tags) THEN 'past_patient'
            END
            WHERE client_id IS NOT NULL AND NOT is_client_anchor AND lead_source IS NULL
              AND (tags && ARRAY['meta_lead', 'ads-lead', 'organic-lead', 'Previous Patient'])
        """)
        # Source auto-tags (lead_flags.SOURCE_TAGS): catalog entries only.
        # Every lead-creation path stamps its own source tags. The backfill
        # onto existing leads that used to run here on EVERY startup was
        # removed 2026-11-04: it re-added tags (e.g. "Database Reactivation")
        # that clients had removed in the portal, on each deploy. Existing
        # leads were already backfilled by earlier deploys.
        import lead_flags
        await conn.execute("INSERT INTO tags (name, color) VALUES ('meta_lead', '#1877f2') ON CONFLICT (name) DO NOTHING")
        await conn.execute("INSERT INTO tags (name, color) VALUES ($1, '#2dd4bf') ON CONFLICT (name) DO NOTHING", lead_flags.INBOUND_TAG)
        await conn.execute("INSERT INTO tags (name, color) VALUES ($1, '#e1306c') ON CONFLICT (name) DO NOTHING", lead_flags.SOCIAL_TAG)

        # Database reactivation (client_reactivation.py): a campaign is one
        # audience of a client's EXISTING leads (by lead_source and/or tag)
        # with its own 4 SMS touches; enrollments are the snapshot of who it
        # texts, taken when the campaign starts.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS reactivation_campaigns (
                id            SERIAL PRIMARY KEY,
                client_id     INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                name          TEXT NOT NULL,
                audience_sources TEXT[] NOT NULL DEFAULT '{}',
                audience_tags TEXT[] NOT NULL DEFAULT '{}',
                angle         TEXT NOT NULL DEFAULT '',
                touches       JSONB NOT NULL DEFAULT '[]',
                daily_cap     INTEGER NOT NULL DEFAULT 30,
                status        TEXT NOT NULL DEFAULT 'draft',
                created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
                started_at    TIMESTAMPTZ
            );
            CREATE TABLE IF NOT EXISTS reactivation_enrollments (
                id            SERIAL PRIMARY KEY,
                campaign_id   INTEGER NOT NULL REFERENCES reactivation_campaigns(id) ON DELETE CASCADE,
                contact_id    TEXT NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
                status        TEXT NOT NULL DEFAULT 'queued',
                touches_sent  INTEGER NOT NULL DEFAULT 0,
                first_touch_at TIMESTAMPTZ,
                last_touch_at TIMESTAMPTZ,
                ended_at      TIMESTAMPTZ,
                end_reason    TEXT,
                created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (campaign_id, contact_id)
            );
            CREATE INDEX IF NOT EXISTS idx_reactivation_enrollments_status ON reactivation_enrollments(campaign_id, status);
            -- Playbooks (client_reactivation.PLAYBOOKS): checkin / social / last_call.
            -- ends_on = the offer's last day (last_call only).
            ALTER TABLE reactivation_campaigns ADD COLUMN IF NOT EXISTS playbook TEXT NOT NULL DEFAULT 'checkin';
            ALTER TABLE reactivation_campaigns ADD COLUMN IF NOT EXISTS ends_on DATE;
            -- 'first_spend' / 'budget_spent' when client_reactivation.on_ad_spend started it.
            ALTER TABLE reactivation_campaigns ADD COLUMN IF NOT EXISTS auto_trigger TEXT;
            -- Check-in playbook: a new cycle every 90 days until they book.
            ALTER TABLE reactivation_enrollments ADD COLUMN IF NOT EXISTS cycle INTEGER NOT NULL DEFAULT 1;
            ALTER TABLE reactivation_enrollments ADD COLUMN IF NOT EXISTS next_checkin_at TIMESTAMPTZ;
            -- The offer named in the last text they got (last_call's 30-day
            -- update says "again" vs "our new one" from it).
            ALTER TABLE reactivation_enrollments ADD COLUMN IF NOT EXISTS offer_sent TEXT;
            -- 'owner' / 'agent': whose name this person's texts went out under
            -- (owner voice sticks to threads that started that way).
            ALTER TABLE reactivation_enrollments ADD COLUMN IF NOT EXISTS sent_as TEXT;
            CREATE INDEX IF NOT EXISTS idx_reactivation_enrollments_next_checkin
                ON reactivation_enrollments(campaign_id, next_checkin_at) WHERE next_checkin_at IS NOT NULL;
            -- Why the text agent closed a thread (close_conversation): 'doing_fine'
            -- keeps 90-day check-ins going, 'not_interested' stops them.
            ALTER TABLE client_lead_conversations ADD COLUMN IF NOT EXISTS closed_kind TEXT;
            ALTER TABLE client_lead_conversations ADD COLUMN IF NOT EXISTS closed_reason TEXT;
            -- Ad spend milestones that start reactivation (on_ad_spend).
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS ad_first_spend_at TIMESTAMPTZ;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS react_checkin_auto_at TIMESTAMPTZ;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS react_lastcall_auto_cap NUMERIC;
            -- The offer reactivation texts name (client_reactivation.current_offer).
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS reactivation_offer_name TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS reactivation_offer_detail TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS reactivation_offer_auto BOOLEAN NOT NULL DEFAULT FALSE;
        """)
        # Clients whose ads were already running before the auto-start existed
        # (Crosacore, Advantage): their first dollar is long spent, so the
        # check-in auto-start must not fire for them. One-time by date.
        await conn.execute("""
            UPDATE client_marketing_config
               SET ad_first_spend_at = campaign_launched_at, react_checkin_auto_at = campaign_launched_at
             WHERE ad_first_spend_at IS NULL AND campaign_launched_at < '2026-11-17'
        """)

        # Social media conversation agent (client_dm_agent.py): Instagram and
        # Facebook Page DMs to a client, one thread per person per platform
        # (Meta's page-scoped sender id). contact_id fills in once the agent
        # gets their mobile number, which is what lets the booking and SMS
        # follow-up take over after Meta's 24-hour messaging window closes.
        await conn.execute("""
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS dm_agent_enabled BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS instagram_account_id TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS dm_connected_at TIMESTAMPTZ;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS dm_connect_error TEXT;
            CREATE TABLE IF NOT EXISTS client_dm_threads (
                id              SERIAL PRIMARY KEY,
                client_id       INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                platform        TEXT NOT NULL,
                sender_id       TEXT NOT NULL,
                sender_name     TEXT,
                contact_id      TEXT REFERENCES contacts(id) ON DELETE SET NULL,
                phone           TEXT,
                status          TEXT NOT NULL DEFAULT 'ai_active',
                status_reason   TEXT,
                last_inbound_at TIMESTAMPTZ,
                last_outbound_at TIMESTAMPTZ,
                human_last_at   TIMESTAMPTZ,
                reply_due_at    TIMESTAMPTZ,
                nudges_sent     INTEGER NOT NULL DEFAULT 0,
                sms_handoff_at  TIMESTAMPTZ,
                created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (client_id, platform, sender_id)
            );
            CREATE INDEX IF NOT EXISTS idx_client_dm_threads_due ON client_dm_threads(reply_due_at) WHERE reply_due_at IS NOT NULL;
            CREATE TABLE IF NOT EXISTS client_dm_messages (
                id         SERIAL PRIMARY KEY,
                thread_id  INTEGER NOT NULL REFERENCES client_dm_threads(id) ON DELETE CASCADE,
                direction  TEXT NOT NULL,
                sender     TEXT NOT NULL,
                body       TEXT NOT NULL,
                mid        TEXT UNIQUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_client_dm_messages_thread ON client_dm_messages(thread_id, created_at);
        """)

        # AI voice agent (client_voice_agent.py, Retell over the client's own
        # Twilio number): one row per dial attempt, seq_id = the lead's first
        # attempt. Calls Meta leads after the Instant Form got the AI-call
        # consent line (voice_consent_meta_since) and funnel leads who ticked
        # the booking page's call-consent box (booking_partials.call_consent).
        await conn.execute("""
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_agent_enabled BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_id TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_agent_name TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_speed REAL;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS retell_llm_id TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS retell_agent_id TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_synced_at TIMESTAMPTZ;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_sync_error TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_consent_meta_since TIMESTAMPTZ;
            ALTER TABLE meta_lead_openers ADD COLUMN IF NOT EXISTS note TEXT;
            CREATE TABLE IF NOT EXISTS client_voice_calls (
                id                  SERIAL PRIMARY KEY,
                client_id           INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                phone               TEXT NOT NULL,
                lead_name           TEXT,
                lead_email          TEXT,
                source              TEXT NOT NULL,
                partial_id          INTEGER,
                seq_id              INTEGER,
                attempt             INTEGER NOT NULL DEFAULT 1,
                double_dial         BOOLEAN NOT NULL DEFAULT false,
                texted_first        BOOLEAN NOT NULL DEFAULT false,
                text_released       BOOLEAN NOT NULL DEFAULT false,
                not_interested      BOOLEAN NOT NULL DEFAULT false,
                transferred         BOOLEAN NOT NULL DEFAULT false,
                note                TEXT,
                token               TEXT NOT NULL,
                run_at              TIMESTAMPTZ NOT NULL,
                status              TEXT NOT NULL DEFAULT 'pending',
                outcome             TEXT,
                error               TEXT,
                twilio_call_sid     TEXT,
                retell_call_id      TEXT,
                dialed_at           TIMESTAMPTZ,
                answered_at         TIMESTAMPTZ,
                duration_ms         INTEGER,
                disconnection_reason TEXT,
                transcript          TEXT,
                summary             TEXT,
                recording_url       TEXT,
                created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_client_voice_calls_due ON client_voice_calls(run_at) WHERE status = 'pending';
            -- Which Retell agent places the call: 'ads' (new Meta/funnel leads) or
            -- 'react' (the separate database reactivation voice agent, 2026-11-17).
            ALTER TABLE client_voice_calls ADD COLUMN IF NOT EXISTS agent_kind TEXT NOT NULL DEFAULT 'ads';
            ALTER TABLE client_voice_calls ADD COLUMN IF NOT EXISTS lead_since TIMESTAMPTZ;
            -- The lead's own Meta form answers ("What are you dealing with?: Back pain"),
            -- so the reactivation call opens on their issue.
            ALTER TABLE client_voice_calls ADD COLUMN IF NOT EXISTS form_info TEXT;
            -- Per-client call scripts Dylan edits in the Agents tab (NULL = the default
            -- script in client_voice_agent.default_script). Business info is appended.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_script_ads TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_script_react TEXT;
            -- Voice style preset for both voice agents (client_voice_agent.VOICE_STYLES);
            -- NULL = 'stock' (Retell defaults); 'tuned' = the original preset.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_style TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS react_voice_enabled BOOLEAN NOT NULL DEFAULT false;
            -- Dylan's call per client: the reactivation agent also calls ad
            -- leads who never ticked/stamped AI-call consent (Advantage, 2026-11-17).
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS react_call_without_consent BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS react_retell_llm_id TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS react_retell_agent_id TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS react_voice_synced_at TIMESTAMPTZ;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS react_voice_sync_error TEXT;
            -- Reminder system v2 (2026-12-30): confirm-or-call. Third Retell agent
            -- kind 'remind' calls patients who haven't confirmed their visit.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS voice_script_remind TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS remind_voice_enabled BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS remind_call_without_consent BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS remind_retell_llm_id TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS remind_retell_agent_id TEXT;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS remind_voice_synced_at TIMESTAMPTZ;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS remind_voice_sync_error TEXT;
            ALTER TABLE client_voice_calls ADD COLUMN IF NOT EXISTS appointment_id INTEGER;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS confirmed_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS confirm_source TEXT;  -- text | call
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS confirm_call_queued_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS at_risk_at TIMESTAMPTZ;
            ALTER TABLE appointment_reminders ADD COLUMN IF NOT EXISTS at_risk_note TEXT;
            CREATE INDEX IF NOT EXISTS idx_client_voice_calls_client ON client_voice_calls(client_id, phone);
        """)

        # Placeholder agent slots an admin can name ahead of building them
        # (e.g. a future database-reactivation agent) — the existing
        # Facebook Leads response agent stays wired to client_marketing_config
        # and is NOT a row in this table; see ClientsPanel.jsx's Agents tab.
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS client_agents (
                id         SERIAL PRIMARY KEY,
                client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                name       TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )

        # Queue for personalized Send Info Loom videos — the outreach-video
        # skill needs local Playwright/ffmpeg + the local headcam master
        # clip, none of which exist on this Railway container, so a
        # disposition change can't generate the video synchronously. This
        # gets drained by a scheduled local Claude Code run (see
        # content-agent/run-send-info-queue.ps1), same shape as
        # leadgen-agent's scheduled scrape-leads run. See send_info_queue.py.
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS send_info_loom_queue (
                id           SERIAL PRIMARY KEY,
                contact_id   TEXT NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
                status       TEXT NOT NULL DEFAULT 'pending',
                watch_url    TEXT,
                error        TEXT,
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                completed_at TIMESTAMPTZ
            )
            """
        )
        # Outbox for Dylan's own Gmail: automated sends queue here and go out
        # at least 10 minutes apart (integrations.process_email_outbox).
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS email_outbox (
                id             SERIAL PRIMARY KEY,
                to_email       TEXT NOT NULL,
                subject        TEXT NOT NULL,
                body           TEXT NOT NULL,
                is_html        BOOLEAN NOT NULL DEFAULT false,
                track          BOOLEAN NOT NULL DEFAULT false,
                is_automated   BOOLEAN NOT NULL DEFAULT false,
                tracking_token TEXT,
                priority       INTEGER NOT NULL DEFAULT 1,
                status         TEXT NOT NULL DEFAULT 'queued',
                result         TEXT,
                created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
                sent_at        TIMESTAMPTZ
            )
            """
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_email_outbox_queued ON email_outbox(priority, id) WHERE status = 'queued'"
        )

        # 'send_info' | 'gatekeeper_deferral' — which email complete() sends
        # once the video's ready (send_info_queue.py).
        await conn.execute(
            "ALTER TABLE send_info_loom_queue ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'send_info'"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_send_info_loom_queue_pending "
            "ON send_info_loom_queue(created_at) WHERE status = 'pending'"
        )
        # When this row's email actually went out (complete() sets it) —
        # Send Info and Gatekeeper Deferral emails count toward Email
        # analytics from 2026-10-20 (analytics.py::_email_metrics). One-time
        # backfill of that day's sends made before this column existed: a
        # done row counts if an outbox email to the contact was queued around
        # its completion.
        await conn.execute(
            "ALTER TABLE send_info_loom_queue ADD COLUMN IF NOT EXISTS email_sent_at TIMESTAMPTZ"
        )
        # The email itself, held until the outreach identity's daily cap has
        # room (send_info_queue.send_queued_emails). email_status: NULL (no
        # email for this row) | queued | sent | skipped | failed.
        await conn.execute("""
            ALTER TABLE send_info_loom_queue ADD COLUMN IF NOT EXISTS email_status  TEXT;
            ALTER TABLE send_info_loom_queue ADD COLUMN IF NOT EXISTS email_subject TEXT;
            ALTER TABLE send_info_loom_queue ADD COLUMN IF NOT EXISTS email_body    TEXT;
            CREATE INDEX IF NOT EXISTS idx_send_info_loom_queue_email_queued
                ON send_info_loom_queue(completed_at) WHERE email_status = 'queued';
        """)
        # 2026-12-09: weekly + final reports text the link in addition to the email.
        if await conn.fetchval(
            "INSERT INTO dialer_settings (key, value, updated_at) VALUES ('csm_send_sms_on_2026_12_09', 'done', now()) "
            "ON CONFLICT (key) DO NOTHING RETURNING key"
        ):
            await conn.execute(
                "INSERT INTO dialer_settings (key, value, updated_at) VALUES ('csm_send_sms', 'on', now()) "
                "ON CONFLICT (key) DO UPDATE SET value = 'on', updated_at = now()")
        if await conn.fetchval(
            "INSERT INTO dialer_settings (key, value, updated_at) VALUES ('send_info_email_sent_backfill', 'done', now()) "
            "ON CONFLICT (key) DO NOTHING RETURNING key"
        ):
            await conn.execute("""
                UPDATE send_info_loom_queue q SET email_sent_at = q.completed_at
                FROM contacts c
                WHERE c.id = q.contact_id AND q.status = 'done' AND q.email_sent_at IS NULL
                  AND q.completed_at >= '2026-10-20 00:00 America/New_York'::timestamptz
                  AND EXISTS (SELECT 1 FROM email_outbox o
                              WHERE lower(o.to_email) = lower(c.email)
                                AND o.created_at BETWEEN q.completed_at - interval '10 minutes'
                                                     AND q.completed_at + interval '1 minute')
            """)

        # Dylan's OWN Calendly connection — same idea as client_marketing_config's
        # calendly_* columns above, just for DigiGrowth's own pipeline rather
        # than a client's. Reuses dialer_settings (the app's existing
        # generic key/value store, see reminder_engine.py/dm_followup_sequence.py's
        # template storage) instead of a dedicated table for a handful of values.

        # DigiGrowth Booking (booking_engine.py): our own Calendly replacement.
        # booking_settings = one row per client (calendar it books into,
        # public slug, Stripe connected account, refund policy). Hours are
        # per clinic (shared by every event type); date overrides close a
        # day or replace its hours. bookings = one row per patient booking;
        # its appointment_id links the appointment_reminders row that
        # record_booking() creates (reminders/drips run off that, unchanged).
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS booking_settings (
                client_id              INTEGER PRIMARY KEY REFERENCES clients(id) ON DELETE CASCADE,
                enabled                BOOLEAN NOT NULL DEFAULT false,
                booking_slug           TEXT UNIQUE NOT NULL,
                calendar_id            TEXT,
                busy_calendar_ids      TEXT[] NOT NULL DEFAULT '{}',
                timezone               TEXT,
                accent_color           TEXT NOT NULL DEFAULT '#2f6fd6',
                stripe_account_id      TEXT,
                stripe_charges_enabled BOOLEAN NOT NULL DEFAULT false,
                refund_policy          TEXT NOT NULL DEFAULT '24h',
                created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at             TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE TABLE IF NOT EXISTS booking_event_types (
                id                 SERIAL PRIMARY KEY,
                client_id          INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                slug               TEXT NOT NULL,
                name               TEXT NOT NULL,
                description        TEXT,
                duration_min       INTEGER NOT NULL DEFAULT 60,
                location_type      TEXT NOT NULL DEFAULT 'in_person',
                location_text      TEXT,
                price_cents        INTEGER NOT NULL DEFAULT 0,
                anchor_price_cents INTEGER,
                spots_per_month    INTEGER,
                ask_question       TEXT,
                buffer_before_min  INTEGER NOT NULL DEFAULT 0,
                buffer_after_min   INTEGER NOT NULL DEFAULT 0,
                min_notice_hours   INTEGER NOT NULL DEFAULT 12,
                max_days_ahead     INTEGER NOT NULL DEFAULT 30,
                daily_cap          INTEGER,
                slot_interval_min  INTEGER NOT NULL DEFAULT 30,
                active             BOOLEAN NOT NULL DEFAULT true,
                sort_order         INTEGER NOT NULL DEFAULT 0,
                created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (client_id, slug)
            );
            CREATE TABLE IF NOT EXISTS booking_hours (
                id         SERIAL PRIMARY KEY,
                client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                weekday    SMALLINT NOT NULL CHECK (weekday BETWEEN 0 AND 6),
                start_time TIME NOT NULL,
                end_time   TIME NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_booking_hours_client ON booking_hours(client_id);
            CREATE TABLE IF NOT EXISTS booking_date_overrides (
                id         SERIAL PRIMARY KEY,
                client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                date       DATE NOT NULL,
                closed     BOOLEAN NOT NULL DEFAULT false,
                start_time TIME,
                end_time   TIME
            );
            CREATE INDEX IF NOT EXISTS idx_booking_overrides_client ON booking_date_overrides(client_id, date);
            -- Pre-visit video (previsit_video.py): one R2-hosted MP4 per client,
            -- linked from the Booking Confirmation + 24h reminder via {video_line}.
            CREATE TABLE IF NOT EXISTS previsit_videos (
                client_id  INTEGER PRIMARY KEY REFERENCES clients(id) ON DELETE CASCADE,
                r2_key     TEXT NOT NULL,
                title      TEXT,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            -- Pre-visit video builder state (previsit_build.py): script -> approve -> video -> approve -> attach.
            CREATE TABLE IF NOT EXISTS previsit_video_builds (
                client_id   INTEGER PRIMARY KEY REFERENCES clients(id) ON DELETE CASCADE,
                stage       TEXT NOT NULL DEFAULT 'none',
                spec        JSONB,
                workdir     TEXT,
                preview_key TEXT,
                error       TEXT,
                updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE TABLE IF NOT EXISTS bookings (
                id                    SERIAL PRIMARY KEY,
                client_id             INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                event_type_id         INTEGER NOT NULL REFERENCES booking_event_types(id),
                status                TEXT NOT NULL,
                start_at              TIMESTAMPTZ NOT NULL,
                end_at                TIMESTAMPTZ NOT NULL,
                name                  TEXT,
                phone                 TEXT,
                email                 TEXT,
                answer                TEXT,
                utm_source            TEXT,
                utm_content           TEXT,
                manage_token          TEXT UNIQUE NOT NULL,
                price_cents           INTEGER NOT NULL DEFAULT 0,
                hold_expires_at       TIMESTAMPTZ,
                stripe_session_id     TEXT,
                stripe_payment_intent TEXT,
                paid_at               TIMESTAMPTZ,
                refunded_at           TIMESTAMPTZ,
                google_event_id       TEXT,
                meet_link             TEXT,
                calendar_error        TEXT,
                appointment_id        INTEGER REFERENCES appointment_reminders(id) ON DELETE SET NULL,
                cancelled_at          TIMESTAMPTZ,
                cancelled_by          TEXT,
                cancel_reason         TEXT,
                rescheduled_at        TIMESTAMPTZ,
                reschedule_count      INTEGER NOT NULL DEFAULT 0,
                created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_bookings_client_time ON bookings(client_id, start_at);
            CREATE INDEX IF NOT EXISTS idx_bookings_appointment ON bookings(appointment_id);
        """)

        # DigiGrowth Booking v2 (conversion revamp, 2026-11-06): page details
        # (provider, photo, what-to-expect lines, reviews), unfinished-booking
        # follow-up, step tracking for the funnel view, 14-day default horizon.
        await conn.execute("""
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS provider_name TEXT;
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS provider_title TEXT;
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS photo_url TEXT;
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS what_to_expect TEXT;
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS review_rating NUMERIC(2,1);
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS review_count INTEGER;
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS reviews JSONB NOT NULL DEFAULT '[]';
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS google_place_id TEXT;
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS reviews_fetched_at TIMESTAMPTZ;
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS abandon_followup BOOLEAN NOT NULL DEFAULT true;
            -- Patient booking pages show only the next 5 days (Dylan, 2026-12-02);
            -- the AI agents book further out (booking_engine.AGENT_MAX_DAYS_AHEAD).
            ALTER TABLE booking_event_types ALTER COLUMN max_days_ahead SET DEFAULT 14;
            CREATE TABLE IF NOT EXISTS schema_one_time (name TEXT PRIMARY KEY, ran_at TIMESTAMPTZ NOT NULL DEFAULT now());
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS session_id TEXT;
            -- When Page details were last auto-filled from portal/website/funnel (booking_autofill.py).
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS page_autofilled_at TIMESTAMPTZ;
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS page_autofill_note TEXT;
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS logo_url TEXT;
            -- Shown to patients in the booking confirmation text ("Questions?
            -- Call ... or email ..."). NULL = fall back to clients.email/phone.
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS contact_email TEXT;
            ALTER TABLE booking_settings ADD COLUMN IF NOT EXISTS contact_phone TEXT;

            -- One row per booking-page visit that left a name + mobile but
            -- may not have finished (session_id = the page load). booking_id
            -- is set once they book; otherwise booking_engine texts them.
            CREATE TABLE IF NOT EXISTS booking_partials (
                id               SERIAL PRIMARY KEY,
                client_id        INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                event_type_id    INTEGER REFERENCES booking_event_types(id) ON DELETE SET NULL,
                session_id       TEXT UNIQUE NOT NULL,
                resume_token     TEXT UNIQUE NOT NULL,
                name             TEXT,
                phone            TEXT NOT NULL,
                slot_start       TIMESTAMPTZ,
                utm_source       TEXT,
                utm_content      TEXT,
                booking_id       INTEGER REFERENCES bookings(id) ON DELETE SET NULL,
                followup_due_at  TIMESTAMPTZ,
                followed_up_at   TIMESTAMPTZ,
                followup_skipped TEXT,
                created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_booking_partials_due ON booking_partials(followup_due_at)
                WHERE booking_id IS NULL AND followed_up_at IS NULL AND followup_skipped IS NULL;
            -- The booking page's optional, unticked text-consent checkbox (A2P
            -- 10DLC, 2026-11-10). NULL = page loaded before the checkbox existed.
            -- No consent: no unfinished-booking texts; a booking still gets its
            -- own confirmation + reminders (transactional, number given for that).
            ALTER TABLE booking_partials ADD COLUMN IF NOT EXISTS sms_consent BOOLEAN;
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS sms_consent BOOLEAN;
            -- Booked from an excluded IP (Dylan testing): kept out of funnel analytics.
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS excluded BOOLEAN NOT NULL DEFAULT false;
            -- Meta match signals captured on the booking page (Conversions API event match quality).
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS fbc TEXT;
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS fbp TEXT;
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS client_ip TEXT;
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS client_ua TEXT;
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS pay_in_person BOOLEAN NOT NULL DEFAULT false;
            -- Card hold (2026-11-25): a paid visit 6 days out or less is only
            -- authorized at booking and captured at the 24h cancel cutoff, so a
            -- cancel before then releases the hold instead of refunding.
            -- NULL = charged right away; held / captured / released / capture_failed.
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS payment_hold TEXT;
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS held_at TIMESTAMPTZ;
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS captured_at TIMESTAMPTZ;
            ALTER TABLE bookings ADD COLUMN IF NOT EXISTS capture_error TEXT;
            -- First moment a client's ads went live: portal analytics count nothing before it
            -- (client_funnel.py). Auto-set by meta_ads.py from the first day with spend.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS campaign_launched_at TIMESTAMPTZ;

            -- Funnel steps per page visit: view, time, details, submit, booked.
            CREATE TABLE IF NOT EXISTS booking_events (
                id            BIGSERIAL PRIMARY KEY,
                client_id     INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                event_type_id INTEGER,
                session_id    TEXT NOT NULL,
                step          TEXT NOT NULL,
                utm_source    TEXT,
                utm_content   TEXT,
                created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (session_id, step)
            );
            CREATE INDEX IF NOT EXISTS idx_booking_events_client ON booking_events(client_id, created_at);

            -- Meta ad spend cap per client (ad_spend_caps.py, every 30 min):
            -- pauses the client's campaigns (status PAUSED, so Dylan can switch
            -- them back on) once spend reaches the cap. Deliberately NOT Meta's
            -- campaign spending limit. cap = signed marketing budget - $100.
            -- campaign_ids empty = every campaign in the client's ad account.
            -- start_date NULL = all-time spend of those campaigns.
            CREATE TABLE IF NOT EXISTS ad_spend_caps (
                client_id           INTEGER PRIMARY KEY REFERENCES clients(id) ON DELETE CASCADE,
                cap                 NUMERIC(10,2) NOT NULL,
                start_date          DATE,
                campaign_ids        TEXT[] NOT NULL DEFAULT '{}',
                enabled             BOOLEAN NOT NULL DEFAULT true,
                last_spend          NUMERIC(10,2),
                currency            TEXT,
                last_checked_at     TIMESTAMPTZ,
                last_error          TEXT,
                warned_at           TIMESTAMPTZ,
                paused_at           TIMESTAMPTZ,
                paused_campaigns    JSONB NOT NULL DEFAULT '[]',
                updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            -- Cap value Dylan was last texted about reaching (ad_spend_caps.
            -- _text_dylan_once): one text per cap, re-armed by raising it.
            ALTER TABLE ad_spend_caps ADD COLUMN IF NOT EXISTS texted_cap NUMERIC(10,2);
            -- "can't be checked" / "can't pause" To-Dos already raised for the
            -- current problem (ad_spend_caps._alert_once). Checking a To-Do off
            -- deletes it, so the todos table can't remember this; cleared once
            -- the problem is fixed so a recurrence alerts again.
            -- Existing rows start as already alerted (Dylan has had these
            -- To-Dos many times); new rows default to false.
            ALTER TABLE ad_spend_caps ADD COLUMN IF NOT EXISTS cant_check_alerted BOOLEAN NOT NULL DEFAULT true;
            ALTER TABLE ad_spend_caps ADD COLUMN IF NOT EXISTS cant_pause_alerted BOOLEAN NOT NULL DEFAULT true;
            ALTER TABLE ad_spend_caps ALTER COLUMN cant_check_alerted SET DEFAULT false;
            ALTER TABLE ad_spend_caps ALTER COLUMN cant_pause_alerted SET DEFAULT false;
        """)
        # One time (Dylan, 2026-12-02): every existing patient booking page
        # drops to a 5-day window. Later edits in Booking setup stick.
        if await conn.fetchval(
            "INSERT INTO schema_one_time (name) VALUES ('booking_page_5_days') ON CONFLICT DO NOTHING RETURNING 1"
        ):
            await conn.execute("UPDATE booking_event_types SET max_days_ahead = 5")
        # One time (Dylan, 2026-12-05): self-booking pages show 2 weeks (14 days).
        if await conn.fetchval(
            "INSERT INTO schema_one_time (name) VALUES ('booking_page_14_days') ON CONFLICT DO NOTHING RETURNING 1"
        ):
            await conn.execute("ALTER TABLE booking_event_types ALTER COLUMN max_days_ahead SET DEFAULT 14")
            await conn.execute("UPDATE booking_event_types SET max_days_ahead = 14")
        # One time (2026-12-02): check-in texts sent before the switch to the
        # agent's name went out as the owner; those threads keep the owner voice.
        if await conn.fetchval(
            "INSERT INTO schema_one_time (name) VALUES ('reactivation_sent_as_backfill') ON CONFLICT DO NOTHING RETURNING 1"
        ):
            await conn.execute(
                "UPDATE reactivation_enrollments re SET sent_as = 'owner' FROM reactivation_campaigns rc "
                "WHERE rc.id = re.campaign_id AND coalesce(rc.playbook, 'checkin') = 'checkin' "
                "AND re.first_touch_at IS NOT NULL AND re.sent_as IS NULL")

        # Voice agent hold on the unfinished-booking text (client_voice_agent.py).
        await conn.execute("""
            ALTER TABLE booking_partials ADD COLUMN IF NOT EXISTS call_consent BOOLEAN;
            ALTER TABLE booking_partials ADD COLUMN IF NOT EXISTS voice_hold BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE booking_partials ADD COLUMN IF NOT EXISTS voice_released_at TIMESTAMPTZ;
        """)

        # AI Client Success Manager (client_success.py): weekly + final campaign
        # reports, the client's questions/suggestions on them, per-client settings.
        await conn.execute("""
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS campaign_length_days INTEGER;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS campaign_booking_goal INTEGER;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS campaign_ended_at TIMESTAMPTZ;
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS csm_reports_enabled BOOLEAN NOT NULL DEFAULT true;
            -- What the goal counts ("assessments", "consultations"); shown on reports.
            ALTER TABLE client_marketing_config ADD COLUMN IF NOT EXISTS campaign_goal_label TEXT;
            -- When the ad spend cap was first reached for the current cap value: the
            -- campaign ends there (client_success.campaign_window). Cleared when the
            -- cap is raised above spend.
            ALTER TABLE ad_spend_caps ADD COLUMN IF NOT EXISTS cap_reached_at TIMESTAMPTZ;
            CREATE TABLE IF NOT EXISTS client_reports (
                id                   SERIAL PRIMARY KEY,
                client_id            INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                kind                 TEXT NOT NULL,              -- weekly | final
                week_number          INTEGER,
                campaign_launched_at TIMESTAMPTZ,
                period_start         TIMESTAMPTZ,
                period_end           TIMESTAMPTZ,
                slug                 TEXT NOT NULL UNIQUE,
                html                 TEXT NOT NULL,
                data                 JSONB NOT NULL DEFAULT '{}',
                analysis             JSONB NOT NULL DEFAULT '{}',
                analysis_source      TEXT,                       -- ai | rules
                sent_at              TIMESTAMPTZ,
                sent_channels        TEXT[] NOT NULL DEFAULT '{}',
                send_error           TEXT,
                artifact_url         TEXT,
                viewed_at            TIMESTAMPTZ,
                view_count           INTEGER NOT NULL DEFAULT 0,
                created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_client_reports_client ON client_reports(client_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS client_report_feedback (
                id             SERIAL PRIMARY KEY,
                report_id      INTEGER REFERENCES client_reports(id) ON DELETE CASCADE,
                client_id      INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                kind           TEXT NOT NULL DEFAULT 'feedback',  -- question | suggestion | feedback
                message        TEXT NOT NULL DEFAULT '',
                rating         INTEGER,
                testimonial_ok BOOLEAN NOT NULL DEFAULT false,
                wants_next     BOOLEAN NOT NULL DEFAULT false,
                answer         TEXT,
                answered_at    TIMESTAMPTZ,
                created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
            );
        """)

        # AI CSM part 2 (csm_extras.py): health score history, milestone and
        # onboarding check-in drafts, the client's lead-quality ratings.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS client_health (
                id          SERIAL PRIMARY KEY,
                client_id   INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                score       INTEGER NOT NULL,
                band        TEXT NOT NULL,
                factors     JSONB NOT NULL DEFAULT '{}',
                reasons     TEXT[] NOT NULL DEFAULT '{}',
                computed_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_client_health_client ON client_health(client_id, computed_at DESC);
            CREATE TABLE IF NOT EXISTS client_milestones (
                client_id            INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                campaign_launched_at TIMESTAMPTZ NOT NULL,
                key                  TEXT NOT NULL,
                sent_at              TIMESTAMPTZ,
                created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (client_id, campaign_launched_at, key)
            );
            CREATE TABLE IF NOT EXISTS client_checkins (
                client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                key        TEXT NOT NULL,              -- d1 | d3 | d7
                subject    TEXT NOT NULL DEFAULT '',
                body       TEXT NOT NULL DEFAULT '',
                status     TEXT NOT NULL DEFAULT 'draft',   -- draft (awaiting Dylan) | sent | dismissed
                sent_at    TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (client_id, key)
            );
            CREATE TABLE IF NOT EXISTS lead_quality_ratings (
                id             SERIAL PRIMARY KEY,
                client_id      INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                appointment_id INTEGER NOT NULL UNIQUE REFERENCES appointment_reminders(id) ON DELETE CASCADE,
                contact_id     TEXT,
                rating         TEXT NOT NULL,          -- good | not_fit
                note           TEXT,
                created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
            );
        """)
        # Per-client services + portal intake (client_services.py, 2026-11-17).
        # intake_required is added with DEFAULT false so every client that
        # exists today is grandfathered (no gate), then flipped to DEFAULT
        # true so clients created from now on answer the intake first.
        await conn.execute("""
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS services JSONB;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS portal_intake JSONB NOT NULL DEFAULT '{}';
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS intake_completed_at TIMESTAMPTZ;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS intake_required BOOLEAN NOT NULL DEFAULT false;
            ALTER TABLE clients ALTER COLUMN intake_required SET DEFAULT true;
            -- Portal Leads > Import: "re-engage patients after their care ends" (60 days
            -- after care ends we text a check-in). Clinics can switch it off.
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS reengage_after_care BOOLEAN NOT NULL DEFAULT true;
        """)
        # Which services each portal Setup Step / Launch Progress item belongs
        # to (NULL = every client). Seeded by title only on the deploy that
        # adds the column, so later edits in the OS stick.
        _svc_seed = {
            "onboarding_action_items": {
                "Give Meta Ads Manager Access": ["paid_ads", "social_media", "dm_agent"],
                "Import Your Old Leads": ["reactivation"],
                "Connect Stripe to Get Paid": ["online_booking", "funnel", "ai_text", "ai_voice"],
                "Give Us Access to Your Domain Settings": ["funnel"],
                "Share Your Google Calendar with DigiGrowth": ["online_booking", "funnel", "ai_text", "ai_voice"],
                "Upload Marketing Material": ["paid_ads", "social_media", "funnel"],
            },
            "launch_checklist_items": {
                "Week 1 — Let Meta Collect Data": ["paid_ads"],
                "Week 2 — Analyze Data & Find Areas of Improvement": ["paid_ads"],
                "Weeks 3-4 — Implement Finalized Campaign & Drive Conversions": ["paid_ads"],
                "Set up SMS marketing": ["ai_text", "ai_voice", "reactivation", "followup", "ai_reminders"],
                "Set up response AI": ["ai_text"],
                "Create landing page": ["funnel"],
                "Create paid ad creatives": ["paid_ads"],
                "Launch database reactivation": ["reactivation"],
                "Launch campaign": ["paid_ads"],
            },
        }
        for _table, _titles in _svc_seed.items():
            _has = await conn.fetchval(
                "SELECT 1 FROM information_schema.columns WHERE table_name = $1 AND column_name = 'services'", _table)
            if _has:
                continue
            await conn.execute(f"ALTER TABLE {_table} ADD COLUMN IF NOT EXISTS services TEXT[]")
            for _title, _svcs in _titles.items():
                await conn.execute(f"UPDATE {_table} SET services = $2 WHERE title = $1", _title, _svcs)

        # Patient intake per client prospect (patient_intake.py, 2026-11-19):
        # injury, how long, what they've tried... filled by Claude from the
        # lead form, booking form, texts, DMs and AI call transcripts, editable
        # by the clinic and Dylan on the contact card. fields = {key: {value,
        # source, by: 'ai'|'manual', updated_at}}; manual fields are never
        # overwritten. fingerprint = sha1 of the sources last read.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS patient_intake (
                contact_id   TEXT PRIMARY KEY REFERENCES contacts(id) ON DELETE CASCADE,
                client_id    INTEGER REFERENCES clients(id) ON DELETE CASCADE,
                fields       JSONB NOT NULL DEFAULT '{}',
                summary      TEXT,
                fingerprint  TEXT,
                extracted_at TIMESTAMPTZ,
                error        TEXT,
                updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_patient_intake_client ON patient_intake(client_id);
        """)

        # Client retention (client_retention.py, 2026-11-21): one row per
        # finished campaign, opened when its final report is sent; Dylan records
        # renewed / churned / paused + monthly value. Feeds Analytics -> Retention.
        import client_retention
        await conn.execute(client_retention.SCHEMA)

        # Portal on our own domain (portal_links.py, 2026-11-21):
        # portal.digigrowthllc.com/<portal_slug>, behind an email login code.
        # portal_emails = extra addresses (beyond clients.email + the anchor
        # contact's) allowed to log in.
        await conn.execute("""
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS portal_slug TEXT;
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS portal_emails TEXT[];
            CREATE UNIQUE INDEX IF NOT EXISTS idx_clients_portal_slug ON clients(portal_slug);
            CREATE TABLE IF NOT EXISTS client_portal_login_codes (
                id         SERIAL PRIMARY KEY,
                client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                email      TEXT NOT NULL,
                code_hash  TEXT NOT NULL,
                attempts   INTEGER NOT NULL DEFAULT 0,
                expires_at TIMESTAMPTZ NOT NULL,
                used_at    TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_portal_login_codes_lookup ON client_portal_login_codes(client_id, email, created_at);

            -- Logins v2 (portal_links.py): addresses denied by Dylan or removed
            -- by the client, and unknown addresses waiting on Dylan's Allow.
            ALTER TABLE clients ADD COLUMN IF NOT EXISTS portal_blocked_emails TEXT[];
            CREATE TABLE IF NOT EXISTS client_portal_access_requests (
                id         SERIAL PRIMARY KEY,
                client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                email      TEXT NOT NULL,
                status     TEXT NOT NULL DEFAULT 'pending',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                decided_at TIMESTAMPTZ
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_portal_access_req_pending
                ON client_portal_access_requests(client_id, email) WHERE status = 'pending';
            ALTER TABLE todos ADD COLUMN IF NOT EXISTS portal_access_request_id INTEGER;
        """)
        import portal_links
        await portal_links.backfill_slugs(conn)

        # Dylan's own booking page (personal_booking.py, 2026-11-21).
        import personal_booking
        await personal_booking.ensure_seeded(conn)

        # Automatic bookkeeping (finance_auto.py, 2026-11-22).
        import ai_usage
        await ai_usage.ensure_schema(conn)
        import finance_auto
        await finance_auto.ensure_schema(conn)

        # Sales campaigns, Fireflies call data, two-call-close blueprints
        # (sales_tracking.py, 2026-11-25).
        import sales_tracking
        import post_call_followup
        await sales_tracking.ensure_schema(conn)
        await post_call_followup.ensure_schema(conn)
        await sales_tracking.ensure_seeded(conn)

        # Google review campaign: plan-of-care end -> review-ask text
        # (review_campaign.py, 2026-12-01).
        import review_campaign
        await review_campaign.ensure_schema(conn)

        # Service delivery autopilot + browser jobs + OS-scheduled organic
        # posts (setup_autopilot.py, organic_posts.py, 2026-12-03).
        import setup_autopilot
        await setup_autopilot.ensure_schema(conn)
        import organic_posts
        await organic_posts.ensure_schema(conn)
