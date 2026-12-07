import React, { useState } from "react";
import { api } from "../../api/client.js";
import { fraudNotice, money } from "../../api/format.js";
import Toast from "../../components/Toast.jsx";

export default function TransferApproval({ action, onDone }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  async function act(kind) {
    setBusy(true);
    try {
      const r = await api(`/approvals/${action.id}/${kind}`, { method: "POST" });
      onDone(kind === "approve" ? `Transfer of ${money(action.amount)} to ${action.to_name} completed (ref ${r.txn_id}).` + (r.fraud ? " ⚠️ " + fraudNotice(r.fraud) : "") : "Transfer request rejected.", kind === "approve");
    } catch (e) { setErr(e.message); setBusy(false); onDone(null, false); }
  }

  return (
    <div className="approval"><h3>⚠️ Approval required: transfer</h3>
      <p style={{ margin: "4px 0" }}>Send <b>{money(action.amount)}</b> to <b>{action.to_name}</b> (account {action.to_id}){action.note ? ` – “${action.note}”` : ""}.</p>
      {!action.is_beneficiary && <p className="hint" style={{ color: "#b7791f" }}>This account is not in your beneficiary list. Double-check the number.</p>}
      <p className="hint">Nothing has been sent. The assistant cannot move money without your approval.</p>
      {err && <Toast t={{ ok: false, msg: err }} />}
      <div className="actions">
        <button className="btn ok" disabled={busy} onClick={() => act("approve")}>Approve transfer</button>
        <button className="btn bad" disabled={busy} onClick={() => act("reject")}>Reject</button>
      </div>
    </div>
  );
}
