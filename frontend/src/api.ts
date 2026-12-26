// Thin fetch wrapper. No clinic rules here: refusals come back from the server
// as {code, message} and are shown verbatim.
export const API = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export interface User { role: "patient" | "doctor" | "staff"; name: string; patient_id?: string; doctor_id?: string }
export interface Doctor { doctor_id: string; name: string; specialities: string[] }
export interface Appt {
  appointment_id: string; patient_id: string; patient_name: string; doctor_id: string; doctor_name: string;
  speciality: string; visit_type: string; date: string; start_time: string; end_time: string; status: string;
  reason?: string | null; doctor_note?: string | null; urgent?: boolean;
  request?: { action: "cancel" | "reschedule"; status: "pending" | "approved" | "rejected";
    date?: string | null; start_time?: string | null };
}
export interface Slot { start: string; end: string }
export class ApiError extends Error {
  constructor(public code: string, message: string, public emergency?: string) { super(message); }
}

let token: string | null = null;
export const setToken = (t: string | null) => { token = t; };

export async function api<T>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API + path, {
      method: opts.method ?? "GET",
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
  } catch {
    throw new ApiError("NETWORK", "Cannot reach the clinic server. Please check it is running and try again.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(data.code ?? "ERROR", data.message ?? "Something went wrong.", data.emergency);
  return data as T;
}
