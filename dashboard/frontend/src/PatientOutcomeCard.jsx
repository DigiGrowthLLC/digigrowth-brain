import React, { useState } from "react";
import { T, Toggle, inputStyle } from "./ui.jsx";

// The clinic's appointment outcome card (client portal), in the order a front
// desk actually fills it in after an initial evaluation:
//   1. Did they attend?  2. Did they start a plan of care? (or why not)
//   3. Plan of care: frequency x duration, how they pay, plan value
//   4. Good fit?  5. Google review text when care ends  6. Notes
// Saves the outcome (PATCH patchUrl), the plan of care + review text
// (POST careUrl -> backend review_campaign.save_request) and the fit rating
// (POST ratingUrl -> csm_extras.rate_patient). Dylan's own sales calls use
// AppointmentOutcomeCard.jsx instead.

const REASONS = [
  ["price", "Price"], ["insurance", "Wanted to use insurance"], ["think_about_it", "Wanted to think about it"],
  ["schedule", "Scheduling"], ["not_a_fit", "Not a good fit"], ["other", "Other"],
];
const PAYMENT = [
  ["per_visit", "Pay per visit"], ["package", "Prepaid package"], ["insurance", "Insurance"],
];

const money = (n) => (n == null || isNaN(n) ? "" : `$${Number(n).toLocaleString(undefined, { maximumFractionDigits: Number(n) % 1 ? 2 : 0 })}`);

function planEnd(startIso, length, unit) {
  const n = parseInt(length, 10);
  if (!startIso || !n || n < 1) return "";
  const d = new Date(startIso);
  if (unit === "months") {
    const day = d.getDate();
    d.setDate(1); d.setMonth(d.getMonth() + n);
    d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate()));
  } else {
    d.setDate(d.getDate() + n * 7);
  }
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function Seg({ options, value, onChange, disabled }) {
  return (
    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
      {options.map(([v, label, tone]) => {
        const on = value === v;
        const c = tone === "bad" ? T.bad : tone === "good" ? T.good : T.accent;
        return (
          <button key={v} type="button" disabled={disabled} onClick={() => onChange(on ? null : v)}
            style={{
              padding: "8px 14px", borderRadius: 10, fontFamily: T.font, fontSize: 13.5, fontWeight: 600,
              cursor: disabled ? "not-allowed" : "pointer", transition: "all .12s",
              color: on ? c : T.textDim, background: on ? `${c}1f` : T.surface2,
              border: `1px solid ${on ? c : T.line}`,
            }}>{label}</button>
        );
      })}
    </div>
  );
}

function Step({ n, title, hint, done, children, last }) {
  return (
    <div style={{ display: "flex", gap: 14 }}>
      <div style={{ display: "flex", flexDirection: "column", alignItems: "center" }}>
        <div style={{
          width: 24, height: 24, borderRadius: "50%", flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center",
          fontSize: 12, fontWeight: 700, fontFamily: T.display,
          color: done ? "#06261a" : T.textDim, background: done ? T.good : "rgba(169,186,216,0.12)",
        }}>{done ? "✓" : n}</div>
        {!last && <div style={{ width: 1, flex: 1, background: T.line, marginTop: 6 }} />}
      </div>
      <div style={{ flex: 1, minWidth: 0, paddingBottom: last ? 0 : 20 }}>
        <div style={{ fontSize: 14, fontWeight: 600, color: T.text, lineHeight: "24px" }}>{title}</div>
        {hint && <div style={{ fontSize: 12.5, color: T.textMute, marginTop: 2 }}>{hint}</div>}
        <div style={{ marginTop: 10 }}>{children}</div>
      </div>
    </div>
  );
}

function Field({ label, children, width }) {
  return (
    <label style={{ display: "flex", flexDirection: "column", gap: 5, width }}>
      <span style={{ fontSize: 12, color: T.textMute }}>{label}</span>
      {children}
    </label>
  );
}

function NumberBox({ value, onChange, suffix, prefix, placeholder, disabled, width = 110 }) {
  return (
    <div style={{ ...inputStyle, display: "flex", alignItems: "center", gap: 6, width, padding: "0 10px" }}>
      {prefix && <span style={{ color: T.textMute, fontSize: 13.5 }}>{prefix}</span>}
      <input type="number" min="0" inputMode="decimal" value={value} placeholder={placeholder} disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        style={{ flex: 1, minWidth: 0, background: "none", border: "none", outline: "none", color: T.text, fontFamily: T.font, fontSize: 13.5, padding: "9px 0" }} />
      {suffix && <span style={{ color: T.textMute, fontSize: 12.5, whiteSpace: "nowrap" }}>{suffix}</span>}
    </div>
  );
}

