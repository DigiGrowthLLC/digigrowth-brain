import React, { useState, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { useParams } from "react-router-dom";
import logoWordmark from "../assets/logo-wordmark.png";
import {
  LineChart, Line,
  BarChart, Bar,
  XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer,
} from "recharts";
import { SECTIONS as ALL_SECTIONS } from "../onboardingSections.js";
import PeriodToggle from "../components/PeriodToggle.jsx";
import PatientOutcomeCard from "../PatientOutcomeCard.jsx";
import PatientIntake from "../PatientIntake.jsx";

// Shared "All Time / Month / Week / Today" bucket vocabulary — matches
// dashboard/backend/routers/client_portal.py's _PERIOD_INTERVAL exactly
// (string keys, not the internal Analytics tab's numeric-days convention),
// used by both the Dashboard tab's period selector and the Inbox tab's
// time filter below.
const PORTAL_PERIOD_OPTIONS = [["today", "Today"], ["week", "Week"], ["month", "Month"], ["all", "All Time"]];

// An appointment counts as "still upcoming" until an hour past its actual
// time — a bit of grace for a call running long — rather than the instant
// its clock time passes. Defined once here (not just near the Appointments
// tab further down) so the dashboard's UpcomingAppointmentsWidget can apply
// the same rule: the backend's status=scheduled filter alone doesn't mean
// "in the future" — a past appointment whose outcome was never marked
// Show/No-Show/Closed stays status='scheduled' forever, so without this
// client-side time check it would show up as "upcoming" indefinitely.
const APPT_PAST_GRACE_MS = 60 * 60 * 1000;

// Portal navigation (revamp 2026-11-16): one flat sidebar in plain words,
// grouped by what the client is trying to do, instead of two rows of tabs.
// Leaf ids are unchanged (tab state, onGoToTab/setTab callers and action
// items' stored link_tab values all still match on them).
const NAV_GROUPS = [
  { label: "Overview", items: [
    { id: "dashboard", label: "Home", icon: "home", desc: "" },
    { id: "analytics", label: "Results", icon: "chart", desc: "How your ads turn into leads, booked visits and patients." },
  ] },
  { label: "Patients", items: [
    { id: "inbox", label: "Inbox", icon: "chat", desc: "Every text conversation with your leads. Read and reply right here." },
    { id: "leads", label: "Leads", icon: "users", desc: "Everyone who has reached out. Click a name to see their details, tag them or book them." },
    { id: "appointments", label: "Appointments", icon: "calendar", desc: "Upcoming and past visits booked for you. Mark who showed up so your results stay accurate." },
  ] },
  { label: "Your marketing", items: [
    { id: "sequences", label: "Automatic Texts", icon: "bolt", desc: "The texts that go out for you automatically: confirmations, reminders and follow-ups. Switch any of them on or off." },
    { id: "website", label: "Your Website", icon: "globe", desc: "Your booking page and how many visitors it turns into appointments." },
  ] },
  { label: "Getting started", items: [
    { id: "onboarding", label: "Setup Steps", icon: "rocket", desc: "A few things we need from you to get everything live. Work through them top to bottom." },
    { id: "todo", label: "Launch Progress", icon: "check", desc: "What we're setting up for you and where each piece stands. Nothing to do here, it updates by itself." },
    { id: "upload", label: "Upload Files", icon: "upload", desc: "Send us photos, your logo, patient lists or anything else we ask for." },
    { id: "videos", label: "How-To Videos", icon: "play", desc: "Short walkthroughs of everything in your portal." },
    { id: "team", label: "Team Access", icon: "users", desc: "Who on your team can log in to this portal. Add anyone who needs access." },
  ] },
];
const NAV_ITEMS = NAV_GROUPS.flatMap((g) => g.items);

// Flat leaf-id -> label lookup — ActionItemRow's "Go to {label}" link
// (item.link_tab references a leaf id directly) reads this.
const TAB_LABELS = Object.fromEntries(NAV_ITEMS.map((i) => [i.id, i.label]));

const NAV_ICON_PATHS = {
  home: "M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z",
  chart: "M4 20V10M10 20V4M16 20v-7M22 20H2",
  chat: "M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z",
  users: "M16 20v-1.5a3.5 3.5 0 0 0-3.5-3.5h-5A3.5 3.5 0 0 0 4 18.5V20M10 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM20 20v-1.5a3.5 3.5 0 0 0-2.5-3.4M15.5 4.2a3.5 3.5 0 0 1 0 6.6",
  calendar: "M4 6.5A1.5 1.5 0 0 1 5.5 5h13A1.5 1.5 0 0 1 20 6.5v12a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5zM4 10h16M8 3v4M16 3v4",
  bolt: "M13 2 4 14h7l-1 8 9-12h-7z",
  globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18",
  rocket: "M5 15c-1.5 1.5-2 5-2 5s3.5-.5 5-2M9 13l2 2M14.5 4.5c2-1.5 5.5-1.5 5.5-1.5s0 3.5-1.5 5.5L12 15l-3-3zM9 9H5l2.5-3H11M15 15v4l-3 2.5V18",
  check: "M9 11.5 11.5 14 16 9M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z",
  upload: "M12 15V4M7.5 8.5 12 4l4.5 4.5M4 15v3.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V15",
  play: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM10 8.5v7l6-3.5z",
  menu: "M4 7h16M4 12h16M4 17h16",
  close: "M6 6l12 12M18 6 6 18",
};
function NavIcon({ name, size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" style={{ flexShrink: 0 }}>
      <path d={NAV_ICON_PATHS[name]} />
    </svg>
  );
}

function Field({ q, value, onChange }) {
  return (
    <div style={{ marginBottom: 18 }}>
      <label style={{ display: "block", fontFamily: "'Space Grotesk', sans-serif", fontSize: 13, color: "#b8cce8", marginBottom: 6 }}>
        {q.label}
      </label>
      <textarea
        className="dg-input"
        rows={2}
        value={value || ""}
        onChange={(e) => onChange(q.key, e.target.value)}
        style={{ width: "100%", resize: "vertical", fontFamily: "'Space Grotesk', sans-serif" }}
      />
    </div>
  );
}

function ActionItemRow({ token, item, onUpdated, onGoToTab }) {
  const [saving, setSaving] = useState(false);
  const done = !!item.completed_at;

  const toggle = async () => {
    setSaving(true);
    const r = await fetch(`/portal-api/${token}/action-items/${item.id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ completed: !done }),
    });
    if (r.ok) {
      const updated = await r.json();
      onUpdated({ ...item, completed_at: updated.completed_at });
    }
    setSaving(false);
  };

  return (
    <div style={{
      display: "flex", alignItems: "flex-start", gap: 12, padding: "12px 16px", borderRadius: 10,
      background: done ? "rgba(20,200,130,0.05)" : "rgba(255,255,255,0.02)",
      border: done ? "1px solid rgba(20,200,130,0.2)" : "1px solid transparent",
    }}>
      <button onClick={toggle} disabled={saving} style={{
        flexShrink: 0, width: 20, height: 20, marginTop: 2, borderRadius: 5, cursor: "pointer",
        border: done ? "1px solid #14c882" : "1px solid rgba(58,123,213,0.35)",
        background: done ? "#14c882" : "transparent",
        color: "#06110c", fontSize: 12, fontWeight: 700,
        display: "flex", alignItems: "center", justifyContent: "center",
      }}>{done ? "✓" : ""}</button>
      <div style={{ flex: 1 }}>
        <div style={{ fontSize: 13.5, fontWeight: 600, color: done ? "#8fd9bd" : "#d0e8ff", textDecoration: done ? "line-through" : "none" }}>
          {item.title}
        </div>
        {item.description && (
          <div style={{ fontSize: 12, color: "#8aaad0", marginTop: 3, lineHeight: 1.5, whiteSpace: "pre-wrap" }}>{item.description}</div>
        )}
        {item.link_tab && TAB_LABELS[item.link_tab] && (
          <button onClick={() => onGoToTab(item.link_tab)} style={{ marginTop: 6, background: "none", border: "none", color: "#3a7bd5", fontSize: 11.5, cursor: "pointer", padding: 0, textDecoration: "underline" }}>
            ▶ Go to {TAB_LABELS[item.link_tab]}
          </button>
        )}
        {item.link_url && (
          <a href={item.link_url} target="_blank" rel="noreferrer" style={{ display: "block", marginTop: 6, color: "#3a7bd5", fontSize: 11.5, textDecoration: "underline" }}>
            ▶ {item.link_url.includes("/stripe/connect") ? "Connect Stripe" : item.link_url.includes("/artifact/") ? "Open the step-by-step guide" : "Open Link"}
          </a>
        )}
      </div>
    </div>
  );
}

function NextStepsSection({ token, onGoToTab }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(`/portal-api/${token}/action-items`)
      .then((r) => r.json())
      .then((data) => { setItems(data); setLoading(false); })
      .catch(() => setLoading(false));
  }, [token]);

  if (loading || items.length === 0) return null;

  const doneCount = items.filter((i) => i.completed_at).length;

  return (
    <div style={{ marginBottom: 28 }}>
      <SectionHeading>Next Steps ({doneCount}/{items.length})</SectionHeading>
      <div className="glass-card" style={{ padding: 12, display: "flex", flexDirection: "column", gap: 8 }}>
        {items.map((item) => (
          <ActionItemRow
            key={item.id}
            token={token}
            item={item}
            onUpdated={(updated) => setItems((prev) => prev.map((i) => (i.id === updated.id ? updated : i)))}
            onGoToTab={onGoToTab}
          />
        ))}
      </div>
    </div>
  );
}

// Read-only counterpart to NextStepsSection: DigiGrowth's own launch-
// readiness checklist. Unlike Next Steps (client checks these off
// themselves), the agency completes these on the client's behalf from the
// admin Clients panel — the client just watches progress here, no checkbox
// to click. Grouped Prelaunch / Post Launch to mirror the admin catalog.
const CHECKLIST_PHASE_LABELS = { prelaunch: "Prelaunch", post_launch: "Post Launch" };

function ChecklistRow({ item }) {
  const done = !!item.completed_at;
  return (
    <div style={{
      display: "flex", alignItems: "flex-start", gap: 12, padding: "12px 16px", borderRadius: 10,
      background: done ? "rgba(20,200,130,0.05)" : "rgba(255,255,255,0.02)",
      border: done ? "1px solid rgba(20,200,130,0.2)" : "1px solid transparent",
    }}>
      <div style={{
        flexShrink: 0, width: 20, height: 20, marginTop: 2, borderRadius: 5,
        border: done ? "1px solid #14c882" : "1px solid rgba(58,123,213,0.35)",
        background: done ? "#14c882" : "transparent",
        color: "#06110c", fontSize: 12, fontWeight: 700,
        display: "flex", alignItems: "center", justifyContent: "center",
      }}>{done ? "✓" : ""}</div>
      <div style={{ flex: 1 }}>
        <div style={{ fontSize: 13.5, fontWeight: 600, color: done ? "#8fd9bd" : "#d0e8ff", textDecoration: done ? "line-through" : "none" }}>
          {item.title}
        </div>
        {item.description && (
          <div style={{ fontSize: 12, color: "#8aaad0", marginTop: 3, lineHeight: 1.5, whiteSpace: "pre-wrap" }}>{item.description}</div>
        )}
      </div>
    </div>
  );
}

function ChecklistPhaseGroup({ label, items }) {
  if (items.length === 0) return null;
  const doneCount = items.filter((i) => i.completed_at).length;
  return (
    <div style={{ marginBottom: 18 }}>
      <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#5a7aa0", letterSpacing: "0.12em", marginBottom: 8 }}>
        {label.toUpperCase()} ({doneCount}/{items.length})
      </div>
      <div className="glass-card" style={{ padding: 12, display: "flex", flexDirection: "column", gap: 8 }}>
        {items.map((item) => <ChecklistRow key={item.id} item={item} />)}
      </div>
    </div>
  );
}

function LaunchChecklistTab({ token }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(`/portal-api/${token}/todo`)
      .then((r) => r.json())
      .then((data) => { setItems(data); setLoading(false); })
      .catch(() => setLoading(false));
  }, [token]);

  const prelaunch = items.filter((i) => (i.phase || "prelaunch") === "prelaunch");
  const postLaunch = items.filter((i) => i.phase === "post_launch");
  // Top progress bar tracks only prelaunch — post-launch items are a
  // separate, ongoing phase and shouldn't dilute "ready to launch" progress.
  const doneCount = prelaunch.filter((i) => i.completed_at).length;
  const pct = prelaunch.length ? Math.round((doneCount / prelaunch.length) * 100) : 0;

  return (
    <div>
      <div className="glass-card" style={{ padding: "20px 24px", marginBottom: 24 }}>
        <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff", marginBottom: 6 }}>
          Watch as we get you ready to launch
        </div>
        <div style={{ fontSize: 12.5, color: "#8aaad0", lineHeight: 1.6, marginBottom: !loading && prelaunch.length > 0 ? 16 : 0 }}>
          This is our own checklist, not yours — we're handling every item below.
          Check back anytime to see our progress as we build out your campaign.
        </div>
        {!loading && prelaunch.length > 0 && (
          <div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 6 }}>
              <span style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#5a7aa0", letterSpacing: "0.1em" }}>
                {doneCount} OF {prelaunch.length} COMPLETE
              </span>
              <span style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 13, fontWeight: 700, color: "#6ab0ff" }}>{pct}%</span>
            </div>
            <div style={{ height: 6, borderRadius: 999, background: "rgba(58,123,213,0.1)", overflow: "hidden" }}>
              <div style={{ height: "100%", width: `${pct}%`, borderRadius: 999, background: "linear-gradient(90deg, #3a7bd5, #14c882)", transition: "width 0.3s ease" }} />
            </div>
          </div>
        )}
      </div>

      {loading && <div style={{ color: "#5a7aa0", fontFamily: "'Share Tech Mono', monospace", fontSize: 11, padding: 20 }}>LOADING...</div>}
      {!loading && items.length === 0 && (
        <div style={{ textAlign: "center", padding: 60, fontFamily: "'Share Tech Mono', monospace", fontSize: 11, color: "#4a6a90", letterSpacing: "0.12em" }}>
          NOTHING ON THE CHECKLIST YET
        </div>
      )}
      {!loading && items.length > 0 && (
        <>
          <ChecklistPhaseGroup label={CHECKLIST_PHASE_LABELS.prelaunch} items={prelaunch} />
          <ChecklistPhaseGroup label={CHECKLIST_PHASE_LABELS.post_launch} items={postLaunch} />
        </>
      )}

      <RequestSection token={token} />
    </div>
  );
}

const REQUEST_STATUS_LABELS = { open: "Open", done: "Done" };

function RequestSection({ token }) {
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const load = () => {
    fetch(`/portal-api/${token}/requests`)
      .then((r) => r.json())
      .then((data) => { setRequests(data); setLoading(false); })
      .catch(() => setLoading(false));
  };

  useEffect(load, [token]);

  const submit = async () => {
    const trimmed = message.trim();
    if (!trimmed) return;
    setSubmitting(true);
    const r = await fetch(`/portal-api/${token}/requests`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: trimmed }),
    });
    if (r.ok) {
      setMessage("");
      load();
    }
    setSubmitting(false);
  };

  return (
    <div style={{ marginTop: 28 }}>
      <SectionHeading>Have Something You Need Done?</SectionHeading>
      <div className="glass-card" style={{ padding: 18, marginBottom: 16 }}>
        <div style={{ fontSize: 12.5, color: "#8aaad0", marginBottom: 10, lineHeight: 1.5 }}>
          Noticed something that needs fixing, or want us to add/change something? Let us know here.
        </div>
        <textarea
          className="dg-input"
          rows={3}
          placeholder="e.g. Can you update the phone number on my landing page?"
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          style={{ width: "100%", resize: "vertical", boxSizing: "border-box", marginBottom: 10 }}
        />
        <div style={{ display: "flex", justifyContent: "flex-end" }}>
          <button className="btn btn-primary" onClick={submit} disabled={submitting || !message.trim()} style={{ fontSize: 12 }}>
            {submitting ? "Sending…" : "Send Request"}
          </button>
        </div>
      </div>

      {!loading && requests.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {requests.map((r) => (
            <div key={r.id} className="glass-card" style={{ padding: "12px 16px", display: "flex", alignItems: "flex-start", gap: 12 }}>
              <span style={{
                flexShrink: 0, marginTop: 2, fontFamily: "'Share Tech Mono', monospace", fontSize: 9,
                padding: "3px 8px", borderRadius: 999, letterSpacing: "0.06em",
                color: r.status === "done" ? "#8fd9bd" : "#f0c078",
                background: r.status === "done" ? "rgba(20,200,130,0.1)" : "rgba(240,160,40,0.1)",
                border: r.status === "done" ? "1px solid rgba(20,200,130,0.25)" : "1px solid rgba(240,160,40,0.25)",
              }}>
                {REQUEST_STATUS_LABELS[r.status].toUpperCase()}
              </span>
              <div style={{ flex: 1, fontSize: 13, color: "#d0e8ff", lineHeight: 1.5, textDecoration: r.status === "done" ? "line-through" : "none", opacity: r.status === "done" ? 0.7 : 1 }}>
                {r.message}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function fmtBytes(n) {
  if (n == null) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

// Team access (backend: client_portal.py /team + portal_links.py). Everyone
// listed logs in with their own email and a 6-digit code.
function TeamTab({ token }) {
  const [data, setData] = useState(null);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    fetch(`/portal-api/${token}/team`).then((r) => (r.ok ? r.json() : null)).then(setData).catch(() => setData(null));
  }, [token]);

  const call = async (method, path, body) => {
    setBusy(true); setErr("");
    const r = await fetch(`/portal-api/${token}/team${path}`, {
      method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined,
    });
    const d = await r.json().catch(() => ({}));
    if (r.ok) setData(d); else setErr(d.detail || "Something went wrong. Please try again.");
    setBusy(false);
    return r.ok;
  };
  const add = async (e) => { e.preventDefault(); if (await call("POST", "", { email })) setEmail(""); };

  if (!data) return <div style={{ color: "#5a7aa0", fontSize: 13, padding: 40 }}>Loading…</div>;

  const label = (l) => (l.fixed ? "Main login" : l.source === "Added login" ? "Added by your team" : l.source);
  return (
    <div className="glass-card" style={{ padding: "22px 24px", maxWidth: 680 }}>
      <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff" }}>
        People with access <span style={{ color: "#5f7aa6", fontWeight: 500, fontSize: 14 }}>({data.logins.length})</span>
      </div>
      <div style={{ fontSize: 13, color: "#8aaad0", lineHeight: 1.6, marginTop: 4 }}>
        Everyone here logs in at this same address with their own email and a 6-digit code.
      </div>

      <div style={{ marginTop: 14 }}>
        {data.logins.map((l) => (
          <div key={l.email} style={{ display: "flex", alignItems: "center", gap: 12, padding: "11px 0", borderTop: "1px solid rgba(106,176,255,0.12)" }}>
            <div style={{ width: 34, height: 34, borderRadius: "50%", flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center",
              background: "rgba(58,123,213,0.18)", color: "#8fb8ff", fontWeight: 700, fontSize: 13 }}>
              {(l.email || "?")[0].toUpperCase()}
            </div>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontSize: 14, color: "#e8eefc", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={l.email}>{l.email}</div>
              <div style={{ fontSize: 12, color: "#5f7aa6", marginTop: 1 }}>{label(l)}</div>
            </div>
            {!l.fixed && (
              <button className="btn btn-secondary" style={{ padding: "4px 12px", flexShrink: 0 }} disabled={busy}
                onClick={() => call("DELETE", `/${encodeURIComponent(l.email)}`)}>Remove</button>
            )}
          </div>
        ))}
        {data.domains.length > 0 && (
          <div style={{ padding: "11px 0", borderTop: "1px solid rgba(106,176,255,0.12)", fontSize: 13, color: "#8aaad0", lineHeight: 1.6 }}>
            Anyone with an {data.domains.map((d) => `@${d}`).join(" or ")} email can also log in.
          </div>
        )}
      </div>

      <div style={{ borderTop: "1px solid rgba(106,176,255,0.12)", paddingTop: 16, marginTop: 4 }}>
        <div style={{ fontSize: 14, fontWeight: 600, color: "#e8eefc", marginBottom: 8 }}>Add a teammate</div>
        <form onSubmit={add} style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <input type="email" required className="dg-input" placeholder="name@yourclinic.com" value={email}
            onChange={(e) => setEmail(e.target.value)} style={{ flex: 1, minWidth: 200 }} />
          <button className="btn btn-primary" disabled={busy}>{busy ? "Adding…" : "Add"}</button>
        </form>
        {err && <div style={{ marginTop: 10, fontSize: 13, color: "#ff8a8a" }}>{err}</div>}
        <div style={{ marginTop: 10, fontSize: 12.5, color: "#5f7aa6", lineHeight: 1.6 }}>
          Nothing is sent until they try to log in. Removing someone stops them from logging in again; if they're already logged in on a device, ask us to reset your portal link.
        </div>
      </div>
    </div>
  );
}

function UploadTab({ token }) {
  const [configured, setConfigured] = useState(null);
  const [files, setFiles] = useState([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState([]); // [{name, status: 'uploading'|'error'}]
  const [notes, setNotes] = useState("");
  const fileInputRef = useRef(null);

  const load = () => {
    fetch(`/portal-api/${token}/uploads`)
      .then((r) => r.json())
      .then((data) => { setFiles(data); setLoading(false); })
      .catch(() => setLoading(false));
  };

  useEffect(() => {
    fetch(`/portal-api/${token}/uploads/status`)
      .then((r) => r.json())
      .then((data) => setConfigured(data.configured))
      .catch(() => setConfigured(false));
    load();
  }, [token]);

  const uploadOne = async (file) => {
    setUploading((u) => [...u, { name: file.name, status: "uploading" }]);
    try {
      const presignRes = await fetch(`/portal-api/${token}/uploads/presign`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file_name: file.name, file_type: file.type, file_size: file.size }),
      });
      if (!presignRes.ok) throw new Error("presign failed");
      const { upload_url, r2_key } = await presignRes.json();

      const putRes = await fetch(upload_url, {
        method: "PUT",
        headers: { "Content-Type": file.type || "application/octet-stream" },
        body: file,
      });
      if (!putRes.ok) throw new Error("upload failed");

      await fetch(`/portal-api/${token}/uploads`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          file_name: file.name, file_type: file.type, file_size: file.size,
          r2_key, notes: notes.trim() || undefined,
        }),
      });
      setUploading((u) => u.filter((f) => f.name !== file.name));
      load();
    } catch {
      setUploading((u) => u.map((f) => (f.name === file.name ? { ...f, status: "error" } : f)));
    }
  };

  const handleFiles = (fileList) => {
    Array.from(fileList).forEach(uploadOne);
    setNotes("");
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  return (
    <div>
      <div className="glass-card" style={{ padding: "20px 24px", marginBottom: 24 }}>
        <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff", marginBottom: 6 }}>
          Send Us Files
        </div>
        <div style={{ fontSize: 12.5, color: "#8aaad0", lineHeight: 1.6 }}>
          Got photos, videos, testimonials, logos, or documents we can use in your marketing? Upload
          them here and we'll take it from there.
        </div>
      </div>

      {configured === false && (
        <div className="glass-card" style={{ textAlign: "center", padding: 30, color: "#5a7aa0", fontSize: 13, marginBottom: 20 }}>
          File uploads aren't connected yet — check back soon.
        </div>
      )}

      {configured && (
        <div className="glass-card" style={{ padding: 20, marginBottom: 24 }}>
          <div style={{ marginBottom: 12 }}>
            <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9, color: "#5a7aa0", letterSpacing: "0.12em", marginBottom: 6 }}>
              NOTES (OPTIONAL)
            </div>
            <input
              className="dg-input"
              placeholder="e.g. Photos for the new landing page"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              style={{ width: "100%", boxSizing: "border-box" }}
            />
          </div>
          <input
            ref={fileInputRef}
            type="file"
            multiple
            onChange={(e) => e.target.files.length && handleFiles(e.target.files)}
            style={{ display: "none" }}
            id="portal-upload-input"
          />
          <label
            htmlFor="portal-upload-input"
            style={{
              display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center",
              gap: 8, padding: "36px 20px", borderRadius: 10, cursor: "pointer",
              border: "1.5px dashed rgba(58,123,213,0.35)", background: "rgba(58,123,213,0.04)",
            }}
          >
            <span style={{ fontSize: 26 }}>📁</span>
            <span style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 13, color: "#8aaad0" }}>
              Click to choose files, or drag them here
            </span>
          </label>

          {uploading.length > 0 && (
            <div style={{ marginTop: 14, display: "flex", flexDirection: "column", gap: 6 }}>
              {uploading.map((f) => (
                <div key={f.name} style={{ fontSize: 12, color: f.status === "error" ? "#e05c5c" : "#6ab0ff", fontFamily: "'Share Tech Mono', monospace" }}>
                  {f.status === "error" ? `✕ ${f.name} — upload failed` : `⏳ ${f.name} — uploading…`}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {!loading && files.length > 0 && (
        <div>
          <SectionHeading>Uploaded ({files.length})</SectionHeading>
          <div className="glass-card" style={{ padding: 8 }}>
            {files.map((f) => (
              <div key={f.id} style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 12px", borderRadius: 8 }}>
                <span style={{ fontSize: 16, flexShrink: 0 }}>📄</span>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontSize: 13, color: "#d0e8ff", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.file_name}</div>
                  {f.notes && <div style={{ fontSize: 11, color: "#5a7096", marginTop: 2 }}>{f.notes}</div>}
                </div>
                <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#5a7aa0", flexShrink: 0 }}>
                  {fmtBytes(f.file_size)}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function OnboardingFormSection({ token, hiddenSections }) {
  // Sections that don't apply to this client's services (client_services.py SECTION_SERVICES).
  const SECTIONS = ALL_SECTIONS.filter((s) => !(hiddenSections || []).includes(s.key));
  const [responses, setResponses] = useState({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(null);
  const [openSection, setOpenSection] = useState(null); // all closed until clicked
  const [collapsed, setCollapsed] = useState(false);

  useEffect(() => {
    fetch(`/portal-api/${token}/onboarding`)
      .then((r) => r.json())
      .then((data) => { setResponses(data.responses || {}); setLoading(false); })
      .catch(() => setLoading(false));
  }, [token]);

  const answersFor = (sectionKey) => responses[sectionKey]?.answers || {};

  const setAnswer = (sectionKey, qKey, val) => {
    setResponses((prev) => ({
      ...prev,
      [sectionKey]: { ...prev[sectionKey], answers: { ...(prev[sectionKey]?.answers || {}), [qKey]: val } },
    }));
  };

  const save = async (sectionKey, completed) => {
    setSaving(sectionKey);
    const r = await fetch(`/portal-api/${token}/onboarding/${sectionKey}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers: answersFor(sectionKey), completed }),
    });
    if (r.ok) {
      const updated = await r.json();
      setResponses((prev) => ({ ...prev, [sectionKey]: updated }));
    }
    setSaving(null);
  };

  const completedCount = SECTIONS.filter((s) => responses[s.key]?.completed_at).length;

  return (
    <div>
      <div
        onClick={() => setCollapsed((c) => !c)}
        style={{ display: "flex", alignItems: "center", justifyContent: "space-between", cursor: "pointer", marginBottom: collapsed ? 0 : 12 }}
      >
        <SectionHeading>Onboarding Form ({completedCount}/{SECTIONS.length})</SectionHeading>
        <span style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#5a7aa0" }}>{collapsed ? "▼" : "▲"}</span>
      </div>

      {!collapsed && (loading ? (
        <div style={{ color: "#5a7aa0", fontFamily: "'Share Tech Mono', monospace", fontSize: 11, padding: 20 }}>LOADING...</div>
      ) : (
        SECTIONS.map((s) => {
          const isDone = !!responses[s.key]?.completed_at;
          const isOpen = openSection === s.key;
          return (
            <div key={s.key} className="glass-card" style={{ marginBottom: 14, padding: 0, overflow: "hidden" }}>
              <button
                onClick={() => setOpenSection(isOpen ? null : s.key)}
                style={{ width: "100%", textAlign: "left", background: "none", border: "none", cursor: "pointer", padding: "16px 20px", display: "flex", alignItems: "center", gap: 12 }}
              >
                <span style={{ fontFamily: "'Space Grotesk', sans-serif", fontWeight: 600, fontSize: 14, color: "#d0e8ff", flex: 1 }}>
                  {s.title}
                </span>
                {isDone && (
                  <span style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#14c882", letterSpacing: "0.08em" }}>
                    ✓ COMPLETE
                  </span>
                )}
                <span style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#5a7aa0" }}>
                  {isOpen ? "▲" : "▼"}
                </span>
              </button>
              {isOpen && (
                <div style={{ padding: "0 20px 20px", borderTop: "1px solid rgba(58,123,213,0.1)", paddingTop: 16 }}>
                  {s.questions.map((q) => (
                    <Field key={q.key} q={q} value={answersFor(s.key)[q.key]} onChange={(qk, val) => setAnswer(s.key, qk, val)} />
                  ))}
                  <div style={{ display: "flex", gap: 10 }}>
                    <button className="btn btn-secondary" onClick={() => save(s.key, false)} disabled={saving === s.key}>
                      {saving === s.key ? "Saving..." : "Save"}
                    </button>
                    <button className="btn btn-primary" onClick={() => save(s.key, true)} disabled={saving === s.key}>
                      {saving === s.key ? "Saving..." : "Save & Mark Complete"}
                    </button>
                  </div>
                </div>
              )}
            </div>
          );
        })
      ))}
    </div>
  );
}

function OnboardingTab({ token, onGoToTab, hiddenSections }) {
  return (
    <div>
      <NextStepsSection token={token} onGoToTab={onGoToTab} />
      <OnboardingFormSection token={token} hiddenSections={hiddenSections} />
    </div>
  );
}

// This client's live SMS copy (client_sequence_steps) — DigiGrowth staff edit
// it from the Clients admin panel; the client can switch texts on/off here.
const SEQUENCE_LABELS = {
  prospect_followup: "Prospect Follow-Up",
  appointment_reminder: "Appointment Reminders",
  no_show: "No Show Follow-Up",
  cancellation: "Cancellation Follow-Up",
};
const SEQUENCE_SUMMARY = {
  prospect_followup: "Texts leads who go quiet, until they reply or book.",
  appointment_reminder: "Reminds patients before their appointment.",
  no_show: "Gets patients who miss their appointment back on the schedule.",
  cancellation: "Gets patients who cancel back on the schedule.",
};
const SEQUENCE_ORDER = ["prospect_followup", "appointment_reminder", "no_show", "cancellation"];

// Send timing per column — mirrors client_followup_sequence.py's _TOUCHES
// (chained off the previous touch), client_appointment_reminders.py's
// _WINDOW_HOURS_BY_TOUCH and client_appointment_sequence.py's _TOUCH_DELAYS.
const SEQUENCE_TIMING = {
  prospect_followup: ["3 hours without a reply", "24 hours later", "3 days later", "7 days later"],
  appointment_reminder: ["Right after booking", "24 hours before", "6 hours before", "1 hour before"],
  no_show: ["Right away", "After 3 hours", "After 24 hours"],
  cancellation: ["Right away", "After 3 hours", "After 24 hours"],
};
// Index 0 = the Booking Confirmation (step_order -2), then the 24h/6h/1h windows.
const REMINDER_TITLES = ["Booking Confirmation", "24 Hour Reminder", "6 Hour Reminder", "1 Hour Reminder"];

