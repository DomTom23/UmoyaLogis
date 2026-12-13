import { useEffect, useState } from "react";
import { AlertTriangle, Plus, Trash2 } from "lucide-react";
import type { Origin, PointRow } from "./types";

const EMPTY_POINT: PointRow = { country: "PL", postal: "", desc: "", ldm: null, weight: null, price: null, date: "", drop_country: "", drop_postal: "", drop_desc: "" };
const num = (s: string): number | null => { const n = Number(s.replace(",", ".")); return s.trim() !== "" && Number.isFinite(n) ? n : null; };
const same = (a: PointRow[], b: PointRow[]) => JSON.stringify(a) === JSON.stringify(b);

/**
 * Start pojazdu, data wyjazdu i punkty dodatkowe. Punkt dodatkowy to miejsce, które trasa musi zahaczyć po drodze; opcjonalnie ma
 * własny ładunek (LDM / waga / cena) i miejsce zrzutu - taki ładunek jedzie w każdym wariancie razem ze zleceniami z giełdy.
 * Zmiany punktów wchodzą w życie po „Zastosuj” (każde zastosowanie liczy ranking od nowa).
 */
export function PointsPanel({ origin, onOrigin, startManual, startAt, onStart, points, onPoints, originNote, pointNotes }: {
  origin: Origin; onOrigin: (o: Origin) => void; startManual: boolean; startAt: string; onStart: (manual: boolean, at: string) => void;
  points: PointRow[]; onPoints: (p: PointRow[]) => void; originNote: string; pointNotes: string[];
}) {
  const [country, setCountry] = useState(origin.country), [postal, setPostal] = useState(origin.postal);
  const [draft, setDraft] = useState<PointRow[]>(points);
  useEffect(() => { setCountry(origin.country); setPostal(origin.postal); }, [origin.country, origin.postal]);
  useEffect(() => { setDraft(points); }, [points]);
  const dirty = !same(draft.filter((p) => p.country.trim() && p.postal.trim()), points);
  const set = (i: number, patch: Partial<PointRow>) => setDraft((d) => d.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  const apply = () => onPoints(draft.filter((p) => p.country.trim() && p.postal.trim()).map((p) => ({ ...p, country: p.country.trim().toUpperCase(), postal: p.postal.trim(), drop_country: p.drop_country.trim().toUpperCase() })));
  const commitOrigin = () => { if (country !== origin.country || postal !== origin.postal) onOrigin({ country: country.trim().toUpperCase(), postal: postal.trim() }); };
  const hasCargo = (p: PointRow) => (p.ldm ?? 0) > 0 || (p.weight ?? 0) > 0;
  return (
    <details className="card sim-fold" open={!!(origin.postal || points.length || startManual)}>
      <summary>Start pojazdu i punkty dodatkowe{points.length ? ` (${points.length})` : ""}</summary>
      <div className="sim-fold-body">
        <p className="small muted">Wszystkie warianty liczone są od miejsca startu: dojazd na pierwszy załadunek to puste kilometry w kosztach i zysku. Bez kodu liczymy od pierwszego załadunku. Ten krok jest opcjonalny.</p>
        <div className="origin-row nopad">
          <label className="field">Kraj startu<input value={country} maxLength={2} onChange={(e) => setCountry(e.target.value.toUpperCase())} onBlur={commitOrigin} placeholder="PL" aria-label="Kraj startu" /></label>
          <label className="field">Kod pocztowy startu<input value={postal} onChange={(e) => setPostal(e.target.value)} onBlur={commitOrigin}
                                                          onKeyDown={(e) => { if (e.key === "Enter") commitOrigin(); }} placeholder="np. 62-800" aria-label="Kod pocztowy startu" /></label>
          <label className="sim-check"><input type="checkbox" checked={startManual} onChange={(e) => onStart(e.target.checked, startAt)} />
            <span>Podaj datę i godzinę wyjazdu pojazdu</span></label>
          {startManual && <label className="field wide-field">Wyjazd<input type="datetime-local" value={startAt} onChange={(e) => onStart(true, e.target.value)} aria-label="Data i godzina wyjazdu" /></label>}
        </div>
        <p className="small muted">Bez daty pojazd rusza „automatycznie”: dokładnie tak, żeby zdążyć na początek okna pierwszego załadunku. Z datą pojazd czeka, jeśli przyjedzie za wcześnie, a warianty niemieszczące się w oknach odpadają.</p>
        {originNote && <div className="alert warn"><AlertTriangle size={14} /> {originNote}</div>}

        <h4 className="h4">Punkty dodatkowe (obowiązkowe)</h4>
        <p className="small muted">Każdy trafia w najtańsze miejsce trasy: po starcie, przed ostatnim rozładunkiem. Z ładunkiem (LDM i/lub waga) i miejscem zrzutu jedzie w każdym wariancie (mieści się w limicie zestawu z ustawień: domyślnie 15,6 LDM / 26 t); cena jest opcjonalna (puste = 0 EUR). Data odbioru ogranicza daty załadunku zleceń z giełdy.</p>
        {draft.length > 0 && (
          <div className="rules-scroll"><table className="mini points">
            <thead><tr><th>Kraj</th><th>Kod</th><th>Opis</th><th>LDM</th><th>Tony</th><th>Cena EUR</th><th>Data odbioru</th><th>Zrzut: kraj</th><th>Zrzut: kod</th><th>Zrzut: opis</th><th /></tr></thead>
            <tbody>{draft.map((p, i) => (
              <tr key={i}>
                <td><input value={p.country} maxLength={2} onChange={(e) => set(i, { country: e.target.value })} aria-label={`Kraj punktu ${i + 1}`} /></td>
                <td><input value={p.postal} onChange={(e) => set(i, { postal: e.target.value })} aria-label={`Kod punktu ${i + 1}`} /></td>
                <td><input value={p.desc} onChange={(e) => set(i, { desc: e.target.value })} aria-label={`Opis punktu ${i + 1}`} /></td>
                <td><input inputMode="decimal" value={p.ldm ?? ""} onChange={(e) => set(i, { ldm: num(e.target.value) })} aria-label={`LDM punktu ${i + 1}`} /></td>
                <td><input inputMode="decimal" value={p.weight ?? ""} onChange={(e) => set(i, { weight: num(e.target.value) })} aria-label={`Tony punktu ${i + 1}`} /></td>
                <td><input inputMode="decimal" value={p.price ?? ""} onChange={(e) => set(i, { price: num(e.target.value) })} aria-label={`Cena punktu ${i + 1}`} /></td>
                <td><input type="date" value={p.date} onChange={(e) => set(i, { date: e.target.value })} aria-label={`Data odbioru punktu ${i + 1}`} /></td>
                <td><input value={p.drop_country} maxLength={2} disabled={!hasCargo(p)} onChange={(e) => set(i, { drop_country: e.target.value })} aria-label={`Kraj zrzutu punktu ${i + 1}`} /></td>
                <td><input value={p.drop_postal} disabled={!hasCargo(p)} onChange={(e) => set(i, { drop_postal: e.target.value })} aria-label={`Kod zrzutu punktu ${i + 1}`} /></td>
                <td><input value={p.drop_desc} disabled={!hasCargo(p)} onChange={(e) => set(i, { drop_desc: e.target.value })} aria-label={`Opis zrzutu punktu ${i + 1}`} /></td>
                <td><button className="icon-btn sm" title="Usuń punkt" aria-label={`Usuń punkt ${i + 1}`} onClick={() => setDraft((d) => d.filter((_, j) => j !== i))}><Trash2 size={14} /></button></td>
              </tr>))}</tbody>
          </table></div>
        )}
        <div className="sim-actions nopad">
          <button className="btn" onClick={() => setDraft((d) => [...d, { ...EMPTY_POINT }])}><Plus size={15} /> Dodaj punkt</button>
          <button className="btn primary" disabled={!dirty} onClick={apply}>Zastosuj punkty</button>
          {dirty && <span className="small muted">Niezastosowane zmiany. Wiersze bez kraju i kodu są pomijane.</span>}
        </div>
        {pointNotes.map((n, i) => <div key={i} className="alert warn">{n}</div>)}
      </div>
    </details>
  );
}
