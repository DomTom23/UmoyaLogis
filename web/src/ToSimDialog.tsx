import { useState } from "react";
import { ArrowRight, X } from "lucide-react";
import { ApiError, toSimulator, type ToSimResult } from "./api";

/**
 * „Pracuj dalej w Symulatorze”: wariant trasy z Kalkulatora jako podstawa dalszej pracy. Dwa tryby: **dalej na podstawie wariantu** (zlecenia trasy są obowiązkowe w każdym wariancie
 * Symulatora, a nowe dobiera się z giełdy) albo **trasa powrotna** (start tam, gdzie wariant się kończy, powrót do bazy liczony w kosztach).
 */
export function ToSimDialog({ variantId, code, label, fmt, onClose, onDone }: {
  variantId: number; code: string; label: string; fmt: string; onClose: () => void; onDone: (r: ToSimResult, mode: "continue" | "return") => void;
}) {
  const [mode, setMode] = useState<"continue" | "return">("continue");
  const [country, setCountry] = useState(""), [postal, setPostal] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const go = async () => {
    setBusy(true); setError("");
    try {
      const back = postal.trim() ? { country: (country.trim() || "PL").toUpperCase(), postal: postal.trim() } : null;
      onDone(await toSimulator(variantId, { mode, format: fmt, return_to: back }), mode);
    } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); setBusy(false); }
  };
  return (
    <div className="modal-shade" onClick={onClose}>
      <div className="modal to-sim-dialog" role="dialog" aria-modal="true" aria-label="Pracuj dalej w Symulatorze" onClick={(e) => e.stopPropagation()}>
        <header><h2>Pracuj dalej w Symulatorze</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij"><X size={18} /></button></header>
        <p className="small muted">Trasa <b>{code}</b>{label ? ` (${label})` : ""} przejdzie do Symulatora jako podstawa dalszej pracy. Wczytane tam oferty zostają.</p>
        <div className="radio-cards" role="radiogroup" aria-label="Tryb przekazania">
          <label className={`radio-card ${mode === "continue" ? "on" : ""}`}>
            <input type="radio" name="to-sim-mode" checked={mode === "continue"} onChange={() => setMode("continue")} />
            <span><b>Dołóż zlecenia do tej trasy</b><br /><span className="small muted">Zlecenia trasy są obowiązkowe w każdym wariancie (jako zlecenia posiadane), start i data wyjazdu jak w trasie.
              Wklejasz nowe oferty, a Symulator dobiera do nich najlepsze zlecenia i liczy nowy ranking.</span></span>
          </label>
          <label className={`radio-card ${mode === "return" ? "on" : ""}`}>
            <input type="radio" name="to-sim-mode" checked={mode === "return"} onChange={() => setMode("return")} />
            <span><b>Znajdź trasę powrotną</b><br /><span className="small muted">Start w miejscu ostatniego rozładunku trasy, po jej zakończeniu. Symulator szuka zleceń w drodze powrotnej,
              a powrót do bazy jest w kosztach każdego wariantu.</span></span>
          </label>
        </div>
        <div className="origin-row nopad">
          <label className="field">Powrót do - kraj<input value={country} maxLength={2} onChange={(e) => setCountry(e.target.value.toUpperCase())} placeholder="PL" aria-label="Kraj powrotu" /></label>
          <label className="field">Powrót do - kod pocztowy<input value={postal} onChange={(e) => setPostal(e.target.value)} aria-label="Kod pocztowy powrotu"
                                                                 placeholder={mode === "return" ? "puste = baza auta" : "puste = bez powrotu"} /></label>
        </div>
        {error && <div className="alert warn" role="alert">{error}</div>}
        <footer><button className="btn" onClick={onClose}>Anuluj</button>
          <button className="btn primary" disabled={busy} onClick={() => void go()}><ArrowRight size={15} /> Otwórz w Symulatorze</button></footer>
      </div>
    </div>
  );
}
