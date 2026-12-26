import { FormEvent, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { errMsg } from "./common";

interface Source { source: string; section: string }
interface Reply { reply: string; sources: Source[]; kind: "answer" | "unknown" | "emergency" | "error"; emergency?: boolean }
interface Msg { role: "user" | "assistant"; content: string; kind?: Reply["kind"]; sources?: Source[] }

const MAX = 500;
const HISTORY = 6;

/** Patient chat. The conversation lives in this component's state only: it is gone after
 *  "New chat", a page reload or logging out (PatientView unmounts). Nothing is stored in the browser. */
export default function ChatPanel({ onAuthLost }: { onAuthLost: () => void }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [urgent, setUrgent] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  useEffect(() => { bottom.current?.scrollIntoView?.({ block: "nearest" }); }, [msgs, busy]);

  async function send(e: FormEvent) {
    e.preventDefault();
    const message = text.trim();
    if (!message || busy) return;
    // The last 6 messages the patient has seen answered. Notices (errors, emergencies) are not conversation.
    const history = msgs.filter(m => m.kind !== "error" && m.kind !== "emergency").slice(-HISTORY)
      .map(m => ({ role: m.role, content: m.content }));
    setMsgs(m => [...m, { role: "user", content: message }]);
    setText(""); setBusy(true); setNotice(null);
    try {
      const r = await api<Reply>("/chat", { method: "POST", body: { message, history } });
      if (r.kind === "emergency") setUrgent(r.reply);
      if (r.kind === "error") setNotice(r.reply);
      else setMsgs(m => [...m, { role: "assistant", content: r.reply, kind: r.kind, sources: r.sources }]);
    } catch (err) {
      if (err instanceof ApiError && err.code === "UNAUTHENTICATED") onAuthLost();
      else setNotice(errMsg(err));
    } finally { setBusy(false); }
  }

  function newChat() { setMsgs([]); setText(""); setNotice(null); setUrgent(null); }

  return (
    <section className="card chat" aria-labelledby="chat-h">
      <div className="chat-head">
        <h2 id="chat-h">Ask NetraCare</h2>
        <button type="button" onClick={newChat}>New chat</button>
      </div>
      <p className="muted chat-note">Answers come from NetraCare's clinic documents. This chat cannot book appointments or
        give medical advice; use the Book page to book.</p>
      {urgent && <div className="alert emergency" role="alert">{urgent}</div>}
      <div className="chat-log" role="log" aria-live="polite" aria-label="Conversation">
        {msgs.length === 0 && <p className="muted">Try: “What time does the clinic open on Saturday?”</p>}
        {msgs.map((m, i) => (
          <div key={i} className={`bubble ${m.role}${m.kind === "emergency" ? " emergency" : ""}`}>
            <div>{m.content}</div>
            {m.sources && m.sources.length > 0 &&
              <small className="sources">Sources: {m.sources.map(s => `${s.source} › ${s.section}`).join("; ")}</small>}
          </div>))}
        {busy && <div className="bubble assistant muted">Thinking…</div>}
        <div ref={bottom} />
      </div>
      {notice && <div className="notice" role="status">{notice}</div>}
      <form onSubmit={send} className="chat-form">
        <label className="sr" htmlFor="chat-input">Your message</label>
        <textarea id="chat-input" value={text} maxLength={MAX} rows={2} placeholder="Type your question…"
          onChange={e => setText(e.target.value)}
          onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} />
        <div className="chat-bar">
          <small className="muted" aria-live="off">{text.length}/{MAX}</small>
          <button className="primary" type="submit" disabled={busy || !text.trim()}>{busy ? "Waiting…" : "Send"}</button>
        </div>
      </form>
    </section>
  );
}

