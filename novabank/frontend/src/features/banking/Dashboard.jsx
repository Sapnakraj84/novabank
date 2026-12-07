import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client.js";
import { money } from "../../api/format.js";
import FraudAlerts from "./FraudAlerts.jsx";

export default function Dashboard({ user, version }) {
  const [txs, setTxs] = useState([]);
  const [alerts, setAlerts] = useState([]);
  const load = useCallback(() => {
    api("/transactions").then(setTxs).catch(() => {});
    api("/fraud/alerts").then(setAlerts).catch(() => {});
  }, []);
  useEffect(() => { load(); }, [load, version]);

  return (
    <>
      <FraudAlerts alerts={alerts} onChange={load} />
      <div className="card"><span className="pill">{user.type} · Acct {user.id}</span>
        <div className="balance">{money(user.balance)}</div><div className="hint">Available balance</div></div>
      <div className="card"><h2>Recent activity</h2><p className="sub">Your latest transactions. 🚩 marks transfers flagged as unusual.</p>
        {txs.length === 0 ? <p className="hint">No transactions yet.</p> :
          <table><thead><tr><th>Date</th><th>Details</th><th>Ref</th><th className="num">Amount</th></tr></thead><tbody>
            {txs.map((x) => (
              <tr key={x.id} className={x.flag && x.flag.status === "open" ? "flagged" : ""}>
                <td>{new Date(x.ts * 1000).toLocaleString()}</td>
                <td>{x.flag && <span className={"risk " + x.flag.level} title={x.flag.reasons.join("; ")}>🚩 {x.flag.level}{x.flag.status !== "open" ? " · reviewed" : ""}</span>}{" "}
                  {x.kind === "loan_disbursement" ? "Loan disbursement" : (x.direction === "out" ? "To " : "From ") + x.other_name + ` (${x.other_id})`}{x.note ? " – " + x.note : ""}</td>
                <td><code>{x.id}</code></td>
                <td className={"num " + x.direction}>{x.direction === "out" ? "-" : "+"}{money(x.amount)}</td></tr>))}
          </tbody></table>}
      </div></>
  );
}
