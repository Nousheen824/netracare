import { FormEvent, useEffect, useState } from "react";
import { api, ApiError, Appt, Doctor, Slot } from "../api";
import { Alert, Field, handleErr, todayIso } from "./common";

interface Props {
  doctors: Doctor[];
  onAuthLost: () => void;
  onBooked: () => void;
  /** Staff only: who the booking is for. */
  staff?: { patientId: string; walkInName: string; walkInMobile: string; walkIn: boolean };
}

/** Pick doctor/speciality/visit/date, see the server's free slots, book one.
 *  Which slots exist is decided entirely by the backend. */
export default function BookingForm({ doctors, onAuthLost, onBooked, staff }: Props) {
  const [doctorId, setDoctorId] = useState("");
  const [speciality, setSpeciality] = useState("");
  const [visitType, setVisitType] = useState("new");
  const [date, setDate] = useState(todayIso());
  const [slots, setSlots] = useState<Slot[] | null>(null);
  const [reason, setReason] = useState<string | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [visitReason, setVisitReason] = useState("");
  const [emergency, setEmergency] = useState<string | null>(null);

  const doctor = doctors.find(d => d.doctor_id === doctorId);
  const pid = staff && !staff.walkIn ? staff.patientId : "";

  useEffect(() => { // when the doctor changes, default to their first speciality
    if (doctor && !doctor.specialities.includes(speciality)) setSpeciality(doctor.specialities[0] ?? "");
  }, [doctor, speciality]);

  async function loadSlots() {
    if (!doctorId || !speciality || !date) { setSlots(null); return; }
    try {
      const q = new URLSearchParams({ doctor_id: doctorId, date, speciality, visit_type: visitType });
      if (pid) q.set("patient_id", pid);
      const r = await api<{ slots: Slot[]; reason: string | null }>("/slots?" + q);
      setSlots(r.slots); setReason(r.reason); setChosen(null);
    } catch (e) { setSlots(null); handleErr(e, onAuthLost, setErr); }
  }
  useEffect(() => { setErr(null); loadSlots(); /* eslint-disable-next-line */ }, [doctorId, speciality, visitType, date, pid]);

  async function book(e: FormEvent) {
    e.preventDefault(); setErr(null); setOk(null); setEmergency(null); setBusy(true);
    try {
      const body: Record<string, unknown> = { doctor_id: doctorId, speciality, visit_type: visitType, date, start_time: chosen, reason: visitReason };
      if (staff) {
        if (staff.walkIn) { body.walk_in_name = staff.walkInName; body.walk_in_mobile = staff.walkInMobile; }
        else body.patient_id = staff.patientId;
      }
      const a = await api<Appt & { emergency?: string }>("/appointments", { method: "POST", body });
      setEmergency(a.emergency ?? null); setVisitReason("");
      setOk(`Booked: ${a.speciality} with ${a.doctor_name} on ${a.date} at ${a.start_time}.`);
    } catch (e) {
      if (e instanceof ApiError) setEmergency(e.emergency ?? null);
      handleErr(e, onAuthLost, setErr);
    } finally { setBusy(false); onBooked(); loadSlots(); }
  }

  return (
    <form onSubmit={book} className="card">
      <h2>Book an appointment</h2>
      <div className="grid">
        <Field label="Doctor">
          <select value={doctorId} onChange={e => setDoctorId(e.target.value)} required>
            <option value="">Choose a doctor…</option>
            {doctors.map(d => <option key={d.doctor_id} value={d.doctor_id}>{d.name} ({d.specialities.join(", ")})</option>)}
          </select>
        </Field>
        <Field label="Speciality">
          <select value={speciality} onChange={e => setSpeciality(e.target.value)} disabled={!doctor}>
            {/* all specialities are listed for the chosen doctor only */}
            {doctor?.specialities.map(s => <option key={s}>{s}</option>)}
          </select>
        </Field>
        <Field label="Visit type">
          <select value={visitType} onChange={e => setVisitType(e.target.value)}>
            <option value="new">New visit (20 min)</option>
            <option value="follow_up">Follow-up (10 min)</option>
          </select>
        </Field>
        <Field label="Date"><input type="date" value={date} onChange={e => setDate(e.target.value)} required /></Field>
      </div>

      <label className="field">
        <span>What is the reason for your visit?</span>
        <textarea value={visitReason} onChange={e => setVisitReason(e.target.value)} maxLength={300} rows={2} required />
        <small>{visitReason.length}/300</small>
      </label>

      <h3>Available times</h3>
      {!doctorId ? <p className="muted">Choose a doctor to see times.</p>
        : slots === null ? <p className="muted">Loading…</p>
        : slots.length === 0 ? <p className="muted">No free times. {reason}</p>
        : <div className="slots" role="radiogroup" aria-label="Available times">
            {slots.map(s => (
              <button type="button" key={s.start} role="radio" aria-checked={chosen === s.start}
                className={"slot" + (chosen === s.start ? " on" : "")} onClick={() => setChosen(s.start)}>
                {s.start}–{s.end}
              </button>
            ))}
          </div>}

      {doctorId && (
        <Field label="Or type a time (the clinic rules still apply)">
          <input type="time" step={600} value={chosen ?? ""} onChange={e => setChosen(e.target.value || null)} />
        </Field>)}

      {emergency && <div className="alert emergency" role="alert">{emergency}</div>}
      <Alert msg={err} />
      <Alert msg={ok} kind="ok" />
      <button className="primary" disabled={!chosen || !visitReason.trim() || busy}>{busy ? "Booking…" : chosen ? `Book ${chosen}` : "Choose a time"}</button>
    </form>
  );
}
