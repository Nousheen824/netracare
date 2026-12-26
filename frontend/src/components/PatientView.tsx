import { useCallback, useEffect, useState } from "react";
import { api, Appt, Doctor } from "../api";
import BookingForm from "./BookingForm";
import ChatPanel from "./ChatPanel";
import FactCard from "./FactCard";
import { Alert, fmtDate, handleErr } from "./common";

export default function PatientView({ onAuthLost }: { onAuthLost: () => void }) {
  const [doctors, setDoctors] = useState<Doctor[]>([]);
  const [appts, setAppts] = useState<Appt[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setAppts(await api<Appt[]>("/appointments")); } catch (e) { handleErr(e, onAuthLost, setErr); }
  }, [onAuthLost]);
  useEffect(() => { api<Doctor[]>("/doctors").then(setDoctors).catch(e => handleErr(e, onAuthLost, setErr)); load(); }, [load, onAuthLost]);

  async function cancel(a: Appt) {
    setErr(null); setSent(null);
    try {
      const r = await api<{ result?: string; message?: string }>(`/appointments/${a.appointment_id}/cancel`, { method: "POST" });
      if (r.result === "to_staff") setSent(r.message!); // inside 2 hours: Staff decide
      load();
    }
    catch (e) { handleErr(e, onAuthLost, setErr); }
  }

  return (
    <>
      <FactCard onAuthLost={onAuthLost} />
      <ChatPanel onAuthLost={onAuthLost} onChanged={load} />
      <section className="card">
        <h2>Our doctors</h2>
        <ul className="doctors">{doctors.map(d => <li key={d.doctor_id}><strong>{d.name}</strong> — {d.specialities.join(", ")}</li>)}</ul>
      </section>
      <BookingForm doctors={doctors} onAuthLost={onAuthLost} onBooked={load} />
      <section className="card">
        <h2>My appointments</h2>
        <Alert msg={err} />
        <Alert msg={sent} kind="ok" />
        {appts === null ? <p className="muted">Loading…</p> : appts.length === 0 ? <p className="muted">You have no appointments yet.</p> : (
          <div className="scroll"><table>
            <thead><tr><th>Date</th><th>Time</th><th>Doctor</th><th>Speciality</th><th>Visit</th><th>Reason</th><th>Status</th><th></th></tr></thead>
            <tbody>{appts.map(a => (
              <tr key={a.appointment_id}>
                <td>{fmtDate(a.date)}</td><td>{a.start_time}–{a.end_time}</td><td>{a.doctor_name}</td>
                <td>{a.speciality}</td><td>{a.visit_type === "new" ? "New" : "Follow-up"}</td>
                <td className="wrap">{a.reason}</td>
                <td><span className={"badge " + a.status}>{a.status}</span>
                  {a.request && <div className="muted">
                    {a.request.action === "cancel" ? "Cancellation" : `Move to ${fmtDate(a.request.date!)} ${a.request.start_time}`}
                    {a.request.status === "pending" ? ": waiting for Staff" : `: ${a.request.status} by Staff`}
                  </div>}</td>
                <td>{a.status === "booked" && <button onClick={() => cancel(a)} aria-label={`Cancel appointment on ${a.date} at ${a.start_time}`}>Cancel</button>}</td>
              </tr>))}</tbody>
          </table></div>)}
      </section>
    </>
  );
}

