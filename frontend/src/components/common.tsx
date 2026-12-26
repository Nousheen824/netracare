import { ReactNode } from "react";
import { ApiError } from "../api";

export const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** Backend refusal text, verbatim, in a visible alert. */
export function Alert({ msg, kind = "error" }: { msg: string | null; kind?: "error" | "ok" }) {
  if (!msg) return null;
  return <div className={`alert ${kind}`} role={kind === "error" ? "alert" : "status"}>{msg}</div>;
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="field"><span>{label}</span>{children}</label>;
}

/** Show the server's message; if the session is gone, go back to login. */
export function handleErr(e: unknown, onAuthLost: () => void, set: (m: string) => void) {
  if (e instanceof ApiError && e.code === "UNAUTHENTICATED") onAuthLost();
  else set(errMsg(e));
}

export const fmtDate = (d: string) =>
  new Date(d + "T00:00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });

export const todayIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
