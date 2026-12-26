import { useEffect, useState } from "react";
import { api } from "../api";
import { Alert, fmtDate, handleErr } from "./common";

interface Summary {
  summary: string;
  visits: { date: string; doctor_name: string; speciality: string; note: string | null }[];
}

export default function PatientSummary({ patientId, name, onClose, onAuthLost }:
  { patientId: string; name: string; onClose: () => void; onAuthLost: () => void }) {
  const [data, setData] = useState<Summary | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api<Summary>(`/doctor/patients/${patientId}/summary`).then(setData).catch(e => handleErr(e, onAuthLost, setErr));
  }, [patientId, onAuthLost]);

  return (
    <section className="card">
      <h2>{name}</h2>
      <button type="button" onClick={onClose}>Close</button>
      <Alert msg={err} />
      {!data ? !err && <p className="muted">Writing summary…</p> : <>
        <h3>AI summary of recorded notes. Check the notes below.</h3>
        <p className="summary">{data.summary}</p>
        <h3>Past notes</h3>
        {data.visits.length === 0 && <p className="muted">No previous visits on record.</p>}
        {data.visits.map((v, i) => (
          <div key={i}>
            <strong>{fmtDate(v.date)}</strong> · {v.doctor_name} · {v.speciality}
            <p>{v.note ?? "No note recorded."}</p>
          </div>))}
      </>}
    </section>
  );
}