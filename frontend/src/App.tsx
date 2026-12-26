import { useEffect, useState } from "react";
import { setToken, User } from "./api";
import Login from "./components/Login";
import PatientView from "./components/PatientView";
import StaffView from "./components/StaffView";
import DoctorView from "./components/DoctorView";

const KEY = "netracare-session";

export default function App() {
  const [user, setUser] = useState<User | null>(null);

  // Restore a saved session (storage can be blocked, so always try/catch).
  // The server token map is in memory, so a stale token just fails the first call and logs out.
  useEffect(() => {
    try {
      const s = localStorage.getItem(KEY);
      if (s) { const { token, user } = JSON.parse(s); setToken(token); setUser(user); }
    } catch { /* ignore */ }
  }, []);

  const onLogin = (token: string, u: User) => {
    setToken(token); setUser(u);
    try { localStorage.setItem(KEY, JSON.stringify({ token, user: u })); } catch { /* ignore */ }
  };
  const logout = () => {
    setToken(null); setUser(null);
    try { localStorage.removeItem(KEY); } catch { /* ignore */ }
  };

  if (!user) return <Login onLogin={onLogin} />;
  return (
    <>
      <header className="top">
        <h1>NetraCare</h1>
        <span>{user.name} ({user.role})</span>
        <button onClick={logout}>Log out</button>
      </header>
      <main>
        {user.role === "patient" && <PatientView onAuthLost={logout} />}
        {user.role === "staff" && <StaffView onAuthLost={logout} />}
        {user.role === "doctor" && <DoctorView user={user} onAuthLost={logout} />}
      </main>
    </>
  );
}


