import { useEffect, useState } from "react";
import { api } from "../api";
import { Alert, handleErr } from "./common";

interface Fact { fact: string; caveat: string }

export default function FactCard({ onAuthLost }: { onAuthLost: () => void }) {
  const [fact, setFact] = useState<Fact | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function load(previous = "") {
    setBusy(true); setErr(null);
    try { setFact(await api<Fact>("/fact-of-the-day?" + new URLSearchParams({ previous }))); }
    catch (e) { handleErr(e, onAuthLost, setErr); }
    finally { setBusy(false); }
  }
  useEffect(() => { load(); /* eslint-disable-next-line */ }, []);

  return (
    <section className="card">
      <h2>Fact of the Day</h2>
      {fact ? <><p>{fact.fact}</p><p className="note"><small>{fact.caveat}</small></p></>
        : busy && <p className="muted">Loading…</p>}
      <Alert msg={err} />
      <button type="button" disabled={busy} onClick={() => load(fact?.fact)}>{busy ? "Loading…" : "Refresh"}</button>
    </section>
  );
}