// One column per touch: each touch owns a step_order pair (0-1 = Touch 1,
// 2-3 = Touch 2…; only the SMS step is left in it now), grouped from
// step_order rather than the label so a renamed step still lands in the
// right column.
function sequenceColumns(key, group) {
  const sorted = [...group].sort((a, b) => a.step_order - b.step_order);
  const cols = [];
  for (const s of sorted) {
    const i = Math.floor(s.step_order / 2) + (key === "appointment_reminder" ? 1 : 0);
    if (i < 0) continue;
    const title = key === "appointment_reminder" ? (REMINDER_TITLES[i] || `Reminder ${i}`) : `Touch ${i + 1}`;
    if (!cols[i]) cols[i] = { title, timing: (SEQUENCE_TIMING[key] || [])[i], steps: [] };
    cols[i].steps.push(s);
  }
  return cols.filter(Boolean);
}

// On/off pill for one message or a whole sequence (client_sequence_steps.
// enabled — the same flag DigiGrowth's admin view switches).
function OnOffSwitch({ on, onChange, busy, text }) {
  return (
    <button
      type="button" role="switch" aria-checked={on} disabled={busy}
      onClick={() => onChange(!on)}
      title={on ? "On: click to turn off" : "Off: click to turn on"}
      style={{ display: "inline-flex", alignItems: "center", gap: 6, background: "transparent", border: "none", padding: 0, cursor: busy ? "wait" : "pointer" }}
    >
      <span style={{
        position: "relative", width: 30, height: 16, borderRadius: 999, flexShrink: 0,
        background: on ? "rgba(20,200,130,0.25)" : "rgba(90,111,143,0.2)",
        border: `1px solid ${on ? "rgba(20,200,130,0.6)" : "rgba(90,111,143,0.45)"}`,
      }}>
        <span style={{
          position: "absolute", top: 1, left: on ? 15 : 1, width: 12, height: 12, borderRadius: "50%",
          background: on ? "#14c882" : "#5a6f8f", transition: "left 0.15s",
        }} />
      </span>
      <span style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9, letterSpacing: "0.08em", color: on ? "#14c882" : "#5a6f8f" }}>
        {text || (on ? "ON" : "OFF")}
      </span>
    </button>
  );
}

// One messaging block on the Your Messaging tab: title + one-line summary and
// its controls on top, a divider, then the messages themselves.
function MessagingSection({ title, summary, controls, children }) {
  return (
    <div className="glass-card" style={{ padding: "20px 24px", marginBottom: 20 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}>
        <div style={{ flex: 1, minWidth: 200 }}>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 15, fontWeight: 700, color: "#f0f4ff" }}>{title}</div>
          {summary && <div style={{ fontSize: 12, color: "#6a84a8", marginTop: 3 }}>{summary}</div>}
        </div>
        {controls}
      </div>
      <div className="dg-divider" style={{ margin: "16px 0" }} />
      {children}
    </div>
  );
}

// One touch: its title + send timing and on/off switch, then the text itself.
function SequenceStepCard({ title, timing, step, onToggle, busy }) {
  return (
    <div className="glass-card-sm" style={{ padding: 16, display: "flex", flexDirection: "column", minWidth: 0, opacity: step.enabled === false ? 0.55 : 1 }}>
      <div style={{ display: "flex", alignItems: "flex-start", gap: 8 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontWeight: 600, fontSize: 13, color: "#e8f0ff" }}>{title}</div>
          {timing && (
            <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9.5, color: "#5a7aa0", letterSpacing: "0.06em", marginTop: 3 }}>
              {timing.toUpperCase()}
            </div>
          )}
        </div>
        {onToggle && <OnOffSwitch on={step.enabled !== false} onChange={onToggle} busy={busy} />}
      </div>
      <div className="dg-divider" style={{ margin: "12px 0" }} />
      <div style={{ fontSize: 12.5, color: "#8aaad0", lineHeight: 1.6, whiteSpace: "pre-wrap", overflowWrap: "anywhere", minWidth: 0 }}>{step.body}</div>
    </div>
  );
}

// ── Live sequence management — client-portal port of
// panels/SequenceQueueModal.jsx, backed by the client-branded engines
// (client_appointment_reminders.py / client_appointment_sequence.py) via
// /portal-api/{token}/sequences/{sequence}/... instead of
// /api/appointment-reminders/sequence/{sequence}/... — same three sequence
// keys ("reminder" | "no_show" | "cancel"), same shape, just token-scoped to
// this one client's own leads.

const CLIENT_SEQUENCE_COPY = {
  followup: {
    title: "Prospect Follow-Up — Active Prospects",
    emptyLabel: "NOBODY CURRENTLY IN THE FOLLOW-UP SEQUENCE",
    removeLabel: "Stop Sequence",
    removeConfirm: (name) => `Stop the follow-up sequence for ${name}? They'll get no more follow-up texts unless you or your assistant text them again.`,
    addTitle: "Add Prospect to Follow-Up",
    addHint: "Booked or Unqualified leads can't be added. The 4 texts go out 3 hours, 27 hours, about 4 days, and about 11 days after your last unanswered message, never overnight, and stop the moment they reply.",
    addLabel: "+ Add Prospect",
  },
  no_show: {
    title: "No Show Follow-Up — Active Patients",
    emptyLabel: "NOBODY CURRENTLY IN THE NO-SHOW SEQUENCE",
    removeLabel: "Stop Sequence",
    removeConfirm: (name) => `Stop the no-show sequence for ${name}? They'll receive no further messages unless re-added.`,
    addTitle: "Add Patient to No-Show Sequence",
    addHint: "Only appointments not already mid no-show-sequence are shown. Adding restarts the 3-touch sequence from Touch 1.",
    addLabel: "+ Add Patient",
  },
  cancel: {
    title: "Cancellation Follow-Up — Active Patients",
    emptyLabel: "NOBODY CURRENTLY IN THE CANCELLATION SEQUENCE",
    removeLabel: "Stop Sequence",
    removeConfirm: (name) => `Stop the cancellation sequence for ${name}? They'll receive no further messages unless re-added.`,
    addTitle: "Add Patient to Cancellation Sequence",
    addHint: "Only appointments not already mid cancellation-sequence are shown. Adding restarts the 3-touch sequence from Touch 1 and marks the appointment canceled.",
    addLabel: "+ Add Patient",
  },
  reminder: {
    title: "Appointment Reminders — Upcoming",
    emptyLabel: "NO UPCOMING APPOINTMENTS WITH REMINDERS ACTIVE",
    removeLabel: "Stop Reminders",
    removeConfirm: (name) => `Stop future reminders for ${name}? The appointment itself is unaffected.`,
    addTitle: "Re-Arm Reminders for an Appointment",
    addHint: "Only future, scheduled appointments are shown. Adding resets the reminder windows as if just booked.",
    addLabel: "+ Add Patient",
  },
};

// The prospect follow-up is keyed by lead (contact id), not appointment, so
// it has its own routes (client_portal.py's /followup/...) and picks from
// the Leads list instead of appointments.
function sequenceUrl(token, sequence, id, action) {
  const base = sequence === "followup" ? `/portal-api/${token}/followup` : `/portal-api/${token}/sequences/${sequence}`;
  return id ? `${base}/${id}/${action}` : `${base}/active`;
}

function fmtSeqDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function AddToClientSequenceModal({ token, sequence, activeIds, onClose, onAdded }) {
  const copy = CLIENT_SEQUENCE_COPY[sequence];
  const [q, setQ] = useState("");
  const [all, setAll] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [addingId, setAddingId] = useState(null);

  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        const res = await fetch(sequence === "followup" ? `/portal-api/${token}/leads` : `/portal-api/${token}/appointments?status=all`);
        const data = await res.json();
        setAll(Array.isArray(data) ? data : []);
      } catch { setAll([]); }
      setLoading(false);
    })();
  }, [token]);

  const now = Date.now();
  const candidates = all.filter(a => {
    if (activeIds.has(a.id)) return false;
    if (sequence === "followup" && !(a.phone || "").trim()) return false;
    if (sequence === "reminder" && (a.status !== "scheduled" || new Date(a.appointment_at).getTime() <= now)) return false;
    if (!q.trim()) return true;
    const hay = `${a.prospect_name || ""} ${a.owner || ""} ${a.business || ""} ${a.phone || ""}`.toLowerCase();
    return hay.includes(q.trim().toLowerCase());
  });

  async function add(appt) {
    setAddingId(appt.id);
    setErr("");
    const res = await fetch(sequenceUrl(token, sequence, appt.id, "add"), { method: "POST" });
    if (res.ok) {
      onAdded();
      onClose();
    } else {
      const d = await res.json().catch(() => ({}));
      setErr(d.detail || "Failed to add.");
    }
    setAddingId(null);
  }

  return (
    <div style={{ position: "fixed", inset: 0, zIndex: 70, display: "flex", alignItems: "center", justifyContent: "center" }}>
      <div style={{ position: "absolute", inset: 0, background: "rgba(4,8,16,0.85)" }} onClick={onClose} />
      <div style={{ position: "relative", background: "#0a1020", border: "0.5px solid #1a2540", borderRadius: 8,
                    width: 480, maxWidth: "92vw", maxHeight: "80vh", display: "flex", flexDirection: "column", padding: "24px 28px", gap: 14 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff" }}>{copy.addTitle}</div>
          <button onClick={onClose} style={{ background: "none", border: "none", color: "#5a7aa0", cursor: "pointer", fontSize: 14 }}>✕</button>
        </div>

        <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#5a7aa0" }}>{copy.addHint}</div>

        <input
          value={q}
          onChange={e => setQ(e.target.value)}
          placeholder={sequence === "followup" ? "Search lead…" : "Search patient…"}
          className="dg-input"
          autoFocus
        />

        {err && <div style={{ fontSize: 11, color: "#e05555" }}>{err}</div>}

        <div style={{ overflowY: "auto", flex: 1, display: "flex", flexDirection: "column", gap: 6 }}>
          {loading && <div style={{ fontSize: 11, color: "#5a7aa0" }}>Loading…</div>}
          {!loading && candidates.length === 0 && (
            <div style={{ fontSize: 11, color: "#5a7aa0" }}>{sequence === "followup" ? "No matching leads." : "No matching appointments."}</div>
          )}
          {candidates.map(a => (
            <div key={a.id} style={{ display: "flex", alignItems: "center", gap: 10, padding: "8px 10px",
                                      background: "#060a14", border: "0.5px solid #121e36", borderRadius: 6 }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: 12, color: "#f0f4ff", fontWeight: 600 }}><LeadName id={a.contact_id} phone={a.prospect_phone || a.phone}>{a.prospect_name || a.owner || a.business || a.phone || "—"}</LeadName></div>
                <div style={{ fontSize: 11, color: "#7a94b8" }}>{sequence === "followup" ? a.phone : fmtSeqDate(a.appointment_at)}</div>
              </div>
              <button
                onClick={() => add(a)}
                disabled={addingId === a.id}
                className="btn btn-primary"
                style={{ fontSize: 10, padding: "5px 10px", whiteSpace: "nowrap" }}
              >
                {addingId === a.id ? "Adding…" : "+ Add"}
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function ClientSequenceQueueModal({ token, sequence, onClose }) {
  const copy = CLIENT_SEQUENCE_COPY[sequence];
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showAdd, setShowAdd] = useState(false);
  const [busyId, setBusyId] = useState(null);
  const [err, setErr] = useState("");

  const fetchRows = React.useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(sequenceUrl(token, sequence));
      const data = await res.json();
      setRows(Array.isArray(data) ? data : []);
    } catch { setRows([]); }
    setLoading(false);
  }, [token, sequence]);

  useEffect(() => { fetchRows(); }, [fetchRows]);

  async function remove(row) {
    const name = row.prospect_name || row.owner || `#${row.id}`;
    if (!window.confirm(copy.removeConfirm(name))) return;
    setBusyId(row.id);
    setErr("");
    const res = await fetch(sequenceUrl(token, sequence, row.id, "remove"), { method: "POST" });
    if (res.ok) fetchRows();
    else { const d = await res.json().catch(() => ({})); setErr(d.detail || "Failed to remove."); }
    setBusyId(null);
  }

  return (
    <div style={{ position: "fixed", inset: 0, zIndex: 60, display: "flex", alignItems: "center", justifyContent: "center" }}>
      <div style={{ position: "absolute", inset: 0, background: "rgba(4,8,16,0.85)" }} onClick={onClose} />
      <div style={{ position: "relative", background: "#0a1020", border: "0.5px solid #1a2540", borderRadius: 8,
                    width: "min(900px, 92vw)", maxHeight: "85vh", display: "flex", flexDirection: "column" }}>

        <div style={{ padding: "18px 24px", borderBottom: "0.5px solid #1a2540",
                      display: "flex", alignItems: "center", gap: 16 }}>
          <div>
            <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff" }}>
              {copy.title}
            </div>
            <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9, color: "#5a7aa0",
                          letterSpacing: "0.18em", marginTop: 2 }}>
              {rows.length.toLocaleString()} ACTIVE
            </div>
          </div>
          <div style={{ marginLeft: "auto", display: "flex", gap: 8, alignItems: "center" }}>
            <button onClick={() => setShowAdd(true)} className="btn btn-primary" style={{ whiteSpace: "nowrap" }}>
              {copy.addLabel}
            </button>
            <button onClick={onClose} style={{ background: "none", border: "none", color: "#5a7aa0", cursor: "pointer", fontSize: 16 }}>✕</button>
          </div>
        </div>

        {err && (
          <div style={{ margin: "10px 24px 0", fontSize: 11, color: "#e05555", flexShrink: 0 }}>{err}</div>
        )}

        <div style={{ flex: 1, overflowY: "auto", padding: "14px 24px 20px" }}>
          {loading ? (
            <div style={{ padding: "30px 0", textAlign: "center", fontSize: 11, color: "#5a7aa0" }}>Loading…</div>
          ) : rows.length === 0 ? (
            <div style={{ padding: "30px 0", textAlign: "center", fontFamily: "'Share Tech Mono', monospace",
                          fontSize: 11, color: "#5a7aa0", letterSpacing: "0.18em" }}>
              {copy.emptyLabel}
            </div>
          ) : (
            <table style={{ width: "100%", borderCollapse: "collapse" }}>
              <thead>
                <tr style={{ borderBottom: "0.5px solid #1a2540" }}>
                  {[sequence === "followup" ? "Prospect" : "Patient", "Step", "Next Message Due", ""].map(h => (
                    <th key={h} style={{
                      padding: "6px 10px", textAlign: "left",
                      fontFamily: "'Share Tech Mono', monospace", fontSize: 9, fontWeight: 600,
                      letterSpacing: "0.18em", color: "#4a6a90", textTransform: "uppercase",
                    }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map(r => (
                  <tr key={r.id} style={{ borderBottom: "0.5px solid #121e36" }}>
                    <td style={{ padding: "8px 10px", fontSize: 12, color: "#f0f4ff" }}><LeadName id={r.contact_id} phone={r.prospect_phone || r.phone}>{r.prospect_name || r.owner || "—"}</LeadName></td>
                    <td style={{ padding: "8px 10px", fontSize: 11, color: "#7a94b8" }}>{r.step_label}</td>
                    <td style={{ padding: "8px 10px", fontSize: 11, color: "#7a94b8" }}>{fmtSeqDate(r.next_touch_due_at)}</td>
                    <td style={{ padding: "8px 10px", textAlign: "right" }}>
                      <button
                        onClick={() => remove(r)}
                        disabled={busyId === r.id}
                        className="btn btn-secondary"
                        style={{ fontSize: 10, padding: "5px 10px", color: "#e05555", whiteSpace: "nowrap" }}
                      >
                        {busyId === r.id ? "…" : copy.removeLabel}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {showAdd && (
        <AddToClientSequenceModal
          token={token}
          sequence={sequence}
          activeIds={new Set(rows.map(r => r.id))}
          onClose={() => setShowAdd(false)}
          onAdded={fetchRows}
        />
      )}
    </div>
  );
}

// The text the CLIENT gets on every new booking (client_booking_notification.py),
// not a patient-facing message. Off = silent test bookings.
function BookingAlertSection({ token }) {
  const [alert, setAlert] = useState(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");

  useEffect(() => {
    fetch(`/portal-api/${token}/booking-alert`)
      .then((r) => (r.ok ? r.json() : null))
      .then((a) => { setAlert(a); if (a) setName(a.name || ""); })
      .catch(() => {});
  }, [token]);

  const saveName = async () => {
    setBusy(true);
    const r = await fetch(`/portal-api/${token}/booking-alert/name`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    if (r.ok) { const a = await r.json(); setAlert(a); setName(a.name || ""); }
    setBusy(false);
  };

  if (!alert) return null;

  const setEnabled = async (enabled) => {
    setBusy(true);
    const r = await fetch(`/portal-api/${token}/booking-alert/enabled`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    });
    if (r.ok) setAlert((a) => ({ ...a, enabled }));
    setBusy(false);
  };

  return (
    <MessagingSection
      title="Appointment Confirmation"
      summary={`Texted to you${alert.phone ? ` at ${alert.phone}` : ""} the moment a new appointment is booked.`}
      controls={<OnOffSwitch on={alert.enabled} onChange={setEnabled} busy={busy} />}
    >
      <div className="glass-card-sm" style={{ padding: 16, maxWidth: 520, opacity: alert.enabled ? 1 : 0.55 }}>
        <div style={{ fontSize: 12.5, color: "#8aaad0", lineHeight: 1.6, whiteSpace: "pre-wrap" }}>{alert.body}</div>
        <div className="dg-divider" style={{ margin: "12px 0" }} />
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9.5, color: "#5a7aa0", letterSpacing: "0.08em" }}>GREETS</span>
          <input
            value={name} onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") saveName(); }}
            placeholder="First name" className="dg-input" style={{ width: 160, fontSize: 12, padding: "5px 8px" }}
          />
          {name.trim() !== (alert.name || "") && (
            <button onClick={saveName} disabled={busy} className="btn btn-secondary" style={{ fontSize: 10, padding: "5px 10px" }}>
              Save
            </button>
          )}
        </div>
        {!alert.enabled && (
          <div style={{ fontSize: 11, color: "#e0a040", marginTop: 8 }}>
            Off: new bookings still show up in your portal, you just won't get the text.
          </div>
        )}
      </div>
    </MessagingSection>
  );
}

// Database reactivation texts (client_reactivation.py), read-only: the
// original message for each playbook this client runs, filled in for an
// example patient, and when each goes out.
// Read-only list of who's lined up for a reactivation text or call, and when.
function ReactivationQueueModal({ token, playbook, title, onClose }) {
  const [data, setData] = useState(null);
  useEffect(() => {
    fetch(`/portal-api/${token}/reactivation-queue`).then((r) => (r.ok ? r.json() : { items: [] })).then(setData).catch(() => setData({ items: [] }));
  }, [token]);
  const items = (data?.items || []).filter((i) => i.kind === "reactivation" || i.kind === "pending_budget" ? i.playbook === playbook : playbook === "checkin" && i.kind === "asked_followup");
  const fmt = (iso, est) => {
    const d = new Date(est ? `${iso}T12:00:00` : iso);
    return (est ? "~" : "") + d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" }) +
      (est ? "" : ` ${d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`);
  };
  return (
    <div onClick={onClose} style={{ position: "fixed", inset: 0, background: "rgba(4,8,22,0.75)", zIndex: 1000, display: "flex", alignItems: "center", justifyContent: "center", padding: 16 }}>
      <div onClick={(e) => e.stopPropagation()} className="glass-card" style={{ width: "100%", maxWidth: 760, maxHeight: "85vh", display: "flex", flexDirection: "column", padding: "20px 24px", background: "#0c1430" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <div style={{ flex: 1, fontFamily: "'Space Grotesk', sans-serif", fontSize: 15, fontWeight: 700, color: "#f0f4ff" }}>{title}: Active Prospects</div>
          <button onClick={onClose} className="btn btn-secondary" style={{ fontSize: 10.5, padding: "6px 12px" }}>Close</button>
        </div>
        <div style={{ fontSize: 12, color: "#6a84a8", marginTop: 4 }}>
          Who's lined up next and when. {data?.paused ? "These start sending once DigiGrowth switches reactivation on." : "Texts go out 10am-6pm Mon-Sat, your time."}
        </div>
        <div className="dg-divider" style={{ margin: "14px 0" }} />
        <div style={{ flex: "1 1 auto", minHeight: 0, overflowY: "auto", overscrollBehavior: "contain" }}>
          {!data ? (
            <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 11, color: "#5a7aa0" }}>LOADING...</div>
          ) : !items.length ? (
            <div style={{ fontSize: 12.5, color: "#6a84a8" }}>Nobody is lined up right now.</div>
          ) : (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
              <thead>
                <tr>
                  {["When", "Name", "Phone", "Next"].map((h) => (
                    <th key={h} style={{ textAlign: "left", padding: "6px 8px", fontFamily: "'Share Tech Mono', monospace", fontSize: 9.5, color: "#5a7aa0", letterSpacing: "0.06em" }}>{h.toUpperCase()}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {items.map((it, i) => (
                  <tr key={i} style={{ borderTop: "1px solid rgba(58,123,213,0.08)" }}>
                    <td style={{ padding: "7px 8px", color: "#e8f0ff", whiteSpace: "nowrap" }}>{it.due ? fmt(it.due, it.estimated) : it.when_label}</td>
                    <td style={{ padding: "7px 8px", color: "#e8f0ff" }}><LeadName id={it.contact_id} phone={it.phone}>{it.name || "—"}</LeadName></td>
                    <td style={{ padding: "7px 8px", color: "#8aaad0", whiteSpace: "nowrap" }}>{it.phone}</td>
                    <td style={{ padding: "7px 8px", color: "#8aaad0" }}>{it.what}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        {items.some((i) => i.estimated) && (
          <div style={{ fontSize: 11, color: "#5a6f8f", marginTop: 10 }}>~ = estimated: a set number of new people are texted each day.</div>
        )}
      </div>
    </div>
  );
}

function ReactivationMessagesSection({ token }) {
  const [data, setData] = useState(null);
  const [openQueue, setOpenQueue] = useState(null);
  useEffect(() => {
    fetch(`/portal-api/${token}/reactivation-messages`).then((r) => (r.ok ? r.json() : null)).then(setData).catch(() => {});
  }, [token]);
  if (!data || !data.sections?.length) return null;
  return data.sections.map((sec) => (
    <MessagingSection
      key={sec.playbook} title={sec.title} summary={sec.summary}
      controls={
        <button onClick={() => setOpenQueue(sec)} className="btn btn-secondary" style={{ fontSize: 10.5, padding: "6px 12px", whiteSpace: "nowrap" }}>
          View Active Prospects
        </button>
      }
    >
      {openQueue?.playbook === sec.playbook && (
        <ReactivationQueueModal token={token} playbook={sec.playbook} title={sec.title} onClose={() => setOpenQueue(null)} />
      )}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))", gap: 14 }}>
        {sec.messages.map((m, i) => (
          <SequenceStepCard key={i} title={m.title} timing={m.timing} step={{ body: m.body }} />
        ))}
      </div>
      <div style={{ fontSize: 11, color: "#5a6f8f", marginTop: 12 }}>{data.example}</div>
    </MessagingSection>
  ));
}

// Google review campaign (backend review_campaign.py): when a patient's plan
// of care ends (set on the appointment outcome card), they're texted a link to
// leave a Google review, plus one reminder. On/off, reminder on/off, the
// review link, and who's lined up.
function ReviewCampaignSection({ token }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState("");
  const [showList, setShowList] = useState(false);
  const [err, setErr] = useState("");

  const load = () =>
    fetch(`/portal-api/${token}/review-campaign`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d) { setData(d); setLink(d.custom_link || ""); } })
      .catch(() => {});
  useEffect(() => { load(); }, [token]);

  const update = async (patch) => {
    setBusy(true); setErr("");
    const r = await fetch(`/portal-api/${token}/review-campaign`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch),
    });
    const d = await r.json().catch(() => ({}));
    if (r.ok) { setData(d); setLink(d.custom_link || ""); } else setErr(d.detail || "Couldn't save.");
    setBusy(false);
  };

  const cancelOne = async (id) => {
    setBusy(true);
    await fetch(`/portal-api/${token}/review-requests/${id}/cancel`, { method: "POST" }).catch(() => {});
    await load();
    setBusy(false);
  };

  if (!data) return null;
  const upcoming = data.patients.filter((p) => p.status !== "sent");
  const sent = data.patients.filter((p) => p.status === "sent");
  const fmtDay = (iso) => iso ? new Date(`${String(iso).slice(0, 10)}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" }) : "";
  const plan = (p) => [p.visits ? `${p.visits} visits` : null, p.plan_length ? `${p.plan_length} ${p.plan_unit}` : null].filter(Boolean).join(", ") || "—";

  return (
    <MessagingSection
      title="Google Review Request"
      summary={`Texted to each patient the day their plan of care ends, asking for a Google review. ${upcoming.length} scheduled, ${sent.length} sent.`}
      controls={
        <>
          <OnOffSwitch on={data.enabled} onChange={(enabled) => update({ enabled })} busy={busy} />
          <button onClick={() => setShowList(true)} className="btn btn-secondary" style={{ fontSize: 10.5, padding: "6px 12px", whiteSpace: "nowrap" }}>
            View Scheduled Patients
          </button>
        </>
      }
    >
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))", gap: 14, opacity: data.enabled ? 1 : 0.55 }}>
        {data.messages.map((m) => (
          <SequenceStepCard key={m.key} title={m.title} timing={m.timing} step={{ body: m.body, enabled: m.enabled }}
            onToggle={m.key === "reminder" ? (on) => update({ reminder_enabled: on }) : null} busy={busy} />
        ))}
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 14, flexWrap: "wrap" }}>
        <span style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9.5, color: "#5a7aa0", letterSpacing: "0.08em" }}>REVIEW LINK</span>
        <input value={link} onChange={(e) => setLink(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") update({ custom_link: link }); }}
          placeholder={data.link_source === "google" ? "Using your Google listing's review link" : "Paste your Google review link"}
          className="dg-input" style={{ flex: "1 1 260px", fontSize: 12, padding: "5px 8px" }} />
        {link.trim() !== (data.custom_link || "") && (
          <button onClick={() => update({ custom_link: link })} disabled={busy} className="btn btn-secondary" style={{ fontSize: 10, padding: "5px 10px" }}>Save</button>
        )}
      </div>
      <div style={{ fontSize: 11, color: data.link_source === "none" ? "#e0a040" : "#5a6f8f", marginTop: 6 }}>
        {data.link_source === "none"
          ? "No review link yet. Paste yours, or we'll look up your Google listing before the first text goes out."
          : "Set the plan of care on each appointment's outcome card (Showed + Closed) to schedule a patient."}
      </div>
      {err && <div style={{ fontSize: 11, color: "#f06060", marginTop: 6 }}>{err}</div>}

      {showList && (
        <div onClick={() => setShowList(false)} style={{ position: "fixed", inset: 0, background: "rgba(4,8,22,0.75)", zIndex: 1000, display: "flex", alignItems: "center", justifyContent: "center", padding: 16 }}>
          <div onClick={(e) => e.stopPropagation()} className="glass-card" style={{ width: "100%", maxWidth: 760, maxHeight: "85vh", display: "flex", flexDirection: "column", padding: "20px 24px", background: "#0c1430" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <div style={{ flex: 1, fontFamily: "'Space Grotesk', sans-serif", fontSize: 15, fontWeight: 700, color: "#f0f4ff" }}>Google Review Request: Patients</div>
              <button onClick={() => setShowList(false)} className="btn btn-secondary" style={{ fontSize: 10.5, padding: "6px 12px" }}>Close</button>
            </div>
            <div style={{ fontSize: 12, color: "#6a84a8", marginTop: 4 }}>Texts go out 10am-6pm Mon-Sat, your time.</div>
            <div className="dg-divider" style={{ margin: "14px 0" }} />
            <div style={{ flex: "1 1 auto", minHeight: 0, overflowY: "auto", overscrollBehavior: "contain" }}>
              {!data.patients.length ? (
                <div style={{ fontSize: 12.5, color: "#6a84a8" }}>Nobody yet. Fill in the plan of care on a patient's appointment outcome to schedule one.</div>
              ) : (
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                  <thead>
                    <tr>
                      {["Sends", "Name", "Plan", "Status", ""].map((h) => (
                        <th key={h} style={{ textAlign: "left", padding: "6px 8px", fontFamily: "'Share Tech Mono', monospace", fontSize: 9.5, color: "#5a7aa0", letterSpacing: "0.06em" }}>{h.toUpperCase()}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.patients.map((p) => (
                      <tr key={p.id} style={{ borderTop: "1px solid rgba(58,123,213,0.08)" }}>
                        <td style={{ padding: "7px 8px", color: "#e8f0ff", whiteSpace: "nowrap" }}>{p.status === "sent" ? fmtDay(p.sent_at) : fmtDay(p.send_on)}</td>
                        <td style={{ padding: "7px 8px", color: "#e8f0ff" }}><LeadName id={p.contact_id} phone={p.phone}>{p.patient_name || "—"}</LeadName></td>
                        <td style={{ padding: "7px 8px", color: "#8aaad0" }}>{plan(p)}</td>
                        <td style={{ padding: "7px 8px", color: p.status === "failed" ? "#f06060" : p.status === "sent" ? "#14c882" : "#8aaad0" }}>
                          {{ scheduled: "Scheduled", waiting_link: "Waiting on review link", sent: p.reminder_sent_at ? "Sent + reminded" : "Sent", failed: "Didn't send" }[p.status] || p.status}
                        </td>
                        <td style={{ padding: "7px 8px", textAlign: "right" }}>
                          {p.status !== "sent" && (
                            <button onClick={() => cancelOne(p.id)} disabled={busy} className="btn btn-secondary" style={{ fontSize: 10, padding: "4px 10px" }}>Cancel</button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      )}
    </MessagingSection>
  );
}

const SEQUENCE_MODAL_KEY = { prospect_followup: "followup", appointment_reminder: "reminder", no_show: "no_show", cancellation: "cancel" };

function SequencesTab({ token }) {
  const [steps, setSteps] = useState([]);
  const [loading, setLoading] = useState(true);
  const [openQueue, setOpenQueue] = useState(null); // "reminder" | "no_show" | "cancel" | null
  const [busy, setBusy] = useState(null); // step id or sequence key being switched

  const setStepEnabled = async (stepId, enabled) => {
    setBusy(stepId);
    const r = await fetch(`/portal-api/${token}/sequence-steps/${stepId}/enabled`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    });
    if (r.ok) setSteps((prev) => prev.map((s) => (s.id === stepId ? { ...s, enabled } : s)));
    setBusy(null);
  };

  const setSequenceEnabled = async (key, enabled) => {
    setBusy(key);
    const r = await fetch(`/portal-api/${token}/sequence-keys/${key}/enabled`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    });
    if (r.ok) setSteps((prev) => prev.map((s) => (s.sequence_key === key ? { ...s, enabled } : s)));
    setBusy(null);
  };

  useEffect(() => {
    fetch(`/portal-api/${token}/sequences`)
      .then((r) => r.json())
      .then((data) => { setSteps(data); setLoading(false); })
      .catch(() => setLoading(false));
  }, [token]);

  if (loading) return <div style={{ color: "#5a7aa0", fontFamily: "'Share Tech Mono', monospace", fontSize: 11, padding: 40 }}>LOADING...</div>;

  return (
    <div>
      <div className="glass-card" style={{ padding: "20px 24px", marginBottom: 24 }}>
        <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff", marginBottom: 6 }}>
          Your Patient Messaging
        </div>
        <div style={{ fontSize: 12.5, color: "#8aaad0", lineHeight: 1.6 }}>
          Your appointment reminders and follow-ups are live, texting from your own number.
          Below is every message, plus who's in each sequence right now. Switch off a single
          text, or a whole sequence, and it stops before its next send.
        </div>
      </div>

      <BookingAlertSection token={token} />

      <ReactivationMessagesSection token={token} />

      {SEQUENCE_ORDER.map((key) => {
        const group = steps.filter((s) => s.sequence_key === key);
        if (group.length === 0) return null;
        const modalKey = SEQUENCE_MODAL_KEY[key];
        const onCount = group.filter((s) => s.enabled !== false).length;
        const cols = sequenceColumns(key, group);
        return (
          <MessagingSection
            key={key}
            title={SEQUENCE_LABELS[key] || key}
            summary={`${SEQUENCE_SUMMARY[key] || ""} ${cols.length} text${cols.length === 1 ? "" : "s"}.`.trim()}
            controls={
              <>
                <OnOffSwitch
                  on={onCount > 0}
                  onChange={(enabled) => setSequenceEnabled(key, enabled)}
                  busy={busy === key}
                  text={onCount === group.length ? "ALL ON" : onCount === 0 ? "ALL OFF" : `${onCount}/${group.length} ON`}
                />
                {modalKey && (
                  <button
                    onClick={() => setOpenQueue(modalKey)}
                    className="btn btn-secondary"
                    style={{ fontSize: 10.5, padding: "6px 12px", whiteSpace: "nowrap" }}
                  >
                    {key === "prospect_followup" ? "View Active Prospects" : "View Active Patients"}
                  </button>
                )}
              </>
            }
          >
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))", gap: 14 }}>
              {cols.flatMap((col) => col.steps.map((step) => (
                <SequenceStepCard
                  key={step.id} title={col.title} timing={col.timing} step={step}
                  onToggle={(enabled) => setStepEnabled(step.id, enabled)} busy={busy === step.id}
                />
              )))}
            </div>
          </MessagingSection>
        );
      })}

      {/* Last on the tab: the Google review request goes out at the end of care. */}
      <ReviewCampaignSection token={token} />

      {!loading && steps.length === 0 && (
        <div style={{ textAlign: "center", padding: 60, fontFamily: "'Share Tech Mono', monospace", fontSize: 11, color: "#4a6a90", letterSpacing: "0.12em" }}>
          NOTHING DRAFTED YET — CHECK BACK SOON
        </div>
      )}

      {openQueue && (
        <ClientSequenceQueueModal token={token} sequence={openQueue} onClose={() => setOpenQueue(null)} />
      )}
    </div>
  );
}

function VideosTab({ token }) {
  const [videos, setVideos] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(`/portal-api/${token}/videos`)
      .then((r) => r.json())
      .then((data) => { setVideos(data); setLoading(false); })
      .catch(() => setLoading(false));
  }, [token]);

  if (loading) return <div style={{ color: "#5a7aa0", fontFamily: "'Share Tech Mono', monospace", fontSize: 11, padding: 40 }}>LOADING...</div>;
  if (videos.length === 0) return (
    <div style={{ textAlign: "center", padding: 60, fontFamily: "'Share Tech Mono', monospace", fontSize: 11, color: "#4a6a90", letterSpacing: "0.12em" }}>
      NO VIDEOS YET — CHECK BACK SOON
    </div>
  );

  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))", gap: 18 }}>
      {videos.map((v) => (
        <div key={v.id} className="glass-card-sm">
          <div style={{ position: "relative", paddingTop: "56.25%", borderRadius: 8, overflow: "hidden", marginBottom: 12 }}>
            {v.video_url ? (
              <video
                src={v.video_url}
                poster={v.thumbnail_url || undefined}
                controls
                playsInline
                preload="none"
                style={{ position: "absolute", top: 0, left: 0, width: "100%", height: "100%", background: "#000" }}
              />
            ) : (
              <iframe
                src={v.embed_url}
                title={v.title}
                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                allowFullScreen
                style={{ position: "absolute", top: 0, left: 0, width: "100%", height: "100%", border: "none" }}
              />
            )}
          </div>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontWeight: 600, fontSize: 14, color: "#d0e8ff", marginBottom: 4 }}>{v.title}</div>
          {v.description && <div style={{ fontSize: 12.5, color: "#8aaad0", lineHeight: 1.5 }}>{v.description}</div>}
        </div>
      ))}
    </div>
  );
}

// Websites/funnels built for this client (admin CRUD in routers/clients.py;
// no dedicated admin UI yet) — just the live link, no analytics.
function WebsiteTab({ token }) {
  const [sites, setSites] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(`/portal-api/${token}/websites`)
      .then((r) => r.json())
      .then((data) => { setSites(data); setLoading(false); })
      .catch(() => setLoading(false));
  }, [token]);

  if (loading) return <div style={{ color: "#5a7aa0", fontFamily: "'Share Tech Mono', monospace", fontSize: 11, padding: 40 }}>LOADING...</div>;
  if (sites.length === 0) return (
    <div style={{ textAlign: "center", padding: 60, fontFamily: "'Share Tech Mono', monospace", fontSize: 11, color: "#4a6a90", letterSpacing: "0.12em" }}>
      NO WEBSITES YET — CHECK BACK SOON
    </div>
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {sites.map((s) => (
        <div key={s.id} className="glass-card-sm" style={{ padding: "20px 22px" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
            <div style={{ width: 46, height: 46, borderRadius: 12, flexShrink: 0, display: "grid", placeItems: "center",
              background: "linear-gradient(135deg, #2857a0, #3a7bd5)", color: "#fff", boxShadow: "0 6px 16px -6px rgba(58,123,213,0.7)" }}>
              <NavIcon name="globe" size={22} />
            </div>
            <div style={{ flex: "1 1 220px", minWidth: 0 }}>
              <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontWeight: 600, fontSize: 16, color: "#f0f4ff" }}>{s.label}</div>
              <a href={s.url} target="_blank" rel="noreferrer"
                style={{ fontSize: 13, color: "#6ab0ff", wordBreak: "break-all", display: "inline-block", marginTop: 3 }}>{s.url}</a>
            </div>
            <a href={s.url} target="_blank" rel="noreferrer" className="btn btn-primary"
              style={{ fontSize: 11.5, textDecoration: "none", whiteSpace: "nowrap", flexShrink: 0 }}>Visit site &#8599;</a>
          </div>
        </div>
      ))}
    </div>
  );
}

function SectionHeading({ children }) {
  return (
    <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#5a7aa0", letterSpacing: "0.16em", textTransform: "uppercase", marginBottom: 12 }}>
      {children}
    </div>
  );
}

// ── Dashboard (Vision UI style, mirrors the internal DashboardPanel) ────────

const DASH_ICONS = {
  leads: (
    <svg viewBox="0 0 20 20" fill="none" width={20} height={20}>
      <circle cx="7" cy="7" r="3" stroke="#6ab0ff" strokeWidth="1.6" />
      <path d="M2 17c0-3 2.24-5 5-5m5 0c2.76 0 5 2 5 5" stroke="#6ab0ff" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  ),
  appointments: (
    <svg viewBox="0 0 20 20" fill="none" width={20} height={20}>
      <rect x="3" y="4" width="14" height="13" rx="2" stroke="#6ab0ff" strokeWidth="1.6" />
      <path d="M7 2v4M13 2v4M3 9h14" stroke="#6ab0ff" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  ),
  upcoming: (
    <svg viewBox="0 0 20 20" fill="none" width={20} height={20}>
      <circle cx="10" cy="10" r="7.5" stroke="#6ab0ff" strokeWidth="1.6" />
      <path d="M10 6v4l3 2" stroke="#6ab0ff" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  ),
  rate: (
    <svg viewBox="0 0 20 20" fill="none" width={20} height={20}>
      <path d="M4 11l3.5 3.5L16 6" stroke="#6ab0ff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  ),
};

function DashTopStat({ label, value, delta, iconKey }) {
  return (
    <div className="stat-card">
      <div>
        <div className="stat-card-label">{label}</div>
        <div className="stat-card-value">{value ?? "—"}</div>
        {delta != null && (
          <div className="stat-card-delta" style={{ color: "#14c882" }}>{delta}</div>
        )}
      </div>
      <div className="stat-card-icon">{DASH_ICONS[iconKey]}</div>
    </div>
  );
}

function DashChartTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div style={{
      background: "rgba(10,18,48,0.95)", border: "1px solid rgba(58,123,213,0.2)",
      borderRadius: 10, padding: "8px 14px", fontSize: 12,
      fontFamily: "'Space Grotesk', sans-serif",
    }}>
      <div style={{ color: "#8aaad0", marginBottom: 4 }}>{label}</div>
      {payload.map((p) => (
        <div key={p.dataKey} style={{ color: p.color, fontWeight: 600 }}>{p.name}: {p.value}</div>
      ))}
    </div>
  );
}

function GradientRateCard({ label, pct, sublabel, breakdown }) {
  return (
    <div className="glass-card" style={{ padding: "24px 22px" }}>
      <div className="sec-label">{label}</div>
      <div style={{ textAlign: "center", padding: "10px 0" }}>
        <div style={{
          fontSize: 52, fontWeight: 700, color: "#f0f4ff",
          letterSpacing: "-0.04em", lineHeight: 1,
          background: "linear-gradient(135deg, #3a7bd5, #6ab0ff)",
          WebkitBackgroundClip: "text", WebkitTextFillColor: "transparent",
        }}>
          {pct != null ? `${pct}%` : "—"}
        </div>
        <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#5a7aa0", letterSpacing: "0.12em", marginTop: 8 }}>
          {sublabel}
        </div>
      </div>
      {breakdown && (
        <>
          <div className="dg-divider" style={{ margin: "12px 0" }} />
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            {breakdown.map(({ label: l, value, color }) => (
              <div key={l}>
                <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9, color: "#4a6a90", letterSpacing: "0.12em" }}>{l.toUpperCase()}</div>
                <div style={{ fontSize: 18, fontWeight: 700, color, marginTop: 2 }}>{value}</div>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function UpcomingAppointmentsWidget({ token }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(`/portal-api/${token}/appointments?status=scheduled`)
      .then((r) => r.json())
      .then((data) => {
        // status=scheduled alone doesn't mean "in the future" — see
        // APPT_PAST_GRACE_MS's comment above. Without this filter, an
        // appointment whose outcome was never marked keeps showing here as
        // "upcoming" long after it's actually happened.
        const stillUpcoming = (data || []).filter(
          (r) => new Date(r.appointment_at).getTime() + APPT_PAST_GRACE_MS > Date.now()
        );
        setRows(stillUpcoming.slice(0, 5));
        setLoading(false);
      })
      .catch(() => setLoading(false));
  }, [token]);

  return (
    <div className="glass-card" style={{ padding: "20px 22px", display: "flex", flexDirection: "column", minHeight: 280 }}>
      <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 14, fontWeight: 600, color: "#d0dcf0", marginBottom: 16 }}>
        Upcoming Appointments
      </div>
      {loading && <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#4a6a90" }}>LOADING…</div>}
      {!loading && rows.length === 0 && (
        <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#4a6a90" }}>NOTHING UPCOMING</div>
      )}
      <div style={{ flex: 1, overflowY: "auto", display: "flex", flexDirection: "column", gap: 8 }}>
        {rows.map((r) => (
          <div key={r.id} style={{
            padding: "8px 12px", borderRadius: 10,
            background: "rgba(58,123,213,0.06)", border: "1px solid rgba(58,123,213,0.12)",
            borderLeft: "3px solid #3a7bd5",
          }}>
            <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9, color: "#3a7bd5", letterSpacing: "0.08em", marginBottom: 2 }}>
              {fmtLocal(r.appointment_at, r.prospect_timezone)}
            </div>
            <div style={{ fontSize: 13, color: "#8aaad0", lineHeight: 1.4 }}><LeadName id={r.contact_id} phone={r.prospect_phone}>{r.prospect_name || r.owner || "—"}</LeadName></div>
          </div>
        ))}
      </div>
    </div>
  );
}

function RecentLeadsWidget({ token }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(`/portal-api/${token}/leads`)
      .then((r) => r.json())
      .then((data) => { setRows((data || []).slice(0, 5)); setLoading(false); })
      .catch(() => setLoading(false));
  }, [token]);

  return (
    <div className="glass-card" style={{ padding: "20px 22px", display: "flex", flexDirection: "column", minHeight: 280 }}>
      <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 14, fontWeight: 600, color: "#d0dcf0", marginBottom: 16 }}>
        Recent Leads
      </div>
      {loading && <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#4a6a90" }}>LOADING…</div>}
      {!loading && rows.length === 0 && (
        <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#4a6a90" }}>NO LEADS YET</div>
      )}
      <div style={{ flex: 1, overflowY: "auto", display: "flex", flexDirection: "column", gap: 8 }}>
        {rows.map((l) => (
          <div key={l.id} style={{
            display: "flex", justifyContent: "space-between", alignItems: "center",
            padding: "8px 12px", borderRadius: 10, background: "rgba(255,255,255,0.02)",
          }}>
            <div>
              <div style={{ fontSize: 13, color: "#c4d0e8", fontWeight: 600 }}><LeadName id={l.id}>{leadName(l) || "—"}</LeadName></div>
              <div style={{ fontSize: 10, color: "#5a7096", marginTop: 2 }}>{l.phone}</div>
            </div>
            <div style={{ width: 6, height: 6, borderRadius: "50%", background: "#14c882", flexShrink: 0 }} />
          </div>
        ))}
      </div>
    </div>
  );
}

// Weekly + final campaign reports from DigiGrowth's client success manager
// (backend client_success.py). Hidden until the first report has been sent.
function CampaignReportsCard({ token }) {
  const [reports, setReports] = useState([]);
  useEffect(() => {
    fetch(`/portal-api/${token}/reports`).then((r) => (r.ok ? r.json() : [])).then(setReports).catch(() => {});
  }, [token]);
  if (!reports.length) return null;
  const fmt = (d) => new Date(d).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return (
    <div className="glass-card" style={{ padding: 18, marginBottom: 16 }}>
      <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontWeight: 700, fontSize: 14, color: "#e8f0ff", marginBottom: 4 }}>
        Campaign reports
      </div>
      <div style={{ fontSize: 12, color: "#7f9cc4", marginBottom: 10 }}>
        How your campaign is performing, what we're improving, and a place to send us your questions and ideas.
      </div>
      {reports.map((r) => (
        <a key={r.slug} href={r.url} target="_blank" rel="noreferrer"
          style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 12px", marginTop: 6, borderRadius: 10,
            background: "rgba(58,123,213,0.08)", border: "1px solid rgba(58,123,213,0.18)", textDecoration: "none" }}>
          <span style={{ fontFamily: "'Space Grotesk', sans-serif", fontWeight: 600, fontSize: 13, color: r.kind === "final" ? "#14c882" : "#9cc4f5", whiteSpace: "nowrap" }}>
            {r.kind === "final" ? "Final report" : `Week ${r.week_number}`}
          </span>
          <span style={{ flex: 1, fontSize: 12.5, color: "#c4d0e8", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {r.headline || ""}
          </span>
          <span style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#5a7aa0", whiteSpace: "nowrap" }}>
            {fmt(r.created_at)} ↗
          </span>
        </a>
      ))}
    </div>
  );
}

// base: `/portal-api/${token}` inside the portal, `/portal-api/lc/${t}` on the texted call link.
export function LeadCallsCard({ token, base: baseProp }) {
  const base = baseProp || `/portal-api/${token}`;
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(null);
  const [sess, setSess] = useState(null);   // { id, lead, status, outcome }
  const [callErr, setCallErr] = useState("");
  const [cid, setCid] = useState(null);
  const [cidCode, setCidCode] = useState("");
  const loadCid = () => fetch(`${base}/caller-id`).then((r) => (r.ok ? r.json() : null)).then(setCid).catch(() => {});
  useEffect(() => { if (data?.mode === "self") loadCid(); }, [base, data?.mode]); // eslint-disable-line
  useEffect(() => {
    if (!sess || ["done", "clinic_missed", "failed", "ended"].includes(sess.status)) return undefined;
    const i = setInterval(async () => {
      const r = await fetch(`${base}/call-sessions/${sess.id}`).then((x) => (x.ok ? x.json() : null)).catch(() => null);
      if (r) { setSess((c) => (c && c.id === r.id ? { ...c, ...r } : c)); if (r.status === "done") load(); }
    }, 2000);
    return () => clearInterval(i);
  }, [sess?.id, sess?.status]); // eslint-disable-line
  const call = async (l) => {
    setCallErr(""); setBusy(l.id);
    const r = await fetch(`${base}/lead-calls/${l.id}/call`, { method: "POST" });
    const j = await r.json().catch(() => ({}));
    setBusy(null);
    if (!r.ok) { setCallErr(j.detail || "Couldn't start the call"); return; }
    setSess({ id: j.session_id, lead: l, status: j.status, outcome: null });
  };
  const refine = async (outcome) => {
    await fetch(`${base}/lead-calls/${sess.lead.id}/outcome`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ outcome }) }).catch(() => {});
    setSess(null); load();
  };
  const verifyCid = async () => {
    const r = await fetch(`${base}/caller-id/verify`, { method: "POST" });
    const j = await r.json().catch(() => ({}));
    if (r.ok) setCidCode(j.code); else setCallErr(j.detail || "Couldn't start verification");
  };
  const load = () => fetch(`${base}/lead-calls`).then((r) => (r.ok ? r.json() : null)).then(setData).catch(() => {});
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [base]); // eslint-disable-line
  if (!data || data.mode !== "self") return null;
  const mark = async (id, outcome) => {
    setBusy(id);
    await fetch(`${base}/lead-calls/${id}/called`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ outcome }),
    }).catch(() => {});
    setBusy(null);
    load();
  };
  const open = data.leads.filter((l) => ["pending", "overdue", "in_progress", "incomplete"].includes(l.status));
  const done = data.leads.filter((l) => l.status === "called" || l.status === "late").slice(0, 5);
  const when = (iso) => new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  const btn = { fontSize: 11.5, padding: "5px 10px", borderRadius: 8, border: "1px solid rgba(58,123,213,0.35)", background: "rgba(58,123,213,0.12)", color: "#9cc4f5", cursor: "pointer" };
  return (
    <div className="glass-card" style={{ padding: 18, marginBottom: 16 }}>
      <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontWeight: 700, fontSize: 14, color: "#e8f0ff", marginBottom: 4 }}>
        New leads to call
      </div>
      <div style={{ fontSize: 12, color: "#7f9cc4", marginBottom: 10 }}>
        You chose to make the calls yourself. Call each new lead within 24 hours of when they come in, and make at least 3 calls to
        every lead within 7 days. Tap Call: we ring your phone first, then connect the lead, and the call is logged for you.
      </div>
      {callErr && <div style={{ fontSize: 12.5, color: "#e05c5c", marginBottom: 8 }}>{callErr}</div>}
      {sess && (
        <div style={{ fontSize: 13, color: "#e8f0ff", background: "rgba(58,123,213,0.14)", border: "1px solid rgba(58,123,213,0.35)", borderRadius: 10, padding: "10px 12px", marginBottom: 10 }}>
          {sess.status === "ringing_clinic" && `Calling your phone now. Pick up and we'll connect you to ${sess.lead.name}.`}
          {sess.status === "dialing_lead" && `Connecting you to ${sess.lead.name}...`}
          {sess.status === "clinic_missed" && "We couldn't reach your phone, so nothing was logged. Try again."}
          {sess.status === "failed" && "The call didn't go through. Try again."}
          {sess.status === "ended" && "The call ended before the lead was connected. Nothing was logged."}
          {sess.status === "done" && (
            <div>
              <div style={{ marginBottom: 6 }}>Call logged. How did it go with {sess.lead.name}?</div>
              {["spoke", "voicemail", "no_answer"].map((o) => (
                <button key={o} style={{ ...{ fontSize: 11.5, padding: "5px 10px", borderRadius: 8, border: "1px solid rgba(58,123,213,0.35)", background: o === sess.outcome ? "rgba(58,123,213,0.35)" : "rgba(58,123,213,0.12)", color: "#9cc4f5", cursor: "pointer", marginRight: 6 } }} onClick={() => refine(o)}>
                  {o === "spoke" ? "Spoke with them" : o === "voicemail" ? "Left voicemail" : "No answer"}
                </button>
              ))}
            </div>
          )}
          {["clinic_missed", "failed", "ended"].includes(sess.status) && <button onClick={() => setSess(null)} style={{ marginLeft: 10, fontSize: 11.5, cursor: "pointer", background: "transparent", border: "none", color: "#9cc4f5" }}>Dismiss</button>}
        </div>
      )}
      {cid && !cid.verified && (
        <div style={{ fontSize: 12, color: "#7f9cc4", marginBottom: 10 }}>
          Leads currently see {cid.shown_to_leads || "our number"}. Want them to see your clinic's number ({cid.number})?{" "}
          {cidCode ? <b style={{ color: "#e8f0ff" }}>Answer the call we're placing to you and enter {cidCode}. Then reload this page.</b>
            : <button onClick={verifyCid} style={{ fontSize: 11.5, cursor: "pointer", background: "transparent", border: "none", color: "#9cc4f5", textDecoration: "underline" }}>Verify it</button>}
        </div>
      )}
      {data.guarantee_forfeited_at && (
        <div style={{ fontSize: 12.5, color: "#f0b429", background: "rgba(240,180,41,0.1)", border: "1px solid rgba(240,180,41,0.3)", borderRadius: 10, padding: "8px 12px", marginBottom: 10 }}>
          A lead missed the call rule (first call within 24 hours, 3 attempts in 7 days), so the guarantee no longer applies. Keep calling new leads quickly; it still helps your results.
        </div>
      )}
      {open.length === 0 && <div style={{ fontSize: 12.5, color: "#14c882" }}>You're all caught up. No leads waiting for a call.</div>}
      {open.map((l) => (
        <div key={l.id} style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10, padding: "10px 12px", marginTop: 6, borderRadius: 10,
          background: ["overdue", "incomplete"].includes(l.status) ? "rgba(224,92,92,0.1)" : "rgba(58,123,213,0.08)", border: `1px solid ${["overdue", "incomplete"].includes(l.status) ? "rgba(224,92,92,0.35)" : "rgba(58,123,213,0.18)"}` }}>
          <div style={{ flex: 1, minWidth: 160 }}>
            <div style={{ fontSize: 13, color: "#e8f0ff", fontWeight: 600 }}>{l.name}</div>
            <a href={`tel:${l.phone}`} style={{ fontSize: 12.5, color: "#9cc4f5" }}>{l.phone}</a>
            <div style={{ fontSize: 11, color: ["overdue", "incomplete"].includes(l.status) ? "#e05c5c" : "#7f9cc4", marginTop: 2 }}>
              {l.status === "overdue" ? "Past the 24-hour window"
                : l.status === "incomplete" ? `Past the 7-day window, ${l.attempts} of 3 attempts`
                : l.attempts ? `${l.attempts} of 3 attempts made${l.due_now ? ", call again today" : ""}, ${Math.max(0, l.hours_left)}h left to finish`
                : `${Math.max(0, l.hours_left)}h left for the first call`} · came in {when(l.arrived_at)}
            </div>
          </div>
          <button style={{ ...btn, background: "#3a7bd5", color: "#fff", fontWeight: 600 }} disabled={busy === l.id || (sess && ["ringing_clinic", "dialing_lead"].includes(sess.status))} onClick={() => call(l)}>Call</button>
          <details style={{ fontSize: 11, color: "#7f9cc4" }}>
            <summary style={{ cursor: "pointer" }}>Called another way</summary>
            <div style={{ display: "flex", gap: 6, marginTop: 6, flexWrap: "wrap" }}>
              <button style={btn} disabled={busy === l.id} onClick={() => mark(l.id, "spoke")}>Spoke with them</button>
              <button style={btn} disabled={busy === l.id} onClick={() => mark(l.id, "voicemail")}>Left voicemail</button>
              <button style={btn} disabled={busy === l.id} onClick={() => mark(l.id, "no_answer")}>No answer</button>
            </div>
          </details>
        </div>
      ))}
      {done.length > 0 && (
        <div style={{ fontSize: 11.5, color: "#5a7aa0", marginTop: 10 }}>
          Recently called: {done.map((l) => `${l.name} (${l.status === "late" ? "late, " : ""}${when(l.called_at)})`).join(" · ")}
        </div>
      )}
    </div>
  );
}

function DashboardTab({ token, contactName }) {
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [period, setPeriod] = useState("all");

  useEffect(() => {
    setLoading(true);
    fetch(`/portal-api/${token}/stats?period=${period}`)
      .then((r) => r.json())
      .then((data) => { setStats(data); setLoading(false); })
      .catch(() => setLoading(false));
  }, [token, period]);

  if (loading && !stats) return <div style={{ color: "#5a7aa0", fontFamily: "'Share Tech Mono', monospace", fontSize: 11, padding: 40 }}>LOADING...</div>;
  if (!stats) return null;

  const appt = stats.appointments;

  const funnelData = [
    { stage: "Booked", value: appt.total },
    { stage: "Shown", value: appt.shows },
    { stage: "Closed", value: appt.closed },
  ];
  const hasFunnelData = funnelData.some((d) => d.value > 0);

  // Same ad_campaign_stats rows the Analytics tab reads (see its adConnected
  // logic below) — real once meta_ads.py has synced this client's ad
  // account, empty array (not fake zeros) until then.
  const adDays = stats.ads.days || [];
  const adConnected = adDays.length > 0;
  const adSpend = adDays.reduce((s, d) => s + (Number(d.spend) || 0), 0);
  const adImpressions = adDays.reduce((s, d) => s + (Number(d.impressions) || 0), 0);
  const adClicks = adDays.reduce((s, d) => s + (Number(d.clicks) || 0), 0);
  const adLeads = adDays.reduce((s, d) => s + (Number(d.leads) || 0), 0);

  const channelData = [
    { name: "SMS Sent", value: stats.sms.sent, fill: "#3a7bd5" },
    { name: "SMS Replies", value: stats.sms.replies, fill: "#14c882" },
    // Sent/received through the client's OWN provisioned Twilio number
    // (client_sms.py) — a separate rollup from the two above, which come
    // from DigiGrowth's own outreach system.
    { name: "Your Number — Sent", value: stats.campaign_sms?.sent || 0, fill: "#5ad1c8" },
    { name: "Your Number — Received", value: stats.campaign_sms?.received || 0, fill: "#5ad1c8" },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>

      <div style={{ display: "flex", alignItems: "flex-end", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
        <div>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 22, fontWeight: 700, color: "#f0f4ff", letterSpacing: "-0.02em" }}>
            Welcome back{contactName ? `, ${contactName}` : ""}
          </div>
          <div style={{ fontSize: 12.5, color: "#5a7aa0", marginTop: 4 }}>
            Here's how your campaign is performing.
          </div>
        </div>
        {/* Period selector — same All Time/Month/Week/Today bucket vocabulary
            as the internal OS's Analytics tab, scoping every stat below. */}
        <PeriodToggle days={period} setDays={setPeriod} options={PORTAL_PERIOD_OPTIONS} />
      </div>

      {/* Row 1: top stat cards */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 16 }}>
        <DashTopStat label="Total Leads" value={stats.leads.total} iconKey="leads" />
        <DashTopStat label="Total Appointments" value={appt.total} iconKey="appointments" />
        <DashTopStat label="Upcoming Appointments" value={appt.upcoming} iconKey="upcoming" delta={appt.upcoming > 0 ? "on the calendar" : null} />
        <DashTopStat label="Show Rate" value={appt.shows + appt.no_shows > 0 ? `${appt.show_rate}%` : "—"} iconKey="rate" />
      </div>

      {/* Row 2: upcoming appointments + recent leads */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
        <UpcomingAppointmentsWidget token={token} />
        <RecentLeadsWidget token={token} />
      </div>

      {/* Row 3: charts */}
      <div style={{ display: "grid", gridTemplateColumns: "1.8fr 1fr", gap: 16 }}>
        <div className="glass-card" style={{ padding: "22px 24px" }}>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 600, color: "#d0dcf0", marginBottom: 20 }}>
            Appointment Funnel
          </div>
          {hasFunnelData ? (
            <ResponsiveContainer width="100%" height={180}>
              <LineChart data={funnelData} margin={{ top: 5, right: 10, bottom: 0, left: -20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(58,123,213,0.06)" />
                <XAxis dataKey="stage" tick={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9, fill: "#2a4a7a" }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9, fill: "#2a4a7a" }} axisLine={false} tickLine={false} />
                <Tooltip content={<DashChartTooltip />} />
                <Line type="monotone" dataKey="value" name="Count" stroke="#3a7bd5" strokeWidth={2}
                  dot={{ fill: "#3a7bd5", r: 4, strokeWidth: 0 }} activeDot={{ fill: "#6ab0ff", r: 5, strokeWidth: 0 }} />
              </LineChart>
            </ResponsiveContainer>
          ) : (
            <div style={{ height: 180, display: "flex", alignItems: "center", justifyContent: "center", fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#4a6a90", letterSpacing: "0.15em" }}>
              NO DATA YET
            </div>
          )}
        </div>

        <div className="glass-card" style={{ padding: "22px 24px" }}>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 600, color: "#d0dcf0", marginBottom: 4 }}>
            Channel Activity
          </div>
          <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#3a7bd5", letterSpacing: "0.1em", marginBottom: 18 }}>
            SMS
          </div>
          <ResponsiveContainer width="100%" height={140}>
            <BarChart data={channelData} margin={{ top: 0, right: 0, bottom: 0, left: -20 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(58,123,213,0.06)" />
              <XAxis dataKey="name" tick={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 8, fill: "#2a4a7a" }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9, fill: "#2a4a7a" }} axisLine={false} tickLine={false} />
              <Tooltip content={<DashChartTooltip />} />
              <Bar dataKey="value" name="Count" radius={[4, 4, 0, 0]}>
                {channelData.map((entry, i) => <rect key={i} fill={entry.fill} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Row 4: rate cards */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
        <GradientRateCard
          label="Show Rate"
          pct={appt.shows + appt.no_shows > 0 ? appt.show_rate : null}
          sublabel="SHOWS / BOOKED APPOINTMENTS"
          breakdown={[
            { label: "Shows", value: appt.shows, color: "#14c882" },
            { label: "No-Shows", value: appt.no_shows, color: "#dc3c3c" },
          ]}
        />
        <GradientRateCard
          label="Close Rate"
          pct={appt.closed + appt.not_closed > 0 ? appt.close_rate : null}
          sublabel="CLOSED / DECIDED APPOINTMENTS"
          breakdown={[
            { label: "Closed", value: appt.closed, color: "#14c882" },
            { label: "Lost", value: appt.not_closed, color: "#dc3c3c" },
          ]}
        />
      </div>

      {/* Row 5: Meta ads summary — same source data as the Analytics tab's
          Paid Acquisition section, just a lighter-weight rollup here. */}
      <div>
        <SectionHeading>Facebook Ads</SectionHeading>
        {adConnected ? (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 16 }}>
            <DashTopStat label="Ad Spend" value={`$${adSpend.toLocaleString()}`} iconKey="upcoming" />
            <DashTopStat label="Impressions" value={adImpressions.toLocaleString()} iconKey="upcoming" />
            <DashTopStat label="Clicks" value={adClicks.toLocaleString()} iconKey="upcoming" />
            <DashTopStat label="Leads" value={adLeads.toLocaleString()} iconKey="leads" />
          </div>
        ) : (
          <div className="glass-card" style={{ textAlign: "center", padding: 30, color: "#5a7aa0", fontSize: 13 }}>
            Facebook Ads reporting isn't connected yet — once it is, spend and performance will show here automatically.
          </div>
        )}
      </div>
    </div>
  );
}

// ── Analytics tab — the patient journey from ad to new patient
// (GET /portal-api/{token}/funnel → backend client_funnel.py). Real counts
// only; everything reads 0 until the campaign launches, then counts from
// launch day. Dylan's own visits are excluded server-side
// (tracking_exclusion.py). Step colors compare each step to the targets the
// API returns, so the targets live in one place.
const STEP_TONE = {
  good: { color: "#14c882", label: "On target" },
  ok:   { color: "#f0b429", label: "Close" },
  poor: { color: "#e05c5c", label: "Below target" },
};
// Plain-English line under each step name.
const STEP_HELP = {
  impressions:     "Times your ad was shown",
  link_clicks:     "Clicked the ad",
  leads:           "Filled out the ad's form",
  replied:         "Texted back or picked up a call",
  outreach_leads:  "Ad leads who didn't book themselves, plus past patients",
  reached_out:     "Got a text or a call from us",
  booking_link:    "Got a link to book their visit",
  funnel_visits:   "Landed on your page",
  booking_views:   "Opened the booking page",
  booking_started: "Entered their name and number",
  checkout:        "Reached the payment step",
  booked:          "Booked a visit",
  showed:          "Came to their visit",
  patient:         "Started care with you",
};

const fmtNum = (n) => (n == null ? "—" : Number(n).toLocaleString());
const fmtMoney = (n) => (n == null ? "—" : `$${Number(n).toLocaleString(undefined, { minimumFractionDigits: n > 0 && n < 100 ? 2 : 0, maximumFractionDigits: 2 })}`);
const fmtPct = (n) => (n == null ? "—" : `${n}%`);
const fmtDay = (iso) => (iso ? new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }) : "");

function KpiCard({ label, value, hint, big }) {
  return (
    <div className="glass-card-sm" style={{ padding: big ? "18px 20px" : "14px 16px" }}>
      <div style={{ fontSize: 12, color: "#7a92b8", fontWeight: 500 }}>{label}</div>
      <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: big ? 30 : 22, fontWeight: 700, color: "#f0f4ff", marginTop: 4, letterSpacing: "-0.02em" }}>
        {value}
      </div>
      {hint && <div style={{ fontSize: 11.5, color: "#5a7aa0", marginTop: 2 }}>{hint}</div>}
    </div>
  );
}

