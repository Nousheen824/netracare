import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, Appt, User } from "../api";
import { Alert, Field, handleErr, todayIso } from "./common";
import PatientSummary from "./PatientSummary";

export default function DoctorView({ user, onAuthLost }: { user: User; onAuthLost: () => void }) {
  const [date, setDate] = useState(todayIso());
  const [appts, setAppts] = useState<Appt[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [completing, setCompleting] = useState<Appt | null>(null);
  const [note, setNote] = useState("");
  const [open, setOpen] = useState<Appt | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setAppts(null);
    try { setAppts(await api<Appt[]>(`/appointments?date=${date}&doctor_id=${user.doctor_id}`)); }
    catch (e) { handleErr(e, onAuthLost, setErr); setAppts([]); }
  }, [date, user.doctor_id, onAuthLost]);
  useEffect(() => { load(); }, [load]);

  async function complete(e: FormEvent) {
    e.preventDefault(); setErr(null); setSaving(true);
    try {
      await api(`/appointments/${completing!.appointment_id}/complete`, { method: "POST", body: { doctor_note: note } });
      setCompleting(null); setNote(""); setOpen(null); load();
    } catch (e) { handleErr(e, onAuthLost, setErr); } finally { setSaving(false); }
  }

  return (
    <>
    <section className="card">
      <h2>My schedule</h2>
      <Field label="Day"><input type="date" value={date} onChange={e => { setDate(e.target.value); setCompleting(null); setOpen(null); }} /></Field>
      <Alert msg={err} />
      {appts === null ? <p className="muted">Loading…</p> : appts.length === 0 ? <p className="muted">No appointments on this day.</p> : (
        <div className="scroll"><table>
          <thead><tr><th>Time</th><th>Patient</th><th>Speciality</th><th>Visit</th><th>Reason</th><th>Status</th><th></th></tr></thead>
          <tbody>{appts.map(a => (
            <tr key={a.appointment_id}>
              <td>{a.start_time}–{a.end_time}</td><td>{a.status === "cancelled" ? a.patient_name
                : <button type="button" className="link" onClick={() => setOpen(a)}>{a.patient_name}</button>}</td><td>{a.speciality}</td>
              <td>{a.visit_type === "new" ? "New" : "Follow-up"}</td>
              <td className="wrap">{a.urgent && <span className="badge urgent">Urgent</span>} {a.reason}</td>
              <td><span className={"badge " + a.status}>{a.status}</span></td>
              <td>{a.status === "booked" && <button className="primary" onClick={() => { setCompleting(a); setNote(""); setErr(null); }}>Mark completed</button>}</td>
            </tr>))}</tbody>
        </table></div>)}
      {completing && (
        <form onSubmit={complete}>
          <label className="field">
            <span>Doctor's note for {completing.patient_name} at {completing.start_time} (required)</span>
            <textarea value={note} onChange={e => setNote(e.target.value)} rows={4} maxLength={2000} required autoFocus />
          </label>
          <button className="primary" disabled={!note.trim() || saving}>Save note and complete</button>{" "}
          <button type="button" onClick={() => setCompleting(null)}>Back</button>
        </form>)}
    </section>
    {open && <PatientSummary key={open.appointment_id} patientId={open.patient_id} name={open.patient_name}
      onClose={() => setOpen(null)} onAuthLost={onAuthLost} />}
    </>
  );
}
