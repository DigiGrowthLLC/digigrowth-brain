from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class Contact(BaseModel):
    id: Optional[str] = None
    business: Optional[str] = None
    owner: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    grade: Optional[str] = None
    opener: Optional[str] = None
    status: str = "new"
    call_attempts: int = 0
    last_called_at: Optional[datetime] = None
    last_disposition: Optional[str] = None
    notes: Optional[str] = None
    newsletter: bool = False
    tags: list[str] = []
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ContactUpdate(BaseModel):
    business: Optional[str] = None
    owner: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    grade: Optional[str] = None
    opener: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None
    newsletter: Optional[bool] = None
    client_id: Optional[int] = None


class BulkAction(BaseModel):
    ids: Optional[list[str]] = None      # specific contact IDs
    select_all: bool = False             # if True, applies to all matching filter
    filter_status: Optional[str] = None  # used when select_all=True
    filter_search: Optional[str] = None  # used when select_all=True
    action: str                          # "delete" | "add_tag" | "remove_tag" | "set_status"
    value: Optional[str] = None          # tag name or status value


class NoteAdd(BaseModel):
    text: str


class TagCreate(BaseModel):
    name: str
    color: Optional[str] = None


class TagUpdate(BaseModel):
    color: Optional[str] = None


class TagAssign(BaseModel):
    tag: str


class CallLog(BaseModel):
    id: int
    contact_id: str
    started_at: datetime
    duration_sec: Optional[int] = None
    disposition: Optional[str] = None
    notes: Optional[str] = None


class SmsMessage(BaseModel):
    id: int
    contact_id: Optional[str] = None
    phone: str
    direction: str
    body: str
    sent_at: datetime


class DispositionUpdate(BaseModel):
    disposition: str
    duration_sec: Optional[int] = None
    notes: Optional[str] = None


VALID_STATUSES = {
    "new", "dialer-lead", "sms-handoff", "email-handoff",
    "appointment-booked", "not-interested", "send-info", "voicemail",
    "gatekeeper-blocked", "manual-followup", "gatekeeper-deferral",
}


class CustomStatusCreate(BaseModel):
    key: str
    label: str
    color: Optional[str] = None


class CustomStatusUpdate(BaseModel):
    label: Optional[str] = None
    color: Optional[str] = None
    sort_order: Optional[int] = None

DISPOSITION_TO_STATUS = {
    "Appointment Booked": "appointment-booked",
    "Follow Up 30 Day":   "dialer-lead",
    "Follow Up 90 Day":   "dialer-lead",
    "Not Interested":     "not-interested",
    "Send Info":          "send-info",
    "No Answer":          "dialer-lead",
    "SMS Handoff":        "sms-handoff",
    # Gatekeeper redirected outreach to email instead of a phone number.
    "Email Handoff":      "email-handoff",
    # Voicemail counts as a dial + 6h cooldown, then cycles back into the
    # queue (dialer/queue eligibility query includes 'voicemail' status).
    "Voicemail":          "voicemail",
    # Gatekeeper is terminal — never re-enters the dialer queue, unlike a
    # plain no-answer/voicemail. Distinct from "not-interested" for reporting.
    "Gatekeeper":         "gatekeeper-blocked",
    # Gatekeeper said to reach the owner by email: the owner gets the Send
    # Info video by email, framed around their receptionist (send_info_queue.py).
    "Gatekeeper Deferral": "gatekeeper-deferral",
    # Manual follow-up is terminal from the dialer's perspective — not in
    # _ELIGIBLE_WHERE's status list, so it never gets auto re-dialed. Dylan
    # follows up himself rather than the system re-queueing it.
    "Follow Up (Manual)": "manual-followup",
}


class ClientCreate(BaseModel):
    name: str
    contact_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    notes: Optional[str] = None
    contact_id: Optional[str] = None
    is_test: bool = False
    calendly_url: Optional[str] = None
    booking_notification_enabled: bool = True


class ClientUpdate(BaseModel):
    name: Optional[str] = None
    contact_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None
    is_test: Optional[bool] = None
    calendly_url: Optional[str] = None
    booking_notification_enabled: Optional[bool] = None
    booking_notification_name: Optional[str] = None
    ads_manager_resource: Optional[str] = None
    registrar_resource: Optional[str] = None
    hosting_resource: Optional[str] = None
    funnel_resource: Optional[str] = None
    scheduling_resource: Optional[str] = None
    portal_slug: Optional[str] = None
    portal_emails: Optional[list[str]] = None


class ClientResourceCreate(BaseModel):
    label: str
    value: str
    sort_order: int = 0


class ClientResourceUpdate(BaseModel):
    label: Optional[str] = None
    value: Optional[str] = None
    sort_order: Optional[int] = None


class ClientWebsiteCreate(BaseModel):
    label: str
    url: str
    sort_order: int = 0


class ClientWebsiteUpdate(BaseModel):
    label: Optional[str] = None
    url: Optional[str] = None
    sort_order: Optional[int] = None


class ClientWebsiteStatsSet(BaseModel):
    views: int
    conversions: int


