// Shared source of truth for the client-portal onboarding questionnaire —
// used by pages/ClientPortal.jsx (the form itself) and panels/ClientsPanel.jsx
// (the admin read-only view of submitted answers) so the two never drift.
export const SECTIONS = [
  {
    key: "practice_snapshot",
    title: "Practice Snapshot",
    questions: [
      { key: "name_website", label: "Practice name & website" },
      { key: "service_area", label: "City/metro you serve, and do you treat multiple locations?" },
      { key: "clinic_address", label: "Clinic address where patients come in (street, city, state, ZIP), plus any parking or entrance tips. More than one location? List each one." },
      { key: "top_conditions", label: "Top 3–5 conditions or complaints you treat most" },
      { key: "insurance", label: "Do you accept insurance, cash-pay, or both? If insurance, which panels?" },
    ],
  },
  {
    key: "legal",
    title: "Legal & Business Registration",
    questions: [
      { key: "legal_business_name", label: "Legal business name — exactly as registered with the IRS (check your CP 575 EIN confirmation letter). Needed to set up your text messaging." },
      { key: "business_type", label: "Business type — e.g. LLC, Corporation, Sole Proprietorship, Partnership, Non-Profit" },
      { key: "business_ein", label: "EIN / Business Registration Number (format 12-3456789). If you're a sole proprietor with no EIN, just say so." },
      { key: "business_industry", label: "Business industry (e.g. Healthcare, Professional Services)" },
      { key: "business_website_url", label: "Business website URL — must be live and reflect this business" },
      { key: "business_address", label: "Business address (street, city, state, ZIP) — must match your registered business address" },
    ],
  },
  {
    key: "ideal_patient",
    title: "Ideal Patient",
    questions: [
      { key: "best_patient", label: "Describe your best patient — age range, what brought them in, why they stuck with the full plan of care" },
      { key: "drop_off_reason", label: "What's the #1 reason a good-fit patient doesn't book after inquiring?" },
    ],
  },
  {
    key: "offer_economics",
    title: "Offer & Economics",
    questions: [
      { key: "avg_visits", label: "Average number of visits per plan of care" },
      { key: "avg_revenue", label: "Average revenue per patient over a full plan of care, roughly" },
      { key: "specials", label: "Do you currently run any specials, free screens, or intro offers?" },
    ],
  },
  {
    key: "differentiation_voice",
    title: "Differentiation & Voice",
    questions: [
      { key: "why_you", label: "Why do patients choose you over the PT practice or chiro down the street?" },
      { key: "avoid", label: "Any phrases, claims, or tone you want us to avoid (regulatory, brand, or personal preference)?" },
      { key: "reviews", label: "Link to your best Google/FB reviews, or a couple of patient quotes we can use" },
    ],
  },
  {
    key: "current_marketing",
    title: "Current Marketing & Assets",
    questions: [
      { key: "past_marketing", label: "What marketing have you tried before, and what worked or flopped?" },
      { key: "assets", label: "Do you have existing photo/video of the clinic, staff, or patient sessions we can use?" },
      { key: "inquiry_volume", label: "Roughly how many new patient inquiries are you getting a month right now, from any source?" },
    ],
  },
  {
    key: "ops",
    title: "Ops",
    questions: [
      { key: "booking_software", label: "What do you currently book appointments with (software/system)?" },
      { key: "new_patient_hours", label: "Which days and times can new patients book a first visit with you? (e.g. Mon-Thu 10am-5:30pm)" },
      { key: "handoff", label: "Who on staff should the AI booking agent hand off to for anything it can't answer?" },
      { key: "call_handling", label: "When a lead calls your practice's texting number, what should happen? Give us the phone number calls should forward to, or write \"text only\" if you'd rather not take calls and want the AI agent to follow up by text after a missed call." },
      { key: "no_show_rate", label: "Rough no-show rate today, if you know it" },
    ],
  },
];
