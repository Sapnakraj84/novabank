import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client.js";
import { fraudNotice, money } from "../../api/format.js";
import Toast from "../../components/Toast.jsx";

/** Teller: any source -> any target. Customer: source is locked to their own account. */
export default function AccountTransfer({ user, onChange }) {
  const teller = user.role === "teller";
  const [accounts, setAccounts] = useState([]);
  const [dir, setDir] = useState([]);
  const [from, setFrom] = useState(teller ? "" : String(user.id));
  const [to, setTo] = useState("");
  const [amt, setAmt] = useState("");
  const [t, setT] = useState(null);
  const load = useCallback(() => { api("/directory").then(setDir); if (teller) api("/accounts").then(setAccounts); }, [teller]);
  useEffect(() => { load(); }, [load]);

  const sources = teller ? accounts : [user];
  const src = sources.find((a) => String(a.id) === from);
  const dst = accounts.find((a) => String(a.id) === to);
  const a = parseFloat(amt);

  async function go(e) {
    e.preventDefault();
    try {
      const r = teller
        ? await api("/teller/transfer", { method: "POST", body: { source: parseInt(from, 10), target: parseInt(to, 10), amount: a } })
        : await api("/transfer", { method: "POST", body: { to: parseInt(to, 10), amount: a, note: "Account transfer" } });
      setT({ ok: !r.fraud, msg: fraudNotice(r.fraud) || `Transferred ${money(a)} to account ${to}.` }); setAmt(""); load(); onChange();
    } catch (err) { setT({ ok: false, msg: err.message }); }
  }

  return (
    <>
      <div className="card"><h2>Account-to-Account Transfer</h2>
        <p className="sub">{teller ? "Teller desk: pick any source account, a target account and an amount." : "Pick your source account, a target account and an amount."}</p>
        <Toast t={t} />
        <form onSubmit={go}>
          <div className="row">
            <div><label>Source account</label><select value={from} onChange={(e) => setFrom(e.target.value)}><option value="">Select source…</option>
              {sources.map((c) => <option key={c.id} value={c.id}>{c.id} – {c.name} ({money(c.balance)})</option>)}</select></div>
            <div><label>Target account</label><select value={to} onChange={(e) => setTo(e.target.value)}><option value="">Select target…</option>
              {dir.filter((c) => String(c.id) !== from).map((c) => <option key={c.id} value={c.id}>{c.id} – {c.name}</option>)}</select></div>
          </div>
          <label>Amount (USD)</label><input type="number" min="0.01" step="0.01" value={amt} onChange={(e) => setAmt(e.target.value)} />
          {src && dst && a > 0 && <div className="preview">
            <div><b>{src.name}</b><br />{money(src.balance)} → <b>{money(src.balance - a)}</b></div>
            <div><b>{dst.name}</b><br />{money(dst.balance)} → <b>{money(dst.balance + a)}</b></div></div>}
          <button className="btn" disabled={!from || !to || !(a > 0)}>Transfer</button>
        </form></div>
      {teller && <div className="card"><h2>All accounts</h2>
        <table><thead><tr><th>Acct</th><th>Name</th><th>Type</th><th className="num">Balance</th></tr></thead><tbody>
          {accounts.map((c) => <tr key={c.id}><td>{c.id}</td><td>{c.name}</td><td>{c.type}</td><td className="num">{money(c.balance)}</td></tr>)}</tbody></table></div>}
    </>
  );
}
