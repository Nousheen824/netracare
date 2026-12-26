import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Alert, handleErr } from "./common";

interface Case {
  id: number; patient_name: string; patient_mobile: string; reason: string; category: string; why: string;
  created_at: string; appointment: string | null; source?: string;
}

/** Unseen red-flag cases. Reloads when `version` changes and every 15 seconds. */
export default function UrgentCases({ version, onAuthLost }: { version: number; onAuthLost: () => void }) {
  const [cases, setCases] = useState<Case[]>([]);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setCases(await api<Case[]>("/urgent-cases")); setErr(null); }
    catch (e) { handleErr(e, onAuthLost, setErr); }
  }, [onAuthLost]);
  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, [load, version]);

  async function seen(c: Case) {
    try { await api(`/urgent-cases/${c.id}/seen`, { method: "POST" }); load(); }
    catch (e) { handleErr(e, onAuthLost, setErr); }
  }

  return (
    <section className={"card" + (cases.length ? " urgent-box" : "")}>
      <h2>Urgent cases ({cases.length})</h2>
      <Alert msg={err} />
      {cases.length === 0 && <p className="muted">No unseen urgent cases.</p>}
      {cases.map(c => (
        <div key={c.id} className="alert error urgent-case">
          <div>
            {c.source === "chat" && <span className="badge urgent">From chat</span>} <strong>{c.patient_name}</strong> ({c.patient_mobile}) · {c.category.replace(/_/g, " ")} · {c.created_at.replace("T", " ")}
            <div>“{c.reason}”</div>
            <small>Why flagged: {c.why}</small><br />
            <small>{c.appointment ? `Appointment: ${c.appointment}` : (c.source === "chat" ? "Raised from the patient chat; no appointment." : "No appointment was booked.")}</small>
          </div>
          <button type="button" onClick={() => seen(c)}>Mark seen</button>
        </div>))}
    </section>
  );
}
