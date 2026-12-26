import { useCallback, useEffect, useState } from "react";
import { api, Appt } from "../api";
import { Alert, fmtDate, handleErr } from "./common";

interface Request {
  id: number; action: "cancel" | "reschedule"; date?: string | null; start_time?: string | null;
  new_doctor_name?: string | null; appointment: Appt;
}

/** Patients' late cancel and reschedule requests. `version` changes when appointments change elsewhere. */
export default function Approvals({ version, onDecided, onAuthLost }:
  { version: number; onDecided: () => void; onAuthLost: () => void }) {
  const [requests, setRequests] = useState<Request[]>([]);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setRequests(await api<Request[]>("/staff/approvals")); } catch (e) { handleErr(e, onAuthLost, setErr); }
  }, [onAuthLost]);
  useEffect(() => { load(); }, [load, version]);

  async function decide(r: Request, choice: "approve" | "reject") {
    setErr(null);
    try { await api(`/staff/approvals/${r.id}/${choice}`, { method: "POST" }); onDecided(); }
    catch (e) { handleErr(e, onAuthLost, setErr); } // e.g. the new time was taken meanwhile
    load();
  }

  return (
    <section className="card">
      <div className="chat-head">
        <h2>Approvals</h2>
        <button type="button" onClick={() => { setErr(null); load(); }}>Refresh</button>
      </div>
      <Alert msg={err} />
      {requests.length === 0 ? <p className="muted">No requests are waiting.</p> : (
        <div className="scroll"><table>
          <thead><tr><th>Patient</th><th>Appointment</th><th>Request</th><th></th></tr></thead>
          <tbody>{requests.map(r => (
            <tr key={r.id}>
              <td>{r.appointment.patient_name}</td>
              <td>{fmtDate(r.appointment.date)} {r.appointment.start_time}, {r.appointment.doctor_name}</td>
              <td>{r.action === "cancel" ? "Cancel" : `Move to ${fmtDate(r.date!)} ${r.start_time}, ${r.new_doctor_name}`}</td>
              <td>
                <button onClick={() => decide(r, "approve")} aria-label={`Approve for ${r.appointment.patient_name}`}>Approve</button>{" "}
                <button onClick={() => decide(r, "reject")} aria-label={`Reject for ${r.appointment.patient_name}`}>Reject</button>
              </td>
            </tr>))}</tbody>
        </table></div>)}
    </section>
  );
}
