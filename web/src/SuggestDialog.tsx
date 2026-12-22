import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Wand2, X } from "lucide-react";
import { api } from "./api";
import { fmtInt, fmtMoney, oversizeTitle } from "./format";
import type { RouteSheet, Suggestion } from "./types";

const plDate = (s?: string | null) => (s ? s.slice(8, 10) + "." + s.slice(5, 7) : "—");

/**
 * „Znajdź doładunek do tej trasy”: zlecenia z puli Symulatora, które da się wpiąć w trasę (załadunek i rozładunek w najtańszym miejscu kolejności),
 * uporządkowane wg zysku dodatkowego policzonego po prawdziwej trasie. „Dodaj” wstawia zlecenie dokładnie w to miejsce i można to cofnąć.
 */
export function SuggestDialog({ route, fmt, onClose, onAdd }: {
  route: RouteSheet; fmt: string; onClose: () => void; onAdd: (s: Suggestion, version: number) => void;
}) {
  const [detour, setDetour] = useState(250);
  const q = useQuery({ queryKey: ["suggest", route.variant_id, route.version, fmt, detour], queryFn: () => api.suggest(route.variant_id, fmt, detour), staleTime: 0, retry: 0 });
  const d = q.data;
  return (
    <div className="modal-shade" onClick={onClose}>
      <div className="modal wide suggest" role="dialog" aria-modal="true" aria-label={`Znajdź doładunek do trasy ${route.code}`} onClick={(e) => e.stopPropagation()}>
        <header><h2><Wand2 size={18} /> Znajdź doładunek do trasy {route.code}</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij"><X size={18} /></button></header>
        <p className="small muted">Zlecenia z puli Symulatora, które da się wpiąć w tę trasę bez przekroczenia naczepy i w pobliżu jej terminów. Zysk dodatkowy liczymy po prawdziwej trasie
          (po dołożeniu zlecenia w najlepsze miejsce kolejności).</p>
        <div className="row-actions" style={{ justifyContent: "space-between", alignItems: "center" }}>
          <span className="small">{d?.current ? <>Teraz: marża <b className={d.current.profit >= 0 ? "pos" : "neg"}>{fmtMoney(d.current.profit)} €</b>, {fmtInt(d.current.km)} km</> : ""}</span>
          <label className="small">Maks. objazd{" "}
            <select value={detour} onChange={(e) => setDetour(Number(e.target.value))} aria-label="Maksymalny objazd">
              {[100, 250, 500, 1000].map((x) => <option key={x} value={x}>{x} km</option>)}</select></label>
        </div>
        {q.isLoading && <div className="empty">Szukam pasujących zleceń i liczę trasy…</div>}
        {q.isError && <div className="alert warn">{q.error instanceof Error ? q.error.message : String(q.error)}</div>}
        {d && !d.candidates.length && !q.isLoading && <div className="alert info">{d.message || "Brak pasujących zleceń."}</div>}
        {!!d?.candidates.length && (
          <div className="x-scroll"><table className="mini suggest-table">
            <thead><tr><th>Zlecenie</th><th>Skąd → Dokąd</th><th>Terminy</th><th className="r">LDM / t</th><th className="r">Cena €</th><th className="r">+ km</th>
              <th className="r">Zysk dodatkowy</th><th className="r">Marża po</th><th>Terminy trasy</th><th /></tr></thead>
            <tbody>{d.candidates.map((s) => (
              <tr key={s.id} className={s.price_estimated ? "est-row" : ""}>
                <td><b>{s.id}</b><div className="small muted">{s.client || "—"}</div>{s.oversize ? <div className="oversize-note" title={oversizeTitle(s.oversize)}>⚠ ponadgabaryt: {s.oversize}</div> : null}</td>
                <td className="small">{s.start} → {s.end}</td>
                <td className="small nowrap">{plDate(s.load_date)} → {plDate(s.unload_date)}</td>
                <td className="r">{s.ldm} / {s.weight_t}</td>
                <td className={`r ${s.price_estimated ? "est-cell" : ""}`} title={s.price_estimated ? s.price_note : undefined}>
                  {s.price_estimated ? <><span className="est-price">~{fmtInt(s.price)}</span><span className="badge est">szac.</span>{s.price_rule && <div className="est-note">{s.price_rule}</div>}</> : fmtInt(s.price)}</td>
                <td className="r">+{fmtInt(s.add_km)}</td>
                <td className={`r strong ${s.delta_profit >= 0 ? "pos" : "neg"}`}>{s.delta_profit >= 0 ? "+" : ""}{fmtInt(s.delta_profit)} €</td>
                <td className={`r ${s.profit_after >= 0 ? "pos" : "neg"}`}>{fmtInt(s.profit_after)} €</td>
                <td className="small">{s.worsens_windows ? <span className="neg">poza oknami (+{s.late_h.toFixed(0)} h)</span>
                  : s.late_delta_h > 0.5 ? <span className="muted">+{s.late_delta_h.toFixed(0)} h spóźnienia</span> : <span className="pos">bez pogorszenia</span>}</td>
                <td><button className="btn-sm primary" onClick={() => onAdd(s, d.version)} aria-label={`Dodaj ${s.id} do trasy ${route.code}`}>Dodaj</button></td>
              </tr>))}
            </tbody></table></div>
        )}
        {d && <p className="small muted">Przejrzano {d.considered} z {d.pool} zleceń w puli (pozostałe: za duży objazd, naczepa, termin albo już na trasie).</p>}
        <footer><button className="btn" onClick={onClose}>Zamknij</button></footer>
      </div>
    </div>
  );
}