// Bar width on a log scale (impressions are often 1000x bookings, so a
// linear bar would hide every lower step). The exact number sits beside it.
function stepWidth(value, top) {
  if (!value || !top) return 0;
  return Math.max(6, Math.min(100, (Math.log10(value + 1) / Math.log10(top + 1)) * 100));
}

function JourneyRow({ stage, index, top, first }) {
  const off = !stage.available;
  const tone = STEP_TONE[stage.status];
  const tip = stage.target ? `Target: ${stage.target.good}% or better` : undefined;
  return (
    <div style={{ padding: "12px 0", borderTop: first ? "none" : "1px solid rgba(255,255,255,0.05)" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}>
        {/* Step name */}
        <div style={{ display: "flex", alignItems: "center", gap: 12, flex: "1 1 200px", minWidth: 0 }}>
          <div style={{
            width: 26, height: 26, borderRadius: 13, flexShrink: 0, display: "grid", placeItems: "center",
            background: "rgba(58,123,213,0.15)", color: "#6ab0ff", fontSize: 12, fontWeight: 700,
          }}>{index + 1}</div>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 14, fontWeight: 600, color: off ? "#5a7aa0" : "#f0f4ff" }}>{stage.label}</div>
            <div style={{ fontSize: 11.5, color: "#5a7aa0" }}>
              {off ? "Waiting on ad account access" : STEP_HELP[stage.key] || ""}
            </div>
          </div>
        </div>

        {/* Bar + count */}
        <div style={{ display: "flex", alignItems: "center", gap: 12, flex: "2 1 220px", minWidth: 0 }}>
          <div style={{ flex: 1, height: 10, borderRadius: 5, background: "rgba(255,255,255,0.05)", overflow: "hidden" }}>
            {!off && stage.value > 0 && <div style={{ width: `${stepWidth(stage.value, top)}%`, height: "100%", borderRadius: 5, background: "#3a7bd5" }} />}
          </div>
          <div style={{ width: 80, textAlign: "right", fontFamily: "'Space Grotesk', sans-serif", fontSize: 20, fontWeight: 700, color: off ? "#3a5a80" : "#f0f4ff" }}>
            {off ? "—" : fmtNum(stage.value)}
          </div>
        </div>

        {/* Conversion from the step before (left out until there is one) */}
        {!first && !off && stage.rate != null && (
        <div style={{ width: 128, marginLeft: "auto", textAlign: "right" }} title={tip}>
            <>
              <div style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 14, fontWeight: 700, color: tone ? tone.color : "#a8b8d8" }}>
                {tone && <span style={{ width: 7, height: 7, borderRadius: 4, background: tone.color }} />}
                {fmtPct(stage.rate)}
              </div>
              <div style={{ fontSize: 11, color: "#5a7aa0" }}>
                {stage.rate_basis === "click-through rate" ? "click rate" : "of previous step"}
              </div>
            </>
        </div>
        )}
      </div>
      {stage.note && !off && (
        <div style={{ fontSize: 11.5, color: "#7a92b8", margin: "6px 0 0 38px" }}>{stage.note}</div>
      )}
    </div>
  );
}

function AnalyticsTab({ token }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [period, setPeriod] = useState("month");
  const [pathKey, setPathKey] = useState(null);

  useEffect(() => {
    setLoading(true);
    setErr("");
    fetch(`/portal-api/${token}/funnel?period=${period}`)
      .then(async (r) => {
        const d = await r.json().catch(() => null);
        if (!r.ok) throw new Error(d?.detail || "Couldn't load analytics");
        return d;
      })
      .then((d) => { setData(d); setLoading(false); })
      .catch((e) => { setErr(e.message); setLoading(false); });
  }, [token, period]);

  // Outcomes marked elsewhere (a campaign report's "Appointments waiting on
  // an outcome", or the Appointments tab) show up here without a reload:
  // quiet refetch when the tab regains focus and every 60s while visible.
  useEffect(() => {
    const refresh = () => {
      if (document.visibilityState !== "visible") return;
      fetch(`/portal-api/${token}/funnel?period=${period}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => { if (d) setData(d); })
        .catch(() => {});
    };
    const iv = setInterval(refresh, 60000);
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearInterval(iv);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [token, period]);

  if (loading && !data) return <div style={{ color: "#5a7aa0", fontFamily: "'Share Tech Mono', monospace", fontSize: 11, padding: 40 }}>LOADING...</div>;
  if (err && !data) return <div className="glass-card" style={{ padding: 24, color: "#e05c5c", fontSize: 13 }}>{err}</div>;
  if (!data) return null;

  // Two tabs, Ads and Texts & calls; "After the visit is booked" (box: true)
  // is its own card below them (Dylan, 2026-12-02).
  const paths = (data.paths || []).filter((p) => !p.box);
  const outcomes = (data.paths || []).find((p) => p.box);
  const path = paths.find((p) => p.key === pathKey) || paths[0];
  const k = data.kpis;
  const leak = data.biggest_leak;
  const topOf = (p) => (p ? Math.max(0, ...p.stages.filter((s) => s.available).map((s) => s.value || 0)) : 0);
  const top = topOf(path);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {/* Header */}
      <div style={{ display: "flex", alignItems: "flex-end", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
        <div>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 22, fontWeight: 700, color: "#f0f4ff", letterSpacing: "-0.02em" }}>
            Analytics
          </div>
          <div style={{ fontSize: 13, color: "#7a92b8", marginTop: 4 }}>
            {data.launched
              ? `Campaign live since ${fmtDay(data.launched_at)}`
              : "Your campaign isn't live yet"}
          </div>
        </div>
        <PeriodToggle days={period} setDays={setPeriod} options={PORTAL_PERIOD_OPTIONS} />
      </div>

      {!data.launched && (
        <div className="glass-card-sm" style={{ padding: "14px 18px", borderLeft: "3px solid #3a7bd5", fontSize: 13, color: "#c8d6ee", lineHeight: 1.5 }}>
          Everything below starts counting the day your ads go live. Until then it stays at 0.
        </div>
      )}

      {/* Headline numbers */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 12 }}>
        <KpiCard big label="New patients" value={fmtNum(k.patients)} hint={`${fmtNum(k.shows)} came to their visit`} />
        <KpiCard big label="Visits booked" value={fmtNum(k.booked)} hint={`from ${fmtNum(k.leads)} leads`} />
        <KpiCard big label="Cost per booking" value={fmtMoney(k.cost_per_booking)} hint="ad spend ÷ visits booked" />
        <KpiCard big label="Ad spend" value={fmtMoney(k.spend)} hint={data.meta.connected ? "this period" : "waiting on ad account access"} />
      </div>

      {/* Patient journey */}
      <div className="glass-card" style={{ padding: "18px 22px" }}>
        <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
          <div>
            <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff" }}>Patient journey</div>
            <div style={{ fontSize: 12.5, color: "#7a92b8", marginTop: 2 }}>
              How many people reach each step, and what share moves on to the next.
            </div>
          </div>
          {paths.length > 1 && (
            <div style={{ display: "flex", gap: 6 }}>
              {paths.map((p) => (
                <button key={p.key} className={`btn ${p.key === path.key ? "btn-primary" : "btn-secondary"}`}
                  style={{ fontSize: 11, padding: "5px 12px" }} onClick={() => setPathKey(p.key)}>
                  {p.label}
                </button>
              ))}
            </div>
          )}
        </div>

        {leak && data.launched && (
          <div style={{ marginTop: 14, padding: "10px 14px", borderRadius: 8, background: "rgba(240,180,41,0.08)", fontSize: 13, color: "#e8d9b0" }}>
            <b style={{ color: "#f0b429" }}>Biggest opportunity:</b>{" "}
            {leak.path === "outreach" ? "texts & calls, " : leak.path === "outcomes" ? "after booking, " : ""}
            {leak.label.toLowerCase()} is at {leak.rate}% (target {leak.target}%).
          </div>
        )}

        {!path ? (
          <div style={{ textAlign: "center", padding: 30, color: "#5a7aa0", fontSize: 13 }}>
            Nothing to show yet.
          </div>
        ) : (
          <div style={{ marginTop: 10 }}>
            {path.stages.map((s, i) => <JourneyRow key={s.key} stage={s} index={i} top={top} first={i === 0} />)}
          </div>
        )}

        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 12, paddingTop: 12, borderTop: "1px solid rgba(255,255,255,0.06)", fontSize: 11.5, color: "#7a92b8" }}>
          {Object.values(STEP_TONE).map((t) => (
            <span key={t.label} style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <span style={{ width: 7, height: 7, borderRadius: 4, background: t.color }} />{t.label}
            </span>
          ))}
          <span>No dot = not enough data yet</span>
        </div>
      </div>

      {/* After the visit is booked: every booking from both tabs */}
      {outcomes && (
        <div className="glass-card" style={{ padding: "18px 22px" }}>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff" }}>{outcomes.label}</div>
          <div style={{ fontSize: 12.5, color: "#7a92b8", marginTop: 2 }}>
            Every visit booked, from the ads and from texts & calls. Show-ups and new patients come from what your team marks in Appointments.
          </div>
          <div style={{ marginTop: 10 }}>
            {outcomes.stages.map((s, i) => <JourneyRow key={s.key} stage={s} index={i} top={topOf(outcomes)} first={i === 0} />)}
          </div>
        </div>
      )}

      {/* Costs + ad performance */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 14 }}>
        <div className="glass-card" style={{ padding: "18px 22px" }}>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff", marginBottom: 12 }}>What each result costs</div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <KpiCard label="Per lead" value={fmtMoney(k.cost_per_lead)} />
            <KpiCard label="Per booked visit" value={fmtMoney(k.cost_per_booking)} />
            <KpiCard label="Per visit attended" value={fmtMoney(k.cost_per_show)} />
            <KpiCard label="Per new patient" value={fmtMoney(k.cost_per_patient)} />
          </div>
        </div>
        <div className="glass-card" style={{ padding: "18px 22px" }}>
          <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff", marginBottom: 12 }}>Ad performance</div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <KpiCard label="Times shown" value={fmtNum(k.impressions)} hint={k.cpm != null ? `${fmtMoney(k.cpm)} per 1,000` : null} />
            <KpiCard label="Click rate" value={fmtPct(k.ctr)} hint={k.link_clicks != null ? `${fmtNum(k.link_clicks)} clicks` : null} />
            <KpiCard label="Cost per click" value={fmtMoney(k.cpc)} />
            {k.prepaid_revenue != null
              ? <KpiCard label="Prepaid visits collected" value={fmtMoney(k.prepaid_revenue)} hint={`${fmtNum(k.prepaid_count)} paid bookings`} />
              : <KpiCard label="Leads" value={fmtNum(k.leads)} />}
          </div>
        </div>
      </div>
    </div>
  );
}

function fmtLocal(iso, tz) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("en-US", {
      timeZone: tz, month: "short", day: "numeric",
      hour: "numeric", minute: "2-digit",
    });
  } catch {
    return new Date(iso).toLocaleString("en-US");
  }
}

// Compact clickable summary that opens AppointmentOutcomeCard — same
// "click the appointment -> graphic card" pattern as the internal OS's
// AppointmentsPanel.jsx, sharing the same modal component.
function OutcomeSummary({ appointment, onClick }) {
  const showLabel  = appointment.outcome_show === "show" ? "Attended" : appointment.outcome_show === "no_show" ? "No-show" : null;
  const closeLabel = appointment.outcome_close === "closed"
    ? `Started care${appointment.care_plan_value ? ` · $${Number(appointment.care_plan_value).toLocaleString()}` : ""}`
    : appointment.outcome_close === "not_closed" ? "Didn't start" : null;
  const showColor  = appointment.outcome_show === "show" ? "#14c882" : "#dc3c3c";
  const closeColor = appointment.outcome_close === "closed" ? "#14c882" : "#dc3c3c";
  const hasOutcome = showLabel || closeLabel;
  return (
    <button
      onClick={onClick}
      style={{ background: "none", border: "none", cursor: "pointer", padding: "4px 8px", borderRadius: 6, textAlign: "left", fontFamily: "'Share Tech Mono', monospace", fontSize: 10.5 }}
    >
      {hasOutcome ? (
        <span>
          {showLabel && <span style={{ color: showColor }}>{showLabel}</span>}
          {showLabel && closeLabel && <span style={{ color: "#5a7aa0" }}> · </span>}
          {closeLabel && <span style={{ color: closeColor }}>{closeLabel}</span>}
          {appointment.outcome_notes && <span style={{ color: "#5a6f8f" }}> · 📝</span>}
        </span>
      ) : (
        <span style={{ color: "#5a6f8f" }}>Set outcome ›</span>
      )}
    </button>
  );
}

const APPT_FILTER_LABELS = { upcoming: "Upcoming", past: "Past", canceled: "Canceled", all: "All" };

function AppointmentsTab({ token }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("upcoming");
  const [outcomeTarget, setOutcomeTarget] = useState(null);

  const load = async () => {
    setLoading(true);
    try {
      const backendStatus = filter === "upcoming" || filter === "past" ? "scheduled" : filter;
      const r = await fetch(`/portal-api/${token}/appointments?status=${backendStatus}`);
      setRows(await r.json());
    } catch {
      setRows([]);
    }
    setLoading(false);
  };

  useEffect(() => { load(); /* eslint-disable-next-line */ }, [token, filter]);

  const displayRows = filter === "upcoming"
    ? rows.filter((r) => new Date(r.appointment_at).getTime() + APPT_PAST_GRACE_MS > Date.now())
    : filter === "past"
    ? rows.filter((r) => new Date(r.appointment_at).getTime() + APPT_PAST_GRACE_MS <= Date.now())
    : rows;

  const handleOutcomeSaved = (updated) => {
    setRows((rs) => rs.map((r) => (r.id === updated.id ? { ...r, ...updated } : r)));
    setOutcomeTarget(null);
  };

  const [canceling, setCanceling] = useState(null);
  const cancelAppointment = async (id) => {
    if (!window.confirm("Cancel this appointment? This can't be undone, and it won't count toward your analytics anymore.")) return;
    setCanceling(id);
    try {
      const r = await fetch(`/portal-api/${token}/appointments/${id}/cancel`, { method: "POST" });
      if (r.ok) {
        setRows((rs) => rs.map((row) => (row.id === id ? { ...row, status: "canceled" } : row)));
      } else {
        const d = await r.json().catch(() => ({}));
        window.alert(d.detail || "Couldn't cancel this appointment.");
      }
    } finally {
      setCanceling(null);
    }
  };

  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 16 }}>
        <SectionHeading>{APPT_FILTER_LABELS[filter]} Appointments</SectionHeading>
        <select className="dg-input" value={filter} onChange={(e) => setFilter(e.target.value)} style={{ fontSize: 12, padding: "6px 10px", width: "auto" }}>
          <option value="upcoming">Upcoming</option>
          <option value="past">Past</option>
          <option value="canceled">Canceled</option>
          <option value="all">All</option>
        </select>
      </div>


      <div className="glass-card" style={{ padding: 0, overflow: "hidden", overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid rgba(58,123,213,0.15)" }}>
              {["Patient", "Phone", "Email", "Notes", "Appointment", "Outcome", "Action"].map((h) => (
                <th key={h} style={{ textAlign: "left", padding: "10px 14px", fontSize: 10, color: "#5a6f8f", fontFamily: "'Share Tech Mono', monospace", letterSpacing: "0.05em" }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {!loading && displayRows.length === 0 && (
              <tr><td colSpan={7} style={{ padding: 20, textAlign: "center", color: "#5a7aa0", fontSize: 12 }}>No appointments in this view.</td></tr>
            )}
            {displayRows.map((row) => (
              <tr key={row.id} style={{ borderBottom: "1px solid rgba(58,123,213,0.08)" }}>
                <td style={{ padding: "10px 14px", fontSize: 12, color: "#f0f4ff" }}><LeadName id={row.contact_id} phone={row.prospect_phone}>{row.prospect_name || row.owner || "—"}</LeadName></td>
                <td style={{ padding: "10px 14px", fontSize: 12, color: "#8a9cc0" }}>{row.prospect_phone || "—"}</td>
                <td style={{ padding: "10px 14px", fontSize: 12, color: "#8a9cc0" }}>{row.prospect_email || "—"}</td>
                <td style={{ padding: "10px 14px", fontSize: 12, color: "#8a9cc0" }}>{row.notes || "—"}</td>
                <td style={{ padding: "10px 14px", fontSize: 12, color: "#8a9cc0" }}>{fmtLocal(row.appointment_at, row.prospect_timezone)}</td>
                <td style={{ padding: "10px 14px" }}>
                  {row.status !== "canceled" && <OutcomeSummary appointment={row} onClick={() => setOutcomeTarget(row)} />}
                  {row.status === "canceled" && <span style={{ fontSize: 11, color: "#5a7aa0" }}>canceled</span>}
                </td>
                <td style={{ padding: "10px 14px" }}>
                  {row.status !== "canceled" && (
                    <button
                      onClick={() => cancelAppointment(row.id)}
                      disabled={canceling === row.id}
                      style={{
                        background: "rgba(220,60,60,0.1)", border: "1px solid rgba(220,60,60,0.3)",
                        borderRadius: 6, color: "#e05c5c", fontFamily: "'Space Grotesk', sans-serif",
                        fontSize: 11, fontWeight: 600, padding: "5px 10px",
                        cursor: canceling === row.id ? "default" : "pointer",
                        opacity: canceling === row.id ? 0.6 : 1,
                      }}
                    >
                      {canceling === row.id ? "Canceling…" : "Cancel"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {outcomeTarget && (
        <PatientOutcomeCard
          appointment={outcomeTarget}
          patchUrl={`/portal-api/${token}/appointments/${outcomeTarget.id}`}
          ratingUrl={`/portal-api/${token}/lead-quality/${outcomeTarget.id}`}
          careUrl={`/portal-api/${token}/review-request/${outcomeTarget.id}`}
          onClose={() => setOutcomeTarget(null)}
          onSaved={handleOutcomeSaved}
        />
      )}
    </div>
  );
}

// Header matching is by keyword at the start of a word ("Home Phone", "Patient Name", "Body area"
// all map), not by exact name. Earlier fields claim a header first, so specific keywords win over
// generic ones. Each field is a contact-card field (contact details or patient intake). Any column
// that maps to nothing is not lost: its value goes into the person's notes as "Header: value".
const LEAD_CSV_FIELDS = [
  ["phone", "Phone", ["phone", "mobile", "cell", "telephone"]],
  ["last_visit", "Last visit", ["last visit", "last appointment", "last seen", "discharge", "date of last"]],
  ["body_area", "Where it hurts", ["body area", "body part", "location of pain", "area of pain", "pain location"]],
  ["duration", "How long", ["how long", "duration", "onset"]],
  ["cause", "How it started", ["how it started", "cause", "mechanism", "mechanism of injury"]],
  ["pain_level", "Pain level", ["pain level", "pain score", "pain rating"]],
  ["impact", "What it stops them doing", ["impact", "limitation", "unable to", "functional"]],
  ["tried_before", "What they've tried", ["tried", "previous treatment", "past treatment", "prior treatment", "treatment"]],
  ["goals", "Goals", ["goal"]],
  ["age", "Age", ["age"]],
  ["insurance", "Insurance", ["insurance", "payer", "payment"]],
  ["availability", "Best times", ["best time", "availability", "preferred time"]],
  ["condition", "Condition", ["condition", "injury", "complaint", "diagnosis", "reason for visit", "reason for", "problem", "dx"]],
  ["business", "Business", ["business", "company"]],
  ["email", "Email", ["email", "e-mail"]],
  ["website", "Website", ["website", "url", "web"]],
  ["city", "City", ["city", "town"]],
  ["state", "State", ["state", "province", "region"]],
  ["notes", "Notes", ["notes", "note", "comment"]],
];
const INTAKE_FIELD_KEYS = ["body_area", "duration", "cause", "pain_level", "impact", "tried_before", "goals", "age", "insurance", "availability"];
// Keywords are plain words, so no regex escaping is needed. Matches at the start of a word.
const kwHit = (h, kw) => new RegExp("(^|[^a-z0-9])" + kw, "i").test(h);

// Reads a whole CSV (quoted cells, commas and line breaks inside quotes, "" escapes, BOM, CRLF).
function parseCsvRows(text) {
  const rows = []; let row = [], cur = "", inQ = false;
  const t = text.replace(/^\uFEFF/, "");
  for (let i = 0; i < t.length; i++) {
    const ch = t[i];
    if (inQ) {
      if (ch === '"') { if (t[i + 1] === '"') { cur += '"'; i++; } else inQ = false; }
      else cur += ch;
    } else if (ch === '"') inQ = true;
    else if (ch === ",") { row.push(cur.trim()); cur = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && t[i + 1] === "\n") i++;
      row.push(cur.trim()); cur = "";
      if (row.some((c) => c !== "")) rows.push(row);
      row = [];
    } else cur += ch;
  }
  row.push(cur.trim());
  if (row.some((c) => c !== "")) rows.push(row);
  return rows;
}

// -> { rows, mapped: [labels found], extras: [headers saved into notes], hasPhone }
function parseLeadCSV(text) {
  const all = parseCsvRows(text);
  if (all.length < 2) return { rows: [], mapped: [], extras: [], hasPhone: false };
  const rawHeaders = all[0].map((h) => h.replace(/['"]/g, "").trim());
  const headers = rawHeaders.map((h) => h.toLowerCase());
  const colMap = {}; const claimed = new Set(); const mapped = [];
  const claim = (field, label, idx) => { colMap[field] = idx; claimed.add(idx); mapped.push(label); };
  const find = (kws, skip) => headers.findIndex((h, i) => h && !claimed.has(i) && !(skip && skip(h)) && kws.some((kw) => kwHit(h, kw)));
  for (const [field, label, kws] of LEAD_CSV_FIELDS.slice(0, 2)) { const i = find(kws); if (i >= 0) claim(field, label, i); }
  // Names: "First name" + "Last name" columns are joined; otherwise one name column.
  const fi = find(["first name", "first", "fname", "given name"]);
  if (fi >= 0) claimed.add(fi);
  const li = find(["last name", "last", "lname", "surname", "family name"]);
  if (fi >= 0 && li >= 0) { claimed.add(li); colMap.first = fi; colMap.last = li; mapped.push("Name"); }
  else { if (fi >= 0) claimed.delete(fi); }
  for (const [field, label, kws] of LEAD_CSV_FIELDS.slice(2)) { const i = find(kws); if (i >= 0) claim(field, label, i); }
  if (colMap.first === undefined) { const i = find(["owner", "contact", "patient", "client", "name"]); if (i >= 0) claim("owner", "Name", i); }
  const extraIdx = headers.map((h, i) => i).filter((i) => !claimed.has(i) && rawHeaders[i]);
  const cell = (cols, i) => (cols[i] || "").replace(/^"|"$/g, "").trim();
  const rows = all.slice(1).map((cols) => {
    const row = { intake: {} };
    for (const [field, idx] of Object.entries(colMap)) {
      if (field === "first" || field === "last") continue;
      const v = cell(cols, idx);
      if (INTAKE_FIELD_KEYS.includes(field)) { if (v) row.intake[field] = v; } else row[field] = v;
    }
    if (colMap.first !== undefined) row.owner = [cell(cols, colMap.first), cell(cols, colMap.last)].filter(Boolean).join(" ");
    const lines = extraIdx.map((i) => (cell(cols, i) ? `${rawHeaders[i]}: ${cell(cols, i)}` : "")).filter(Boolean);
    row.notes = [row.notes, ...lines].filter(Boolean).join("\n");
    return row;
  });
  return { rows, mapped, extras: extraIdx.map((i) => rawHeaders[i]), hasPhone: colMap.phone !== undefined };
}

// Where each kind of list starts out; every row can still be changed in the review step.
const IMPORT_DEFAULT_STAGE = { past_patient: "inactive", old_inquiry: "lead", import: "" };
const COMMON_CONDITIONS = ["Low back pain", "Neck pain", "Shoulder pain", "Hip pain", "Knee pain", "Sciatica",
  "Ankle / foot pain", "Elbow / wrist pain", "Headaches", "Post-surgery", "Sports injury", "Auto accident"];

// Small colored pill matching the internal CRM's tag chip look — same
// palette convention (tag.color as the border/text, a translucent fill of
// the same hue) as CRMPanel.jsx's TagChip.
// Care stage (care_stage.py): where a lead is in their relationship with the
// clinic. Automatic by default; picking one here overrides it until "Automatic".
const CARE_STAGES = [
  { key: "lead", label: "Lead", color: "#3a7bd5" },
  { key: "booked", label: "Booked", color: "#f0a028" },
  { key: "active", label: "Active patient", color: "#2fbf71" },
  { key: "inactive", label: "Inactive patient", color: "#8a9cc0" },
  { key: "reactivated", label: "Reactivated", color: "#b06af0" },
];

// Asked whenever someone is marked Active patient: when does their care end?
// After that date they become Inactive and the check-in clock starts.
function CareUntilModal({ count = 1, onConfirm, onCancel }) {
  const [date, setDate] = useState("");
  const today = new Date().toISOString().slice(0, 10);
  // Portal to <body> so no drawer/list container can clip, close or restack it;
  // React events still bubble through portals, so stop them here.
  const stop = (e) => e.stopPropagation();
  return createPortal(
    <div onClick={stop} onMouseDown={stop}
         style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,0.6)", zIndex: 100000,
                  display: "flex", alignItems: "center", justifyContent: "center" }}>
      <div style={{ background: "#0d1530", border: "1px solid rgba(255,255,255,0.12)", borderRadius: 12,
                    padding: 22, width: 340, maxWidth: "90vw" }}>
        <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 600, color: "#fff", marginBottom: 6 }}>
          {count > 1 ? `Active patients (${count})` : "Active patient"}: care until when?
        </div>
        <div style={{ fontSize: 12, color: "#8a9cc0", marginBottom: 14, lineHeight: 1.5 }}>
          Enter the date their plan of care ends. After it they move to Inactive patient automatically.
        </div>
        <input type="date" className="dg-input" min={today} value={date} onChange={(e) => setDate(e.target.value)}
          style={{ width: "100%", fontSize: 13, padding: "8px 10px", marginBottom: 14 }} />
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
          <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={onCancel}>Cancel</button>
          <button className="btn" style={{ fontSize: 12 }} disabled={!date} onClick={() => onConfirm(date)}>Save</button>
        </div>
      </div>
    </div>,
    document.body
  );
}

function StageSelect({ lead, onChange, style }) {
  const cur = lead.care_stage || "lead";
  const meta = CARE_STAGES.find((x) => x.key === cur) || CARE_STAGES[0];
  return (
    <select
      className="dg-input"
      value={lead.care_stage_manual ? cur : "auto"}
      onChange={(e) => onChange(e.target.value)}
      title={lead.care_stage_manual ? "Set by hand" : "Automatic"}
      style={{ fontSize: 11, padding: "3px 6px", color: meta.color, background: "#080c14", ...style }}
    >
      <option value="auto">{`Automatic (${meta.label})`}</option>
      {CARE_STAGES.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
    </select>
  );
}

function TagChip({ tag, onRemove }) {
  const color = tag.color || "#3a7bd5";
  return (
    <span style={{
      display: "inline-flex", alignItems: "center", gap: 4,
      padding: "2px 8px", borderRadius: 999, fontSize: 10,
      fontFamily: "'Space Grotesk', sans-serif", fontWeight: 600,
      color, background: `${color}22`, border: `1px solid ${color}55`,
    }}>
      {tag.name}
      {onRemove && (
        <span onClick={onRemove} style={{ cursor: "pointer", opacity: 0.7, fontWeight: 700 }}>×</span>
      )}
    </span>
  );
}

// Contact card / drawer — mirrors the internal CRM's ContactDrawer
// (CRMPanel.jsx), scaled down to what's meaningful for a client editing
// their own lead: contact fields + notes + tags. Deliberately leaves out
// the internal-only sections (status/grade, SMS+email campaign assignment,
// cold-call opener, Call Now/dialer-queue actions) — those are
// DigiGrowth's own sales-pipeline machinery, not something a client's own
// lead-editing view should expose, same reasoning as leaving contact
// status out of the Inbox filter bar.
// A client's leads are patients, not businesses: the person's name lives in
// contacts.owner (what every lead source writes it to).
const LEAD_DRAWER_FIELDS = [
  { label: "Name", k: "owner" },
  { label: "Phone", k: "phone" },
  { label: "Email", k: "email" },
];

// Older rows (pre-name-column) may only carry a business value.
const leadName = (l) => l.owner || l.business || "";

// contacts.form_answers arrives as a JSON string (asyncpg has no JSONB codec here).
function parseFormAnswers(raw) {
  if (!raw) return [];
  try {
    const v = typeof raw === "string" ? JSON.parse(raw) : raw;
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
}

// Any lead's name anywhere in the portal opens their contact card (Dylan,
// 2026-11-19). <LeadName id|phone|email> renders the clickable name; the
// card itself is mounted once at the portal root (GlobalLeadCard).
const LeadCardContext = React.createContext(null);

function LeadName({ id, phone, email, children, style }) {
  const open = React.useContext(LeadCardContext);
  if (!open || (!id && !phone && !email)) return <>{children}</>;
  return (
    <span role="button" tabIndex={0} className="pt-lead-link" title="Open contact card"
      onClick={(e) => { e.stopPropagation(); open({ id, phone, email }); }}
      onKeyDown={(e) => { if (e.key === "Enter") { e.stopPropagation(); open({ id, phone, email }); } }}
      style={{ cursor: "pointer", textDecoration: "underline", textDecorationColor: "rgba(106,176,255,0.35)", textUnderlineOffset: 3, ...style }}>
      {children}
    </span>
  );
}

function GlobalLeadCard({ token, target, calendlyUrl, onClose, onMessage }) {
  const [lead, setLead] = useState(null);
  const [tags, setTags] = useState([]);
  const [err, setErr] = useState("");
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        let id = target.id;
        if (!id) {
          const q = new URLSearchParams();
          if (target.phone) q.set("phone", target.phone);
          if (target.email) q.set("email", target.email);
          const r = await fetch(`/portal-api/${token}/leads/resolve?${q}`);
          if (!r.ok) throw new Error("This person isn't in your leads yet.");
          id = (await r.json()).id;
        }
        const [lr, tr] = await Promise.all([fetch(`/portal-api/${token}/leads/${id}`), fetch(`/portal-api/${token}/tags`)]);
        if (!lr.ok) throw new Error("This person isn't in your leads yet.");
        const l = await lr.json();
        if (!cancelled) { setLead(l); setTags(tr.ok ? await tr.json() : []); }
      } catch (e) { if (!cancelled) setErr(e.message); }
    })();
    return () => { cancelled = true; };
  }, [token, target]);

  if (err || !lead) {
    return (
      <div onClick={onClose} style={{ position: "fixed", inset: 0, zIndex: 60, background: "rgba(8,12,20,0.6)", display: "grid", placeItems: "center" }}>
        <div className="glass-card" style={{ padding: "16px 20px", fontSize: 13, color: err ? "#f0c078" : "#8aaad0" }}>{err || "Opening contact card…"}</div>
      </div>
    );
  }
  return (
    <LeadDrawer token={token} lead={lead} allTags={tags} calendlyUrl={calendlyUrl}
      onClose={onClose} onUpdated={setLead} onDeleted={onClose}
      onMessage={() => { onMessage(lead.id); onClose(); }} />
  );
}

function LeadDrawer({ token, lead, allTags, calendlyUrl, onClose, onUpdated, onDeleted, onMessage }) {
  const [display, setDisplay] = useState(lead);
  const [form, setForm] = useState(() => {
    const initial = {};
    for (const f of LEAD_DRAWER_FIELDS) initial[f.k] = lead[f.k] || "";
    initial.notes = lead.notes || "";
    return initial;
  });
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState("");
  const [tagPick, setTagPick] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [callMsg, setCallMsg] = useState("");
  // idle | connecting | ringing | connected | ended
  const [callPhase, setCallPhase] = useState("idle");
  const deviceRef = useRef(null);
  const activeCallRef = useRef(null);
  const pollRef = useRef(null);
  const callIdRef = useRef(null);
  const [showBook, setShowBook] = useState(false);

  const setField = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  const stopPolling = () => { clearInterval(pollRef.current); pollRef.current = null; };

  const teardownCall = async () => {
    stopPolling();
    try { activeCallRef.current?.disconnect(); } catch {}
    try { deviceRef.current?.destroy(); } catch {}
    deviceRef.current = null;
    activeCallRef.current = null;
    if (callIdRef.current) {
      await fetch(`/portal-api/${token}/calls/${callIdRef.current}/end`, { method: "POST" }).catch(() => {});
      callIdRef.current = null;
    }
  };

  useEffect(() => () => { teardownCall(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const pollCallStatus = (callId) => {
    stopPolling();
    pollRef.current = setInterval(async () => {
      const r = await fetch(`/portal-api/${token}/calls/${callId}/status`).catch(() => null);
      if (!r || !r.ok) return;
      const d = await r.json();
      if (d.status === "connected") setCallPhase("connected");
      else if (d.status === "ended") {
        setCallPhase("ended");
        setCallMsg("Call ended.");
        stopPolling();
      } else if (d.status === "ringing") setCallPhase("ringing");
    }, 1500);
  };

  const handleCall = async () => {
    if (!window.Twilio?.Device) {
      setCallMsg("Calling isn't ready yet — try refreshing the page.");
      return;
    }
    setCallPhase("connecting");
    setCallMsg("");
    try {
      const cr = await fetch(`/portal-api/${token}/leads/${lead.id}/call`, { method: "POST" });
      const cd = await cr.json().catch(() => ({}));
      if (!cr.ok) { setCallPhase("idle"); setCallMsg(cd.detail || "Couldn't start the call."); return; }
      // Real clients without Voice provisioned yet get a 200 OK with
      // ok:false (the "not connected yet" stub) rather than an HTTP error —
      // stop here instead of trying to connect a Twilio Device that has
      // nothing to connect to.
      if (cd.ok === false) { setCallPhase("idle"); setCallMsg(cd.detail || "Calling isn't available yet."); return; }

      callIdRef.current = cd.call_id;
      const tr = await fetch(`/portal-api/${token}/calls/${cd.call_id}/token`);
      const td = await tr.json().catch(() => ({}));
      if (!tr.ok) { setCallPhase("idle"); setCallMsg(td.detail || "Couldn't connect to the calling line."); return; }

      const device = new window.Twilio.Device(td.token, { logLevel: "warn" });
      deviceRef.current = device;
      device.on("error", (e) => { setCallPhase("idle"); setCallMsg("Call error: " + (e.message || "unknown")); stopPolling(); });

      await device.register();
      const call = await device.connect({ params: { call_id: cd.call_id } });
      activeCallRef.current = call;

      call.on("accept", () => {
        setCallMsg("Connected — dialing " + (leadName(display) || "the lead") + "…");
        pollCallStatus(cd.call_id);
      });
      call.on("disconnect", () => { setCallPhase("ended"); stopPolling(); });
      call.on("cancel", () => { setCallPhase("idle"); setCallMsg("Call was canceled."); stopPolling(); });
    } catch (e) {
      setCallPhase("idle");
      setCallMsg("Could not place call: " + e.message);
    }
  };

  const handleHangup = async () => {
    await teardownCall();
    setCallPhase("ended");
  };

  const handleSave = async () => {
    setSaving(true);
    setSaveErr("");
    const patch = {};
    for (const f of LEAD_DRAWER_FIELDS) {
      if (form[f.k] !== (display[f.k] || "")) patch[f.k] = form[f.k] || null;
    }
    if (form.notes !== (display.notes || "")) patch.notes = form.notes || null;

    if (Object.keys(patch).length > 0) {
      const r = await fetch(`/portal-api/${token}/leads/${lead.id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      if (r.ok) {
        const updated = await r.json();
        setDisplay(updated);
        onUpdated(updated);
      } else {
        const d = await r.json().catch(() => ({}));
        setSaveErr(d.detail || "Save failed.");
      }
    }
    setSaving(false);
  };

  const addTag = async (tagName) => {
    const name = tagName.trim();
    if (!name) return;
    const r = await fetch(`/portal-api/${token}/leads/${lead.id}/tags`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tag: name }),
    });
    if (r.ok) {
      const updated = await r.json();
      setDisplay(updated);
      onUpdated(updated);
    }
    setTagPick("");
  };

  const [askUntil, setAskUntil] = useState(false);
  const setStage = async (stage, until) => {
    if (stage === "active" && !until) { setAskUntil(true); return; }
    setAskUntil(false);
    const r = await fetch(`/portal-api/${token}/leads/${lead.id}/stage`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stage, until }),
    });
    if (r.ok) {
      const updated = await r.json();
      setDisplay(updated);
      onUpdated(updated);
    } else {
      const d = await r.json().catch(() => ({}));
      window.alert(d.detail || "Couldn't change the stage. Refresh the page and try again.");
    }
  };

  const removeTag = async (tagName) => {
    const r = await fetch(`/portal-api/${token}/leads/${lead.id}/tags/${encodeURIComponent(tagName)}`, { method: "DELETE" });
    if (r.ok) {
      const updated = await r.json();
      setDisplay(updated);
      onUpdated(updated);
    }
  };

  // Two clicks (Delete Lead -> Yes, delete) instead of a browser confirm().
  const deleteLead = async () => {
    setDeleting(true);
    setSaveErr("");
    const r = await fetch(`/portal-api/${token}/leads/${lead.id}`, { method: "DELETE" });
    if (r.ok) {
      onDeleted(lead.id);
      return;
    }
    const d = await r.json().catch(() => ({}));
    setSaveErr(d.detail || "Delete failed.");
    setDeleting(false);
    setConfirmDelete(false);
  };

  const tagByName = (name) => allTags.find((t) => t.name === name) || { name, color: "#3a7bd5" };
  const labelStyle = { fontFamily: "'Share Tech Mono', monospace", fontSize: 9, color: "#4a6a90", letterSpacing: "0.15em", marginBottom: 4 };
  const formAnswers = parseFormAnswers(display.form_answers);

  return (
    <div style={{ position: "fixed", inset: 0, zIndex: 50, display: "flex", justifyContent: "flex-end" }}>
      <div style={{ position: "absolute", inset: 0, background: "rgba(8,12,20,0.7)" }} onClick={onClose} />
      <aside style={{
        position: "relative", width: 440, maxWidth: "92vw", background: "#0d1626", borderLeft: "0.5px solid #1a2540",
        height: "100%", overflowY: "auto", display: "flex", flexDirection: "column",
      }}>
        <div style={{ padding: "18px 20px", borderBottom: "0.5px solid #1a2540", display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 10 }}>
          <div>
            <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 16, fontWeight: 700, color: "#f0f4ff" }}>
              {leadName(display) || "Unknown"}
            </div>
            <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#5a7aa0", letterSpacing: "0.12em", marginTop: 3 }}>
              {display.phone || "—"}
            </div>
          </div>
          <button onClick={onClose} style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 12, color: "#5a7aa0", background: "none", border: "none", cursor: "pointer", padding: "2px 6px" }}>✕</button>
        </div>

        <div style={{ padding: 20, display: "flex", flexDirection: "column", gap: 18, flex: 1 }}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0 16px" }}>
            {LEAD_DRAWER_FIELDS.map((f) => (
              <div key={f.k} style={{ marginBottom: 12, gridColumn: f.k === "owner" ? "1 / -1" : undefined }}>
                <div style={labelStyle}>{f.label.toUpperCase()}</div>
                <input value={form[f.k]} onChange={(e) => setField(f.k, e.target.value)} className="dg-input" style={{ width: "100%", fontSize: 12, boxSizing: "border-box" }} />
              </div>
            ))}
          </div>

          <PatientIntake base={`/portal-api/${token}/leads/${lead.id}/intake`} />

          {/* What they told us on the Meta lead form — read-only. */}
          {formAnswers.length > 0 && (
            <div>
              <div style={{ ...labelStyle, marginBottom: 10 }}>LEAD FORM ANSWERS</div>
              <div className="glass-card-sm" style={{ padding: "12px 14px", display: "flex", flexDirection: "column", gap: 10 }}>
                {formAnswers.map((a, i) => (
                  <div key={i}>
                    <div style={{ fontSize: 11, color: "#6a8ab0", marginBottom: 2 }}>{a.question}</div>
                    <div style={{ fontSize: 13, color: "#f0f4ff", lineHeight: 1.5, whiteSpace: "pre-wrap" }}>{a.answer}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div>
            <div style={labelStyle}>NOTES</div>
            <textarea value={form.notes} onChange={(e) => setField("notes", e.target.value)} className="dg-input" rows={3}
              style={{ width: "100%", resize: "vertical", fontFamily: "inherit", boxSizing: "border-box" }} placeholder="Notes about this lead…" />
          </div>

          {saveErr && <div style={{ fontSize: 11, color: "#f06060", fontFamily: "'Share Tech Mono', monospace" }}>{saveErr}</div>}
          <button onClick={handleSave} disabled={saving} className="btn btn-primary">{saving ? "Saving…" : "Save Changes"}</button>

          {confirmDelete ? (
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <span style={{ fontSize: 11, color: "#f06060", flex: 1 }}>Delete this lead permanently?</span>
              <button onClick={() => setConfirmDelete(false)} disabled={deleting} className="btn btn-secondary">Cancel</button>
              <button onClick={deleteLead} disabled={deleting} className="btn"
                style={{ background: "rgba(220,60,60,0.15)", border: "1px solid rgba(220,60,60,0.5)", color: "#f06060" }}>
                {deleting ? "Deleting…" : "Yes, delete"}
              </button>
            </div>
          ) : (
            <button onClick={() => setConfirmDelete(true)} className="btn"
              style={{ background: "transparent", border: "1px solid rgba(220,60,60,0.35)", color: "#f06060" }}>
              Delete Lead
            </button>
          )}

          <div style={{ display: "flex", gap: 8 }}>
            {/* Jumps to the Inbox tab with this lead's thread open — mirrors
                the internal CRM's ContactDrawer "✉ Message" button
                (messageContact() -> onNavigate("inbox", {contactId})). */}
            <button
              onClick={onMessage}
              style={{
                flex: 1, padding: "9px 12px", borderRadius: 8,
                background: "rgba(160,110,240,0.12)", border: "1px solid rgba(160,110,240,0.35)",
                color: "#a06ef0", fontFamily: "'Space Grotesk', sans-serif",
                fontSize: 12, fontWeight: 600, cursor: "pointer",
              }}
            >
              ✉ Message
            </button>
            {/* Places a real call through DigiGrowth's existing shared
                Twilio line — same dialer engine as the internal OS,
                connecting this browser as the agent leg (see handleCall). */}
            {callPhase === "connected" ? (
              <button
                onClick={handleHangup}
                style={{
                  flex: 1, padding: "9px 12px", borderRadius: 8,
                  background: "rgba(220,60,60,0.14)", border: "1px solid rgba(220,60,60,0.4)",
                  color: "#e05c5c", fontFamily: "'Space Grotesk', sans-serif",
                  fontSize: 12, fontWeight: 600, cursor: "pointer",
                }}
              >
                ☎ Hang Up
              </button>
            ) : (
              <button
                onClick={handleCall}
                disabled={callPhase === "connecting" || callPhase === "ringing"}
                style={{
                  flex: 1, padding: "9px 12px", borderRadius: 8,
                  background: "rgba(90,200,140,0.12)", border: "1px solid rgba(90,200,140,0.35)",
                  color: "#5ac88c", fontFamily: "'Space Grotesk', sans-serif",
                  fontSize: 12, fontWeight: 600,
                  cursor: (callPhase === "connecting" || callPhase === "ringing") ? "default" : "pointer",
                  opacity: (callPhase === "connecting" || callPhase === "ringing") ? 0.7 : 1,
                }}
              >
                📞 {callPhase === "connecting" ? "Connecting…" : callPhase === "ringing" ? "Ringing…" : "Call"}
              </button>
            )}
          </div>
          {callMsg && (
            <div style={{ fontSize: 11, color: "#8aaad0", fontFamily: "'Share Tech Mono', monospace", lineHeight: 1.5 }}>
              {callMsg}
            </div>
          )}

          <button
            onClick={() => setShowBook(true)}
            style={{
              width: "100%", padding: "9px 12px", borderRadius: 8,
              background: "rgba(240,160,40,0.12)", border: "1px solid rgba(240,160,40,0.35)",
              color: "#f0a028", fontFamily: "'Space Grotesk', sans-serif",
              fontSize: 12, fontWeight: 600, cursor: "pointer",
            }}
          >
            📅 Book Appointment
          </button>

          <div>
            <div style={{ ...labelStyle, marginBottom: 10 }}>STAGE</div>
            <StageSelect lead={display} onChange={(v) => setStage(v)} style={{ width: "100%", fontSize: 12, padding: "8px 10px" }} />
            {display.care_end_date && ["active", "inactive"].includes(display.care_stage) && (
              <div style={{ fontSize: 11, color: "#8a9cc0", marginTop: 4 }}>
                {display.care_stage === "active"
                  ? `In care until ${String(display.care_end_date).slice(0, 10)}`
                  : `Care ended ${String(display.care_end_date).slice(0, 10)}`}
              </div>
            )}
            {askUntil && <CareUntilModal onConfirm={(d) => setStage("active", d)} onCancel={() => setAskUntil(false)} />}
            <div style={{ fontSize: 10, color: "#5a7aa0", marginTop: 6 }}>
              Booked and active patients never get marketing texts. Inactive patients get a friendly check-in, and your offers if they qualify.
            </div>
          </div>

          <div>
            <div style={{ ...labelStyle, marginBottom: 10 }}>TAGS</div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10 }}>
              {(display.tags || []).length > 0
                ? display.tags.map((t) => <TagChip key={t} tag={tagByName(t)} onRemove={() => removeTag(t)} />)
                : <span style={{ fontSize: 11, color: "#5a7aa0" }}>No tags yet.</span>}
            </div>
            <div style={{ display: "flex", gap: 6 }}>
              <select value={tagPick} onChange={(e) => setTagPick(e.target.value)} className="dg-input" style={{ flex: 1, background: "#080c14" }}>
                <option value="">— add existing tag —</option>
                {allTags.filter((t) => !(display.tags || []).includes(t.name)).map((t) => (
                  <option key={t.id} value={t.name}>{t.name}</option>
                ))}
              </select>
              <button type="button" onClick={() => addTag(tagPick)} disabled={!tagPick} className="btn btn-secondary" style={{ fontSize: 11 }}>Add</button>
            </div>
          </div>
        </div>
      </aside>
      {showBook && (
        <PortalBookingModal
          token={token}
          lead={display}
          calendlyUrl={calendlyUrl}
          onClose={() => setShowBook(false)}
        />
      )}
    </div>
  );
}

function fmtBookedWhen(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-US", {
    weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });
}

