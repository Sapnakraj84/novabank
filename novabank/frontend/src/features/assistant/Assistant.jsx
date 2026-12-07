import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client.js";
import ChatPanel from "./ChatPanel.jsx";
import Documents from "./Documents.jsx";
import LoanContract from "./LoanContract.jsx";
import TransferApproval from "./TransferApproval.jsx";

export default function Assistant({ user, onChange }) {
  const [messages, setMessages] = useState([{ role: "bot", text: `Hi ${user.name.split(" ")[0]}! I can check your balance, prepare a transfer, check loan eligibility, or help with a transaction problem.` }]);
  const [pending, setPending] = useState([]);
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(() => api("/approvals").then(setPending).catch(() => {}), []);
  useEffect(() => { refresh(); }, [refresh]);

  async function send(text) {
    if (busy) return;
    setMessages((m) => [...m, { role: "user", text }]); setBusy(true);
    try { const r = await api("/chat", { method: "POST", body: { message: text } }); setMessages((m) => [...m, { role: "bot", text: r.reply }]); setPending(r.pending); }
    catch (e) { setMessages((m) => [...m, { role: "bot", text: "⚠️ " + e.message }]); }
    setBusy(false);
  }
  function done(text, changed) {
    if (text) setMessages((m) => [...m, { role: "bot", text }]);
    refresh();
    if (changed) onChange();
  }

  return (
    <>
      <ChatPanel messages={messages} busy={busy} onSend={send} />
      {pending.map((a) => a.kind === "transfer"
        ? <TransferApproval key={a.id} action={a} onDone={done} />
        : <LoanContract key={a.id} action={a} user={user} onDone={done} />)}
      <Documents />
    </>
  );
}
