import { FormEvent, useEffect, useState } from "react";
import { api, Doctor, User } from "../api";
import { Alert, errMsg, Field } from "./common";

type Tab = "patient" | "doctor" | "staff";

export default function Login({ onLogin }: { onLogin: (t: string, u: User) => void }) {
  const [tab, setTab] = useState<Tab>("patient");
  const [mobile, setMobile] = useState("");
  const [name, setName] = useState("");
  const [doctorId, setDoctorId] = useState("");
  const [doctors, setDoctors] = useState<Doctor[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Doctor[]>("/doctors").then(d => { setDoctors(d); if (d.length) setDoctorId(d[0].doctor_id); })
      .catch(e => setErr(errMsg(e)));
  }, []);
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setBusy(true);
    try {
      const body = tab === "patient" ? { role: tab, mobile, name } : tab === "doctor" ? { role: tab, doctor_id: doctorId } : { role: tab, name };
      const r = await api<{ token: string; user: User }>("/login", { method: "POST", body });
      onLogin(r.token, r.user);
    } catch (e) { setErr(errMsg(e)); } finally { setBusy(false); }
  }

  return (
    <div className="login">
      <h1>NetraCare Eye Clinic</h1>
      <div role="tablist" className="tabs">
        {(["patient", "doctor", "staff"] as Tab[]).map(t => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => { setTab(t); setErr(null); }}>
            {t[0].toUpperCase() + t.slice(1)}
          </button>
        ))}
      </div>
      <form onSubmit={submit}>
        {tab === "patient" && <>
          <Field label="Mobile number"><input value={mobile} onChange={e => setMobile(e.target.value)} inputMode="numeric" required /></Field>
          <Field label="Full name"><input value={name} onChange={e => setName(e.target.value)} required /></Field>
        </>}
        {tab === "doctor" && (
          <Field label="Doctor">
            <select value={doctorId} onChange={e => setDoctorId(e.target.value)}>
              {doctors.map(d => <option key={d.doctor_id} value={d.doctor_id}>{d.name}</option>)}
            </select>
          </Field>
        )}
        {tab === "staff" && <Field label="Your name"><input value={name} onChange={e => setName(e.target.value)} required /></Field>}
        <Alert msg={err} />
        <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Log in"}</button>
      </form>
      <p className="note">Demo login only, not real security.</p>
    </div>
  );
}