// Full-screen booking modal — mirrors the internal OS's BookingModal.jsx.
// `calendlyUrl` is null until DigiGrowth connects this client's own
// Calendly — shows a plain "not connected yet" message instead of the
// iframe in that case. Booking itself now happens automatically via the
// Calendly webhook (routers/calendly_webhooks.py) once the booking
// completes in the iframe — this just watches for the appointment that
// webhook creates for this lead and offers a Stop Reminders control,
// same as the internal OS's BookingForm.jsx.
function PortalBookingModal({ token, lead, calendlyUrl, onClose }) {
  const [appointment, setAppointment] = useState(null);
  const [checked, setChecked] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [stopped, setStopped] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    const check = async () => {
      try {
        const r = await fetch(`/portal-api/${token}/appointments?status=scheduled`);
        if (r.ok && !cancelled) {
          const rows = await r.json();
          const mine = rows.find((a) => a.contact_id === lead.id);
          if (mine) setAppointment(mine);
        }
      } catch {}
      if (!cancelled) setChecked(true);
    };
    check();
    const id = setInterval(check, 4000);
    return () => { cancelled = true; clearInterval(id); };
  }, [token, lead.id]);

  const stopReminders = async () => {
    if (!appointment) return;
    setStopping(true);
    setError("");
    try {
      const r = await fetch(`/portal-api/${token}/appointments/${appointment.id}/stop-reminders`, { method: "POST" });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Failed to stop reminders");
      setStopped(true);
    } catch (e) {
      setError("Failed to stop reminders: " + e.message);
    }
    setStopping(false);
  };

  return (
    <div onClick={(e) => e.target === e.currentTarget && onClose()} style={{
      position: "fixed", inset: 0, background: "rgba(0,0,0,0.75)",
      display: "flex", alignItems: "center", justifyContent: "center", zIndex: 1000, padding: 24,
    }}>
      <div style={{
        background: "#0d1830", border: "1px solid #1a2540", borderRadius: 12,
        width: "100%", maxWidth: 1180, height: "85vh",
        display: "flex", flexDirection: "column", overflow: "hidden",
        boxShadow: "0 24px 64px rgba(0,0,0,0.6)",
      }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "14px 20px", borderBottom: "1px solid #1a2540", flexShrink: 0 }}>
          <span style={{ fontSize: 14, fontWeight: 700, color: "#f0f4ff", fontFamily: "'Space Grotesk', sans-serif" }}>
            Book Appointment — {leadName(lead) || "Lead"}
          </span>
          <button onClick={onClose} style={{ background: "rgba(30,47,80,0.5)", border: "1px solid #1a2540", borderRadius: 6, color: "#5a6f8f", width: 30, height: 30, cursor: "pointer", fontSize: 16 }}>✕</button>
        </div>

        <div style={{ flex: 1, display: "flex", flexDirection: "column", overflow: "hidden" }}>
          <div style={{ flex: 1, overflow: "hidden" }}>
            {calendlyUrl ? (
              <iframe src={calendlyUrl} style={{ width: "100%", height: "100%", border: "none" }} allow="camera; microphone" />
            ) : (
              <div style={{
                width: "100%", height: "100%", display: "flex", flexDirection: "column",
                alignItems: "center", justifyContent: "center", gap: 8,
                fontFamily: "'Share Tech Mono', monospace", color: "#5a7aa0", textAlign: "center", padding: 24,
              }}>
                <div style={{ fontSize: 32 }}>📅</div>
                <div style={{ fontSize: 13, color: "#8a9cc0", fontFamily: "'Space Grotesk', sans-serif" }}>No Calendly connected yet</div>
                <div style={{ fontSize: 11, maxWidth: 380 }}>
                  DigiGrowth hasn't connected a Calendly account for this business yet — check back once it's connected to book here.
                </div>
              </div>
            )}
          </div>

          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10, padding: "10px 14px", borderTop: "1px solid #1a2540" }}>
            {stopped ? (
              <div style={{ fontSize: 12, color: "#f0a028", fontFamily: "'Space Grotesk', sans-serif" }}>
                Reminders stopped for this appointment — it's still on the books, it just won't text the lead.
              </div>
            ) : appointment ? (
              <>
                <div style={{ fontSize: 12, color: "#14c882", fontFamily: "'Space Grotesk', sans-serif" }}>
                  ✅ Booked for {fmtBookedWhen(appointment.appointment_at)} — reminders scheduled automatically.
                </div>
                <button className="btn btn-danger" disabled={stopping} onClick={stopReminders} style={{ fontSize: 11, padding: "6px 12px" }}>
                  {stopping ? "Stopping…" : "Stop Reminders"}
                </button>
              </>
            ) : (
              <div style={{ fontSize: 11.5, color: "#5a6f8f", fontFamily: "'Space Grotesk', sans-serif" }}>
                {checked ? "Book using the Calendly widget above — reminders will be scheduled automatically once it's booked (usually within a few seconds)." : "Checking…"}
              </div>
            )}
            {error && <div style={{ fontSize: 11, color: "#dc3c3c", width: "100%" }}>{error}</div>}
          </div>
        </div>
      </div>
    </div>
  );
}

