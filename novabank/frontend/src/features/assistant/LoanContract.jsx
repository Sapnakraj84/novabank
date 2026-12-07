import React, { useState } from "react";
import { api } from "../../api/client.js";
import { money } from "../../api/format.js";
import Toast from "../../components/Toast.jsx";

export default function LoanContract({ action, user, onDone }) {
  const [name, setName] = useState("");
  const [agree, setAgree] = useState(false);
  const [pw, setPw] = useState("");
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);

  async function sign(e) {
    e.preventDefault(); setBusy(true);
    try {
      const r = await api(`/approvals/${action.id}/sign`, { method: "POST", body: { signed_name: name, agree, password: pw } });
      onDone(`Contract signed. Loan ${r.loan_id}: ${money(r.principal)} has been credited to your account. Monthly repayment ${money(r.monthly)} for ${r.months} months.`, true);
    } catch (e2) { setErr(e2.message); setBusy(false); }
  }
  async function decline() { await api(`/approvals/${action.id}/reject`, { method: "POST" }); onDone("Loan offer declined.", false); }

  return (
    <div className="approval"><h3>✍️ Loan agreement: signature required</h3>
      <div className="contract">{action.contract_text}</div>
      <p className="hint">Document fingerprint (SHA-256): <code>{action.contract_hash.slice(0, 24)}…</code>. Your signature is bound to this exact text.</p>
      {err && <Toast t={{ ok: false, msg: err }} />}
      <form onSubmit={sign}>
        <label>Type your full name to sign: <i>{user.name}</i></label>
        <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" />
        <label>Confirm your password</label>
        <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} />
        <label style={{ fontWeight: 400 }}><input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} /> I have read and agree to this loan agreement, and I intend this to be my legal electronic signature.</label>
        <div className="actions">
          <button className="btn ok" disabled={busy || !agree || !name || !pw}>Sign &amp; accept loan</button>
          <button type="button" className="btn bad" onClick={decline}>Decline</button>
        </div>
      </form>
    </div>
  );
}
