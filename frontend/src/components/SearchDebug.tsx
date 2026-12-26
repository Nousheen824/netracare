import { FormEvent, useState } from "react";
import { api } from "../api";
import { Alert, handleErr } from "./common";

interface Hit { source: string; section: string; chunk_id: string; score: number }
interface Result { query: string; keyword: Hit[]; vector: Hit[]; hybrid: Hit[] }

const COLS: { key: keyof Omit<Result, "query">; title: string; hint: string }[] = [
  { key: "keyword", title: "Keyword (BM25)", hint: "score = BM25" },
  { key: "vector", title: "Vector", hint: "score = cosine similarity" },
  { key: "hybrid", title: "Hybrid (used by the chat)", hint: "score = rank fusion" },
];

/** Staff: which chunks does each search find for a question? Check here first when an answer looks wrong. */
export default function SearchDebug({ onAuthLost }: { onAuthLost: () => void }) {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function run(e: FormEvent) {
    e.preventDefault();
    if (!q.trim()) return;
    setBusy(true); setErr(null);
    try { setRes(await api<Result>("/staff/search-debug?" + new URLSearchParams({ q: q.trim() }))); }
    catch (x) { setRes(null); handleErr(x, onAuthLost, setErr); }
    finally { setBusy(false); }
  }

  return (
    <section className="card" aria-labelledby="sd-h">
      <h2 id="sd-h">Search debug</h2>
      <form onSubmit={run} className="sd-form">
        <label className="sr" htmlFor="sd-q">Question to search for</label>
        <input id="sd-q" value={q} maxLength={500} onChange={e => setQ(e.target.value)} placeholder="Type a patient question…" />
        <button className="primary" type="submit" disabled={busy || !q.trim()}>{busy ? "Searching…" : "Search"}</button>
      </form>
      <Alert msg={err} />
      {res && (
        <div className="sd-cols">
          {COLS.map(c => (
            <div key={c.key}>
              <h3>{c.title}</h3>
              <small className="muted">{c.hint}</small>
              {res[c.key].length === 0 ? <p className="muted">No match.</p> : (
                <ol className="sd-list">
                  {res[c.key].map(h => (
                    <li key={h.chunk_id}><strong>{h.source}</strong> › {h.section} <span className="muted">({h.score})</span></li>))}
                </ol>)}
            </div>))}
        </div>)}
    </section>
  );
}
