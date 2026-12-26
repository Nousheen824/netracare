import { FormEvent, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { errMsg } from "./common";

interface Source { source: string; section: string }
interface Reply {
  reply: string; sources: Source[]; kind: "answer" | "unknown" | "emergency" | "error";
  emergency?: boolean; pending_action?: string;
}
interface Msg { role: "user" | "assistant"; content: string; kind?: Reply["kind"]; sources?: Source[] }

const MAX = 500;
const newThread = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;

/** Patient chat. The server keeps the conversation under `thread`; "New chat", a reload or logging
 *  out (PatientView unmounts) starts a new one. Nothing is changed until Confirm is pressed. */
export default function ChatPanel({ onAuthLost, onChanged }: { onAuthLost: () => void; onChanged: () => void }) {
  const [thread, setThread] = useState(newThread);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [urgent, setUrgent] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const current = useRef(thread);
  const bottom = useRef<HTMLDivElement>(null);
  useEffect(() => { bottom.current?.scrollIntoView?.({ block: "nearest" }); }, [msgs, busy, pending]);

  async function post(body: { message: string } | { confirm: boolean }) {
    setBusy(true); setNotice(null); setPending(null);
    try {
      const r = await api<Reply>("/chat", { method: "POST", body: { thread_id: thread, ...body } });
      if (current.current !== thread) return; // "New chat" was pressed while waiting
      if (r.kind === "emergency") setUrgent(r.reply);
      if (r.kind === "error") setNotice(r.reply);
      else if (r.reply) setMsgs(m => [...m, { role: "assistant", content: r.reply, kind: r.kind, sources: r.sources }]);
      setPending(r.pending_action ?? null);
    } catch (err) {
      if (err instanceof ApiError && err.code === "UNAUTHENTICATED") onAuthLost();
      else setNotice(errMsg(err));
    } finally {
      setBusy(false);
      onChanged(); // the turn may have booked, moved or cancelled something
    }
  }

  function send(e: FormEvent) {
    e.preventDefault();
    const message = text.trim();
    if (!message || busy) return;
    setMsgs(m => [...m, { role: "user", content: message }]);
    setText("");
    post({ message });
  }

  function answer(confirm: boolean) {
    setMsgs(m => [...m, { role: "user", content: confirm ? "Confirm" : "No" }]);
    post({ confirm });
  }

  function newChat() {
    const next = newThread();
    current.current = next;
    setThread(next); setMsgs([]); setText(""); setNotice(null); setUrgent(null); setPending(null);
  }

  return (
    <section className="card chat" aria-labelledby="chat-h">
      <div className="chat-head">
        <h2 id="chat-h">Ask NetraCare</h2>
        <button type="button" onClick={newChat} disabled={busy}>New chat</button>
      </div>
      <p className="muted chat-note">Ask about the clinic, or ask for free times and book, move or cancel your
        appointment. Nothing changes until you press Confirm. This chat does not give medical advice.</p>
      {urgent && <div className="alert emergency" role="alert">{urgent}</div>}
      <div className="chat-log" role="log" aria-live="polite" aria-label="Conversation">
        {msgs.length === 0 && <p className="muted">Try: “Book me a general check-up on Friday morning.”</p>}
        {msgs.map((m, i) => (
          <div key={i} className={`bubble ${m.role}${m.kind === "emergency" ? " emergency" : ""}`}>
            <div style={{ whiteSpace: "pre-wrap" }}>{m.content}</div>
            {m.sources && m.sources.length > 0 &&
              <small className="sources">Sources: {m.sources.map(s => `${s.source} › ${s.section}`).join("; ")}</small>}
          </div>))}
        {pending && (
          <div className="notice" role="group" aria-label="Please confirm">
            <p><strong>{pending}</strong></p>
            <button type="button" className="primary" onClick={() => answer(true)}>Confirm</button>{" "}
            <button type="button" onClick={() => answer(false)}>No</button>
          </div>)}
        {busy && <div className="bubble assistant muted">Thinking…</div>}
        <div ref={bottom} />
      </div>
      {notice && <div className="notice" role="status">{notice}</div>}
      <form onSubmit={send} className="chat-form">
        <label className="sr" htmlFor="chat-input">Your message</label>
        <textarea id="chat-input" value={text} maxLength={MAX} rows={2} placeholder="Type your message…"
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
