import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, Flag, GripVertical, MapPin, Plus, Search, Trash2, Wand2 } from "lucide-react";
import { api } from "./api";
import type { RouteSheet, StopRow } from "./types";

export interface StopActions {
  /** ``prev`` = kolejność przed zmianą (daje „Cofnij”). */
  onStops: (order: number[], remove: number[], notes: Record<string, string>, prev?: number[]) => void;
  /** „Optymalizuj trasę”: układa kolejność punktów (zapis i „Cofnij” robi rodzic). */
  onOptimize: () => Promise<void>;
  /** „Znajdź doładunek do tej trasy”: otwiera okno z podpowiedziami z puli. */
  onSuggest: () => void;
  onStart: (b: { country?: string; postal?: string; city?: string; start_at: string | null; base?: boolean }) => void;
  onWaypoint: (w: { country: string; postal: string; city: string; note: string; position: number | null }) => void;
}

const KIND: Record<string, { icon: React.ReactNode; label: string }> = {
  L: { icon: <span className="k-load">▲</span>, label: "Załadunek" },
  U: { icon: <span className="k-unload">▼</span>, label: "Rozładunek" },
  W: { icon: <MapPin size={14} />, label: "Punkt dodatkowy" },
};

/** Przebieg trasy: punkt startowy z datą wyjazdu, kolejność punktów: przestawianie (▲▼), usuwanie, punkty dodatkowe; z harmonogramem, gdy trasę da się policzyć. */
export function StopsPanel({ route, fmt, actions }: { route: RouteSheet; fmt: string; actions: StopActions }) {
  const q = useQuery({ queryKey: ["stops", route.variant_id, route.version, fmt], queryFn: () => api.stops(route.variant_id, fmt) });
  const [wp, setWp] = useState({ country: "PL", postal: "", city: "", note: "", position: "end" });
  const start = q.data?.start;
  const [sp, setSp] = useState({ country: "", postal: "", city: "", at: "" });
  const [editStart, setEditStart] = useState(false);         // formularz własnego startu i daty wyjazdu: domyślnie zwinięty (zwarta linia „Start: … Wyjazd: …”)
  useEffect(() => {
    if (start) setSp({ country: start.country, postal: start.postal, city: start.city, at: start.start_at ?? "" });
  }, [start?.place, start?.start_at, route.version]);   // eslint-disable-line react-hooks/exhaustive-deps
  const stops = q.data?.stops ?? [];
  const n = stops.length;
  const ident = stops.map((s) => s.index);
  const move = (i: number, d: number) => {
    const o = [...ident];
    [o[i], o[i + d]] = [o[i + d], o[i]];
    actions.onStops(o, [], {}, undoOrder(o));
  };
  /** Kolejność, która cofa zmianę ``o``: po zmianie punkty dostają nowe numery (pozycje), więc odwracamy permutację, a nie wracamy do starych numerów. */
  const undoOrder = (o: number[]) => ident.map((orig) => o.indexOf(orig));
  const [optimizing, setOptimizing] = useState(false);
  const optimize = async () => { setOptimizing(true); try { await actions.onOptimize(); } finally { setOptimizing(false); } };
  const [dragIdx, setDragIdx] = useState<number | null>(null);     // przeciągany punkt (pozycja na liście)
  const dragRef = useRef<number | null>(null);                      // to samo, ale od razu (``dragover`` bywa szybszy niż rerender)
  const [overIdx, setOverIdx] = useState<number | null>(null);
  const dropAt = (to: number) => {                                  // punkt ląduje na miejscu upuszczenia, reszta się przesuwa
    const from = dragRef.current;
    dragRef.current = null; setDragIdx(null); setOverIdx(null);
    if (from === null || from === to) return;
    const o = [...ident];
    const [m] = o.splice(from, 1);
    o.splice(to, 0, m!);
    actions.onStops(o, [], {}, undoOrder(o));
  };
  const remove = (s: StopRow) => {
    const what = s.kind === "W" ? `punkt dodatkowy ${s.order_id}` : `całe zlecenie ${s.order_id} (załadunek i rozładunek)`;
    if (confirm(`Usunąć ${what}?`)) actions.onStops(ident.filter((x) => x !== s.index), [s.index], {});
  };
  return (
    <div>
      {q.data?.problems.map((p, i) => <div key={i} className="alert warn">{p}</div>)}
      <div className="start-box">
        <div className="start-line">
          <Flag size={15} />
          <span><b>Start:</b> {start ? (start.place || start.vehicle || "—") : "wczytywanie…"}</span>
          {start && <span className={`badge ${start.source === "own" ? "est" : ""}`}>{start.source === "own" ? "własny punkt" : start.source === "prev" ? "koniec poprzedniej trasy" : "start pojazdu"}</span>}
          <span className="muted">·</span>
          <span><b>Wyjazd:</b> {start?.start_at ? start.start_at.replace("T", " ") : `automatycznie${start?.auto_depart ? ` (${start.auto_depart.replace("T", " ")})` : ""}`}</span>
          <span className="grow" />
          <button className="btn-sm" aria-expanded={editStart} onClick={() => setEditStart((v) => !v)} disabled={!start}
                  title="Własny punkt startowy i ręczna data wyjazdu">{editStart ? "Zwiń" : "Zmień start i wyjazd"}</button>
        </div>
        <p className="small muted">
          {start?.source === "own" ? "Ten wariant ma własny punkt startowy."
            : start?.source === "prev" ? `Bez własnego punktu trasa startuje z końca poprzedniej trasy auta (${start.place || "—"}), bo tam auto stoi.`
            : `Bez własnego punktu trasa startuje ze startu pojazdu (${start?.vehicle || "—"}).`}
          {" "}Data wyjazdu z punktu startowego jest początkiem trasy.</p>
        <div className="row-actions" style={{ justifyContent: "flex-start", flexWrap: "wrap" }}>
          {start?.source === "own" && <button className="btn-sm" title="Bez własnego punktu trasa startuje tam, gdzie auto stoi"
                  onClick={() => actions.onStart({ start_at: sp.at || null })}>Wróć do startu automatycznego ({start.prev_end ? "koniec poprzedniej trasy" : "start pojazdu"})</button>}
          {start?.base && <button className="btn-sm" title="Trasa zaczyna się tam, gdzie skończyła się poprzednia"
                  onClick={() => actions.onStart({ start_at: sp.at || null })}>Start z końca poprzedniej trasy ({start.prev_end?.country} {start.prev_end?.postal})</button>}
          {start?.prev_end && !start.base && <button className="btn-sm" title="Auto wraca do bazy przed tą trasą: dojazd z miejsca startu pojazdu liczy się do kosztów"
                  onClick={() => actions.onStart({ start_at: sp.at || null, base: true })}>Start z bazy auta ({start.vehicle || "—"})</button>}
        </div>
        {editStart && (
          <div className="start-edit">
            <div className="form-grid">
              <label className="field">Kraj<input maxLength={2} value={sp.country} onChange={(e) => setSp({ ...sp, country: e.target.value })} /></label>
              <label className="field">Kod pocztowy<input value={sp.postal} onChange={(e) => setSp({ ...sp, postal: e.target.value })} /></label>
              <label className="field">Miejscowość<input value={sp.city} onChange={(e) => setSp({ ...sp, city: e.target.value })} /></label>
              <label className="field">Wyjazd z punktu startowego
                <input type="datetime-local" value={sp.at} onChange={(e) => setSp({ ...sp, at: e.target.value })} /></label>
            </div>
            <p className="small muted">{sp.at ? "Wyjazd ustawiony ręcznie." : `Puste = automatycznie${start?.auto_depart ? ` (teraz: ${start.auto_depart.replace("T", " ")}, tak by zdążyć na pierwszy załadunek)` : ""}.`}</p>
            <div className="row-actions" style={{ justifyContent: "flex-start", flexWrap: "wrap" }}>
              <button className="btn-sm primary" disabled={sp.country.length !== 2 || !sp.postal.trim()}
                      onClick={() => actions.onStart({ country: sp.country, postal: sp.postal, city: sp.city, start_at: sp.at || null })}>Zapisz punkt startowy</button>
              {start?.source !== "own" && <button className="btn-sm" disabled={!sp.at && !start?.start_at}
                      onClick={() => actions.onStart({ start_at: sp.at || null, base: start?.base })}>Zapisz tylko datę wyjazdu</button>}
            </div>
          </div>
        )}
      </div>
      <div className="stops-head">
        <h3>Punkty trasy</h3>
        <button className="btn-sm primary" disabled={optimizing || n < 3} onClick={optimize}
                title="Układa punkty w najlepszej kolejności (załadunek przed rozładunkiem, naczepa w limicie, punkty dodatkowe zostają na miejscach). Można cofnąć.">
          <Wand2 size={13} /> {optimizing ? "Układam…" : "Optymalizuj trasę"}</button>
        <button className="btn-sm" onClick={actions.onSuggest} title="Zlecenia z puli Symulatora, które da się wpiąć w tę trasę, z zyskiem po dołożeniu"><Search size={13} /> Znajdź doładunek</button>
      </div>
      <p className="small muted">Przestaw punkty strzałkami (mniejszy numer = wcześniej). Usunięcie załadunku lub rozładunku usuwa całe zlecenie.
        Zmiana kolejności czyści punkty pośrednie na mapie.</p>
      {q.isLoading && <p className="small muted">Wczytywanie…</p>}
      {n === 0 && !q.isLoading && <p className="muted">Wariant nie ma jeszcze punktów. Dodaj zlecenia („Dodaj zlecenie”).</p>}
      <div className="x-scroll"><table className="mini stops">
        <thead><tr><th>#</th><th>Typ</th><th>Zlecenie</th><th>Miejsce</th><th>Przyjazd</th><th>Status</th><th /></tr></thead>
        <tbody>
          {stops.map((s, i) => (
            <tr key={s.index} className={`${dragIdx === i ? "dragging" : ""} ${overIdx === i && dragIdx !== null && dragIdx !== i ? "drop-over" : ""}`}
                onDragEnter={(e) => { if (dragRef.current !== null) e.preventDefault(); }}
                onDragOver={(e) => { if (dragRef.current !== null) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; if (overIdx !== i) setOverIdx(i); } }}
                onDrop={(e) => { if (dragRef.current !== null) { e.preventDefault(); dropAt(i); } }}>
              <td className="grip-cell"><span className="grip" draggable title="Przeciągnij, aby zmienić kolejność punktów" aria-label={`Przeciągnij punkt ${i + 1}`}
                onDragStart={(e) => { e.dataTransfer.setData("text/plain", `Punkt ${i + 1}`); e.dataTransfer.effectAllowed = "move"; const tr = e.currentTarget.closest("tr"); if (tr) e.dataTransfer.setDragImage(tr, 12, 12); dragRef.current = i; setTimeout(() => setDragIdx(i), 0); }}
                onDragEnd={() => { dragRef.current = null; setDragIdx(null); setOverIdx(null); }}><GripVertical size={14} /></span> {i + 1}</td>
              <td><span className="k-type" role="img" title={KIND[s.kind].label} aria-label={KIND[s.kind].label}>{KIND[s.kind].icon}</span></td>
              <td>{s.kind === "W" ? s.order_id : <><b>{s.order_id}</b><div className="small muted client-ell" title={s.client}>{s.client}</div></>}</td>
              <td>{s.place}
                {s.kind === "W" && <input className="note-in" defaultValue={s.note} placeholder="uwaga" onBlur={(e) => e.target.value !== s.note && actions.onStops(ident, [], { [String(s.index)]: e.target.value })} />}
                {s.kind !== "W" && s.date && <div className="small muted">{s.date}</div>}
              </td>
              <td className="small">{String(s.info["Przyjazd"] ?? "—")}<div className="muted">{String(s.info["Okno"] ?? "")}</div></td>
              <td className="small">{String(s.info["Status"] ?? "")}<div className="muted">{String(s.info["Do następnego"] ?? "")}</div></td>
              <td className="nowrap">
                <button className="icon-btn sm" title="Wcześniej" disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp size={14} /></button>
                <button className="icon-btn sm" title="Później" disabled={i === n - 1} onClick={() => move(i, 1)}><ArrowDown size={14} /></button>
                <button className="icon-btn sm" title="Usuń" onClick={() => remove(s)}><Trash2 size={14} /></button>
              </td>
            </tr>
          ))}
        </tbody>
      </table></div>

      <div className="wp-box">
      <h3>Punkt dodatkowy</h3>
      <p className="small muted">Miejsce do zahaczenia po drodze: magazyn, warsztat, odbiór. Współrzędne ustalamy z kodu pocztowego.</p>
      <div className="form-grid">
        <label className="field">Kraj<input maxLength={2} value={wp.country} onChange={(e) => setWp({ ...wp, country: e.target.value })} /></label>
        <label className="field">Kod pocztowy<input value={wp.postal} onChange={(e) => setWp({ ...wp, postal: e.target.value })} /></label>
        <label className="field">Miejscowość / opis<input value={wp.city} onChange={(e) => setWp({ ...wp, city: e.target.value })} /></label>
        <label className="field">Uwaga<input value={wp.note} onChange={(e) => setWp({ ...wp, note: e.target.value })} /></label>
        <label className="field">Miejsce w trasie
          <select value={wp.position} onChange={(e) => setWp({ ...wp, position: e.target.value })}>
            <option value="end">Na końcu trasy</option>
            {stops.map((_, i) => <option key={i} value={i}>Przed krokiem {i + 1}</option>)}
          </select></label>
      </div>
      <div className="row-actions">
        <button className="btn-sm primary" disabled={wp.country.length !== 2 || !wp.postal.trim()}
                onClick={() => { actions.onWaypoint({ country: wp.country, postal: wp.postal, city: wp.city, note: wp.note, position: wp.position === "end" ? null : Number(wp.position) }); setWp({ ...wp, postal: "", city: "", note: "" }); }}>
          <Plus size={14} /> Dodaj punkt dodatkowy</button>
      </div>
      </div>
    </div>
  );
}
