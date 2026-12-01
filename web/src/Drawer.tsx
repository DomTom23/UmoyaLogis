import { useEffect, useState } from "react";
import { Plus, Trash2, X } from "lucide-react";
import { fmtDec1, fmtInt, fmtMoney } from "./format";
import type { Config, PaidSection, RouteSheet } from "./types";

interface Props {
  route: RouteSheet;
  config: Config;
  onClose: () => void;
  onSavePaid: (sections: PaidSection[]) => void;
  onSaveSettings: (b: { label: string; note: string; start_at: string | null }) => void;
}

const eur = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${fmtMoney(v)} €`);

export function RouteDrawer({ route, config, onClose, onSavePaid, onSaveSettings }: Props) {
  const [paid, setPaid] = useState<PaidSection[]>(route.paid_sections);
  const [label, setLabel] = useState(route.label);
  const [note, setNote] = useState(route.note);
  const [startAt, setStartAt] = useState(route.start_at ?? "");
  useEffect(() => { setPaid(route.paid_sections); setLabel(route.label); setNote(route.note); setStartAt(route.start_at ?? ""); },
    [route.variant_id, route.version]);
  const c = route.cost, s = route.schedule, info = route.route_info;
  const margin = c?.profit ?? null;
  return (
    <div className="drawer-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <aside className="drawer">
        <header>
          <div>
            <div className="small muted">Trasa</div>
            <h2>{route.code}</h2>
            <div className="small muted">Wariant „{route.label}” · wersja {route.version} · zmiana: {route.updated_by || "—"}, {route.updated_at.replace("T", " ").slice(0, 16)}</div>
          </div>
          <button className="icon-btn" onClick={onClose}><X size={18} /></button>
        </header>

        {route.problems.map((p, i) => <div key={i} className="alert warn">{p}</div>)}
        {!route.evaluated && <div className="alert info">Trasy nie da się jeszcze policzyć (za mało punktów albo brak współrzędnych) - w tabeli są tylko dane ze zleceń.</div>}

        {c && (
          <div className="kpis">
            <div className="kpi"><span>Marża łącznie</span><b className={margin !== null && margin >= 0 ? "pos" : "neg"}>{eur(margin)}</b></div>
            <div className="kpi"><span>Przychód</span><b>{eur(c.revenue)}</b></div>
            <div className="kpi"><span>Koszty</span><b>{eur(c.total)}</b><em>paliwo {fmtInt(c.fuel ?? 0)} · myto {fmtInt(c.tolls ?? 0)} · praca {fmtInt(c.labor ?? 0)}{c.fees ? ` · przeprawy ${fmtInt(c.fees)}` : ""}</em></div>
            <div className="kpi"><span>Km pełne / puste</span><b>{fmtInt(c.loaded_km ?? 0)} / {fmtInt(c.empty_km ?? 0)}</b></div>
            <div className="kpi"><span>Naczepa</span>
              <b className={(c.peak_ldm ?? 0) <= route.limits.max_ldm && (c.peak_weight_t ?? 0) <= route.limits.max_weight_t ? "pos" : "neg"}>
                {fmtDec1(c.peak_ldm ?? 0)} / {route.limits.max_ldm} LDM</b>
              <em>{fmtDec1(c.peak_weight_t ?? 0)} / {route.limits.max_weight_t} t</em></div>
            {s && <div className="kpi"><span>Terminy</span><b className={s.feasible ? "pos" : "neg"}>{s.feasible ? "w oknach" : `+${s.max_late_h.toFixed(1)} h`}</b>
              <em>{(s.total_h / 24).toFixed(1)} dnia · czekanie {s.wait_h.toFixed(0)} h</em></div>}
          </div>
        )}
        {info && (
          <p className="small">
            {info.real ? `Trasa po drogach dla ciężarówek (${info.provider}): ${fmtInt(info.km)} km, ${info.hours.toFixed(1)} h jazdy.`
              : `Brak routingu po drogach (${info.error || "serwer niedostępny"}) - trasa orientacyjna (linia prosta).`}
            {info.real && info.straight_legs.length > 0 && ` Odcinki ${info.straight_legs.map((i) => i + 1).join(", ")} liczone linią prostą.`}
          </p>
        )}
        {s && s.late.length > 0 && <div className="alert warn">Plan nie mieści się w oknach czasowych: {s.late.map((l) => `${l.order_id} ${l.kind === "L" ? "załadunek" : "rozładunek"} (+${l.late_h.toFixed(1)} h)`).join("; ")}.</div>}
        {route.crossings.length > 0 && <p className="small">Wykryte na trasie: {route.crossings.map((x) => x.name).join("; ")}.</p>}

        <h3>Płatne odcinki trasy (prom / pociąg / tunel / inne)</h3>
        <p className="small muted">Koszt zwiększa kolumnę Prom/tunel i koszty trasy. Przeprawy wykryte automatycznie są wliczone osobno.</p>
        <table className="mini">
          <thead><tr><th>Rodzaj</th><th>Odcinek / opis</th><th>Koszt (€)</th><th /></tr></thead>
          <tbody>
            {paid.map((p, i) => (
              <tr key={i}>
                <td><select value={p.kind} onChange={(e) => setPaid(paid.map((x, j) => j === i ? { ...x, kind: e.target.value } : x))}>
                  {config.paid_kinds.map((k) => <option key={k}>{k}</option>)}</select></td>
                <td><input value={p.name} onChange={(e) => setPaid(paid.map((x, j) => j === i ? { ...x, name: e.target.value } : x))} /></td>
                <td><input type="number" min={0} step="0.01" value={p.cost_eur} onChange={(e) => setPaid(paid.map((x, j) => j === i ? { ...x, cost_eur: Number(e.target.value) } : x))} /></td>
                <td><button className="icon-btn sm" onClick={() => setPaid(paid.filter((_, j) => j !== i))}><Trash2 size={14} /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="row-actions">
          <button className="btn-sm" onClick={() => setPaid([...paid, { kind: config.paid_kinds[0], name: "", cost_eur: 0 }])}><Plus size={14} /> Dodaj odcinek</button>
          <button className="btn-sm primary" onClick={() => onSavePaid(paid)}>Zapisz płatne odcinki</button>
        </div>

        <h3>Ustawienia wariantu</h3>
        <label className="field">Nazwa wariantu<input value={label} maxLength={60} onChange={(e) => setLabel(e.target.value)} /></label>
        <label className="field">Wyjazd (data i godzina) - puste = automatycznie
          <input type="datetime-local" value={startAt} onChange={(e) => setStartAt(e.target.value)} /></label>
        <label className="field">Notatka<textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} /></label>
        <div className="row-actions"><button className="btn-sm primary" onClick={() => onSaveSettings({ label, note, start_at: startAt || null })}>Zapisz ustawienia</button></div>
      </aside>
    </div>
  );
}
