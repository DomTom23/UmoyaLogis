import { useEffect, useState } from "react";
import { AlertTriangle, Plus, Trash2 } from "lucide-react";
import type { Origin, OwnedRow, PointRow } from "./types";

const EMPTY_POINT: PointRow = { country: "PL", postal: "", desc: "", ldm: null, weight: null, price: null, date: "", drop_country: "", drop_postal: "", drop_desc: "" };
const EMPTY_OWNED: OwnedRow = { client: "", country: "PL", postal: "", city: "", drop_country: "", drop_postal: "", drop_city: "", ldm: null, weight: null, price: null, date: "", unload_date: "" };
const num = (s: string): number | null => { const n = Number(s.replace(",", ".")); return s.trim() !== "" && Number.isFinite(n) ? n : null; };
const same = (a: unknown[], b: unknown[]) => JSON.stringify(a) === JSON.stringify(b);

/**
 * Start pojazdu, data wyjazdu i punkty dodatkowe. Punkt dodatkowy to miejsce, które trasa musi zahaczyć po drodze; opcjonalnie ma
 * własny ładunek (LDM / waga / cena) i miejsce zrzutu - taki ładunek jedzie w każdym wariancie razem ze zleceniami z giełdy.
 * Zmiany punktów wchodzą w życie po „Zastosuj” (każde zastosowanie liczy ranking od nowa).
 */
