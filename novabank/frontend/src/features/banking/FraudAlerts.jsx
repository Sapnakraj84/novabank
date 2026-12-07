import React, { useState } from "react";
import { api } from "../../api/client.js";
import { money } from "../../api/format.js";
import Toast from "../../components/Toast.jsx";

const LEVEL_LABEL = { high: "HIGH RISK", medium: "MEDIUM RISK", low: "LOW" };

function AlertCard({ alert, onResolved }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  async function act(kind) {
    setBusy(true);
    try { await api(`/fraud/alerts/${alert.id}/${kind}`, { method: "POST" }); onResolved(kind); }
    catch (e) { setErr(e.message); setBusy(false); }
  }

  return (
    <div className={"fraud-card " + alert.level}>
      <div className="fraud-head">
        <span className={"risk " + alert.level}>{LEVEL_LABEL[alert.level] || alert.level}</span>
        <b>{money(alert.amount)}</b> to {alert.to_name} ({alert.to_id})
        <span className="hint" style={{ marginLeft: "auto" }}>{new Date(alert.ts * 1000).toLocaleString()} · score {alert.score}/100</span>
      </div>
      <ul className="reasons">{alert.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
      {err && <Toast t={{ ok: false, msg: err }} />}
      <div className="actions">
        <button className="btn ok" disabled={busy} onClick={() => act("confirm")}>This was me</button>
        <button className="btn bad" disabled={busy} onClick={() => act("report")}>Not me – report fraud</button>
      </div>
    </div>
  );
}

/** Dashboard banner: open alerts first (with actions), resolved ones summarised below. */
export default function FraudAlerts({ alerts, onChange }) {
  const open = alerts.filter((a) => a.status === "open");
  const resolved = alerts.length - open.length;
  if (alerts.length === 0) return null;
  return (
    <div className={"card fraud-banner" + (open.length ? " has-open" : "")} role={open.length ? "alert" : undefined}>
      {open.length > 0 ? (
        <>
          <h2>⚠️ {open.length} unusual transaction{open.length > 1 ? "s" : ""} need your attention</h2>
          <p className="sub">Our fraud checks flagged these transfers. The money has already moved. Tell us if it was you, or report it.</p>
          {open.map((a) => <AlertCard key={a.id} alert={a} onResolved={onChange} />)}
        </>
      ) : <p className="hint" style={{ margin: 0 }}>✅ No open fraud alerts.</p>}
      {resolved > 0 && <p className="hint">{resolved} earlier alert{resolved > 1 ? "s" : ""} reviewed.</p>}
    </div>
  );
}
