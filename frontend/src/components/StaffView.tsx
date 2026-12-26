import { useCallback, useEffect, useState } from "react";
import { api, Appt, Doctor } from "../api";
import Approvals from "./Approvals";
import BookingForm from "./BookingForm";
import SearchDebug from "./SearchDebug";
import UrgentCases from "./UrgentCases";
import { Alert, Field, fmtDate, handleErr } from "./common";

interface P { patient_id: string; name: string; mobile: string }

export default function StaffView({ onAuthLost }: { onAuthLost: () => void }) {
  const [doctors, setDoctors] = useState<Doctor[]>([]);
  const [patients, setPatients] = useState<P[]>([]);
  const [appts, setAppts] = useState<Appt[] | null>(null);
  const [fDate, setFDate] = useState("");
  const [fDoctor, setFDoctor] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [walkIn, setWalkIn] = useState(false);
  const [patientId, setPatientId] = useState("");
  const [walkInName, setWalkInName] = useState("");
  const [walkInMobile, setWalkInMobile] = useState("");
  const [version, setVersion] = useState(0);

  const load = useCallback(async () => {
    try {
      const q = new URLSearchParams();
      if (fDate) q.set("date", fDate);
      if (fDoctor) q.set("doctor_id", fDoctor);
      setAppts(await api<Appt[]>("/appointments?" + q));
    } catch (e) { handleErr(e, onAuthLost, setErr); }
  }, [fDate, fDoctor, onAuthLost]);

  const loadPatients = () => api<P[]>("/patients").then(setPatients).catch(e => handleErr(e, onAuthLost, setErr));
  useEffect(() => { api<Doctor[]>("/doctors").then(setDoctors); loadPatients(); /* eslint-disable-next-line */ }, []);
  useEffect(() => { load(); }, [load]);

  async function cancel(a: Appt) {
    setErr(null);
    try { await api(`/appointments/${a.appointment_id}/cancel`, { method: "POST" }); load(); setVersion(v => v + 1); }
    catch (e) { handleErr(e, onAuthLost, setErr); }
  }

  return (
    <>
      <UrgentCases version={version} onAuthLost={onAuthLost} />
      <Approvals version={version} onDecided={load} onAuthLost={onAuthLost} />
      <SearchDebug onAuthLost={onAuthLost} />
      <section className="card">
        <h2>Book for a patient</h2>
        <label className="check"><input type="checkbox" checked={walkIn} onChange={e => setWalkIn(e.target.checked)} /> Walk-in (new patient)</label>
        <div className="grid">
          {walkIn ? <>
            <Field label="Patient name"><input value={walkInName} onChange={e => setWalkInName(e.target.value)} /></Field>
            <Field label="Mobile (10 digits)"><input value={walkInMobile} onChange={e => setWalkInMobile(e.target.value)} inputMode="numeric" /></Field>
          </> : (
            <Field label="Patient">
              <select value={patientId} onChange={e => setPatientId(e.target.value)}>
                <option value="">Choose a patient…</option>
                {patients.map(p => <option key={p.patient_id} value={p.patient_id}>{p.name} ({p.mobile})</option>)}
              </select>
            </Field>)}
        </div>
      </section>
      <BookingForm doctors={doctors} onAuthLost={onAuthLost} staff={{ patientId, walkIn, walkInName, walkInMobile }}
        onBooked={() => { load(); loadPatients(); setVersion(v => v + 1); }} />

      <section className="card">
        <h2>All appointments</h2>
        <div className="grid">
          <Field label="Day"><input type="date" value={fDate} onChange={e => setFDate(e.target.value)} /></Field>
          <Field label="Doctor">
            <select value={fDoctor} onChange={e => setFDoctor(e.target.value)}>
              <option value="">All doctors</option>
              {doctors.map(d => <option key={d.doctor_id} value={d.doctor_id}>{d.name}</option>)}
            </select>
          </Field>
        </div>
        <Alert msg={err} />
        {appts === null ? <p className="muted">Loading…</p> : appts.length === 0 ? <p className="muted">No appointments match.</p> : (
          <div className="scroll"><table>
            <thead><tr><th>Date</th><th>Time</th><th>Patient</th><th>Doctor</th><th>Speciality</th><th>Visit</th><th>Reason</th><th>Status</th><th></th></tr></thead>
            <tbody>{appts.map(a => (
              <tr key={a.appointment_id}>
                <td>{fmtDate(a.date)}</td><td>{a.start_time}–{a.end_time}</td><td>{a.patient_name}</td><td>{a.doctor_name}</td>
                <td>{a.speciality}</td><td>{a.visit_type === "new" ? "New" : "Follow-up"}</td>
                <td className="wrap">{a.urgent && <span className="badge urgent">Urgent</span>} {a.reason}</td>
                <td><span className={"badge " + a.status}>{a.status}</span></td>
                <td>{a.status === "booked" && <button onClick={() => cancel(a)} aria-label={`Cancel ${a.patient_name} on ${a.date} at ${a.start_time}`}>Cancel</button>}</td>
              </tr>))}</tbody>
          </table></div>)}
      </section>
    </>
  );
}