function LeadsTab({ token, onMessage, calendlyUrl }) {
  const [leads, setLeads] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showAdd, setShowAdd] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [form, setForm] = useState({ owner: "", phone: "", email: "", notes: "" });
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");
  const [parsed, setParsed] = useState(null);
  const [importResult, setImportResult] = useState(null);
  const [importing, setImporting] = useState(false);
  const [importTags, setImportTags] = useState([]); // tag names to stamp on every imported/updated row
  const [newTagName, setNewTagName] = useState("");
  const [importListType, setImportListType] = useState("import"); // contacts.lead_source for the whole file
  const [importErr, setImportErr] = useState("");
  const [parsedInfo, setParsedInfo] = useState(null); // {mapped, extras, noPhone} from the last file
  const [reengage, setReengage] = useState(null); // null = loading; clinic-wide "re-engage after care ends" switch
  useEffect(() => {
    fetch(`/portal-api/${token}/reengage-setting`).then((r) => (r.ok ? r.json() : null)).then((d) => d && setReengage(d.enabled)).catch(() => {});
    // eslint-disable-next-line
  }, [token]);
  const toggleReengage = async () => {
    const next = !reengage;
    setReengage(null); // locked while saving
    try {
      const r = await fetch(`/portal-api/${token}/reengage-setting`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: next }),
      });
      setReengage(r.ok ? next : !next);
    } catch { setReengage(!next); }
  };
  const [reviewSel, setReviewSel] = useState(() => new Set()); // parsed-row ids ticked in the review step
  const [bulkStageVal, setBulkStageVal] = useState("");
  const [bulkUntil, setBulkUntil] = useState("");
  const [bulkCond, setBulkCond] = useState("");
  const [selected, setSelected] = useState(() => new Set()); // lead ids ticked for bulk delete
  const [confirmBulk, setConfirmBulk] = useState(false);
  const [bulkDeleting, setBulkDeleting] = useState(false);
  const [bulkErr, setBulkErr] = useState("");

  // Tagging — mirrors the internal CRM's tag system (routers/tags.py +
  // routers/crm.py's per-contact tag endpoints), scoped to this client's
  // own leads via the portal_add_lead_tag/portal_remove_lead_tag endpoints.
  const [allTags, setAllTags] = useState([]);
  const [activeTag, setActiveTag] = useState("");
  const [activeStage, setActiveStage] = useState("");
  const [tagPickFor, setTagPickFor] = useState(null); // lead id currently showing the "add tag" picker
  const [selectedLead, setSelectedLead] = useState(null); // lead currently open in the contact card drawer

  const tagByName = (name) => allTags.find((t) => t.name === name) || { name, color: "#3a7bd5" };

  const loadTags = async () => {
    const r = await fetch(`/portal-api/${token}/tags`);
    if (r.ok) setAllTags(await r.json());
  };

  const load = async () => {
    setLoading(true);
    const qp = [];
    if (activeTag) qp.push(`tag=${encodeURIComponent(activeTag)}`);
    if (activeStage) qp.push(`stage=${encodeURIComponent(activeStage)}`);
    const r = await fetch(`/portal-api/${token}/leads${qp.length ? `?${qp.join("&")}` : ""}`);
    if (r.ok) setLeads(await r.json());
    setLoading(false);
  };

  useEffect(() => { loadTags(); /* eslint-disable-next-line */ }, [token]);
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [token, activeTag, activeStage]);

  const addTagToLead = async (leadId, tagName) => {
    if (!tagName.trim()) return;
    const r = await fetch(`/portal-api/${token}/leads/${leadId}/tags`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tag: tagName.trim() }),
    });
    if (r.ok) {
      const updated = await r.json();
      setLeads((prev) => prev.map((l) => (l.id === leadId ? updated : l)));
    } else {
      const d = await r.json().catch(() => ({}));
      window.alert(d.detail || "Couldn't change the stage. Refresh the page and try again.");
    }
    setTagPickFor(null);
  };

  const toggleSelected = (id) => setSelected((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const allSelected = leads.length > 0 && leads.every((l) => selected.has(l.id));
  const toggleAll = () => setSelected(allSelected ? new Set() : new Set(leads.map((l) => l.id)));

  const [askUntil, setAskUntil] = useState(null); // {leadId} or {bulk: true}
  const setLeadStage = async (leadId, stage, until) => {
    if (stage === "active" && !until) { setAskUntil({ leadId }); return; }
    setAskUntil(null);
    const r = await fetch(`/portal-api/${token}/leads/${leadId}/stage`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stage, until }),
    });
    if (r.ok) {
      const updated = await r.json();
      setLeads((prev) => prev.map((l) => (l.id === leadId ? updated : l)));
    }
  };

  const bulkSetStage = async (stage, until) => {
    if (!stage) return;
    if (stage === "active" && !until) { setAskUntil({ bulk: true }); return; }
    setAskUntil(null);
    setBulkErr("");
    const r = await fetch(`/portal-api/${token}/leads/bulk-stage`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: [...selected], stage, until }),
    });
    if (r.ok) { setSelected(new Set()); load(); }
    else { const d = await r.json().catch(() => ({})); setBulkErr(d.detail || "Update failed."); }
  };

  const [bulkNewTag, setBulkNewTag] = useState(null); // null = hidden, string = typing a new tag
  const bulkAddNewTag = async () => {
    const tag = await createTag(bulkNewTag || "");
    if (!tag) { setBulkErr("Couldn't create tag."); return; }
    setBulkNewTag(null);
    await bulkAddTag(tag.name);
  };
  const bulkAddTag = async (tag) => {
    if (tag === "__new__") { setBulkNewTag(""); return; }
    if (!tag) return;
    setBulkErr("");
    const r = await fetch(`/portal-api/${token}/leads/bulk-tag`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: [...selected], tag }),
    });
    if (r.ok) { setSelected(new Set()); load(); }
    else { const d = await r.json().catch(() => ({})); setBulkErr(d.detail || "Tagging failed."); }
  };

  // Two clicks (Delete N -> Yes, delete) instead of a browser confirm().
  const bulkDelete = async () => {
    setBulkDeleting(true);
    setBulkErr("");
    const ids = [...selected];
    const r = await fetch(`/portal-api/${token}/leads/bulk-delete`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids }),
    });
    if (r.ok) {
      const gone = new Set(ids);
      setLeads((prev) => prev.filter((l) => !gone.has(l.id)));
      setSelected(new Set());
    } else {
      const d = await r.json().catch(() => ({}));
      setBulkErr(d.detail || "Delete failed.");
    }
    setBulkDeleting(false);
    setConfirmBulk(false);
  };

  const removeTagFromLead = async (leadId, tagName) => {
    const r = await fetch(`/portal-api/${token}/leads/${leadId}/tags/${encodeURIComponent(tagName)}`, { method: "DELETE" });
    if (r.ok) {
      const updated = await r.json();
      setLeads((prev) => prev.map((l) => (l.id === leadId ? updated : l)));
    }
  };

  const addLead = async () => {
    if (!form.phone.trim()) { setErr("Phone is required."); return; }
    setSaving(true); setErr("");
    const r = await fetch(`/portal-api/${token}/leads`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(form),
    });
    if (r.ok) {
      setForm({ owner: "", phone: "", email: "", notes: "" });
      setShowAdd(false);
      load();
    } else {
      const d = await r.json().catch(() => ({}));
      setErr(d.detail || "Save failed.");
    }
    setSaving(false);
  };

  const handleFile = (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      const def = IMPORT_DEFAULT_STAGE[importListType] || "";
      const res = parseLeadCSV(ev.target.result);
      if (!res.hasPhone) { setParsed(null); setImportErr("We couldn't find a phone number column. Rename the column that has phone numbers to \"Phone\" and choose the file again."); return; }
      const withPhone = res.rows.filter((r) => r.phone);
      if (!withPhone.length) { setParsed(null); setImportErr("No rows with a phone number were found in that file."); return; }
      setParsed(withPhone.map((r, i) => ({ ...r, _id: i, stage: def, until: "" })));
      setParsedInfo({ mapped: res.mapped, extras: res.extras, noPhone: res.rows.length - withPhone.length });
      setImportResult(null); setImportErr(""); setReviewSel(new Set());
    };
    reader.readAsText(file);
  };

  // Changing the list type re-defaults the stage on rows nobody has edited yet.
  const changeListType = (next) => {
    const prev = IMPORT_DEFAULT_STAGE[importListType] || "", def = IMPORT_DEFAULT_STAGE[next] || "";
    setImportListType(next);
    setParsed((rows) => rows && rows.map((r) => (!r._edited && r.stage === prev ? { ...r, stage: def } : r)));
  };

  const patchRows = (ids, patch) => setParsed((rows) => rows.map((r) => (ids.has(r._id) ? { ...r, ...patch, ...("stage" in patch ? { _edited: true } : {}) } : r)));
  // Bulk edits hit the ticked rows, or every row when nothing is ticked.
  const bulkTargets = () => (reviewSel.size ? reviewSel : new Set(parsed.map((r) => r._id)));

  const doImport = async () => {
    if (!parsed?.length) return;
    const noName = parsed.filter((r) => !(r.owner || r.business || "").trim()).length;
    if (noName) { setImportErr(`${noName} ${noName > 1 ? "people need" : "person needs"} a name. Fill in the red boxes.`); return; }
    const missing = parsed.filter((r) => r.stage === "active" && !r.until).length;
    if (missing) { setImportErr(`${missing} active patient${missing > 1 ? "s need" : " needs"} an "in care until" date.`); return; }
    setImportErr("");
    setImporting(true);
    try {
    const r = await fetch(`/portal-api/${token}/leads/import`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        contacts: parsed.map(({ _id, _edited, last_visit, ...row }) => ({
          ...row,
          intake: { ...row.intake, ...(last_visit ? { last_visit } : {}) },
          source_detail: [row.condition, last_visit && `last visit ${last_visit}`].filter(Boolean).join(", "),
        })),
        tags: importTags,
        lead_source: importListType,
      }),
    });
    if (r.ok) { setImportResult(await r.json()); load(); }
    else { const d = await r.json().catch(() => ({})); setImportErr(d.detail || "Import failed. Try again."); }
    } catch { setImportErr("Connection problem. Check your internet and try again."); }
    setImporting(false);
  };

  const toggleImportTag = (name) => {
    setImportTags((prev) => (prev.includes(name) ? prev.filter((t) => t !== name) : [...prev, name]));
  };

  // Creates a tag in the shared catalog and returns it (or null on
  // failure) — used both by the always-visible "+ New Tag" control below
  // and by the import panel's tag picker.
  const createTag = async (name) => {
    const trimmed = name.trim();
    if (!trimmed) return null;
    const r = await fetch(`/portal-api/${token}/tags`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: trimmed }),
    });
    if (!r.ok) return null;
    const tag = await r.json();
    setAllTags((prev) => (prev.some((t) => t.name === tag.name) ? prev : [...prev, tag]));
    return tag;
  };

  const createAndSelectTag = async () => {
    const tag = await createTag(newTagName);
    if (tag) setImportTags((prev) => (prev.includes(tag.name) ? prev : [...prev, tag.name]));
    setNewTagName("");
  };

  const [showNewTag, setShowNewTag] = useState(false);
  const [headerNewTagName, setHeaderNewTagName] = useState("");
  const createHeaderTag = async () => {
    const tag = await createTag(headerNewTagName);
    if (tag) { setHeaderNewTagName(""); setShowNewTag(false); }
  };

  const withPhone = parsed || [];

  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 16, flexWrap: "wrap", gap: 10 }}>
        <SectionHeading>Leads ({leads.length})</SectionHeading>
        {askUntil && (
          <CareUntilModal count={askUntil.bulk ? selected.size : 1}
            onConfirm={(d) => (askUntil.bulk ? bulkSetStage("active", d) : setLeadStage(askUntil.leadId, "active", d))}
            onCancel={() => setAskUntil(null)} />
        )}
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <select
            className="dg-input"
            value={activeStage}
            onChange={(e) => setActiveStage(e.target.value)}
            style={{ fontSize: 11, padding: "6px 10px", width: 150 }}
          >
            <option value="">All stages</option>
            {CARE_STAGES.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
          </select>
          <select
            className="dg-input"
            value={activeTag}
            onChange={(e) => setActiveTag(e.target.value)}
            style={{ fontSize: 11, padding: "6px 10px", width: 150 }}
          >
            <option value="">All tags</option>
            {allTags.map((t) => <option key={t.id} value={t.name}>{t.name}</option>)}
          </select>
          {showNewTag ? (
            <>
              <input
                className="dg-input" autoFocus placeholder="New tag name…"
                value={headerNewTagName} onChange={(e) => setHeaderNewTagName(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") createHeaderTag(); if (e.key === "Escape") setShowNewTag(false); }}
                style={{ fontSize: 11, padding: "6px 10px", width: 140 }}
              />
              <button className="btn btn-primary" style={{ fontSize: 11 }} onClick={createHeaderTag} disabled={!headerNewTagName.trim()}>SAVE</button>
              <button className="btn btn-secondary" style={{ fontSize: 11 }} onClick={() => { setShowNewTag(false); setHeaderNewTagName(""); }}>CANCEL</button>
            </>
          ) : (
            <button className="btn btn-secondary" style={{ fontSize: 11 }} onClick={() => setShowNewTag(true)}>+ NEW TAG</button>
          )}
          <button className="btn btn-secondary" style={{ fontSize: 11 }} onClick={() => { setShowImport((s) => !s); setShowAdd(false); setParsed(null); setImportResult(null); setImportTags([]); setImportListType("import"); }}>
            {showImport ? "CANCEL" : "IMPORT CSV"}
          </button>
          <button className="btn btn-primary" style={{ fontSize: 11 }} onClick={() => { setShowAdd((s) => !s); setShowImport(false); }}>
            {showAdd ? "CANCEL" : "+ ADD LEAD"}
          </button>
        </div>
      </div>

      {showAdd && (
        <div className="glass-card" style={{ padding: "18px 20px", marginBottom: 20, display: "flex", flexDirection: "column", gap: 12 }}>
          <input className="dg-input" placeholder="Name" value={form.owner} onChange={(e) => setForm((f) => ({ ...f, owner: e.target.value }))} />
          <div style={{ display: "flex", gap: 10 }}>
            <input className="dg-input" placeholder="Phone *" value={form.phone} onChange={(e) => setForm((f) => ({ ...f, phone: e.target.value }))} style={{ flex: 1 }} />
            <input className="dg-input" placeholder="Email" value={form.email} onChange={(e) => setForm((f) => ({ ...f, email: e.target.value }))} style={{ flex: 1 }} />
          </div>
          <textarea className="dg-input" rows={2} placeholder="Notes" value={form.notes} onChange={(e) => setForm((f) => ({ ...f, notes: e.target.value }))} style={{ resize: "vertical" }} />
          {err && <div style={{ fontSize: 12, color: "#e05555" }}>{err}</div>}
          <div style={{ display: "flex", justifyContent: "flex-end" }}>
            <button className="btn btn-primary" onClick={addLead} disabled={saving} style={{ fontSize: 11 }}>{saving ? "SAVING…" : "SAVE LEAD"}</button>
          </div>
        </div>
      )}

      {showImport && (
        <div className="glass-card" style={{ padding: "18px 20px", marginBottom: 20, display: "flex", flexDirection: "column", gap: 14 }}>
          {!parsed && !importResult && (
            <>
              <div style={{ fontSize: 14, fontWeight: 600, color: "#f0f4ff" }}>Import your past patients and old leads</div>
              <ol style={{ margin: 0, paddingLeft: 22, fontSize: 12.5, color: "#8aaad0", lineHeight: 1.8, listStyle: "decimal outside" }}>
                <li>Export your list from your EMR, spreadsheet or phone as a <strong>.csv</strong> file. A <strong>name</strong> and a <strong>phone</strong> are required for each person. Everything else in your file (condition, last visit, how long, insurance, notes...) is picked up automatically and saved to each person.</li>
                <li>Pick the kind of list below and choose the file. The more you tell us about each person (their condition and history with your practice), the better we can tailor our marketing to them.</li>
                <li>Next you will see every person in a table. Set their <strong>stage</strong> (lead, active, inactive...) and <strong>condition</strong> for the whole list or a selection in one click, then import.</li>
              </ol>
              <div className="glass-card-sm" style={{ display: "flex", alignItems: "flex-start", gap: 12, padding: "12px 14px" }}>
                <button onClick={toggleReengage} disabled={reengage === null} aria-pressed={!!reengage} title="Re-engage patients after their care ends"
                  style={{ flexShrink: 0, width: 38, height: 22, borderRadius: 999, border: "none", cursor: "pointer", position: "relative", marginTop: 1,
                    background: reengage ? "#14c882" : "rgba(138,156,192,0.35)" }}>
                  <span style={{ position: "absolute", top: 2, left: reengage ? 18 : 2, width: 18, height: 18, borderRadius: "50%", background: "#fff", transition: "left .15s" }} />
                </button>
                <div style={{ fontSize: 12, color: "#8aaad0", lineHeight: 1.6 }}>
                  <strong style={{ color: "#f0f4ff" }}>Re-engage patients after their care ends: {reengage === null ? "…" : reengage ? "On" : "Off"}</strong><br />
                  When a current patient finishes care with you, we wait 60 days and then send a friendly check-in. Turn this off and patients who finish care with you will not get our check-in texts.
                </div>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <span style={{ fontSize: 12, color: "#8aaad0" }}>What kind of list is this?</span>
                <select className="dg-input" value={importListType} onChange={(e) => changeListType(e.target.value)} style={{ fontSize: 11, padding: "6px 10px", width: 240 }}>
                  <option value="past_patient">Past patients</option>
                  <option value="old_inquiry">Old inquiries that never booked</option>
                  <option value="import">Other contacts</option>
                </select>
              </div>
              <input type="file" accept=".csv,text/csv" onChange={handleFile} />
              {importErr && <div style={{ fontSize: 12, color: "#e05555" }}>{importErr}</div>}
            </>
          )}
          {parsed && !importResult && (() => {
            const stageLabel = (k) => (CARE_STAGES.find((x) => x.key === k) || {}).label;
            const allTicked = parsed.length > 0 && reviewSel.size === parsed.length;
            const target = reviewSel.size ? `${reviewSel.size} selected` : `all ${parsed.length}`;
            const ctl = { fontSize: 12, padding: "6px 10px", background: "#080c14" };
            return (
              <>
                <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                  <div style={{ fontSize: 14, fontWeight: 600, color: "#f0f4ff" }}>{parsed.length} people ready. Tell us about them.</div>
                  <select className="dg-input" value={importListType} onChange={(e) => changeListType(e.target.value)} style={{ ...ctl, width: 230 }}>
                    <option value="past_patient">Past patients</option>
                    <option value="old_inquiry">Old inquiries that never booked</option>
                    <option value="import">Other contacts</option>
                  </select>
                </div>
                {parsedInfo && (
                  <div style={{ fontSize: 12, color: "#8aaad0", lineHeight: 1.6 }}>
                    We found and filled in: <strong style={{ color: "#f0f4ff" }}>{parsedInfo.mapped.join(", ") || "phone numbers"}</strong>.
                    {parsedInfo.extras.length > 0 && <> Everything else in your file ({parsedInfo.extras.join(", ")}) is saved to each person's notes.</>}
                    {parsedInfo.noPhone > 0 && <> {parsedInfo.noPhone} row{parsedInfo.noPhone > 1 ? "s" : ""} without a phone number {parsedInfo.noPhone > 1 ? "were" : "was"} left out.</>}
                  </div>
                )}
                <div className="glass-card-sm" style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", padding: "10px 12px" }}>
                  <span style={{ fontSize: 11.5, color: "#8aaad0" }}>Set for {target}:</span>
                  <select className="dg-input" value={bulkStageVal} onChange={(e) => setBulkStageVal(e.target.value)} style={{ ...ctl, width: 160 }}>
                    <option value="">Stage…</option>
                    {CARE_STAGES.filter((x) => x.key !== "booked" && x.key !== "reactivated").map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
                    <option value="auto">Automatic</option>
                  </select>
                  {bulkStageVal === "active" && (
                    <input type="date" className="dg-input" value={bulkUntil} onChange={(e) => setBulkUntil(e.target.value)} title="Care runs until" min={new Date().toISOString().slice(0, 10)} style={{ ...ctl, width: 150 }} />
                  )}
                  <button className="btn btn-secondary" style={{ fontSize: 11 }} disabled={!bulkStageVal || (bulkStageVal === "active" && !bulkUntil)}
                    onClick={() => { patchRows(bulkTargets(), { stage: bulkStageVal === "auto" ? "" : bulkStageVal, until: bulkStageVal === "active" ? bulkUntil : "" }); setBulkStageVal(""); }}>Apply stage</button>
                  <span style={{ width: 1, height: 20, background: "rgba(58,123,213,0.25)", margin: "0 4px" }} />
                  <input className="dg-input" list="import-conditions" value={bulkCond} onChange={(e) => setBulkCond(e.target.value)} placeholder="Condition (e.g. Shoulder pain)" style={{ ...ctl, width: 210 }} />
                  <button className="btn btn-secondary" style={{ fontSize: 11 }} disabled={!bulkCond.trim()}
                    onClick={() => { patchRows(bulkTargets(), { condition: bulkCond.trim() }); setBulkCond(""); }}>Apply condition</button>
                  {reviewSel.size > 0 && <button className="btn btn-secondary" style={{ fontSize: 11 }} onClick={() => setReviewSel(new Set())}>Clear selection</button>}
                </div>
                <datalist id="import-conditions">{COMMON_CONDITIONS.map((c) => <option key={c} value={c} />)}</datalist>
                <div style={{ maxHeight: 380, overflow: "auto", border: "1px solid rgba(58,123,213,0.15)", borderRadius: 8 }}>
                  <table style={{ width: "100%", borderCollapse: "collapse" }}>
                    <thead>
                      <tr style={{ position: "sticky", top: 0, background: "#0d1630", zIndex: 1 }}>
                        <th style={{ width: 32, padding: "8px 0 8px 12px" }}>
                          <input type="checkbox" checked={allTicked} onChange={() => setReviewSel(allTicked ? new Set() : new Set(parsed.map((r) => r._id)))} title="Select all" />
                        </th>
                        {["Name *", "Phone", "Email", "Stage", "Condition", "Last visit"].map((h) => (
                          <th key={h} style={{ textAlign: "left", padding: "8px 10px", fontSize: 11, color: "#8aaad0", fontWeight: 600 }}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {parsed.map((r) => (
                        <tr key={r._id} style={{ borderTop: "1px solid rgba(58,123,213,0.08)" }}>
                          <td style={{ width: 32, padding: "6px 0 6px 12px" }}>
                            <input type="checkbox" checked={reviewSel.has(r._id)} onChange={() => setReviewSel((p) => { const n = new Set(p); n.has(r._id) ? n.delete(r._id) : n.add(r._id); return n; })} />
                          </td>
                          <td style={{ padding: "6px 10px" }}>
                            <input className="dg-input" value={r.owner || r.business || ""} onChange={(e) => patchRows(new Set([r._id]), { owner: e.target.value })} placeholder="Name required"
                              style={{ ...ctl, padding: "3px 6px", fontSize: 11, width: 150, borderColor: (r.owner || r.business) ? undefined : "#e05555" }} />
                          </td>
                          <td style={{ padding: "6px 10px", fontSize: 12, color: "#8a9cc0", whiteSpace: "nowrap" }}>{r.phone}</td>
                          <td style={{ padding: "6px 10px" }}>
                            <input className="dg-input" value={r.email || ""} onChange={(e) => patchRows(new Set([r._id]), { email: e.target.value })} placeholder="—" style={{ ...ctl, padding: "3px 6px", fontSize: 11, width: 170 }} />
                          </td>
                          <td style={{ padding: "6px 10px", whiteSpace: "nowrap" }}>
                            <select className="dg-input" value={r.stage} onChange={(e) => patchRows(new Set([r._id]), { stage: e.target.value, until: "" })} style={{ ...ctl, padding: "3px 6px", fontSize: 11, width: 130 }}>
                              <option value="">Automatic</option>
                              {CARE_STAGES.filter((x) => x.key !== "booked" && x.key !== "reactivated").map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
                            </select>
                            {r.stage === "active" && (
                              <input type="date" className="dg-input" value={r.until} onChange={(e) => patchRows(new Set([r._id]), { until: e.target.value })} title="Care runs until" min={new Date().toISOString().slice(0, 10)}
                                style={{ ...ctl, padding: "3px 6px", fontSize: 11, width: 130, marginLeft: 4, borderColor: r.until ? undefined : "#e05555" }} />
                            )}
                          </td>
                          <td style={{ padding: "6px 10px" }}>
                            <input className="dg-input" list="import-conditions" value={r.condition || ""} onChange={(e) => patchRows(new Set([r._id]), { condition: e.target.value })} placeholder="—" style={{ ...ctl, padding: "3px 6px", fontSize: 11, width: 150 }} />
                          </td>
                          <td style={{ padding: "6px 10px", fontSize: 11.5, color: "#8a9cc0", whiteSpace: "nowrap" }}>{r.last_visit || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div>
                  <div style={{ fontSize: 11.5, color: "#8aaad0", marginBottom: 6 }}>Extra tags for the whole list (optional):</div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
                    {allTags.map((t) => {
                      const on = importTags.includes(t.name);
                      return (
                        <span key={t.id} onClick={() => toggleImportTag(t.name)}
                          style={{ cursor: "pointer", display: "inline-flex", alignItems: "center", padding: "2px 8px", borderRadius: 999, fontSize: 10,
                            fontFamily: "'Space Grotesk', sans-serif", fontWeight: 600, color: t.color, background: on ? `${t.color}44` : `${t.color}15`, border: `1px solid ${t.color}${on ? "aa" : "40"}` }}>
                          {t.name}
                        </span>
                      );
                    })}
                    <input className="dg-input" placeholder="New tag name…" value={newTagName} onChange={(e) => setNewTagName(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter") createAndSelectTag(); }} style={{ fontSize: 10, padding: "3px 8px", width: 130 }} />
                    <button className="btn btn-secondary" style={{ fontSize: 10, padding: "3px 10px" }} onClick={createAndSelectTag} disabled={!newTagName.trim()}>Create</button>
                  </div>
                </div>
                {importErr && <div style={{ fontSize: 12, color: "#e05555" }}>{importErr}</div>}
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <button className="btn btn-primary" onClick={doImport} disabled={importing} style={{ fontSize: 12 }}>
                    {importing ? "Importing…" : `Import ${parsed.length} people`}
                  </button>
                  <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => { setParsed(null); setImportErr(""); }}>Choose a different file</button>
                </div>
              </>
            );
          })()}
          {importResult && (
            <div style={{ fontSize: 13, color: "#14c882" }}>
              Done: {importResult.inserted} added · {importResult.updated} already on your list (details added, stage left as is) · {importResult.skipped} skipped
              {importResult.skipped > 0 && <div style={{ color: "#8aaad0", fontSize: 12, marginTop: 4 }}>Skipped: {[importResult.skipped_no_phone && `${importResult.skipped_no_phone} no phone`, importResult.skipped_no_name && `${importResult.skipped_no_name} no name`, importResult.skipped_other_owner && `${importResult.skipped_other_owner} already belong to another account`].filter(Boolean).join(", ")}</div>}
              {importResult.stage_errors?.length > 0 && <div style={{ color: "#e05555", fontSize: 12, marginTop: 6 }}>Some stages or tags could not be set: {importResult.stage_errors.join("; ")}</div>}
            </div>
          )}
        </div>
      )}

      {selected.size > 0 && (
        <div className="glass-card-sm" style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8, padding: "10px 14px", marginBottom: 10 }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: "#f0f4ff", flex: 1, whiteSpace: "nowrap", minWidth: 110 }}>
            {selected.size} lead{selected.size > 1 ? "s" : ""} selected
            {bulkErr && <span style={{ color: "#f06060", marginLeft: 10, fontSize: 11 }}>{bulkErr}</span>}
          </span>
          {confirmBulk ? (
            <>
              <span style={{ fontSize: 11, color: "#f06060" }}>Delete {selected.size} permanently?</span>
              <button className="btn btn-secondary" style={{ fontSize: 11 }} onClick={() => setConfirmBulk(false)} disabled={bulkDeleting}>Cancel</button>
              <button className="btn" onClick={bulkDelete} disabled={bulkDeleting}
                style={{ fontSize: 11, background: "rgba(220,60,60,0.15)", border: "1px solid rgba(220,60,60,0.5)", color: "#f06060" }}>
                {bulkDeleting ? "Deleting…" : "Yes, delete"}
              </button>
            </>
          ) : (
            <>
              <select className="dg-input" value="" onChange={(e) => bulkSetStage(e.target.value)}
                style={{ fontSize: 12, padding: "6px 10px", background: "#080c14", width: 150, flex: "0 0 auto" }}>
                <option value="">Set stage…</option>
                <option value="auto">Automatic</option>
                {CARE_STAGES.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
              </select>
              <select className="dg-input" value="" onChange={(e) => bulkAddTag(e.target.value)}
                style={{ fontSize: 12, padding: "6px 10px", background: "#080c14", width: 150, flex: "0 0 auto" }}>
                <option value="">Add tag…</option>
                {allTags.map((t) => <option key={t.name} value={t.name}>{t.name}</option>)}
                <option value="__new__">+ New tag…</option>
              </select>
              {bulkNewTag !== null && (
                <>
                  <input className="dg-input" autoFocus value={bulkNewTag} placeholder="New tag name"
                    onChange={(e) => setBulkNewTag(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter") bulkAddNewTag(); if (e.key === "Escape") setBulkNewTag(null); }}
                    style={{ fontSize: 12, padding: "6px 10px", background: "#080c14", width: 150 }} />
                  <button className="btn" style={{ fontSize: 11 }} onClick={bulkAddNewTag} disabled={!bulkNewTag.trim()}>Create + add</button>
                </>
              )}
              <button className="btn btn-secondary" style={{ fontSize: 11 }} onClick={() => setSelected(new Set())}>Clear</button>
              <button className="btn" onClick={() => setConfirmBulk(true)}
                style={{ fontSize: 11, background: "transparent", border: "1px solid rgba(220,60,60,0.35)", color: "#f06060" }}>
                Delete {selected.size}
              </button>
            </>
          )}
        </div>
      )}

      <div className="glass-card" style={{ padding: 0, overflow: "hidden", overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid rgba(58,123,213,0.15)" }}>
              <th style={{ width: 32, padding: "10px 0 10px 14px" }}>
                <input type="checkbox" checked={allSelected} onChange={toggleAll} title="Select all" style={{ cursor: "pointer" }} />
              </th>
              {["Name", "Phone", "Email", "Stage", "Tags"].map((h) => (
                <th key={h} style={{ textAlign: "left", padding: "10px 14px", fontSize: 10, color: "#5a6f8f", fontFamily: "'Share Tech Mono', monospace", letterSpacing: "0.05em" }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {!loading && leads.length === 0 && (
              <tr><td colSpan={6} style={{ padding: 20, textAlign: "center", color: "#5a7aa0", fontSize: 12 }}>No leads yet.</td></tr>
            )}
            {leads.map((l) => (
              <tr
                key={l.id}
                onClick={() => setSelectedLead(l)}
                style={{ borderBottom: "1px solid rgba(58,123,213,0.08)", cursor: "pointer" }}
                onMouseEnter={(e) => { e.currentTarget.style.background = "rgba(58,123,213,0.04)"; }}
                onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
              >
                <td style={{ width: 32, padding: "10px 0 10px 14px" }} onClick={(e) => e.stopPropagation()}>
                  <input type="checkbox" checked={selected.has(l.id)} onChange={() => toggleSelected(l.id)} style={{ cursor: "pointer" }} />
                </td>
                <td style={{ padding: "10px 14px", fontSize: 12, color: "#f0f4ff" }}>{leadName(l) || "—"}</td>
                <td style={{ padding: "10px 14px", fontSize: 12, color: "#8a9cc0" }}>{l.phone || "—"}</td>
                <td style={{ padding: "10px 14px", fontSize: 12, color: "#8a9cc0" }}>{l.email || "—"}</td>
                <td style={{ padding: "10px 14px" }} onClick={(e) => e.stopPropagation()}>
                  <StageSelect lead={l} onChange={(v) => setLeadStage(l.id, v)} style={{ width: 150 }} />
                </td>
                <td style={{ padding: "10px 14px", fontSize: 12 }} onClick={(e) => e.stopPropagation()}>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 4, alignItems: "center" }}>
                    {(l.tags || []).map((tagName) => (
                      <TagChip key={tagName} tag={tagByName(tagName)} onRemove={() => removeTagFromLead(l.id, tagName)} />
                    ))}
                    {tagPickFor === l.id ? (
                      <select
                        autoFocus
                        className="dg-input"
                        style={{ fontSize: 10, padding: "2px 6px", width: 110 }}
                        onChange={(e) => addTagToLead(l.id, e.target.value)}
                        onBlur={() => setTagPickFor(null)}
                        defaultValue=""
                      >
                        <option value="" disabled>Pick tag…</option>
                        {allTags.filter((t) => !(l.tags || []).includes(t.name)).map((t) => (
                          <option key={t.id} value={t.name}>{t.name}</option>
                        ))}
                      </select>
                    ) : (
                      <span
                        onClick={() => setTagPickFor(l.id)}
                        style={{ cursor: "pointer", fontSize: 10, color: "#3a7bd5", fontFamily: "'Share Tech Mono', monospace" }}
                      >+ tag</span>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {selectedLead && (
        <LeadDrawer
          token={token}
          lead={selectedLead}
          allTags={allTags}
          calendlyUrl={calendlyUrl}
          onClose={() => setSelectedLead(null)}
          onUpdated={(updated) => {
            setSelectedLead(updated);
            setLeads((prev) => prev.map((l) => (l.id === updated.id ? updated : l)));
          }}
          onDeleted={(id) => {
            setSelectedLead(null);
            setSelected((prev) => { const next = new Set(prev); next.delete(id); return next; });
            setLeads((prev) => prev.filter((l) => l.id !== id));
          }}
          onMessage={() => { onMessage(selectedLead.id); setSelectedLead(null); }}
        />
      )}
    </div>
  );
}

// AI voice call in a lead's thread (GET /portal-api/{token}/inbox/{id} merges
// client_voice_calls in as channel "call"): who called, the result, length,
// the call summary and the recording.
const CALL_OUTCOME = {
  answered:       { label: "Answered", color: "#14c882" },
  booked:         { label: "Answered · booked a visit", color: "#14c882" },
  not_interested: { label: "Answered · not interested", color: "#f0b429" },
  voicemail:      { label: "Left a voicemail", color: "#8fb3e8" },
  no_answer:      { label: "No answer", color: "#8fb3e8" },
  in_progress:    { label: "Calling now…", color: "#6ab0ff" },
  unknown:        { label: "Call ended", color: "#8fb3e8" },
};

// Compact by default ("Call · 1m 12s · date/time") so calls don't crowd the
// texts; tap to open the details (Dylan, 2026-11-19).
function CallBubble({ m }) {
  const [open, setOpen] = useState(false);
  const c = m.call;
  const o = CALL_OUTCOME[c.outcome] || CALL_OUTCOME.unknown;
  const len = c.duration_s ? (c.duration_s >= 60 ? `${Math.floor(c.duration_s / 60)}m ${c.duration_s % 60}s` : `${c.duration_s}s`) : "0s";
  const label = { fontSize: 10.5, color: "#5a7aa0", marginBottom: 3 };
  return (
    <div style={{ display: "flex", justifyContent: "flex-end" }}>
      <div style={{
        maxWidth: open ? "78%" : "72%", minWidth: open ? 280 : 0, borderRadius: 12,
        background: "rgba(20,200,130,0.08)", border: "1px solid rgba(20,200,130,0.28)",
      }}>
        <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open}
          style={{ display: "flex", alignItems: "center", gap: 8, width: "100%", padding: "8px 12px", background: "none", border: "none", cursor: "pointer", color: "inherit", font: "inherit", textAlign: "left" }}>
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#14c882" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z" />
          </svg>
          <span style={{ fontSize: 12.5, fontWeight: 600, color: "#d0e8ff" }}>Call</span>
          <span style={{ fontSize: 12, color: "#a8c0e0" }}>{len}</span>
          <span style={{ fontSize: 10.5, color: "#5a7aa0" }}>{fmtMsgTime(m.sent_at)}</span>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#7a92b8" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"
            style={{ marginLeft: "auto", transform: open ? "rotate(180deg)" : "none", transition: "transform .15s" }}>
            <path d="m6 9 6 6 6-6" />
          </svg>
        </button>
        {open && (
          <div style={{ padding: "2px 12px 12px", borderTop: "1px solid rgba(20,200,130,0.18)", display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", gap: 18, flexWrap: "wrap", paddingTop: 8 }}>
              <div><div style={label}>Result</div><div style={{ fontSize: 12.5, fontWeight: 600, color: o.color }}>{o.label}</div></div>
              <div><div style={label}>Called by</div><div style={{ fontSize: 12.5, color: "#d0e8ff" }}>{c.agent}{c.test ? " (test)" : ""}</div></div>
            </div>
            {m.body && <div><div style={label}>Summary</div><div style={{ fontSize: 12.5, color: "#c8d6ee", lineHeight: 1.5, whiteSpace: "pre-wrap" }}>{m.body}</div></div>}
            {c.recording_url && (
              <div><div style={label}>Recording</div><audio controls preload="none" src={c.recording_url} style={{ width: "100%", height: 32 }} /></div>
            )}
            {c.transcript && (
              <div>
                <div style={label}>Transcript</div>
                <div style={{ maxHeight: 220, overflowY: "auto", fontSize: 12, color: "#c8d6ee", lineHeight: 1.55, whiteSpace: "pre-wrap", background: "rgba(0,0,0,0.18)", borderRadius: 8, padding: "8px 10px" }}>
                  {c.transcript}
                </div>
              </div>
            )}
            {!m.body && !c.recording_url && !c.transcript && (
              <div style={{ fontSize: 12, color: "#7a92b8" }}>No recording for this call (it wasn't answered).</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function fmtMsgTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

// ── AI follow-ups + lessons (Dylan, 2026-12-02) ─────────────────────────────
// Mirrors the OS inbox: the AI books a check-in when a lead says "text me in
// January" (or the team books one here), and texts them then unless they
// text first. Lessons are what the AI learned from replies the team typed
// itself; they're in use right away and can be edited or turned off.
// Backend: client_portal.py /follow-ups + /lessons.

function fmtClinicTime(iso, timeZone) {
  try {
    return new Date(iso).toLocaleString("en-US", { timeZone, weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  } catch { return new Date(iso).toLocaleString(); }
}
function clinicParts(iso, timeZone) {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return { date: `${p.year}-${p.month}-${p.day}`, time: `${p.hour}:${p.minute}` };
}
function tomorrowDate() {
  const d = new Date(Date.now() + 86400000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// Date + time (+ note) editor for one follow-up. `existing` = moving one.
function FollowUpForm({ token, contactId, existing, timezone, onDone, onCancel }) {
  const start = existing ? clinicParts(existing.due_at, timezone) : { date: tomorrowDate(), time: "10:00" };
  const [date, setDate] = useState(start.date);
  const [time, setTime] = useState(start.time);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const save = async () => {
    setBusy(true); setErr(null);
    const r = await fetch(`/portal-api/${token}/follow-ups`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ contact_id: contactId, date, time, note: note.trim(), keep_note: !!existing && !note.trim() }),
    });
    const d = await r.json().catch(() => ({}));
    setBusy(false);
    if (!r.ok) { setErr(d.detail || "Couldn't save that, try again."); return; }
    onDone();
  };
  return (
    <div style={{ padding: "10px 12px", borderRadius: 8, border: "1px solid rgba(224,160,48,0.35)", background: "rgba(224,160,48,0.05)" }}>
      <div style={{ fontSize: 12, color: "#f0c070", fontWeight: 600, marginBottom: 8 }}>
        {existing ? "Move the AI follow-up" : "AI follow-up: the AI texts them then, unless they text first"}
      </div>
      <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap", marginBottom: 6 }}>
        <input className="dg-input" type="date" value={date} onChange={(e) => setDate(e.target.value)} style={{ width: 150, fontSize: 12 }} />
        <input className="dg-input" type="time" value={time} onChange={(e) => setTime(e.target.value)} style={{ width: 110, fontSize: 12 }} />
        <span style={{ fontSize: 11, color: "#5a7aa0" }}>clinic time</span>
      </div>
      <textarea className="dg-input" rows={2} value={note} onChange={(e) => setNote(e.target.value)}
        placeholder={existing ? "Optional: update the note for the AI" : "Optional note for the AI (never sent). e.g. wants to come in after her Dec 17 doctor visit, offer the week of Jan 7"}
        style={{ width: "100%", boxSizing: "border-box", resize: "vertical", fontSize: 12 }} />
      <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
        <button className="btn btn-primary" onClick={save} disabled={busy || !date} style={{ fontSize: 11 }}>{busy ? "Saving..." : existing ? "Save" : "Schedule"}</button>
        <button className="btn btn-secondary" onClick={onCancel} disabled={busy} style={{ fontSize: 11 }}>Cancel</button>
      </div>
      {err && <div style={{ fontSize: 11.5, color: "#e05c5c", marginTop: 6 }}>{err}</div>}
    </div>
  );
}

// The follow-up strip at the top of a conversation.
function ThreadFollowUp({ token, contactId, followUp, timezone, onChanged }) {
  const [editing, setEditing] = useState(false);
  useEffect(() => { setEditing(false); }, [contactId]);
  const cancel = async () => {
    if (!window.confirm("Cancel this follow-up? The AI won't text them unless they reply.")) return;
    await fetch(`/portal-api/${token}/follow-ups/${contactId}`, { method: "DELETE" });
    onChanged();
  };
  if (editing) {
    return (
      <div style={{ padding: "10px 18px", borderBottom: "1px solid rgba(58,123,213,0.12)" }}>
        <FollowUpForm token={token} contactId={contactId} existing={followUp} timezone={timezone}
          onDone={() => { setEditing(false); onChanged(); }} onCancel={() => setEditing(false)} />
      </div>
    );
  }
  if (!followUp) {
    return (
      <div style={{ padding: "6px 18px", borderBottom: "1px solid rgba(58,123,213,0.08)" }}>
        <button className="btn btn-secondary" style={{ fontSize: 10.5 }} onClick={() => setEditing(true)}>+ AI follow-up</button>
      </div>
    );
  }
  return (
    <div style={{ padding: "10px 18px", borderBottom: "1px solid rgba(224,160,48,0.25)", background: "rgba(224,160,48,0.06)",
                  display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
      <div style={{ fontSize: 12, color: "#f0c070", lineHeight: 1.5, minWidth: 0 }}>
        AI follow-up <b>{fmtClinicTime(followUp.due_at, followUp.timezone || timezone)}</b>
        <span style={{ color: "#8a7a50" }}> · {followUp.set_by === "team" ? "set by your team" : "the AI set this when they asked"}</span>
        {followUp.note && <div style={{ color: "#c8b88a", marginTop: 2 }}>{followUp.note}</div>}
      </div>
      <div style={{ display: "flex", gap: 6 }}>
        <button className="btn btn-secondary" style={{ fontSize: 10.5 }} onClick={() => setEditing(true)}>Change</button>
        <button className="btn btn-secondary" style={{ fontSize: 10.5 }} onClick={cancel}>Cancel</button>
      </div>
    </div>
  );
}

// Every scheduled follow-up, soonest first.
function FollowUpsPanel({ token, onOpen, onChanged }) {
  const [data, setData] = useState(null);
  const [moving, setMoving] = useState(null);
  const load = async () => {
    const r = await fetch(`/portal-api/${token}/follow-ups`);
    if (r.ok) setData(await r.json());
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [token]);
  const changed = () => { load(); onChanged?.(); };
  const cancel = async (f) => {
    if (!window.confirm(`Cancel the follow-up with ${f.owner || f.phone}? The AI won't text them unless they reply.`)) return;
    await fetch(`/portal-api/${token}/follow-ups/${f.contact_id}`, { method: "DELETE" });
    changed();
  };
  const list = data?.follow_ups || [];
  return (
    <div className="glass-card" style={{ padding: "14px 18px", marginBottom: 16 }}>
      <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 14, fontWeight: 600, color: "#d0e8ff" }}>Scheduled follow-ups</div>
      <div style={{ fontSize: 12, color: "#7a92b8", marginTop: 2, marginBottom: 12 }}>
        Check-ins the AI will text, booked by the AI when a lead asked for later, or by your team. If they text first, the AI answers them instead.
      </div>
      {!data && <div style={{ fontSize: 12, color: "#5a7aa0" }}>Loading...</div>}
      {data && list.length === 0 && <div style={{ fontSize: 12, color: "#5a7aa0" }}>No follow-ups scheduled right now. Add one from any conversation with "+ AI follow-up".</div>}
      {list.map((f) => (
        <div key={f.contact_id} style={{ padding: "10px 0", borderTop: "1px solid rgba(58,123,213,0.08)" }}>
          {moving === f.contact_id ? (
            <FollowUpForm token={token} contactId={f.contact_id} existing={f} timezone={data.timezone}
              onDone={() => { setMoving(null); changed(); }} onCancel={() => setMoving(null)} />
          ) : (
            <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
              <div style={{ minWidth: 0, flex: "1 1 260px" }}>
                <div style={{ fontSize: 13, fontWeight: 600, color: "#f0f4ff" }}>{f.owner || f.phone}</div>
                <div style={{ fontSize: 12, color: "#f0c070", marginTop: 2 }}>
                  {fmtClinicTime(f.due_at, data.timezone)}
                  <span style={{ color: "#5a7aa0" }}> · {f.set_by === "team" ? "set by your team" : "set by the AI"}</span>
                </div>
                {f.note && <div style={{ fontSize: 12, color: "#8fa3c4", marginTop: 3 }}>{f.note}</div>}
                {f.last_inbound && <div style={{ fontSize: 11.5, color: "#5a7aa0", marginTop: 3 }}>They said: "{f.last_inbound.trim().slice(0, 160)}"</div>}
              </div>
              <div style={{ display: "flex", gap: 6 }}>
                <button className="btn btn-secondary" style={{ fontSize: 10.5 }} onClick={() => onOpen(f.contact_id)}>Open</button>
                <button className="btn btn-secondary" style={{ fontSize: 10.5 }} onClick={() => setMoving(f.contact_id)}>Change</button>
                <button className="btn btn-secondary" style={{ fontSize: 10.5 }} onClick={() => cancel(f)}>Cancel</button>
              </div>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

// What the AI learned from replies your team typed itself.
function LessonsPanel({ token }) {
  const [lessons, setLessons] = useState(null);
  const [editing, setEditing] = useState(null);
  const [text, setText] = useState("");
  const load = async () => {
    const r = await fetch(`/portal-api/${token}/lessons`);
    if (r.ok) setLessons(await r.json());
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [token]);
  const patch = async (id, body) => {
    await fetch(`/portal-api/${token}/lessons/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    load();
  };
  const remove = async (l) => {
    if (!window.confirm("Delete this lesson? The AI stops using it.")) return;
    await fetch(`/portal-api/${token}/lessons/${l.id}`, { method: "DELETE" });
    load();
  };
  return (
    <div className="glass-card" style={{ padding: "14px 18px", marginBottom: 16 }}>
      <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 14, fontWeight: 600, color: "#d0e8ff" }}>Lessons learned</div>
      <div style={{ fontSize: 12, color: "#7a92b8", marginTop: 2, marginBottom: 12 }}>
        When your team texts a lead yourselves, the AI learns how you handled it and does the same next time. Lessons are in use right away. Edit or turn off any that aren't right. Prices and promises are never turned into lessons.
      </div>
      {!lessons && <div style={{ fontSize: 12, color: "#5a7aa0" }}>Loading...</div>}
      {lessons && lessons.length === 0 && <div style={{ fontSize: 12, color: "#5a7aa0" }}>No lessons yet. They appear a few minutes after your team replies to a lead from this inbox.</div>}
      {(lessons || []).map((l) => {
        const on = l.status === "active";
        return (
          <div key={l.id} style={{ padding: "10px 0", borderTop: "1px solid rgba(58,123,213,0.08)", opacity: on ? 1 : 0.6 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <span style={{ fontSize: 12.5, fontWeight: 600, color: "#f0f4ff", flex: 1, minWidth: 0 }}>{l.situation || "Lesson"}</span>
              <span style={{ fontSize: 11, color: on ? "#14c882" : "#7a92b8" }}>{on ? "In use" : l.status === "pending" ? "Not in use yet" : "Turned off"}</span>
            </div>
            {editing === l.id ? (
              <div style={{ marginTop: 6 }}>
                <textarea className="dg-input" rows={3} value={text} onChange={(e) => setText(e.target.value)}
                  style={{ width: "100%", boxSizing: "border-box", resize: "vertical", fontSize: 12 }} />
                <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
                  <button className="btn btn-primary" style={{ fontSize: 10.5 }} disabled={!text.trim()}
                    onClick={async () => { await patch(l.id, { lesson: text.trim() }); setEditing(null); }}>Save</button>
                  <button className="btn btn-secondary" style={{ fontSize: 10.5 }} onClick={() => setEditing(null)}>Cancel</button>
                </div>
              </div>
            ) : (
              <div style={{ fontSize: 12.5, color: "#c8d6ee", marginTop: 4, lineHeight: 1.5 }}>{l.lesson}</div>
            )}
            {l.human_reply && editing !== l.id && (
              <div style={{ fontSize: 11.5, color: "#5a7aa0", marginTop: 4 }}>From your reply: "{l.human_reply.trim().slice(0, 200)}"</div>
            )}
            {editing !== l.id && (
              <div style={{ display: "flex", gap: 6, marginTop: 8 }}>
                <button className="btn btn-secondary" style={{ fontSize: 10.5 }} onClick={() => patch(l.id, { status: on ? "disabled" : "active" })}>
                  {on ? "Turn off" : "Turn on"}
                </button>
                <button className="btn btn-secondary" style={{ fontSize: 10.5 }} onClick={() => { setEditing(l.id); setText(l.lesson || ""); }}>Edit</button>
                <button className="btn btn-secondary" style={{ fontSize: 10.5 }} onClick={() => remove(l)}>Delete</button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function InboxThread({ token, contactId, onSent, onBack, onMarkedUnread }) {
  const [thread, setThread] = useState(null);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState("");
  const [notice, setNotice] = useState(null);
  const [sending, setSending] = useState(false);
  const bottomRef = useRef(null);
  const msgCount = thread?.messages?.length ?? 0;
  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [msgCount]);

  const load = async () => {
    setLoading(true);
    const r = await fetch(`/portal-api/${token}/inbox/${contactId}`);
    if (r.ok) {
      setThread(await r.json());
    }
    setLoading(false);
  };

  // Background refetch for new messages arriving mid-conversation (e.g. the
  // response AI's reply) without a full page reload. Skips setLoading so
  // it doesn't flash "LOADING..." over an already-open thread every tick,
  // and leaves the draft box alone — only the message list updates.
  const refreshSilently = async () => {
    const r = await fetch(`/portal-api/${token}/inbox/${contactId}`);
    if (r.ok) setThread(await r.json());
  };

  useEffect(() => { setNotice(null); setDraft(""); load(); /* eslint-disable-next-line */ }, [token, contactId]);

  useEffect(() => {
    const id = setInterval(refreshSilently, 6000);
    return () => clearInterval(id);
    /* eslint-disable-next-line */
  }, [token, contactId]);

  const send = async () => {
    if (!draft.trim()) return;
    setSending(true);
    // Backend now times out a hung Twilio call after 20s (see
    // client_portal.py's portal_send_message), but this client-side
    // AbortController is the actual fix for the reported "freeze" — the
    // fetch itself had no timeout at all before, so if the request somehow
    // never got a response (network drop, etc.) the SEND button would stay
    // disabled forever with no way out short of reloading the page.
    const controller = new AbortController();
    const abortTimer = setTimeout(() => controller.abort(), 25000);
    try {
      const r = await fetch(`/portal-api/${token}/inbox/${contactId}/send`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ channel: "sms", body: draft.trim() }),
        signal: controller.signal,
      });
      const data = await r.json().catch(() => ({}));
      if (r.ok && data.ok) {
        setNotice(null);
        setDraft("");
        await load();
        onSent?.();
      } else {
        setNotice(data.detail || "Couldn't send — try again.");
      }
    } catch (e) {
      setNotice(e.name === "AbortError" ? "Send timed out — try again." : "Couldn't send — try again.");
    } finally {
      clearTimeout(abortTimer);
      setSending(false);
    }
  };

  if (loading) return <div style={{ padding: 40, color: "#5a7aa0", fontFamily: "'Share Tech Mono', monospace", fontSize: 11 }}>LOADING...</div>;
  if (!thread) return null;

  const { contact, messages } = thread;

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div style={{ padding: "14px 20px", borderBottom: "0.5px solid #1a2540", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap", flexShrink: 0 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0 }}>
          {onBack && (
            <button onClick={onBack} style={{ background: "none", border: "none", color: "#3a7bd5", cursor: "pointer", fontFamily: "'Share Tech Mono', monospace", fontSize: 10, letterSpacing: "0.06em", padding: "4px 6px 4px 0", flexShrink: 0 }}>‹ BACK</button>
          )}
          <div style={{ minWidth: 0 }}>
            <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 14, fontWeight: 600, color: "#f0f4ff" }}>
              <LeadName id={contact.id}>{contact.owner || contact.business || "—"}</LeadName>
            </div>
            <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9, color: "#3a5a80", letterSpacing: "0.1em", marginTop: 2 }}>
              {[contact.phone || "NO PHONE NUMBER ON FILE", ...(contact.tags || [])].join(" · ")}
            </div>
          </div>
        </div>
        <button className="btn btn-ghost" style={{ fontSize: 10 }} title="Put this conversation back in your Unread list"
          onClick={async () => {
            const r = await fetch(`/portal-api/${token}/inbox/${contactId}/unread`, { method: "POST" });
            if (r.ok) onMarkedUnread?.();
          }}>
          MARK UNREAD
        </button>
      </div>

      {contact.phone && (
        <ThreadFollowUp token={token} contactId={contactId} followUp={thread.follow_up} timezone={thread.timezone}
          onChanged={() => { refreshSilently(); onSent?.(); }} />
      )}

      {thread.ai && ["escalated", "closed"].includes(thread.ai.status) && (
        <div style={{
          padding: "10px 18px", borderBottom: "1px solid rgba(240,160,40,0.25)", background: "rgba(240,160,40,0.08)",
          display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12,
        }}>
          <div style={{ fontSize: 12, color: "#f0c070", lineHeight: 1.5 }}>
            {thread.ai.status === "escalated"
              ? <>AI paused, this lead needs you{thread.ai.escalation_reason ? `: ${thread.ai.escalation_reason}` : "."}</>
              : <>AI closed this conversation. It reopens if they text again.</>}
          </div>
          <button
            className="btn btn-secondary"
            style={{ fontSize: 10, whiteSpace: "nowrap" }}
            onClick={async () => {
              const r = await fetch(`/portal-api/${token}/inbox/${contactId}/resume-ai`, { method: "POST" });
              if (r.ok) refreshSilently();
              else setNotice("Couldn't hand it back, try again.");
            }}
          >
            HAND BACK TO AI
          </button>
        </div>
      )}

      {/* minHeight: 0 is load-bearing here — a flex child defaults to
          min-height: auto, so without it this div grows to fit every
          message instead of respecting flex:1, pushing the parent past
          the glass-card's fixed 560px height and getting clipped by its
          overflow:hidden instead of actually scrolling. Reported live as
          "doesn't let me scroll" with the last message cut off. */}
      <div style={{ flex: 1, minHeight: 0, overflowY: "auto", padding: "16px 20px", display: "flex", flexDirection: "column", gap: 10 }}>
        {messages.length === 0 && (
          <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 10, color: "#1a2f52" }}>NO MESSAGES YET</div>
        )}
        {messages.map((m, i) => {
          const outbound = m.direction === "outbound";
          if (m.channel === "call" && m.call) return <CallBubble key={i} m={m} />;
          return (
            <div key={i} style={{ display: "flex", justifyContent: outbound ? "flex-end" : "flex-start" }}>
              <div style={{
                maxWidth: "min(420px, 82%)", padding: "9px 13px", borderRadius: outbound ? "8px 8px 2px 8px" : "8px 8px 8px 2px",
                background: outbound ? "#1f3d70" : "#0d1626", border: `0.5px solid ${outbound ? "#2857a0" : "#1a2540"}`,
              }}>
                <div style={{ fontSize: 13, color: outbound ? "#c8dcff" : "#8aaad0", lineHeight: 1.5, whiteSpace: "pre-wrap" }}>{m.body}</div>
                <div style={{ fontFamily: "'Share Tech Mono', monospace", fontSize: 9, color: outbound ? "#5a7faa" : "#4a6a8a", marginTop: 4, textAlign: outbound ? "right" : "left" }}>
                  {fmtMsgTime(m.sent_at)}
                </div>
              </div>
            </div>
          );
        })}
        <div ref={bottomRef} />
      </div>

      <div style={{ padding: "12px 20px", borderTop: "0.5px solid #1a2540", flexShrink: 0 }}>
        {notice && (
          <div style={{ fontSize: 11.5, color: "#f0a028", marginBottom: 10, lineHeight: 1.5 }}>{notice}</div>
        )}
        <div style={{ display: "flex", gap: 8 }}>
          <textarea
            className="dg-input" rows={2} placeholder="Type a reply… (Ctrl+Enter to send)"
            value={draft} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !sending) send(); }}
            style={{ flex: 1, resize: "none", fontSize: 13 }}
          />
          <button className="btn btn-primary" onClick={send} disabled={sending || !draft.trim()} style={{ alignSelf: "flex-end" }}>
            {sending ? "..." : "SEND"}
          </button>
        </div>
      </div>
    </div>
  );
}

// Phones can't fit the inbox's 300px list + thread side by side — the
// thread got squeezed to ~60px and clipped, so a client on mobile couldn't
// reach the reply box at all (reported live by a client replying from his
// phone). Below this width the inbox shows one pane at a time instead.
const INBOX_NARROW_PX = 760;
function useIsNarrow(maxPx) {
  const query = `(max-width: ${maxPx}px)`;
  const [narrow, setNarrow] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const mql = window.matchMedia(query);
    const onChange = () => setNarrow(mql.matches);
    onChange();
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  }, [query]);
  return narrow;
}

const INBOX_PAGE = 100;
const SEG_BTN = (active) => ({
  flex: 1, padding: "6px 0", borderRadius: 6, cursor: "pointer", whiteSpace: "nowrap",
  border: `1px solid ${active ? "rgba(58,123,213,0.6)" : "rgba(58,123,213,0.2)"}`,
  background: active ? "rgba(58,123,213,0.15)" : "transparent",
  color: active ? "#6ab0ff" : "#5a7aa0", fontSize: 11, fontWeight: 600,
});

function InboxTab({ token, initialContactId, onInitialContactConsumed }) {
  const narrow = useIsNarrow(INBOX_NARROW_PX);
  const paneHeight = narrow ? "calc(100dvh - 140px)" : 620;
  const [convos, setConvos] = useState([]);
  const [total, setTotal] = useState(0);
  const [unreadCount, setUnreadCount] = useState(0);
  const [needsYouCount, setNeedsYouCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState(null);
  const [sinceFilter, setSinceFilter] = useState("all");
  const [tagFilter, setTagFilter] = useState("");
  const [allTags, setAllTags] = useState([]);
  // Search runs on the server (name, phone, email and any message text, like
  // the OS inbox), debounced so each keystroke isn't a request.
  const [searchQuery, setSearchQuery] = useState("");
  const [searchQ, setSearchQ] = useState("");
  // "all" | "unread" | "read" — server-side, same as the OS inbox.
  const [readFilter, setReadFilter] = useState("all");
  // "all" | "needs_you" | "ai_active" | "booked"
  const [stateFilter, setStateFilter] = useState("all");
  const [pageSize, setPageSize] = useState(INBOX_PAGE);
  // "followups" | "lessons" | null: the panel open above the inbox.
  const [panel, setPanel] = useState(null);
  const [followUpCount, setFollowUpCount] = useState(null);
  const loadFollowUpCount = async () => {
    const r = await fetch(`/portal-api/${token}/follow-ups`);
    if (r.ok) setFollowUpCount(((await r.json()).follow_ups || []).length);
  };
  useEffect(() => { loadFollowUpCount(); /* eslint-disable-next-line */ }, [token]);

  // The clinic's text AI: on/off (response_ai_enabled). Clients have no draft/auto modes.
  const [ai, setAi] = useState(null);
  const [aiSaving, setAiSaving] = useState(false);
  const [aiError, setAiError] = useState("");
  useEffect(() => {
    fetch(`/portal-api/${token}/ai-agent`).then((r) => r.ok && r.json()).then((d) => d && setAi(d));
  }, [token]);
  const setAiEnabled = async (enabled) => {
    if (!ai || ai.enabled === enabled || aiSaving) return;
    if (!enabled && !window.confirm("Turn your AI off? It stops answering new texts. Leads who text will wait for you to reply.")) return;
    setAiSaving(true); setAiError("");
    const r = await fetch(`/portal-api/${token}/ai-agent`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled }) });
    const d = await r.json().catch(() => ({}));
    if (r.ok) setAi({ ...ai, enabled: d.enabled }); else setAiError(d.detail || "Couldn't change it");
    setAiSaving(false);
  };

  useEffect(() => {
    const id = setTimeout(() => setSearchQ(searchQuery.trim()), 300);
    return () => clearTimeout(id);
  }, [searchQuery]);
  useEffect(() => { setPageSize(INBOX_PAGE); }, [sinceFilter, tagFilter, readFilter, stateFilter, searchQ]);

  const fetchList = async () => {
    const params = new URLSearchParams({ since: sinceFilter, read: readFilter, state: stateFilter, limit: String(pageSize) });
    if (tagFilter) params.set("tag", tagFilter);
    if (searchQ) params.set("q", searchQ);
    const r = await fetch(`/portal-api/${token}/inbox?${params.toString()}`);
    if (r.ok) {
      const d = await r.json();
      setConvos(d.rows); setTotal(d.total); setUnreadCount(d.unread_count); setNeedsYouCount(d.needs_you_count);
    }
  };
  const load = async () => { setLoading(true); await fetchList(); setLoading(false); };

  useEffect(() => {
    fetch(`/portal-api/${token}/tags`).then((r) => r.ok && r.json()).then((d) => d && setAllTags(d));
    /* eslint-disable-next-line */
  }, [token]);
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [token, sinceFilter, tagFilter, readFilter, stateFilter, searchQ, pageSize]);

  // New texts (or the response AI's reply) surface without a reload; polls
  // pause while the tab is in the background and catch up on return.
  useEffect(() => {
    const tick = () => { if (!document.hidden) fetchList(); };
    const id = setInterval(tick, 10000);
    document.addEventListener("visibilitychange", tick);
    return () => { clearInterval(id); document.removeEventListener("visibilitychange", tick); };
    /* eslint-disable-next-line */
  }, [token, sinceFilter, tagFilter, readFilter, stateFilter, searchQ, pageSize]);

  // Jumped here from a lead's "Message" button — open that contact's thread
  // directly even with no prior messages, then clear the pending target.
  useEffect(() => {
    if (initialContactId) {
      setSelected(initialContactId);
      onInitialContactConsumed?.();
    }
    /* eslint-disable-next-line */
  }, [initialContactId]);

  const openConvo = (contactId) => {
    setSelected(contactId);
    setConvos((prev) => prev.map((c) => (c.contact_id === contactId ? { ...c, unread: false } : c)));
  };

  const markAllRead = async () => {
    await fetch(`/portal-api/${token}/inbox/read-all`, { method: "POST" });
    load();
  };

  const filtered = searchQ || readFilter !== "all" || stateFilter !== "all" || tagFilter || sinceFilter !== "all";
  const clearFilters = () => { setSearchQuery(""); setReadFilter("all"); setStateFilter("all"); setTagFilter(""); setSinceFilter("all"); };

  const MONO = { fontFamily: "'Share Tech Mono', monospace", letterSpacing: "0.06em" };
  const selectStyle = {
    ...MONO, fontSize: 9, background: "#0d1626", color: "#c4d0e8", border: "1px solid #1a2540",
    borderRadius: 6, padding: "5px 8px", cursor: "pointer", minWidth: 0, textOverflow: "ellipsis", flex: 1,
  };
  const badgeFor = (c) => c.needs_human ? { label: "NEEDS YOU", cls: "badge-amber" }
    : c.booked ? { label: "BOOKED", cls: "badge-green" }
    : c.ai_status === "ai_active" ? { label: "AI ACTIVE", cls: "badge-blue" } : null;
  const linkBtn = (color) => ({ ...MONO, fontSize: 9, padding: 0, border: "none", background: "transparent", cursor: "pointer", color, textAlign: "left", whiteSpace: "nowrap" });
  const modal = (title, sub, children) => (
    <div style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,0.65)", backdropFilter: "blur(6px)", zIndex: 1000, display: "flex", alignItems: "center", justifyContent: "center", padding: 16 }}
      onClick={() => setPanel(null)}>
      <div className="glass-card" style={{ width: "100%", maxWidth: 620, maxHeight: "85vh", padding: 0, overflow: "hidden", display: "flex", flexDirection: "column" }} onClick={(e) => e.stopPropagation()}>
        <div style={{ padding: "18px 22px 14px", borderBottom: "0.5px solid #1a2540", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <div>
            <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 15, fontWeight: 700, color: "#f0f4ff" }}>{title}</div>
            <div style={{ ...MONO, fontSize: 9, color: "#5a6f8f", marginTop: 3 }}>{sub}</div>
          </div>
          <button onClick={() => setPanel(null)} style={{ background: "transparent", border: "none", color: "#3a5a80", cursor: "pointer", fontSize: 18, lineHeight: 1, padding: "2px 6px" }}>×</button>
        </div>
        <div style={{ padding: "16px 22px", overflowY: "auto" }}>{children}</div>
      </div>
    </div>
  );

  return (
    <div>
      <SectionHeading>Inbox</SectionHeading>
      {panel === "followups" && modal("Scheduled Follow-Ups", "CHECK-INS YOUR AI WILL SEND · SOONEST FIRST",
        <FollowUpsPanel token={token} onChanged={loadFollowUpCount} onOpen={(id) => { openConvo(id); setPanel(null); }} />)}
      {panel === "lessons" && modal("What Your AI Learned From You", "FROM THREADS WHERE YOU REPLIED YOURSELF · LESSONS IN USE GO INTO EVERY REPLY",
        <LessonsPanel token={token} />)}
      <div className="glass-card" style={{ padding: 0, overflow: "hidden", display: "flex", height: paneHeight }}>
        {/* Sidebar — same stack as the OS inbox: title, AI bar, filters, list */}
        <aside style={{ width: narrow ? "100%" : 280, flexShrink: 0, borderRight: narrow ? "none" : "0.5px solid #1a2540", display: narrow && selected ? "none" : "flex", flexDirection: "column", minHeight: 0 }}>
          <div style={{ padding: "14px 16px", borderBottom: "0.5px solid #1a2540", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 14, fontWeight: 600, color: "#f0f4ff" }}>Inbox</div>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              {unreadCount > 0 && <button onClick={markAllRead} style={linkBtn("#3a7bd5")}>MARK ALL READ</button>}
              <div style={{ ...MONO, fontSize: 9, color: "#3a5a80" }}>{total} THREADS</div>
            </div>
          </div>

          {ai && (
            <div style={{ padding: "8px 16px", borderBottom: "0.5px solid #1a2540", display: "flex", flexDirection: "column", gap: 6 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span title={ai.has_number ? "Your AI answers new texts" : "Your texting number isn't connected yet"}
                  style={{ ...MONO, fontSize: 9, color: "#8fa3c4", display: "flex", alignItems: "center", gap: 6, whiteSpace: "nowrap" }}>
                  <span style={{ width: 6, height: 6, borderRadius: 3, flexShrink: 0, background: ai.enabled ? "#14c882" : "#5a6f8f" }} />
                  AI AGENT{ai.has_number ? "" : " · NO NUMBER YET"}
                </span>
                <div style={{ flex: 1 }} />
                <div style={{ display: "flex", border: "1px solid rgba(58,123,213,0.2)", borderRadius: 6, overflow: "hidden", flexShrink: 0 }}>
                  {[["off", false, "#5a6f8f"], ["on", true, "#14c882"]].map(([k, val, col]) => (
                    <button key={k} onClick={() => setAiEnabled(val)} disabled={aiSaving}
                      style={{ ...MONO, fontSize: 9, padding: "3px 9px", cursor: "pointer", border: "none", whiteSpace: "nowrap",
                        background: ai.enabled === val ? `${col}26` : "transparent", color: ai.enabled === val ? col : "#5a6f8f" }}>
                      {k.toUpperCase()}
                    </button>
                  ))}
                </div>
              </div>
              {aiError && <div style={{ ...MONO, fontSize: 9, color: "#dc3c3c" }}>{aiError.toUpperCase()}</div>}
              <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
                {followUpCount > 0 && <button onClick={() => setPanel("followups")} title="Check-ins your AI will send" style={linkBtn("#e0a030")}>{followUpCount} FOLLOW-UP{followUpCount === 1 ? "" : "S"} →</button>}
                <button onClick={() => setPanel("lessons")} title="What your AI learned from your own replies" style={linkBtn("#14c882")}>LESSONS LEARNED →</button>
              </div>
            </div>
          )}

          <div style={{ padding: "10px 16px", borderBottom: "0.5px solid #1a2540", display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ position: "relative" }}>
              <input className="dg-input" value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Escape") setSearchQuery(""); }}
                placeholder="Search name, phone, message text..."
                style={{ width: "100%", boxSizing: "border-box", fontSize: 12, padding: "7px 28px 7px 10px" }} />
              {searchQuery && (
                <button onClick={() => setSearchQuery("")} title="Clear search"
                  style={{ position: "absolute", right: 6, top: "50%", transform: "translateY(-50%)", background: "transparent", border: "none", color: "#5a6f8f", cursor: "pointer", fontSize: 14, lineHeight: 1, padding: "2px 4px" }}>×</button>
              )}
            </div>
            <div style={{ display: "flex", gap: 6 }}>
              {[["all", "ALL"], ["unread", `UNREAD${unreadCount ? ` (${unreadCount})` : ""}`], ["read", "READ"]].map(([v, label]) => (
                <button key={v} onClick={() => setReadFilter(v)}
                  style={{ flex: 1, padding: "5px 0", borderRadius: 6, cursor: "pointer", ...MONO, fontSize: 9,
                    border: `1px solid ${readFilter === v ? "rgba(58,123,213,0.6)" : "rgba(58,123,213,0.2)"}`,
                    background: readFilter === v ? "rgba(58,123,213,0.15)" : "transparent",
                    color: readFilter === v ? "#3a7bd5" : "#5a6f8f" }}>{label}</button>
              ))}
            </div>
            <div style={{ display: "flex", gap: 6 }}>
              <select value={stateFilter} onChange={(e) => setStateFilter(e.target.value)} style={selectStyle}>
                <option value="all">ALL STATUSES</option>
                <option value="needs_you">{`NEEDS YOU${needsYouCount ? ` (${needsYouCount})` : ""}`}</option>
                <option value="ai_active">AI ACTIVE</option>
                <option value="booked">BOOKED</option>
              </select>
              <select value={sinceFilter} onChange={(e) => setSinceFilter(e.target.value)} style={selectStyle}>
                <option value="all">ALL TIME</option>
                <option value="today">TODAY</option>
                <option value="week">LAST 7 DAYS</option>
                <option value="month">LAST 30 DAYS</option>
              </select>
            </div>
            {allTags.length > 0 && (
              <select value={tagFilter} onChange={(e) => setTagFilter(e.target.value)} style={{ ...selectStyle, flex: "none", width: "100%" }}>
                <option value="">ALL TAGS</option>
                {allTags.map((t) => <option key={t.id} value={t.name}>{t.name}</option>)}
              </select>
            )}
          </div>

          <div style={{ flex: 1, minHeight: 0, overflowY: "auto" }}>
            {loading && <div style={{ padding: 16, ...MONO, fontSize: 10, color: "#1a2f52" }}>LOADING...</div>}
            {!loading && convos.length === 0 && (
              <div style={{ padding: 16, ...MONO, fontSize: 10, color: "#3a5a80", lineHeight: 1.7 }}>
                {filtered
                  ? <>NO MATCHING CONVERSATIONS <button onClick={clearFilters} style={linkBtn("#3a7bd5")}>· CLEAR FILTERS</button></>
                  : "NO CONVERSATIONS YET. THIS FILLS IN ONCE YOUR TEXTING NUMBER IS CONNECTED."}
              </div>
            )}
            {convos.map((c) => {
              const isSel = selected === c.contact_id;
              const isUnread = c.unread && !isSel;
              const badge = badgeFor(c);
              return (
                <button key={c.contact_id} onClick={() => openConvo(c.contact_id)}
                  style={{
                    width: "100%", textAlign: "left", padding: "12px 16px", cursor: "pointer", display: "block",
                    background: isSel ? "#0d1626" : (isUnread ? "rgba(58,123,213,0.06)" : "transparent"),
                    borderTop: "none", borderRight: "none", borderBottom: "0.5px solid #1a2540",
                    borderLeft: isSel ? "2px solid #3a7bd5" : (isUnread ? "2px solid rgba(58,123,213,0.5)" : "2px solid transparent"),
                    transition: "all 0.1s",
                  }}
                  onMouseEnter={(e) => { if (!isSel) e.currentTarget.style.background = "#0a1020"; }}
                  onMouseLeave={(e) => { if (!isSel) e.currentTarget.style.background = isUnread ? "rgba(58,123,213,0.06)" : "transparent"; }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 3 }}>
                    <span style={{ display: "flex", alignItems: "center", gap: 6, overflow: "hidden", flex: 1 }}>
                      {isUnread && <span title="Unread message" style={{ width: 7, height: 7, borderRadius: "50%", flexShrink: 0, background: "#3a7bd5", boxShadow: "0 0 6px 1px rgba(58,123,213,0.7)" }} />}
                      <span style={{ fontSize: 13, fontWeight: isUnread ? 700 : 500, color: isUnread ? "#f0f4ff" : "#c4d0e8", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {c.owner || c.business || c.phone || c.email}
                      </span>
                    </span>
                    {badge && <span className={`badge ${badge.cls}`} style={{ marginLeft: 6, flexShrink: 0 }}>{badge.label}</span>}
                  </div>
                  <div style={{ ...MONO, fontSize: 9, color: "#2a4a7a" }}>{c.phone || c.email}</div>
                  {c.last_message && (
                    <div style={{ fontSize: 11, color: isUnread ? "#8aaad0" : "#3a4f6f", fontWeight: isUnread ? 600 : 400, marginTop: 4, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {c.last_message}
                    </div>
                  )}
                </button>
              );
            })}
            {convos.length < total && (
              <button onClick={() => setPageSize((n) => n + INBOX_PAGE)} style={{ width: "100%", padding: "12px 16px", cursor: "pointer", background: "transparent", border: "none", color: "#3a7bd5", ...MONO, fontSize: 9 }}>
                LOAD MORE ({total - convos.length} OLDER)
              </button>
            )}
          </div>
        </aside>

        {/* Thread — fills the rest, same as the OS inbox */}
        <div style={{ flex: 1, minWidth: 0, height: paneHeight, overflow: "hidden", display: narrow && !selected ? "none" : "block" }}>
          {selected ? (
            <InboxThread token={token} contactId={selected}
              onSent={() => { fetchList(); loadFollowUpCount(); }}
              onMarkedUnread={() => { setSelected(null); fetchList(); }}
              onBack={narrow ? () => setSelected(null) : null} />
          ) : (
            <div style={{ height: "100%", display: "flex", alignItems: "center", justifyContent: "center", ...MONO, fontSize: 10, color: "#1a2f52", letterSpacing: "0.2em" }}>
              SELECT A CONVERSATION
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// "3:42 PM" today, "Mon" within a week, else "Nov 4" — the list's compact stamp.
function fmtListTime(ts) {
  if (!ts) return "";
  const d = new Date(ts), diff = Date.now() - d;
  if (diff < 86400000 && d.getDate() === new Date().getDate()) return d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  if (diff < 6 * 86400000) return d.toLocaleDateString("en-US", { weekday: "short" });
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

// Portal shell (revamp 2026-11-16): DigiGrowth's own navy + blue, with a few
// accent colors for contrast (teal #14c882, violet #8b6cf0, amber #f0a028):
// per-section dots in the sidebar, different-colored stat icons, a gradient
// underline on page titles and a glowing sidebar edge. Scoped under
// .dg-portal so the internal OS, which shares these class names, is untouched.
const PORTAL_CSS = `
  .dg-portal { --pt-line: rgba(58,123,213,0.14); --pt-blue: #3a7bd5; --pt-sky: #6ab0ff; --pt-teal: #14c882;
    --pt-violet: #8b6cf0; --pt-amber: #f0a028; }
  .dg-portal .glass-card, .dg-portal .glass-card-sm {
    border: 1px solid rgba(58,123,213,0.12);
    box-shadow: 0 20px 40px rgba(0,0,0,0.45), inset 0 1px 0 rgba(106,176,255,0.08);
    transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease;
  }
  .dg-portal .glass-card:hover, .dg-portal .glass-card-sm:hover { border-color: rgba(106,176,255,0.24); }
  .dg-portal .stat-card { padding: 20px 22px; border: 1px solid rgba(58,123,213,0.12);
    transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease; }
  .dg-portal .stat-card:hover { transform: translateY(-3px); border-color: rgba(106,176,255,0.28);
    box-shadow: 0 16px 34px rgba(0,0,0,0.45), 0 0 0 1px rgba(106,176,255,0.06); }
  .dg-portal .stat-card-value { font-size: 30px; }
  .dg-portal .stat-card-label { font-size: 13px; }
  .dg-portal .stat-card-delta { font-size: 12px; }
  .dg-portal .stat-card-icon { width: 52px; height: 52px; border-radius: 14px; }
  .dg-portal .stat-card-icon svg { width: 23px; height: 23px; }
  .dg-portal .stat-card-icon svg [stroke] { stroke: #ffffff; }
  /* A different accent per stat card in a row: blue, teal, violet, amber. */
  .dg-portal .stat-card:nth-child(4n+2) .stat-card-icon { background: linear-gradient(135deg, #0c7a55, #14c882); box-shadow: 0 6px 18px -4px rgba(20,200,130,0.5); }
  .dg-portal .stat-card:nth-child(4n+3) .stat-card-icon { background: linear-gradient(135deg, #5a3fc0, #8b6cf0); box-shadow: 0 6px 18px -4px rgba(139,108,240,0.5); }
  .dg-portal .stat-card:nth-child(4n+4) .stat-card-icon { background: linear-gradient(135deg, #b86b0a, #f0a028); box-shadow: 0 6px 18px -4px rgba(240,160,40,0.45); }
  .dg-portal .btn { transition: transform 0.12s ease, box-shadow 0.15s ease, background 0.15s ease, color 0.15s ease; }
  .dg-portal .btn-primary:hover:not(:disabled), .dg-portal .btn-secondary:hover:not(:disabled) { transform: translateY(-1px); }
  .dg-portal .btn-secondary { color: #8ab4ea; }
  .dg-portal .dg-input { color: #c8d8f0; }
  .dg-portal .dg-input:focus { box-shadow: 0 0 0 3px rgba(58,123,213,0.15); }

  .pt-shell { display: grid; grid-template-columns: 252px minmax(0, 1fr); min-height: 100vh; }
  .pt-side { position: sticky; top: 0; height: 100vh; overflow-y: auto; padding: 22px 14px; box-sizing: border-box;
    background: linear-gradient(180deg, rgba(10,18,48,0.92) 0%, rgba(7,12,32,0.96) 100%);
    display: flex; flex-direction: column; gap: 18px; }
  .pt-side::after { content: ""; position: fixed; top: 0; bottom: 0; left: 251px; width: 1px; pointer-events: none;
    background: linear-gradient(180deg, rgba(106,176,255,0.0), rgba(106,176,255,0.55) 25%, rgba(20,200,130,0.45) 60%, rgba(139,108,240,0.35) 85%, rgba(139,108,240,0)); }
  .pt-topbar { display: none; }
  .pt-main { padding: 34px 40px 60px; max-width: 1240px; width: 100%; margin: 0 auto; box-sizing: border-box; }
  .pt-nav-btn { position: relative; display: flex; align-items: center; gap: 11px; width: 100%; padding: 9px 12px;
    border-radius: 10px; border: 1px solid transparent; background: none; cursor: pointer; text-align: left; color: #7f9cc4;
    font-family: 'Space Grotesk', sans-serif; font-size: 13.5px; font-weight: 500; transition: background 0.15s, color 0.15s; }
  .pt-nav-btn:hover { background: rgba(58,123,213,0.08); color: #d0e8ff; }
  .pt-nav-btn.on { color: #f0f4ff; border-color: rgba(58,123,213,0.3);
    background: linear-gradient(135deg, rgba(40,87,160,0.45), rgba(58,123,213,0.18));
    box-shadow: 0 6px 18px -8px rgba(58,123,213,0.7); }
  .pt-nav-btn.on::before { content: ""; position: absolute; left: -14px; top: 8px; bottom: 8px; width: 3px;
    border-radius: 0 3px 3px 0; background: var(--pt-accent, var(--pt-sky)); box-shadow: 0 0 10px var(--pt-accent, var(--pt-sky)); }
  .pt-nav-btn.on svg { color: var(--pt-accent, var(--pt-sky)); }
  .pt-group { display: flex; align-items: center; gap: 7px; font-family: 'Space Grotesk', sans-serif; font-size: 10.5px;
    font-weight: 600; letter-spacing: 0.12em; text-transform: uppercase; color: #4f6a92; padding: 0 12px; margin-bottom: 6px; }
  .pt-group::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--pt-accent, var(--pt-sky));
    box-shadow: 0 0 6px var(--pt-accent, var(--pt-sky)); }
  .pt-badge { margin-left: auto; min-width: 20px; height: 20px; padding: 0 6px; border-radius: 999px; display: grid;
    place-items: center; font-size: 11px; font-weight: 700; color: #241500; background: var(--pt-amber); }
  .pt-title-bar { width: 56px; height: 3px; border-radius: 3px; margin-top: 10px;
    background: linear-gradient(90deg, #3a7bd5, #14c882 60%, #8b6cf0); }
  @keyframes ptFade { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
  .pt-fade { animation: ptFade 0.28s ease; }
  @keyframes ptPulse { 0%, 100% { opacity: 0.5; } 50% { opacity: 1; } }

  @media (max-width: 900px) {
    .pt-shell { grid-template-columns: minmax(0, 1fr); }
    .pt-side { position: fixed; z-index: 50; left: 0; top: 0; width: 280px; transform: translateX(-100%);
      transition: transform 0.25s ease; background: #0a1230; box-shadow: 20px 0 60px rgba(0,0,0,0.6); }
    .pt-side::after { display: none; }
    .pt-side.open { transform: none; }
    .pt-topbar { display: flex; position: sticky; top: 0; z-index: 40; align-items: center; gap: 12px; padding: 12px 16px;
      background: rgba(9,15,38,0.9); backdrop-filter: blur(14px); border-bottom: 1px solid var(--pt-line); }
    .pt-main { padding: 20px 16px 48px; }
  }
`;

// One accent per sidebar section: dots, active bar and active icon.
const GROUP_ACCENTS = { "Overview": "#6ab0ff", "Patients": "#14c882", "Your marketing": "#8b6cf0", "Getting started": "#f0a028" };

// Co-branded lockup: "DigiGrowth × <clinic name>".
function PortalBrand({ client }) {
  return (
    <div style={{ display: "grid", gap: 6, padding: "0 12px" }}>
      {/* justifySelf keeps the wordmark at its natural width instead of
          stretching it to the full sidebar width (which distorts it). */}
      <img src={logoWordmark} alt="DigiGrowth" style={{ height: 40, width: "auto", justifySelf: "start", display: "block" }} />
      {client?.name && (
        <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
          <span style={{ fontSize: 28, fontWeight: 400, lineHeight: 1, color: "#6ab0ff", flexShrink: 0,
            textShadow: "0 0 10px rgba(106,176,255,0.6)" }}>×</span>
          <span style={{ display: "grid", gap: 5, minWidth: 0 }}>
            <span style={{ fontSize: 15, fontWeight: 700, color: "#f0f4ff", lineHeight: 1.3, overflowWrap: "anywhere" }}>{client.name}</span>
            {/* Blue underline in the nav's own blues (active pill #3a7bd5 → accent #6ab0ff). */}
            <span style={{ display: "block", height: 1, borderRadius: 1,
              background: "linear-gradient(90deg, #3a7bd5, #6ab0ff)", boxShadow: "0 0 6px rgba(106,176,255,0.5)" }} />
          </span>
        </div>
      )}
    </div>
  );
}

// New-client intake (2026-11-17, backend client_services.py): shown in place
// of the whole portal until answered. The services they check decide which
// Setup Steps, Launch Progress items and questionnaire sections they see
// (and which Marketing Setup steps Dylan sees in the OS).
function IntakeOption({ on, multi, onClick, children, hint }) {
  return (
    <button type="button" onClick={onClick} style={{
      display: "flex", alignItems: "flex-start", gap: 12, width: "100%", textAlign: "left", padding: "12px 14px",
      borderRadius: 12, cursor: "pointer", fontFamily: "inherit",
      border: on ? "1px solid rgba(58,123,213,0.7)" : "1px solid rgba(58,123,213,0.18)",
      background: on ? "linear-gradient(135deg, rgba(40,87,160,0.4), rgba(58,123,213,0.12))" : "rgba(255,255,255,0.02)",
    }}>
      <span style={{
        flexShrink: 0, width: 20, height: 20, marginTop: 1, borderRadius: multi ? 6 : "50%",
        border: on ? "1px solid #6ab0ff" : "1px solid rgba(106,176,255,0.35)", background: on ? "#3a7bd5" : "transparent",
        color: "#fff", fontSize: 12, fontWeight: 700, display: "grid", placeItems: "center",
      }}>{on ? "✓" : ""}</span>
      <span style={{ minWidth: 0 }}>
        <span style={{ display: "block", fontSize: 14, fontWeight: 600, color: on ? "#f0f4ff" : "#c8daf2" }}>{children}</span>
        {hint && <span style={{ display: "block", fontSize: 12.5, color: "#7f9cc4", marginTop: 2, lineHeight: 1.45 }}>{hint}</span>}
      </span>
    </button>
  );
}

function IntakeGate({ token, onDone }) {
  const [form, setForm] = useState(null);
  const [services, setServices] = useState([]);
  const [answers, setAnswers] = useState({});
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    fetch(`/portal-api/${token}/intake`)
      .then((r) => r.json())
      .then((d) => { setForm(d); setServices(d.selected || []); setAnswers(d.answers || {}); })
      .catch(() => setErr("Couldn't load the questions. Refresh to try again."));
  }, [token]);

  if (!form) {
    return <div style={{ padding: 60, textAlign: "center", color: "#7f9cc4", fontSize: 13 }}>{err || "Loading..."}</div>;
  }

  const applies = (q) => !q.services || q.services.some((s) => services.includes(s));
  const visible = form.questions.filter((q) => applies(q) && (!q.show_if || answers[q.show_if[0]] === q.show_if[1]));
  const toggleService = (id) => setServices((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  const setAns = (k, v) => setAnswers((p) => ({ ...p, [k]: v }));
  const toggleMulti = (k, opt) => {
    const cur = answers[k] || [];
    setAns(k, cur.includes(opt) ? cur.filter((x) => x !== opt) : [...cur, opt]);
  };

  const submit = async () => {
    setErr("");
    if (!services.length) { setErr("Check at least one service we're providing for you."); return; }
    const missing = visible.find((q) => !q.optional && !q.show_if
      && !(Array.isArray(answers[q.key]) ? answers[q.key].length : String(answers[q.key] || "").trim()));
    if (missing) { setErr(`Please answer: ${missing.label}`); return; }
    setSaving(true);
    const r = await fetch(`/portal-api/${token}/intake`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ services, answers }),
    });
    const d = await r.json().catch(() => ({}));
    setSaving(false);
    if (!r.ok) { setErr(d.detail || "Something went wrong. Please try again."); return; }
    onDone();
  };

  const first = (form.contact_name || "").split(" ")[0];
  const card = { padding: "22px 22px 24px", borderRadius: 18, border: "1px solid rgba(58,123,213,0.2)",
    background: "linear-gradient(160deg, rgba(20,32,72,0.75), rgba(10,18,48,0.75))", backdropFilter: "blur(14px)" };
  const qLabel = { fontSize: 15, fontWeight: 600, color: "#e8f0ff", marginBottom: 12, lineHeight: 1.4 };

  return (
    <div style={{ maxWidth: 680, margin: "0 auto", padding: "40px 16px 64px" }}>
      <img src={logoWordmark} alt="DigiGrowth" style={{ height: 24, display: "block", marginBottom: 28 }} />
      <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700, letterSpacing: "-0.02em", color: "#f0f4ff", lineHeight: 1.2 }}>
        Welcome{first ? `, ${first}` : ""}! Let's set up your portal.
      </h1>
      <p style={{ margin: "10px 0 0", fontSize: 15, color: "#8aaad0", lineHeight: 1.55 }}>
        A few quick questions so your portal only shows the steps that matter for {form.name}. Takes about a minute.
      </p>
      <div className="pt-title-bar" style={{ marginBottom: 26 }} />

      <div style={{ display: "grid", gap: 18 }}>
        <div style={card}>
          <div style={qLabel}>What services are we providing for you?</div>
          <div style={{ fontSize: 12.5, color: "#7f9cc4", margin: "-6px 0 14px" }}>
            Check everything that applies. Not sure about one? Check what you remember and we'll confirm on your onboarding call.
          </div>
          <div style={{ display: "grid", gap: 8 }}>
            {form.services.map((s) => (
              <IntakeOption key={s.id} multi on={services.includes(s.id)} hint={s.hint} onClick={() => toggleService(s.id)}>
                {s.label}
              </IntakeOption>
            ))}
          </div>
        </div>

        {services.length > 0 && visible.map((q) => (
          <div key={q.key} style={card}>
            <div style={qLabel}>{q.label}</div>
            {q.type === "text" ? (
              <textarea className="dg-input" rows={q.rows || (q.multiline ? 3 : 1)} placeholder={q.placeholder || ""}
                value={answers[q.key] || ""} onChange={(e) => setAns(q.key, e.target.value)}
                style={{ width: "100%", resize: "vertical", fontFamily: "inherit", fontSize: 14 }} />
            ) : (
              <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))" }}>
                {q.options.map((o) => (
                  <IntakeOption key={o} multi={q.type === "multi"}
                    on={q.type === "multi" ? (answers[q.key] || []).includes(o) : answers[q.key] === o}
                    onClick={() => (q.type === "multi" ? toggleMulti(q.key, o) : setAns(q.key, o))}>
                    {o}
                  </IntakeOption>
                ))}
              </div>
            )}
          </div>
        ))}

        {err && <div style={{ color: "#f87171", fontSize: 13.5 }}>{err}</div>}
        <button className="btn btn-primary" onClick={submit} disabled={saving}
          style={{ padding: "14px 20px", fontSize: 15, fontWeight: 700, justifySelf: "start" }}>
          {saving ? "Saving..." : "Continue to my portal →"}
        </button>
      </div>
    </div>
  );
}

// Patients waiting on the clinic's yes/no to paying in person (pay_in_person.py).
function PayInPersonBanner({ token }) {
  const [reqs, setReqs] = useState([]);
  const [busy, setBusy] = useState(null);
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const load = () => fetch(`/portal-api/${token}/pay-in-person`)
    .then((r) => (r.ok ? r.json() : [])).then(setReqs).catch(() => {});
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [token]);
  const answer = async (id, action) => {
    setBusy(id); setErr("");
    const r = await fetch(`/portal-api/${token}/pay-in-person/${id}/${action}`, { method: "POST" });
    if (!r.ok) { const d = await r.json().catch(() => ({})); setErr(d.detail || "Something went wrong."); }
    else if (action === "manual") { const d = await r.json().catch(() => ({})); setNote(`Got it, the AI is paused. Text ${d.name || "them"} yourself at ${d.phone}.`); }
    setBusy(null); load();
  };
  if (!reqs.length && !note) return null;
  return (
    <div style={{ marginBottom: 18, display: "grid", gap: 10 }}>
      {note && <div style={{ padding: "12px 16px", borderRadius: 12, background: "rgba(80,200,120,0.1)", border: "1px solid rgba(80,200,120,0.4)", color: "#d0e8ff", fontSize: 14 }}>{note}</div>}
      {reqs.map((q) => (
        <div key={q.id} style={{ padding: "14px 18px", borderRadius: 14, border: "1px solid rgba(240,160,40,0.45)",
                                 background: "rgba(240,160,40,0.08)", color: "#d0e8ff", fontSize: 14 }}>
          <div style={{ fontWeight: 700, marginBottom: 4 }}>Pay-in-person request</div>
          <div style={{ marginBottom: 10, lineHeight: 1.5 }}>
            <b>{q.name || q.phone}</b> asked if they can pay at the clinic for <b>{q.when}</b>.
            Approve to book them for that time and collect at the visit, or decline and we text them automatically.
          </div>
          <div style={{ marginBottom: 10, padding: "10px 12px", borderRadius: 10, background: "rgba(255,255,255,0.05)", fontSize: 13, lineHeight: 1.5 }}>
            <div style={{ opacity: 0.7, marginBottom: 4 }}>If you decline, this text goes to them:</div>
            {q.decline_text}
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn" disabled={busy === q.id} onClick={() => answer(q.id, "approve")}>Approve: book, pay at clinic</button>
            <button className="btn btn-secondary" disabled={busy === q.id} onClick={() => answer(q.id, "decline")}>Decline: send this text</button>
            <button className="btn btn-secondary" disabled={busy === q.id} onClick={() => answer(q.id, "manual")}>Text them myself</button>
          </div>
        </div>
      ))}
      {err && <div style={{ color: "#f06060", fontSize: 13 }}>{err}</div>}
    </div>
  );
}

export default function ClientPortal({ token: tokenProp }) {
  const params = useParams();
  // portal.digigrowthllc.com/<slug> passes the token in (PortalEntry.jsx);
  // old /portal/<token> routes read it from the URL.
  const token = tokenProp || params.token;
  const [client, setClient] = useState(null);
  const [notFound, setNotFound] = useState(false);
  const [tab, setTabRaw] = useState("dashboard");
  const [menuOpen, setMenuOpen] = useState(false);
  // Open "things we need from you" (portal action items) for the sidebar badge.
  const [openAsks, setOpenAsks] = useState(0);
  // Set by LeadDrawer's "Message" button (via LeadsTab's onMessage prop) to
  // jump to the Inbox tab with that lead's thread already open. Lives here
  // since Leads and Inbox are sibling tabs.
  const [inboxTargetContactId, setInboxTargetContactId] = useState(null);
  // Contact card opened from a lead's name anywhere in the portal (LeadName).
  const [leadTarget, setLeadTarget] = useState(null);

  const setTab = (id) => {
    setTabRaw(id);
    setMenuOpen(false);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const loadClient = () => fetch(`/portal-api/${token}`)
    .then((r) => {
      if (!r.ok) { setNotFound(true); return null; }
      return r.json();
    })
    .then((data) => { if (data) setClient(data); })
    .catch(() => setNotFound(true));
  useEffect(() => { loadClient(); }, [token]);

  useEffect(() => {
    fetch(`/portal-api/${token}/action-items`)
      .then((r) => (r.ok ? r.json() : []))
      .then((items) => setOpenAsks((items || []).filter((i) => !i.completed_at).length))
      .catch(() => {});
  }, [token, tab]);

  if (notFound) {
    return (
      <div style={{ minHeight: "100vh", background: "#090f26", display: "flex", alignItems: "center", justifyContent: "center", fontFamily: "'Space Grotesk', sans-serif", color: "#8aaad0" }}>
        This link is no longer valid.
      </div>
    );
  }

  const current = NAV_ITEMS.find((i) => i.id === tab) || NAV_ITEMS[0];

  if (client?.intake_pending) {
    return (
      <div className="dg-portal" style={{
        minHeight: "100vh", background: "#090f26", fontFamily: "'Space Grotesk', sans-serif",
        backgroundImage: "radial-gradient(ellipse at 20% 0%, rgba(40,87,160,0.18) 0%, transparent 55%), radial-gradient(ellipse at 95% 10%, rgba(20,200,130,0.06) 0%, transparent 45%)",
        backgroundAttachment: "fixed",
      }}>
        <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Share+Tech+Mono&display=swap" rel="stylesheet" />
        <style>{PORTAL_CSS}</style>
        <IntakeGate token={token} onDone={() => { loadClient(); setTabRaw("onboarding"); window.scrollTo({ top: 0 }); }} />
      </div>
    );
  }

  return (
    <LeadCardContext.Provider value={setLeadTarget}>
    <div className="dg-portal" style={{
      minHeight: "100vh",
      background: "#090f26",
      backgroundImage: "radial-gradient(ellipse at 20% 0%, rgba(40,87,160,0.18) 0%, transparent 55%), radial-gradient(ellipse at 95% 10%, rgba(20,200,130,0.06) 0%, transparent 45%), radial-gradient(ellipse at 60% 100%, rgba(139,108,240,0.07) 0%, transparent 50%)",
      backgroundAttachment: "fixed",
      fontFamily: "'Space Grotesk', sans-serif",
    }}>
      <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Share+Tech+Mono&display=swap" rel="stylesheet" />
      <style>{PORTAL_CSS}</style>

      <div className="pt-shell">
        {menuOpen && <div onClick={() => setMenuOpen(false)} style={{ position: "fixed", inset: 0, zIndex: 45, background: "rgba(4,8,22,0.6)" }} />}
        <aside className={`pt-side${menuOpen ? " open" : ""}`}>
          <PortalBrand client={client} />
          <nav style={{ display: "grid", gap: 16 }}>
            {NAV_GROUPS.map((g) => (
              <div key={g.label} style={{ "--pt-accent": GROUP_ACCENTS[g.label] }}>
                <div className="pt-group">{g.label}</div>
                <div style={{ display: "grid", gap: 2 }}>
                  {g.items.map((it) => (
                    <button key={it.id} className={`pt-nav-btn${tab === it.id ? " on" : ""}`} onClick={() => setTab(it.id)}>
                      <NavIcon name={it.icon} />
                      {it.label}
                      {it.id === "onboarding" && openAsks > 0 && <span className="pt-badge" title="Things we need from you">{openAsks}</span>}
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </nav>
        </aside>

        <div style={{ minWidth: 0 }}>
          <div className="pt-topbar">
            <button onClick={() => setMenuOpen(true)} aria-label="Open menu"
              style={{ background: "rgba(58,123,213,0.15)", border: "1px solid rgba(58,123,213,0.3)", borderRadius: 10, padding: 7, color: "#d0e8ff", cursor: "pointer", display: "grid" }}>
              <NavIcon name="menu" size={20} />
            </button>
            <div style={{ minWidth: 0 }}>
              <div style={{ fontSize: 15, fontWeight: 700, color: "#f0f4ff" }}>{current.label}</div>
              {client && <div style={{ fontSize: 11.5, color: "#7f9cc4", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{client.name}</div>}
            </div>
            {openAsks > 0 && (
              <button onClick={() => setTab("onboarding")} className="pt-badge" style={{ marginLeft: "auto", border: "none", cursor: "pointer", height: 24 }}>
                {openAsks} to do
              </button>
            )}
          </div>

          <main className="pt-main">
            <PayInPersonBanner token={token} />
            {tab !== "dashboard" && (
              <header style={{ marginBottom: 24 }}>
                <h1 style={{ margin: 0, fontSize: 26, fontWeight: 700, letterSpacing: "-0.02em", color: "#f0f4ff" }}>{current.label}</h1>
                {current.desc && <p style={{ margin: "6px 0 0", fontSize: 14, color: "#8aaad0", maxWidth: 680, lineHeight: 1.5 }}>{current.desc}</p>}
                <div className="pt-title-bar" />
              </header>
            )}
            {tab === "dashboard" && client && client.status !== "active" && (
              <div style={{
                display: "flex", alignItems: "center", gap: 10, marginBottom: 18, padding: "12px 18px", borderRadius: 14, fontSize: 14,
                border: "1px solid rgba(138,170,208,0.3)", background: "rgba(138,170,208,0.07)", color: "#a9bad8",
              }}>
                <span style={{ width: 8, height: 8, borderRadius: "50%", background: "#5a6f8f", flexShrink: 0 }} />
                <span><b style={{ color: "#d0e8ff" }}>Campaigns offline.</b> Your campaigns aren't running right now. Your leads, appointments and results are all still here.</span>
              </div>
            )}
            {tab === "dashboard" && openAsks > 0 && (
              <button onClick={() => setTab("onboarding")} style={{
                width: "100%", display: "flex", alignItems: "center", gap: 12, marginBottom: 18, padding: "14px 18px",
                borderRadius: 14, cursor: "pointer", textAlign: "left", fontFamily: "inherit", flexWrap: "wrap",
                border: "1px solid rgba(240,160,40,0.35)", background: "linear-gradient(135deg, rgba(240,160,40,0.14), rgba(240,160,40,0.03))", color: "#f0c078",
              }}>
                <NavIcon name="rocket" size={20} />
                <span style={{ fontSize: 14 }}>
                  <b style={{ color: "#fde7b0" }}>We need {openAsks} thing{openAsks === 1 ? "" : "s"} from you</b> to keep everything moving.
                </span>
                <span style={{ marginLeft: "auto", fontSize: 13, fontWeight: 700, color: "#f0a028", whiteSpace: "nowrap" }}>Open setup steps →</span>
              </button>
            )}

            <div key={tab} className="pt-fade">
              {(tab === "dashboard" || tab === "leads") && client?.lead_call_mode === "self" && <LeadCallsCard token={token} />}
              {tab === "dashboard" && <CampaignReportsCard token={token} />}
              {tab === "dashboard" && <DashboardTab token={token} contactName={client?.contact_name} />}
              {tab === "analytics" && <AnalyticsTab token={token} />}
              {tab === "appointments" && <AppointmentsTab token={token} />}
              {tab === "leads" && (
                <LeadsTab
                  token={token}
                  calendlyUrl={client?.calendly_url}
                  onMessage={(contactId) => { setInboxTargetContactId(contactId); setTab("inbox"); }}
                />
              )}
              {tab === "inbox" && (
                <InboxTab
                  token={token}
                  initialContactId={inboxTargetContactId}
                  onInitialContactConsumed={() => setInboxTargetContactId(null)}
                />
              )}
              {tab === "website" && <WebsiteTab token={token} />}
              {tab === "onboarding" && <OnboardingTab token={token} onGoToTab={setTab} hiddenSections={client?.hidden_sections} />}
              {tab === "sequences" && <SequencesTab token={token} />}
              {tab === "videos" && <VideosTab token={token} />}
              {tab === "todo" && <LaunchChecklistTab token={token} />}
              {tab === "upload" && <UploadTab token={token} />}
              {tab === "team" && <TeamTab token={token} />}
            </div>
          </main>
        </div>
      </div>
      {leadTarget && (
        <GlobalLeadCard token={token} target={leadTarget} calendlyUrl={client?.calendly_url}
          onClose={() => setLeadTarget(null)}
          onMessage={(contactId) => { setInboxTargetContactId(contactId); setTab("inbox"); }} />
      )}
    </div>
    </LeadCardContext.Provider>
  );
}
