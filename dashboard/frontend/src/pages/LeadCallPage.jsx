import React from "react";
import { useParams } from "react-router-dom";
import { LeadCallsCard } from "./ClientPortal.jsx";

// portal.<domain>/call/<signed token>: the page the lead-call text links to. Scoped to lead calling only.
export default function LeadCallPage() {
  const { t } = useParams();
  return (
    <div style={{ minHeight: "100vh", background: "#090f26", padding: "20px 14px", fontFamily: "'Inter', sans-serif" }}>
      <div style={{ maxWidth: 640, margin: "0 auto" }}>
        <LeadCallsCard base={`/portal-api/lc/${t}`} />
      </div>
    </div>
  );
}
