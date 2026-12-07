import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client.js";
import Toast from "../../components/Toast.jsx";

export default function Beneficiaries() {
  const [list, setList] = useState([]);
  const [dir, setDir] = useState([]);
  const [acct, setAcct] = useState("");
  const [t, setT] = useState(null);
  const load = useCallback(() => api("/beneficiaries").then(setList), []);
  useEffect(() => { load(); api("/directory").then(setDir); }, [load]);
  const found = dir.find((d) => String(d.id) === acct.trim());

  async function add(e) {
    e.preventDefault();
    try {
      const b = await api("/beneficiaries", { method: "POST", body: { account: parseInt(acct, 10) } });
      setT({ ok: true, msg: `${b.name} added as a beneficiary.` }); setAcct(""); load();
    } catch (err) { setT({ ok: false, msg: err.message }); }
  }

  return (
    <>
      <div className="card"><h2>Add Beneficiary</h2><p className="sub">Enter the account number of another NovaBank customer.</p>
        <Toast t={t} />
        <form onSubmit={add}>
          <label>Beneficiary account number</label><input value={acct} onChange={(e) => setAcct(e.target.value)} placeholder="e.g. 1004" />
          <div className="hint">{acct.trim() ? (found ? <>Account holder: <b>{found.name}</b> ({found.type})</> : "No matching account") : "We'll show the account holder's name here."}</div>
          <button className="btn">Add beneficiary</button>
        </form></div>
      <div className="card"><h2>Your beneficiaries</h2>
        {list.length === 0 ? <p className="hint">None yet.</p> :
          <table><thead><tr><th>Name</th><th>Account</th><th></th></tr></thead><tbody>
            {list.map((b) => <tr key={b.id}><td>{b.name}</td><td>{b.id}</td>
              <td className="num"><button className="link" onClick={async () => { await api("/beneficiaries/" + b.id, { method: "DELETE" }); load(); }}>Remove</button></td></tr>)}
          </tbody></table>}
      </div></>
  );
}
