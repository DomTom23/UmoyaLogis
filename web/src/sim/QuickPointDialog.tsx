import { useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import type { PointRow } from "./types";
import { badNumbers, badNumbersText, numberIn } from "../num";

const EMPTY = { country: "PL", postal: "", desc: "", date: "", ldm: "", weight: "", price: "", dc: "", dp: "", dd: "" };
const pl = (n: number) => String(n).replace(".", ",");

/** Opis punktu na liście: miejsce, a przy ładunku także LDM / tony / kwota i miejsce zrzutu. */
function describe(p: PointRow): string {
  const cargo = (p.ldm ?? 0) > 0 || (p.weight ?? 0) > 0;
  const parts = [`${p.country} ${p.postal}${p.desc ? ` (${p.desc})` : ""}`];
  if (cargo) {
    parts.push([p.ldm ? `${pl(p.ldm)} LDM` : "", p.weight ? `${pl(p.weight)} t` : "", p.price ? `${pl(p.price)} EUR` : ""].filter(Boolean).join(" · "));
    parts.push(`zrzut ${p.drop_country || p.country} ${p.drop_postal}`);
    if (p.date) parts.push(`odbiór ${p.date}`);
  }
  return parts.join(" · ");
}

/**
 * Szybkie dodanie punktu dodatkowego przy tabeli zleceń: wystarczą kraj i kod pocztowy (zwykły przystanek po drodze). Opcjonalnie data odbioru, LDM, waga i kwota -
 * wtedy to własny ładunek, który jedzie w każdym wariancie, więc trzeba podać miejsce zrzutu. Punkty wchodzą od razu (ranking liczy się od nowa), na liście można je usunąć.
 */
export function QuickPointDialog({ points, onPoints, maxLdm, maxT, onClose }: { points: PointRow[]; onPoints: (p: PointRow[]) => void; maxLdm: number; maxT: number; onClose: () => void }) {
  const [f, setF] = useState(EMPTY);
  const set = (k: keyof typeof EMPTY, v: string) => setF((p) => ({ ...p, [k]: v }));
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  const ldm = numberIn(f.ldm, 0, 100) ?? null, weight = numberIn(f.weight, 0, 200) ?? null, price = numberIn(f.price, 0) ?? null;
  const bad = badNumbers({ LDM: [f.ldm, 0, 100], tony: [f.weight, 0, 200], kwota: [f.price, 0] });
  const cargo = (ldm ?? 0) > 0 || (weight ?? 0) > 0;
  const placeOk = f.country.trim().length === 2 && f.postal.trim() !== "";
  const dropOk = !cargo || f.dp.trim() !== "";
  const tooBig = (ldm ?? 0) > maxLdm + 1e-9 || (weight ?? 0) > maxT + 1e-9;
  const why = bad.length ? badNumbersText(bad) : !placeOk ? "Podaj dwuliterowy kraj i kod pocztowy punktu." : !dropOk ? "Ładunek trzeba gdzieś wyładować - podaj kod pocztowy zrzutu (albo usuń LDM i tony: wtedy to zwykły przystanek)."
    : tooBig ? `Ładunek nie mieści się na naczepie (limit ${pl(maxLdm)} LDM / ${pl(maxT)} t).` : "";
  const add = () => {
    if (why) return;
    const row: PointRow = {
      country: f.country.trim().toUpperCase(), postal: f.postal.trim(), desc: f.desc.trim(), ldm: cargo ? ldm : null, weight: cargo ? weight : null, price: cargo ? price : null, date: cargo ? f.date : "",
      drop_country: cargo ? (f.dc.trim() || f.country.trim()).toUpperCase() : "", drop_postal: cargo ? f.dp.trim() : "", drop_desc: cargo ? f.dd.trim() : "",
    };
    onPoints([...points, row]);
    setF((p) => ({ ...EMPTY, country: p.country }));                  // kolejny punkt z tego samego kraju: wystarczy wpisać kod
  };
  const input = (k: keyof typeof EMPTY, label: string, extra: Record<string, unknown> = {}) =>
    <label className="field">{label}<input value={f[k]} onChange={(e) => set(k, e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") add(); }} {...extra} /></label>;
  return (
    <div className="modal-shade" onClick={onClose}>
      <div className="modal wide" role="dialog" aria-modal="true" aria-label="Dodaj punkt dodatkowy" onClick={(e) => e.stopPropagation()}>
        <header><h2>Dodaj punkt dodatkowy</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij">✕</button></header>
        <p className="small muted">Wystarczy kraj i kod pocztowy: trasa zahaczy o to miejsce po drodze (obowiązkowo, w najtańszym miejscu trasy). Gdy podasz też LDM i/lub tony,
          punkt staje się własnym ładunkiem, który jedzie w każdym wariancie - wtedy potrzebne jest miejsce zrzutu, a data odbioru i kwota są opcjonalne (pusta kwota = 0 EUR).</p>
        <div className="form-grid">
          {input("country", "Kraj", { maxLength: 2, placeholder: "DE", "aria-label": "Nowy punkt: kraj", autoFocus: true })}{input("postal", "Kod pocztowy", { placeholder: "20095", "aria-label": "Nowy punkt: kod" })}{input("desc", "Opis (miejscowość)", { "aria-label": "Nowy punkt: opis" })}
          {input("date", "Data odbioru", { type: "date", "aria-label": "Nowy punkt: data odbioru" })}{input("ldm", "LDM", { inputMode: "decimal", "aria-label": "Nowy punkt: LDM" })}{input("weight", "Waga (t)", { inputMode: "decimal", "aria-label": "Nowy punkt: tony" })}
          {input("price", "Kwota (EUR)", { inputMode: "decimal", "aria-label": "Nowy punkt: kwota" })}
          {cargo && <>{input("dc", "Zrzut: kraj", { maxLength: 2, placeholder: f.country, "aria-label": "Nowy punkt: zrzut kraj" })}{input("dp", "Zrzut: kod pocztowy", { "aria-label": "Nowy punkt: zrzut kod" })}{input("dd", "Zrzut: opis", { "aria-label": "Nowy punkt: zrzut opis" })}</>}
        </div>
        {why && f.postal.trim() !== "" && <div className="alert warn" role="status">{why}</div>}
        {points.length > 0 && (
          <section aria-label="Dodane punkty">
            <h4 className="h4">Dodane punkty ({points.length})</h4>
            <ul className="point-list">{points.map((p, i) => (
              <li key={i}><b>P{i + 1}</b> <span>{describe(p)}</span>
                <button className="icon-btn sm" title="Usuń punkt" aria-label={`Usuń punkt dodatkowy ${i + 1}`} onClick={() => onPoints(points.filter((_, j) => j !== i))}><Trash2 size={14} /></button></li>))}</ul>
          </section>
        )}
        <footer><button className="btn" onClick={onClose}>Zamknij</button><button className="btn primary" disabled={!!why} title={why || undefined} onClick={add}>Dodaj punkt</button></footer>
      </div>
    </div>
  );
}
