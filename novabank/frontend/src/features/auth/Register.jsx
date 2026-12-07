import React, { useState } from "react";
import { api, session } from "../../api/client.js";
import Toast from "../../components/Toast.jsx";

export default function Register({ onAuth, goLogin }) {
  const [f, setF] = useState({ name: "", email: "", pw: "", pw2: "", type: "Savings", dep: "100" });
  const [t, setT] = useState(null);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  async function submit(e) {
    e.preventDefault();
    if (f.pw !== f.pw2) return setT({ ok: false, msg: "Passwords do not match." });
    try {
      const r = await api("/register", { method: "POST", body: { name: f.name, email: f.email, password: f.pw, type: f.type } });
      session.set(r.token);
      onAuth(r.user);
    } catch (err) { setT({ ok: false, msg: err.message }); }
  }

  return (
    <div className="center"><div className="card"><h2>Open an Account</h2><p className="sub">Register as a new customer.</p>
      <Toast t={t} />
      <form onSubmit={submit}>
        <label>Full name</label><input value={f.name} onChange={set("name")} />
        <label>Email</label><input value={f.email} onChange={set("email")} />
        <div className="row">
          <div><label>Password (8+ chars)</label><input type="password" value={f.pw} onChange={set("pw")} /></div>
          <div><label>Confirm password</label><input type="password" value={f.pw2} onChange={set("pw2")} /></div>
        </div>
        <div className="row">
          <div><label>Account type</label><select value={f.type} onChange={set("type")}><option>Savings</option><option>Checking</option></select></div>
          <p className="hint">New accounts open with a $0 balance. Funds are added by the bank after verification.</p>
        </div>
        <button className="btn" style={{ width: "100%" }}>Create account</button>
      </form>
      <p className="hint">Already a customer? <button className="link" onClick={goLogin}>Log in</button></p>
    </div></div>
  );
}
