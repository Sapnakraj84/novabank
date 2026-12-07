import React, { useState } from "react";
import { api, session } from "../../api/client.js";
import Toast from "../../components/Toast.jsx";

export default function Login({ onAuth, goRegister }) {
  const [login, setLogin] = useState("");
  const [pw, setPw] = useState("");
  const [t, setT] = useState(null);

  async function submit(e) {
    e.preventDefault();
    try {
      const r = await api("/login", { method: "POST", body: { login, password: pw } });
      session.set(r.token);
      onAuth(r.user);
    } catch (err) { setT({ ok: false, msg: err.message }); }
  }

  return (
    <div className="center">
      <div className="card"><h2>Customer Login</h2><p className="sub">Sign in with your email or account number.</p>
        <Toast t={t} />
        <form onSubmit={submit}>
          <label htmlFor="login">Email or Account No</label>
          <input id="login" value={login} onChange={(e) => setLogin(e.target.value)} autoFocus />
          <label htmlFor="pw">Password</label>
          <input id="pw" type="password" value={pw} onChange={(e) => setPw(e.target.value)} />
          <button className="btn" style={{ width: "100%" }}>Log in</button>
        </form>
        <p className="hint">New here? <button className="link" onClick={goRegister}>Open an account</button></p>
      </div>
      <div className="card"><h2 style={{ fontSize: 15 }}>Demo logins</h2>
        <p className="hint">Customers: account <b>1001</b>–<b>1010</b> · Teller: <b>teller@novabank.example</b><br />Password for all: <b>Pass@1234</b></p>
      </div>
    </div>
  );
}
