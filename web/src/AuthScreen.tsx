import { useState } from "react";
import { api } from "./api";
import type { SessionInfo } from "./types";

/** Adres powrotu po zalogowaniu (np. Kalkulator na innym porcie): tylko ta sama nazwa hosta albo ścieżka względna. */
export function nextUrl(): string | null {
  const n = new URLSearchParams(location.search).get("next");
  if (!n) return null;
  try {
    const u = new URL(n, location.origin);
    return u.hostname === location.hostname ? u.toString() : null;
  } catch { return null; }
}

/** Logowanie albo - gdy nie ma jeszcze kont - założenie konta administratora. */
export function AuthScreen({ session, onDone }: { session: SessionInfo; onDone: () => void }) {
  const setup = session.mode === "setup";
  const regMode = session.registration ?? "approval";
  const [reg, setReg] = useState(false);                // formularz zakładania własnego konta
  const [waiting, setWaiting] = useState(false);        // konto założone, czeka na administratora
  const [f, setF] = useState({ setup_password: "", username: "", display_name: "", password: "", password2: "", code: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    if ((setup || reg) && f.password !== f.password2) { setErr("Hasła się różnią."); return; }
    setBusy(true);
    try {
      if (reg) {
        const r = await api.register({ username: f.username, display_name: f.display_name, password: f.password, code: f.code });
        if (r.pending) { setWaiting(true); setReg(false); setF({ ...f, password: "", password2: "", code: "" }); return; }
      } else if (setup) await api.setup({ setup_password: f.setup_password, username: f.username, display_name: f.display_name, password: f.password });
      else await api.login(f.username, f.password);
      const n = nextUrl();
      if (n) location.href = n; else onDone();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : String(e2));
    } finally { setBusy(false); }
  };
  const toggleReg = (on: boolean) => { setReg(on); setErr(""); setWaiting(false); setF({ ...f, password: "", password2: "", code: "" }); };
  return (
    <div className="boot">
      <form className="login card" onSubmit={submit}>
        <h2>🚛 Symulator tras LTL</h2>
        {waiting && <div className="alert ok">Konto „{f.username}” zostało założone i czeka na zatwierdzenie przez administratora.
          Zalogujesz się, gdy je zatwierdzi.</div>}
        {reg ? (
          <>
            <p className="small muted">Załóż własne konto. {regMode === "approval"
              ? "Administrator musi je zatwierdzić, zanim się zalogujesz."
              : "Potrzebny jest kod firmy (poda go administrator)."}</p>
            <label className="field">Login (bez spacji i polskich znaków)<input value={f.username} onChange={set("username")} autoFocus /></label>
            <label className="field">Imię i nazwisko (dyspozytor zleceń)<input value={f.display_name} onChange={set("display_name")} /></label>
            <label className="field">Hasło (min. 8 znaków)<input type="password" value={f.password} onChange={set("password")} autoComplete="new-password" /></label>
            <label className="field">Powtórz hasło<input type="password" value={f.password2} onChange={set("password2")} autoComplete="new-password" /></label>
            {regMode === "code" && <label className="field">Kod firmy<input type="password" value={f.code} onChange={set("code")} /></label>}
          </>
        ) : setup ? (
          <>
            <p className="small muted">Nie ma jeszcze żadnego konta. Utwórz konto administratora - potem dodasz kolejne osoby w menu „Konta”.</p>
            <label className="field">Hasło serwera (APP_PASSWORD z pliku .env; puste, jeśli nie ustawiono)
              <input type="password" value={f.setup_password} onChange={set("setup_password")} /></label>
            <label className="field">Login (bez spacji i polskich znaków)<input value={f.username} onChange={set("username")} autoFocus /></label>
            <label className="field">Imię i nazwisko (dyspozytor zleceń)<input value={f.display_name} onChange={set("display_name")} /></label>
            <label className="field">Hasło (min. 8 znaków)<input type="password" value={f.password} onChange={set("password")} /></label>
            <label className="field">Powtórz hasło<input type="password" value={f.password2} onChange={set("password2")} /></label>
          </>
        ) : (
          <>
            <input placeholder="Login" value={f.username} onChange={set("username")} autoFocus autoComplete="username" />
            <input type="password" placeholder="Hasło" value={f.password} onChange={set("password")} autoComplete="current-password" />
          </>
        )}
        <button className="btn primary" disabled={busy || !f.username || !f.password || (reg && (!f.display_name || (regMode === "code" && !f.code)))}>
          {reg ? "Załóż konto" : setup ? "Utwórz konto" : "Zaloguj"}</button>
        {err && <div className="alert warn">{err}</div>}
        {!setup && regMode !== "closed" && (
          reg ? <button type="button" className="link-btn" onClick={() => toggleReg(false)}>← Mam już konto</button>
              : <button type="button" className="link-btn" onClick={() => toggleReg(true)}>Nie masz konta? Załóż konto</button>)}
      </form>
    </div>
  );
}
