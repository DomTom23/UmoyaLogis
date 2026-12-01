import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { api } from "./api";
import type { Account, Config, RegistrationMode, RegistrationSettings } from "./types";

/** Zarządzanie kontami (administrator): nowe konto, rola, format ustawień, wyłączenie, reset hasła. */
export function AccountsDialog({ formats, onClose, notify }: {
  formats: Config["formats"]; onClose: () => void; notify: (level: "ok" | "warn" | "err", text: string) => void;
}) {
  const [users, setUsers] = useState<Account[]>([]);
  const [nu, setNu] = useState({ username: "", display_name: "", password: "", role: "user" });
  const [reg, setReg] = useState<RegistrationSettings | null>(null);
  const load = () => {
    api.registrationSettings().then(setReg).catch(() => undefined);
    return api.users().then(setUsers).catch((e) => notify("err", e.message));
  };
  useEffect(() => { load(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); notify("ok", ok); await load(); } catch (e) { notify("err", e instanceof Error ? e.message : String(e)); }
  };
  return (
    <div className="modal-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide">
        <header><h2>Konta użytkowników</h2><button className="icon-btn" onClick={onClose}><X size={18} /></button></header>
        <p className="small muted">Nazwa konta jest podpisem zmian i dyspozytorem dodawanych zleceń. Każde konto ma własny format ustawień
          (koszty, paliwo, silnik tras) - zapisuje się w nim automatycznie.</p>
        {reg && (
          <div className="reg-box">
            <label className="field">Zakładanie kont przez użytkowników
              <select value={reg.mode} onChange={(e) => act(() => api.setRegistration(e.target.value as RegistrationMode), "Zmieniono tryb rejestracji.")}>
                <option value="approval">z zatwierdzeniem przez administratora</option>
                <option value="code">z kodem firmy (konto działa od razu)</option>
                <option value="closed">wyłączone</option>
              </select></label>
            {reg.mode === "code" && !reg.code_set && <div className="alert warn">Na serwerze nie ustawiono APP_PASSWORD (kodu firmy) - rejestracja z kodem nie zadziała.</div>}
            <p className="small muted">Kod firmy to hasło serwera (APP_PASSWORD z pliku .env).</p>
          </div>
        )}
        {users.some((u) => u.pending) && (
          <>
            <h3>Oczekują na zatwierdzenie</h3>
            <table className="mini">
              <thead><tr><th>Login</th><th>Imię i nazwisko</th><th>Założone</th><th /></tr></thead>
              <tbody>
                {users.filter((u) => u.pending).map((u) => (
                  <tr key={u.id}>
                    <td><b>{u.username}</b></td><td>{u.display_name}</td><td className="small muted">{u.created_at?.replace("T", " ")}</td>
                    <td className="nowrap">
                      <button className="btn-sm" onClick={() => act(() => api.patchUser(u.id, { active: true }), `Zatwierdzono konto ${u.username}.`)}>Zatwierdź</button>{" "}
                      <button className="btn-sm" onClick={() => confirm(`Odrzucić i usunąć konto ${u.username}?`) && act(() => api.rejectUser(u.id), "Konto odrzucone.")}>Odrzuć</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        <table className="mini">
          <thead><tr><th>Login</th><th>Imię i nazwisko</th><th>Rola</th><th>Format ustawień</th><th>Ostatnie logowanie</th><th /></tr></thead>
          <tbody>
            {users.filter((u) => !u.pending).map((u) => (
              <tr key={u.id} className={u.active ? "" : "off"}>
                <td><b>{u.username}</b></td>
                <td><input defaultValue={u.display_name} onBlur={(e) => e.target.value !== u.display_name && act(() => api.patchUser(u.id, { display_name: e.target.value }), "Zapisano nazwę.")} /></td>
                <td><select value={u.role} onChange={(e) => act(() => api.patchUser(u.id, { role: e.target.value }), "Zmieniono rolę.")}>
                  <option value="user">użytkownik</option><option value="admin">administrator</option></select></td>
                <td><input list="fmts" defaultValue={u.format_name} onBlur={(e) => e.target.value !== u.format_name && act(() => api.patchUser(u.id, { format_name: e.target.value }), "Zmieniono format ustawień.")} /></td>
                <td className="small muted">{u.last_login?.replace("T", " ") ?? "—"}</td>
                <td className="nowrap">
                  <button className="btn-sm" onClick={() => { const p = prompt(`Nowe hasło dla ${u.username} (min. 8 znaków):`); if (p) act(() => api.patchUser(u.id, { password: p }), "Hasło zmienione."); }}>Hasło</button>{" "}
                  <button className="btn-sm" onClick={() => act(() => api.patchUser(u.id, { active: !u.active }), u.active ? "Konto wyłączone." : "Konto włączone.")}>{u.active ? "Wyłącz" : "Włącz"}</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <datalist id="fmts">{formats.map((f) => <option key={f} value={f} />)}</datalist>
        <h3>Nowe konto</h3>
        <div className="form-grid">
          <label className="field">Login<input value={nu.username} onChange={(e) => setNu({ ...nu, username: e.target.value })} /></label>
          <label className="field">Imię i nazwisko<input value={nu.display_name} onChange={(e) => setNu({ ...nu, display_name: e.target.value })} /></label>
          <label className="field">Hasło początkowe (min. 8 znaków)<input type="password" value={nu.password} onChange={(e) => setNu({ ...nu, password: e.target.value })} /></label>
          <label className="field">Rola<select value={nu.role} onChange={(e) => setNu({ ...nu, role: e.target.value })}>
            <option value="user">użytkownik</option><option value="admin">administrator</option></select></label>
        </div>
        <footer>
          <button className="btn primary" disabled={!nu.username || !nu.display_name || nu.password.length < 8}
                  onClick={() => act(async () => { await api.createUser(nu); setNu({ username: "", display_name: "", password: "", role: "user" }); }, "Utworzono konto.")}>Dodaj konto</button>
        </footer>
      </div>
    </div>
  );
}

export function PasswordDialog({ onClose, notify }: { onClose: () => void; notify: (level: "ok" | "warn" | "err", text: string) => void }) {
  const [o, setO] = useState(""), [n, setN] = useState(""), [n2, setN2] = useState("");
  return (
    <div className="modal-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal">
        <header><h2>Zmiana hasła</h2><button className="icon-btn" onClick={onClose}><X size={18} /></button></header>
        <label className="field">Obecne hasło<input type="password" value={o} onChange={(e) => setO(e.target.value)} /></label>
        <label className="field">Nowe hasło (min. 8 znaków)<input type="password" value={n} onChange={(e) => setN(e.target.value)} /></label>
        <label className="field">Powtórz nowe hasło<input type="password" value={n2} onChange={(e) => setN2(e.target.value)} /></label>
        <footer>
          <button className="btn primary" disabled={!o || n.length < 8 || n !== n2}
                  onClick={async () => { try { await api.changePassword(o, n); notify("ok", "Hasło zmienione."); onClose(); } catch (e) { notify("err", e instanceof Error ? e.message : String(e)); } }}>Zmień hasło</button>
        </footer>
      </div>
    </div>
  );
}