class ClientTransactionCreate(BaseModel):
    date: str
    description: Optional[str] = None
    amount: float
    is_income: bool = False
    category: str = "Other"
    notes: Optional[str] = None


class ClientTransactionUpdate(BaseModel):
    category: Optional[str] = None
    notes: Optional[str] = None


class ClientLinkContact(BaseModel):
    contact_id: Optional[str] = None


class ClientMarketingConfigUpdate(BaseModel):
    twilio_subaccount_sid: Optional[str] = None
    twilio_number: Optional[str] = None
    response_ai_enabled: Optional[bool] = None
    response_ai_context: Optional[str] = None
    response_ai_sequence: Optional[list] = None
    response_ai_min_delay_seconds: Optional[int] = None
    response_ai_max_words: Optional[int] = None
    response_ai_rules: Optional[str] = None
    calendly_api_token: Optional[str] = None
    calendly_event_type_url: Optional[str] = None
    ghl_api_token: Optional[str] = None
    landing_page_url: Optional[str] = None
    funnel_domain: Optional[str] = None
    booking_domain: Optional[str] = None   # e.g. book.clientdomain.com (setup step booking_domain)
    sms_terms_url: Optional[str] = None
    meta_pixel_id: Optional[str] = None
    meta_form_id: Optional[str] = None   # Instant Form built by hand in Meta (setup step lead_form)
    campaign_booking_goal: Optional[int] = None   # client_success.py pace bar + milestones
    campaign_length_days: Optional[int] = None    # optional; with an ad spend cap the campaign ends at the cap
    campaign_goal_label: Optional[str] = None     # "assessments", "consultations"... shown on client reports
    meta_ad_account_id: Optional[str] = None
    meta_page_id: Optional[str] = None
    dm_agent_enabled: Optional[bool] = None
    voice_agent_enabled: Optional[bool] = None
    react_voice_enabled: Optional[bool] = None
    react_call_without_consent: Optional[bool] = None
    remind_voice_enabled: Optional[bool] = None            # reminder confirm-call agent (2026-12-30)
    remind_call_without_consent: Optional[bool] = None
    voice_style: Optional[str] = None            # client_voice_agent.VOICE_STYLES key   # database reactivation voice agent (separate Retell agent)
    voice_id: Optional[str] = None
    voice_agent_name: Optional[str] = None
    voice_speed: Optional[float] = None
    instagram_account_id: Optional[str] = None
    call_forward_number: Optional[str] = None
    ad_creative_status: Optional[dict] = None
    guide_progress: Optional[dict] = None
    campaign_launched_at: Optional[datetime] = None


class ClientSmsSequenceUpdate(BaseModel):
    curiosity_opener: Optional[str] = None
    relevance: Optional[str] = None
    guarantee: Optional[str] = None
    ask: Optional[str] = None
    cta: Optional[str] = None


class SequenceStepUpdate(BaseModel):
    label: Optional[str] = None
    channel: Optional[str] = None
    subject: Optional[str] = None
    body: Optional[str] = None
    enabled: Optional[bool] = None


class SequenceEnabledSet(BaseModel):
    enabled: bool


class BookingAlertNameSet(BaseModel):
    name: str


class ClientRequestCreate(BaseModel):
    message: str


class ClientRequestUpdate(BaseModel):
    status: str  # 'open' | 'done'


class UploadPresignRequest(BaseModel):
    file_name: str
    file_type: Optional[str] = None
    file_size: Optional[int] = None


class UploadRecordCreate(BaseModel):
    file_name: str
    file_type: Optional[str] = None
    file_size: Optional[int] = None
    r2_key: str
    notes: Optional[str] = None


class OnboardingVideoCreate(BaseModel):
    title: str
    description: Optional[str] = None
    embed_url: str
    sort_order: int = 0


class OnboardingVideoUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    embed_url: Optional[str] = None
    sort_order: Optional[int] = None
    active: Optional[bool] = None
    video_r2_key: Optional[str] = None
    thumbnail_r2_key: Optional[str] = None


class OnboardingSectionSave(BaseModel):
    answers: dict
    completed: bool = False


class ActionItemCreate(BaseModel):
    title: str
    description: Optional[str] = None
    link_tab: Optional[str] = None
    link_url: Optional[str] = None
    sort_order: int = 0


class ActionItemUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    link_tab: Optional[str] = None
    link_url: Optional[str] = None
    sort_order: Optional[int] = None
    active: Optional[bool] = None
    # client_services.py ids; empty = shown to every client
    services: Optional[list[str]] = None


class ActionItemComplete(BaseModel):
    completed: bool


class LaunchChecklistItemCreate(BaseModel):
    title: str
    description: Optional[str] = None
    phase: str = "prelaunch"
    sort_order: int = 0


class LaunchChecklistItemUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    phase: Optional[str] = None
    sort_order: Optional[int] = None
    active: Optional[bool] = None
    # client_services.py ids; empty = shown to every client
    services: Optional[list[str]] = None


class LaunchChecklistStatusUpdate(BaseModel):
    completed: bool


ONBOARDING_SECTIONS = [
    "practice_snapshot",
    "legal",
    "ideal_patient",
    "offer_economics",
    "differentiation_voice",
    "current_marketing",
    "ops",
]
