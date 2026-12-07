import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client.js";
import Toast from "../../components/Toast.jsx";

export default function Documents() {
  const [docs, setDocs] = useState([]);
  const [t, setT] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api("/uploads").then(setDocs), []);
  useEffect(() => { load(); }, [load]);

  async function upload(e) {
    const f = e.target.files[0]; e.target.value = "";
    if (!f) return;
    setBusy(true);
    const form = new FormData(); form.append("file", f); form.append("purpose", "supporting_document");
    try { const r = await api("/uploads", { method: "POST", form }); setT({ ok: true, msg: `${r.name} passed the malware scan (ref ${r.id}).` }); load(); }
    catch (err) { setT({ ok: false, msg: "Upload blocked: " + err.message }); }
    setBusy(false);
  }

  return (
    <div className="card"><h2>Supporting documents</h2>
      <p className="sub">Attach evidence for a transaction issue. PDF, PNG or JPG up to 4 MB. Every file is scanned for malicious content before it is stored.</p>
      <Toast t={t} />
      <input type="file" accept=".pdf,.png,.jpg,.jpeg" onChange={upload} disabled={busy} />
      {docs.length > 0 && <table style={{ marginTop: 12 }}><thead><tr><th>Ref</th><th>File</th><th>Scan</th></tr></thead><tbody>
        {docs.map((d) => <tr key={d.id}><td><code>{d.id}</code></td><td>{d.name}</td><td><span className="badge">✓ {d.scan}</span></td></tr>)}</tbody></table>}
      <p className="hint">Tip: tell the assistant “report an issue with transaction &lt;ref&gt;, attach document &lt;ref&gt;”.</p>
    </div>
  );
}