export function PointsPanel({ origin, onOrigin, returnTo, onReturn, endNote, startManual, startAt, onStart, points, onPoints, owned, onOwned, originNote, pointNotes, maxLdm, maxT }: {
  origin: Origin; onOrigin: (o: Origin) => void; returnTo: Origin | null; onReturn: (r: Origin | null) => void; endNote: string; startManual: boolean; startAt: string; onStart: (manual: boolean, at: string) => void;
  points: PointRow[]; onPoints: (p: PointRow[]) => void; owned: OwnedRow[]; onOwned: (o: OwnedRow[]) => void; originNote: string; pointNotes: string[];
  maxLdm: number; maxT: number;
}) {
  const [country, setCountry] = useState(origin.country), [postal, setPostal] = useState(origin.postal);
  const [rCountry, setRCountry] = useState(returnTo?.country ?? ""), [rPostal, setRPostal] = useState(returnTo?.postal ?? "");
  const [draft, setDraft] = useState<PointRow[]>(points);
  const [ownDraft, setOwnDraft] = useState<OwnedRow[]>(owned);
  useEffect(() => { setCountry(origin.country); setPostal(origin.postal); }, [origin.country, origin.postal]);
  useEffect(() => { setRCountry(returnTo?.country ?? ""); setRPostal(returnTo?.postal ?? ""); }, [returnTo?.country, returnTo?.postal]);
  useEffect(() => { setDraft(points); }, [points]);
  useEffect(() => { setOwnDraft(owned); }, [owned]);
  const cleanPoints = () => draft.filter((p) => p.country.trim() && p.postal.trim()).map((p) => ({ ...p, country: p.country.trim().toUpperCase(), postal: p.postal.trim(), drop_country: p.drop_country.trim().toUpperCase() }));
  const cleanOwned = () => ownDraft.filter((o) => o.postal.trim() && o.drop_postal.trim()).map((o) => ({ ...o, country: o.country.trim().toUpperCase(), postal: o.postal.trim(), drop_country: o.drop_country.trim().toUpperCase(), drop_postal: o.drop_postal.trim() }));
  const dirtyPoints = !same(draft.filter((p) => p.country.trim() && p.postal.trim()), points);
  const dirtyOwned = !same(cleanOwned().map((o) => ({ ...o })), owned.map((o) => ({ ...o, country: o.country.trim().toUpperCase(), drop_country: o.drop_country.trim().toUpperCase() })));
  const dirty = dirtyPoints || dirtyOwned;
  const set = (i: number, patch: Partial<PointRow>) => setDraft((d) => d.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  const setOwn = (i: number, patch: Partial<OwnedRow>) => setOwnDraft((d) => d.map((o, j) => (j === i ? { ...o, ...patch } : o)));
  const apply = () => { if (dirtyPoints) onPoints(cleanPoints()); if (dirtyOwned) onOwned(cleanOwned()); };
  const ownRows = (o: OwnedRow[]) => o.filter((x) => x.postal.trim() && x.drop_postal.trim()).length;
  const commitOrigin = () => { if (country !== origin.country || postal !== origin.postal) onOrigin({ country: country.trim().toUpperCase(), postal: postal.trim() }); };
  const commitReturn = () => {
    const c = rCountry.trim().toUpperCase(), p = rPostal.trim();
    if (c === (returnTo?.country ?? "") && p === (returnTo?.postal ?? "")) return;
    onReturn(p ? { country: c || "PL", postal: p } : null);
  };
  const hasCargo = (p: PointRow) => (p.ldm ?? 0) > 0 || (p.weight ?? 0) > 0;
  return (
    <details className="card sim-fold" open={!!(origin.postal || points.length || owned.length || startManual || returnTo)}>
      <summary>Start pojazdu i punkty dodatkowe · zlecenia posiadane{points.length + owned.length ? ` (${points.length + owned.length})` : ""}{returnTo ? ` · powrót ${returnTo.country} ${returnTo.postal}` : ""}</summary>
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

        <h4 className="h4">Powrót (trasa powrotna)</h4>
        <p className="small muted">Opcjonalnie: po ostatnim rozładunku pojazd wraca pusty w to miejsce (np. do bazy). Ten odcinek jest w kilometrach, kosztach i zysku każdego wariantu, więc ranking
          pokazuje najlepszą trasę <b>razem z powrotem</b>. Puste = bez powrotu (trasa kończy się na ostatnim rozładunku).</p>
        <div className="origin-row nopad">
          <label className="field">Kraj powrotu<input value={rCountry} maxLength={2} onChange={(e) => setRCountry(e.target.value.toUpperCase())} onBlur={commitReturn} placeholder="PL" aria-label="Kraj powrotu" /></label>
          <label className="field">Kod pocztowy powrotu<input value={rPostal} onChange={(e) => setRPostal(e.target.value)} onBlur={commitReturn}
                                                            onKeyDown={(e) => { if (e.key === "Enter") commitReturn(); }} placeholder="np. 62-800 (baza auta)" aria-label="Kod pocztowy powrotu" /></label>
          {returnTo && <button className="btn-sm" onClick={() => onReturn(null)} title="Ranking przestanie liczyć powrót.">Bez powrotu</button>}
        </div>
        {endNote && <div className="alert warn"><AlertTriangle size={14} /> {endNote}</div>}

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
        </div>

        <h4 className="h4">Punkty posiadane (zlecenia, które już mamy)</h4>
        <p className="small muted">Zlecenia już przyjęte albo umówione: jadą w <b>każdym</b> wariancie jako obowiązkowe, a kolejne zlecenia z giełdy są dobierane wokół nich (limit naczepy liczy się razem z nimi).
          Wymagane są kody załadunku i rozładunku; puste LDM i waga = cała naczepa ({String(maxLdm).replace(".", ",")} LDM / {String(maxT).replace(".", ",")} t), pusta cena = 0 EUR. Numery O1, O2…</p>
        {ownDraft.length > 0 && (
          <div className="rules-scroll"><table className="mini points owned">
            <thead><tr><th>Zleceniodawca</th><th>Kraj zał.</th><th>Kod zał.</th><th>Miejscowość zał.</th><th>Kraj rozł.</th><th>Kod rozł.</th><th>Miejscowość rozł.</th><th>LDM</th><th>Waga (t)</th><th>Cena EUR</th><th>Data zał.</th><th>Data rozł.</th><th /></tr></thead>
            <tbody>{ownDraft.map((o, i) => (
              <tr key={i}>
                <td><input value={o.client} onChange={(e) => setOwn(i, { client: e.target.value })} aria-label={`Zleceniodawca posiadanego ${i + 1}`} /></td>
                <td><input value={o.country} maxLength={2} onChange={(e) => setOwn(i, { country: e.target.value })} aria-label={`Kraj załadunku posiadanego ${i + 1}`} /></td>
                <td><input value={o.postal} onChange={(e) => setOwn(i, { postal: e.target.value })} aria-label={`Kod załadunku posiadanego ${i + 1}`} /></td>
                <td><input value={o.city} onChange={(e) => setOwn(i, { city: e.target.value })} aria-label={`Miejscowość załadunku posiadanego ${i + 1}`} /></td>
                <td><input value={o.drop_country} maxLength={2} placeholder={o.country} onChange={(e) => setOwn(i, { drop_country: e.target.value })} aria-label={`Kraj rozładunku posiadanego ${i + 1}`} /></td>
                <td><input value={o.drop_postal} onChange={(e) => setOwn(i, { drop_postal: e.target.value })} aria-label={`Kod rozładunku posiadanego ${i + 1}`} /></td>
                <td><input value={o.drop_city} onChange={(e) => setOwn(i, { drop_city: e.target.value })} aria-label={`Miejscowość rozładunku posiadanego ${i + 1}`} /></td>
                <td><input inputMode="decimal" value={o.ldm ?? ""} onChange={(e) => setOwn(i, { ldm: num(e.target.value) })} aria-label={`LDM posiadanego ${i + 1}`} /></td>
                <td><input inputMode="decimal" value={o.weight ?? ""} onChange={(e) => setOwn(i, { weight: num(e.target.value) })} aria-label={`Waga posiadanego ${i + 1}`} /></td>
                <td><input inputMode="decimal" value={o.price ?? ""} onChange={(e) => setOwn(i, { price: num(e.target.value) })} aria-label={`Cena posiadanego ${i + 1}`} /></td>
                <td><input type="date" value={o.date} onChange={(e) => setOwn(i, { date: e.target.value })} aria-label={`Data załadunku posiadanego ${i + 1}`} /></td>
                <td><input type="date" value={o.unload_date} onChange={(e) => setOwn(i, { unload_date: e.target.value })} aria-label={`Data rozładunku posiadanego ${i + 1}`} /></td>
                <td><button className="icon-btn sm" title="Usuń zlecenie posiadane" aria-label={`Usuń posiadane ${i + 1}`} onClick={() => setOwnDraft((d) => d.filter((_, j) => j !== i))}><Trash2 size={14} /></button></td>
              </tr>))}</tbody>
          </table></div>
        )}
        <div className="sim-actions nopad">
          <button className="btn" onClick={() => setOwnDraft((d) => [...d, { ...EMPTY_OWNED }])}><Plus size={15} /> Dodaj zlecenie posiadane</button>
          <button className="btn primary" disabled={!dirty} onClick={apply}>Zastosuj punkty i zlecenia</button>
          {dirty && <span className="small muted">Niezastosowane zmiany. Punkty bez kraju i kodu oraz zlecenia bez kodów załadunku i rozładunku są pomijane.</span>}
          {!dirty && ownRows(owned) > 0 && <span className="small muted">Obowiązkowe w każdym wariancie: {ownRows(owned)} {ownRows(owned) === 1 ? "zlecenie posiadane" : "zleceń posiadanych"}.</span>}
        </div>
        {pointNotes.map((n, i) => <div key={i} className="alert warn">{n}</div>)}
      </div>
    </details>
  );
}
