import React, { useEffect, useState } from "react";
import { API } from "../api.js";
import { T, Card, PageHeader, Pill, Stat, Empty, Loading } from "../ui.jsx";

// OS nav → Clients → Lead calls: clinics that call their own new leads (backend/self_call.py).
// Each must make the first call within 24h and at least 3 calls within 7 days or the guarantee is forfeited.
// "Verified" attempts went through the portal's bridge call; "self-reported" were button taps.

const TONE = { green: "good", amber: "warn", red: "bad" };

export default function LeadCallsPanel() {
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState("");
  const load = () => fetch(API("/lead-call-board"))
    .then((r) => { if (!r.ok) throw new Error("Couldn't load"); return r.json(); })
    .then(setRows).catch((e) => setErr(e.message));
  useEffect(() => { load(); const i = setInterval(load, 60000); return () => clearInterval(i); }, []);

  const clearForfeit = async (id) => {
    await fetch(API(`/clients/${id}/self-call`), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clear_forfeit: true }) });
    load();
  };

  return (
    <div>
      <PageHeader title="Lead calls" subtitle="Clinics calling their own leads: first call within 24 hours, at least 3 calls within 7 days." />
      {err && <div style={{ color: T.bad, marginBottom: 12 }}>{err}</div>}
      {!rows ? <Loading /> : rows.length === 0 ? <Empty>No client has chosen to call their own leads yet.</Empty> : (
        <div style={{ display: "grid", gap: 14 }}>
          {rows.map((c) => (
            <Card key={c.client_id}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap", marginBottom: 14 }}>
                <div style={{ fontFamily: T.display, fontSize: 17, fontWeight: 600, color: T.text }}>{c.name}</div>
                <Pill tone={TONE[c.health]} dot>{c.health === "red" ? "Needs action" : c.health === "amber" ? "Deadline close" : "On track"}</Pill>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))", gap: 14 }}>
                <Stat label="Leads" value={c.leads} />
                <Stat label="Called on time" value={c.on_time_pct == null ? "–" : `${c.on_time_pct}%`} sub={`${c.on_time} of ${c.first_called} called`} />
                <Stat label="Avg hours to first call" value={c.avg_hours_to_first_call ?? "–"} />
                <Stat label="Finished all 3 calls" value={c.complete} />
                <Stat label="Calls verified" value={c.attempts_verified} sub={`${c.attempts_self_reported} self-reported`} />
              </div>
              {c.guarantee_forfeited_at && (
                <div style={{ marginTop: 14, padding: 12, borderRadius: 10, background: "rgba(240,106,106,0.1)", color: T.text, fontSize: 13.5 }}>
                  Guarantee forfeited: {c.guarantee_forfeit_reason}
                  <button onClick={() => clearForfeit(c.client_id)} style={{ marginLeft: 12, cursor: "pointer", background: "transparent", border: `1px solid ${T.lineStrong}`, color: T.text, borderRadius: 8, padding: "4px 10px" }}>Honor it anyway</button>
                </div>
              )}
              {c.overdue.length > 0 && <List title="Missed" color={T.bad} items={c.overdue.map((o) => `${o.name} (${o.attempts} of 3 calls)`)} />}
              {c.at_risk.length > 0 && <List title="Under 6 hours left" color={T.warn} items={c.at_risk.map((o) => `${o.name} (${o.hours_left}h)`)} />}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

function List({ title, color, items }) {
  return (
    <div style={{ marginTop: 12, fontSize: 13.5, color: T.textDim }}>
      <span style={{ color, fontWeight: 600 }}>{title}: </span>{items.join(", ")}
    </div>
  );
}
