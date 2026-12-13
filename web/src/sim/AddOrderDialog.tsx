import { useEffect, useState } from "react";
import type { SimOrder } from "./types";

const num = (s: string): number | null => { const n = Number(s.replace(",", ".")); return s.trim() !== "" && Number.isFinite(n) ? n : null; };

/** Ręczne dodanie zlecenia do tabeli (jak „dodaj wiersz” w tabeli Symulatora w Streamlicie). */
export function AddOrderDialog({ onClose, onAdd, tpl = 1.75 }: { onClose: () => void; onAdd: (o: Partial<SimOrder>) => void; tpl?: number }) {
  const [f, setF] = useState({ client: "", sc: "", sp: "", sct: "", ec: "", ep: "", ect: "", load: "", unload: "", ldm: "", wt: "", km: "", price: "" });
  const set = (k: keyof typeof f, v: string) => setF((p) => ({ ...p, [k]: v }));
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  const ok = f.sc.trim().length === 2 && f.sp.trim() && f.ec.trim().length === 2 && f.ep.trim();
  const k = tpl > 0 ? tpl : 1.75;                                       // 1 LDM = tpl t (ustawienie wspólne): podane tylko LDM albo tylko waga - drugie wyliczamy
  const r2 = (x: number) => Math.round(x * 100) / 100;
  const submit = () => ok && onAdd({
    client: f.client.trim(), start_country: f.sc.trim().toUpperCase(), start_postal: f.sp.trim(), start_city: f.sct.trim(),
    end_country: f.ec.trim().toUpperCase(), end_postal: f.ep.trim(), end_city: f.ect.trim(), load_date: f.load || null, unload_date: f.unload || null,
    ldm: num(f.ldm) ?? (num(f.wt) != null ? r2(num(f.wt)! / k) : 13.6), weight_t: num(f.wt) ?? (num(f.ldm) != null ? r2(num(f.ldm)! * k) : 24),
    distance_km: num(f.km), price_eur: num(f.price), source: "Ręcznie",
  });
  const input = (k: keyof typeof f, label: string, extra: Record<string, unknown> = {}) =>
    <label className="field">{label}<input value={f[k]} onChange={(e) => set(k, e.target.value)} autoFocus={k === "client"} {...extra} /></label>;
  return (
    <div className="modal-shade" onClick={onClose}>
      <div className="modal wide" role="dialog" aria-modal="true" aria-label="Dodaj zlecenie" onClick={(e) => e.stopPropagation()}>
        <header><h2>Dodaj zlecenie</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij">✕</button></header>
        <p className="small muted">Potrzebne są kraj i kod pocztowy załadunku oraz rozładunku. Puste LDM i waga oznaczają cały pojazd (13,6 LDM / 24 t); gdy podasz tylko jedno z nich, drugie wyliczymy (1 LDM = {String(k).replace(".", ",")} t).</p>
        <div className="form-grid">
          {input("client", "Zleceniodawca")}
          {input("sc", "Kraj załadunku", { maxLength: 2, placeholder: "DE" })}{input("sp", "Kod załadunku", { placeholder: "20095" })}{input("sct", "Miasto załadunku")}
          {input("ec", "Kraj rozładunku", { maxLength: 2, placeholder: "FR" })}{input("ep", "Kod rozładunku", { placeholder: "75001" })}{input("ect", "Miasto rozładunku")}
          {input("load", "Data załadunku", { type: "date" })}{input("unload", "Data rozładunku", { type: "date" })}
          {input("ldm", "LDM", { inputMode: "decimal" })}{input("wt", "Waga (t)", { inputMode: "decimal" })}
          {input("km", "Dystans (km)", { inputMode: "decimal" })}{input("price", "Cena (EUR)", { inputMode: "decimal" })}
        </div>
        <footer><button className="btn" onClick={onClose}>Anuluj</button><button className="btn primary" disabled={!ok} onClick={submit}>Dodaj</button></footer>
      </div>
    </div>
  );
}
