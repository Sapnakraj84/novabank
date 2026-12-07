import React, { useEffect, useState } from "react";
import { api } from "../../api/client.js";
import { fraudNotice, money } from "../../api/format.js";
import Toast from "../../components/Toast.jsx";

export default function TransferToBeneficiary({ user, onChange }) {
  const [list, setList] = useState([]);
  const [to, setTo] = useState("");
  const [amt, setAmt] = useState("");
  const [note, setNote] = useState("");
  const [t, setT] = useState(null);
  useEffect(() => { api("/beneficiaries").then(setList); }, []);

  async function send(e) {
    e.preventDefault();
    try {
      const r = await api("/transfer", { method: "POST", body: { to: parseInt(to, 10), amount: parseFloat(amt), note } });
      setT({ ok: !r.fraud, msg: fraudNotice(r.fraud) || `Sent ${money(parseFloat(amt))} successfully.` }); setAmt(""); setNote(""); onChange();
    } catch (err) { setT({ ok: false, msg: err.message }); }
  }

  return (
    <div className="card"><h2>Transfer to Beneficiary</h2><p className="sub">From account {user.id}</p>
      <Toast t={t} />
      {list.length === 0 ? <p className="hint">Add a beneficiary first.</p> :
        <form onSubmit={send}>
          <label>Beneficiary</label>
          <select value={to} onChange={(e) => setTo(e.target.value)}><option value="">Select…</option>{list.map((b) => <option key={b.id} value={b.id}>{b.name} – {b.id}</option>)}</select>
          <div className="row">
            <div><label>Amount (USD)</label><input type="number" min="0.01" step="0.01" value={amt} onChange={(e) => setAmt(e.target.value)} /></div>
            <div><label>Note (optional)</label><input value={note} maxLength={60} onChange={(e) => setNote(e.target.value)} /></div>
          </div>
          <button className="btn" disabled={!to || !amt}>Send money</button>
        </form>}
    </div>
  );
}
