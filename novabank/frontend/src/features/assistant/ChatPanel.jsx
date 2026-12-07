import React, { useEffect, useRef, useState } from "react";

const SUGGESTIONS = ["What's my balance?", "Am I eligible for a loan?", "I'd like to take the loan", "Show my recent transactions"];

export default function ChatPanel({ messages, busy, onSend }) {
  const [input, setInput] = useState("");
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView?.({ behavior: "smooth" }); }, [messages, busy]);

  function submit(e) { e.preventDefault(); if (input.trim()) { onSend(input); setInput(""); } }

  return (
    <div className="card"><h2>🤖 NovaBank Assistant</h2>
      <p className="sub">Ask about your balance, send money, or check loan eligibility (≥ $10,000 balance qualifies for a $20,000 loan).</p>
      <div className="chat" aria-live="polite">
        {messages.map((m, i) => <div key={i} className={"msg " + m.role}>{m.text}</div>)}
        {busy && <div className="msg bot">Thinking…</div>}
        <div ref={end} />
      </div>
      <div className="chips">{SUGGESTIONS.map((c) => <button key={c} onClick={() => onSend(c)} disabled={busy}>{c}</button>)}</div>
      <form className="chatbox" onSubmit={submit}>
        <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="e.g. Send $50 to account 1003" maxLength={1000} aria-label="Message" />
        <button className="btn" disabled={busy}>Send</button>
      </form>
    </div>
  );
}
