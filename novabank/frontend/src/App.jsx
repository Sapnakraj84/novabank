import React, { useEffect, useState } from "react";
import { api, session } from "./api/client.js";
import Assistant from "./features/assistant/Assistant.jsx";
import Login from "./features/auth/Login.jsx";
import Register from "./features/auth/Register.jsx";
import AccountTransfer from "./features/banking/AccountTransfer.jsx";
import Beneficiaries from "./features/banking/Beneficiaries.jsx";
import Dashboard from "./features/banking/Dashboard.jsx";
import TransferToBeneficiary from "./features/banking/TransferToBeneficiary.jsx";
import { tabsFor } from "./tabs.js";

export default function App() {
  const [user, setUser] = useState(null);
  const [ready, setReady] = useState(!session.has());
  const [view, setView] = useState("login");
  const [tab, setTab] = useState("dash");
  const [version, setVersion] = useState(0);

  const auth = (u) => { setUser(u); setTab(tabsFor(u)[0][0]); };
  const bump = () => { setVersion((v) => v + 1); api("/me").then(setUser).catch(() => {}); };

  useEffect(() => {
    if (session.has()) api("/me").then(auth).catch(() => session.set("")).finally(() => setReady(true));
  }, []);

  async function logout() {
    try { await api("/logout", { method: "POST" }); } catch { /* token may already be invalid */ }
    session.set(""); setUser(null); setView("login");
  }
  if (!ready) return <main>Loading…</main>;

  return (
    <>
      <header><h1>🏦 NovaBank</h1>
        <div className="who">{user
          ? <><span>{user.name} · {user.id}{user.role === "teller" ? " (teller)" : ""}</span><button className="btn" onClick={logout}>Log out</button></>
          : <><button className="btn" onClick={() => setView("login")}>Login</button><button className="btn" onClick={() => setView("register")}>Register</button></>}</div></header>
      <main>
        {!user
          ? (view === "login" ? <Login onAuth={auth} goRegister={() => setView("register")} /> : <Register onAuth={auth} goLogin={() => setView("login")} />)
          : <>
            <nav className="tabs">{tabsFor(user).map(([k, l]) => <button key={k} className={"tab" + (tab === k ? " on" : "")} onClick={() => setTab(k)}>{l}</button>)}</nav>
            {tab === "dash" && <Dashboard user={user} version={version} />}
            {tab === "assistant" && <Assistant user={user} onChange={bump} />}
            {tab === "ben" && <Beneficiaries />}
            {tab === "pay" && <TransferToBeneficiary user={user} onChange={bump} />}
            {tab === "acct" && <AccountTransfer user={user} onChange={bump} />}
          </>}
      </main>
    </>
  );
}