export default function PatientOutcomeCard({ appointment: a, patchUrl, careUrl, ratingUrl, onClose, onSaved }) {
  const str = (v) => (v == null ? "" : String(v));
  const [show, setShow] = useState(a.outcome_show || null);
  const [close, setClose] = useState(a.outcome_close || null);
  const [reason, setReason] = useState(a.care_not_started_reason || null);
  const [perWeek, setPerWeek] = useState(str(a.care_visits_per_week));
  const [length, setLength] = useState(str(a.care_plan_length));
  const unit = a.care_plan_unit === "months" ? "months" : "weeks";
  const [visitsEdited, setVisitsEdited] = useState(a.care_visits != null && !(a.care_visits_per_week && a.care_plan_length));
  const [visitsTyped, setVisitsTyped] = useState(str(a.care_visits));
  const [payment, setPayment] = useState(a.care_payment_type || null);
  const [rate, setRate] = useState(str(a.care_visit_rate));
  const [pkg, setPkg] = useState(str(a.care_package_price));
  const [fit, setFit] = useState(a.fit_rating || null);
  const [fitNote, setFitNote] = useState(a.fit_note || "");
  const reviewSent = a.review_status === "sent";
  const [review, setReview] = useState(a.review_status ? ["scheduled", "waiting_link"].includes(a.review_status) : a.review_campaign_on !== false);
  const [sendOn, setSendOn] = useState(a.review_send_on ? String(a.review_send_on).slice(0, 10) : "");
  const [sendOnEdited, setSendOnEdited] = useState(!!a.review_send_on);
  const [editDate, setEditDate] = useState(false);
  const [notes, setNotes] = useState(a.outcome_notes || "");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  const attended = show === "show";
  const started = attended && close === "closed";
  const notStarted = attended && close === "not_closed";
  const autoVisits = unit === "weeks" && parseInt(perWeek, 10) > 0 && parseInt(length, 10) > 0 ? parseInt(perWeek, 10) * parseInt(length, 10) : null;
  const visits = visitsEdited ? parseInt(visitsTyped, 10) || null : autoVisits;
  const rateN = parseFloat(rate), pkgN = parseFloat(pkg);
  const value = payment === "package" ? (pkgN >= 0 ? pkgN : null)
    : (payment && rateN >= 0 && visits ? rateN * visits : null);
  const autoDate = planEnd(a.appointment_at, length, unit);
  const date = sendOnEdited && sendOn ? sendOn : autoDate;
  const planDone = !!(visits && payment && (payment === "insurance" || value != null));

  const save = async () => {
    setErr("");
    if (!show) { setErr("Pick whether they attended first."); return; }
    if (started && review && !reviewSent && !date) { setErr("Add the plan length (or a send date) to schedule the Google review text, or switch it off."); return; }
    setSaving(true);
    try {
      const r = await fetch(patchUrl, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ outcome_show: show, outcome_close: attended ? close : null, outcome_notes: notes.trim() || null }),
      });
      const resp = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(resp.detail || "Couldn't save the outcome.");

      let care = null;
      if (careUrl && (started || (notStarted && reason))) {
        const cr = await fetch(careUrl, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(started ? {
            visits_per_week: perWeek || null, plan_length: length || null, plan_unit: unit, visits: visits || null,
            payment_type: payment, visit_rate: payment !== "package" ? (rate || null) : null,
            package_price: payment === "package" ? (pkg || null) : null,
            schedule: review && !reviewSent, send_on: review ? (date || null) : null,
          } : { not_started_reason: reason }),
        });
        care = await cr.json().catch(() => ({}));
        if (!cr.ok) throw new Error(`Outcome saved. ${care.detail || "The plan of care didn't save."}`);
      }
      if (started && fit && ratingUrl) {
        await fetch(ratingUrl, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rating: fit, note: fitNote.trim() }),
        }).catch(() => {});
      }
      onSaved?.({
        ...a, outcome_show: show, outcome_close: attended ? close : null, outcome_notes: notes.trim() || null,
        ...(started && fit ? { fit_rating: fit, fit_note: fitNote.trim() || null } : {}),
        ...(care ? {
          care_visits: care.visits, care_plan_length: care.plan_length, care_plan_unit: care.plan_unit,
          care_visits_per_week: care.visits_per_week, care_payment_type: care.payment_type, care_visit_rate: care.visit_rate,
          care_package_price: care.package_price, care_plan_value: care.plan_value, care_not_started_reason: care.not_started_reason,
          review_status: care.status, review_send_on: care.send_on, review_sent_at: care.sent_at,
        } : {}),
      });
    } catch (e) {
      setErr(e.message);
      setSaving(false);
    }
  };

  const when = a.appointment_at
    ? new Date(a.appointment_at).toLocaleString("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })
    : "";
  const fmtDate = (iso) => iso ? new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" }) : "";

  let n = 0;
  const steps = [];
  steps.push(
    <Step key="attend" n={++n} title="Did they attend their evaluation?" done={!!show}>
      <Seg disabled={saving} value={show} onChange={(v) => { setShow(v); if (v !== "show") setClose(null); }}
        options={[["show", "Attended", "good"], ["no_show", "No-show", "bad"]]} />
    </Step>
  );
  if (attended) steps.push(
    <Step key="start" n={++n} title="Did they start a plan of care?" done={!!close}>
      <Seg disabled={saving} value={close} onChange={setClose}
        options={[["closed", "Yes, started care", "good"], ["not_closed", "No, didn't start", "bad"]]} />
      {notStarted && (
        <div style={{ marginTop: 12 }}>
          <div style={{ fontSize: 12.5, color: T.textMute, marginBottom: 7 }}>What held them back?</div>
          <Seg disabled={saving} value={reason} onChange={setReason} options={REASONS} />
        </div>
      )}
    </Step>
  );
  if (started) steps.push(
    <Step key="plan" n={++n} title="Plan of care" hint="As written in their plan: frequency, duration and how they're paying." done={planDone}>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "flex-end" }}>
        <Field label="Frequency"><NumberBox value={perWeek} onChange={setPerWeek} suffix="x / week" placeholder="2" disabled={saving} width={118} /></Field>
        <Field label="Duration"><NumberBox value={length} onChange={setLength} suffix={unit} placeholder="6" disabled={saving} width={118} /></Field>
        <Field label="Total visits">
          <NumberBox value={visitsEdited ? visitsTyped : (autoVisits ?? "")} disabled={saving} width={96} placeholder="12"
            onChange={(v) => { setVisitsEdited(true); setVisitsTyped(v); }} />
        </Field>
      </div>
      <div style={{ fontSize: 12.5, color: T.textMute, margin: "14px 0 7px" }}>How are they paying?</div>
      <Seg disabled={saving} value={payment} onChange={setPayment} options={PAYMENT} />
      {payment && (
        <div style={{ display: "flex", gap: 14, alignItems: "flex-end", flexWrap: "wrap", marginTop: 12 }}>
          {payment === "package"
            ? <Field label="Package price"><NumberBox value={pkg} onChange={setPkg} prefix="$" placeholder="1,800" disabled={saving} width={140} /></Field>
            : <Field label={payment === "insurance" ? "Patient copay per visit (optional)" : "Rate per visit"}>
                <NumberBox value={rate} onChange={setRate} prefix="$" placeholder={payment === "insurance" ? "30" : "150"} disabled={saving} width={140} />
              </Field>}
          {value != null && value > 0 && (
            <div style={{ paddingBottom: 6 }}>
              <div style={{ fontSize: 12, color: T.textMute }}>{payment === "insurance" ? "Patient pays over the plan" : "Plan value"}</div>
              <div style={{ fontFamily: T.display, fontSize: 20, fontWeight: 700, color: T.good, letterSpacing: "-0.01em" }}>
                {money(value)}
                {payment !== "package" && visits ? <span style={{ fontFamily: T.font, fontSize: 12, fontWeight: 500, color: T.textMute }}> · {visits} visits × {money(rateN)}</span> : null}
              </div>
            </div>
          )}
        </div>
      )}
    </Step>
  );
  if (started && ratingUrl) steps.push(
    <Step key="fit" n={++n} title="Is this the kind of patient you want more of?" hint="Only DigiGrowth sees this. It tells us who to find more of." done={!!fit}>
      <Seg disabled={saving} value={fit} onChange={setFit}
        options={[["good", "Yes, more like this", "good"], ["not_fit", "Not a good fit", "bad"]]} />
      {fit && (
        <input value={fitNote} onChange={(e) => setFitNote(e.target.value)} disabled={saving}
          style={{ ...inputStyle, marginTop: 10 }}
          placeholder={fit === "good" ? "What made them a great fit? (optional)" : "Why not? (optional)"} />
      )}
    </Step>
  );
  if (started && careUrl) steps.push(
    <Step key="review" n={++n} title="Google review" done={reviewSent || (review && !!date)}>
      {reviewSent ? (
        <div style={{ fontSize: 13, color: T.good }}>
          Review text sent{a.review_sent_at ? ` ${new Date(a.review_sent_at).toLocaleDateString("en-US", { month: "short", day: "numeric" })}` : ""}.
        </div>
      ) : (
        <>
          <Toggle on={review} onChange={setReview} busy={saving} label="Text them for a Google review when care ends" />
          {review && (
            <div style={{ fontSize: 12.5, color: T.textMute, marginTop: 8, display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              {editDate ? (
                <input type="date" value={date} disabled={saving} autoFocus
                  onChange={(e) => { setSendOn(e.target.value); setSendOnEdited(!!e.target.value); }}
                  onBlur={() => setEditDate(false)}
                  style={{ ...inputStyle, width: "auto", padding: "5px 9px", fontSize: 12.5 }} />
              ) : date ? (
                <span>Sends <b style={{ color: T.textDim }}>{fmtDate(date)}</b>{sendOnEdited ? "" : ", the day their plan ends"}.</span>
              ) : (
                <span>Add the duration above and we'll send it the day their plan ends.</span>
              )}
              {!editDate && (
                <button type="button" onClick={() => setEditDate(true)}
                  style={{ background: "none", border: "none", padding: 0, color: T.accent, fontSize: 12.5, cursor: "pointer" }}>
                  {date ? "Change date" : "Pick a date"}
                </button>
              )}
            </div>
          )}
          {review && a.review_campaign_on === false && (
            <div style={{ fontSize: 12, color: T.warn, marginTop: 6 }}>Review texts are off on your Messaging tab, so this waits until they're back on.</div>
          )}
        </>
      )}
    </Step>
  );
  steps.push(
    <Step key="notes" n={++n} title="Notes" hint="Optional" done={!!notes.trim()} last>
      <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} disabled={saving}
        style={{ ...inputStyle, resize: "vertical", fontFamily: T.font }}
        placeholder={show === "no_show" ? "Did they reschedule? Anything we should know..." : "Anything worth knowing about this patient..."} />
    </Step>
  );

  return (
    <div style={{ position: "fixed", inset: 0, zIndex: 60, display: "flex", alignItems: "center", justifyContent: "center", padding: 16 }}>
      <div style={{ position: "absolute", inset: 0, background: "rgba(4,8,22,0.75)" }} onClick={saving ? undefined : onClose} />
      <div className="ui-card" style={{
        position: "relative", width: 520, maxWidth: "100%", maxHeight: "90vh", display: "flex", flexDirection: "column",
        padding: 0, background: "#0b1330", fontFamily: T.font,
      }}>
        <div style={{ padding: "20px 24px 16px", borderBottom: `1px solid ${T.line}`, display: "flex", alignItems: "flex-start", gap: 12 }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontFamily: T.display, fontSize: 18, fontWeight: 700, color: T.text }}>{a.prospect_name || "Patient"}</div>
            <div style={{ fontSize: 12.5, color: T.textMute, marginTop: 3 }}>Evaluation · {when}</div>
          </div>
          <button onClick={onClose} disabled={saving} aria-label="Close"
            style={{ background: "none", border: "none", color: T.textMute, fontSize: 18, cursor: "pointer", padding: 4, lineHeight: 1 }}>×</button>
        </div>
        <div style={{ padding: "20px 24px", overflowY: "auto", overscrollBehavior: "contain" }}>{steps}</div>
        <div style={{ padding: "14px 24px", borderTop: `1px solid ${T.line}`, display: "flex", alignItems: "center", gap: 10 }}>
          <div style={{ flex: 1, fontSize: 12.5, color: T.bad }}>{err}</div>
          <button onClick={onClose} disabled={saving} className="btn btn-secondary">Cancel</button>
          <button onClick={save} disabled={saving} className="btn btn-primary">{saving ? "Saving…" : "Save outcome"}</button>
        </div>
      </div>
    </div>
  );
}
