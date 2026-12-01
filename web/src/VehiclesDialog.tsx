import { useState } from "react";
import { Trash2, X } from "lucide-react";
import type { Vehicle } from "./types";

type Draft = Pick<Vehicle, "name" | "note" | "body" | "max_ldm" | "max_weight_t" | "start_country" | "start_postal" | "start_city">;
const blank: Draft = { name: "", note: "", body: "", max_ldm: 13.6, max_weight_t: 24, start_country: "PL", start_postal: "", start_city: "" };

export function VehiclesDialog({ vehicles, onClose, onSave, onRetire }: {
  vehicles: Vehicle[]; onClose: () => void; onSave: (d: Draft, id?: number) => void; onRetire: (id: number) => void;
}) {
  const [draft, setDraft] = useState<Draft>(blank);
  const [editing, setEditing] = useState<number | undefined>();
  const set = (k: keyof Draft) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setDraft({ ...draft, [k]: k === "max_ldm" || k === "max_weight_t" ? Number(e.target.value) : e.target.value });
  return (
    <div className="modal-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide">
        <header><h2>Pojazdy</h2><button className="icon-btn" onClick={onClose}><X size={18} /></button></header>
        <p className="small muted">Miejsce startu auta (kraj i kod) jest początkiem jego trasy, a LDM i ładowność - limitem sprawdzanym przy układaniu planu.</p>
        <table className="mini">
          <thead><tr><th>Nazwa / nr rej.</th><th>Nadwozie</th><th>LDM</th><th>Ładowność (t)</th><th>Start</th><th /></tr></thead>
          <tbody>
            {vehicles.map((v) => (
              <tr key={v.id} className={editing === v.id ? "sel" : ""}>
                <td><a className="link" onClick={() => { setEditing(v.id); setDraft({ ...v }); }}>{v.name}</a><div className="small muted">{v.note}</div></td>
                <td>{v.body}</td><td>{v.max_ldm}</td><td>{v.max_weight_t}</td>
                <td>{[v.start_country, v.start_postal, v.start_city].filter(Boolean).join(" ")}</td>
                <td><button className="icon-btn sm" title="Wycofaj pojazd" onClick={() => confirm(`Wycofać pojazd ${v.name}?`) && onRetire(v.id)}><Trash2 size={14} /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
        <h3>{editing ? "Edycja pojazdu" : "Nowy pojazd"}</h3>
        <div className="form-grid">
          <label className="field">Nazwa / numer rejestracyjny<input value={draft.name} onChange={set("name")} /></label>
          <label className="field">Nadwozie<input value={draft.body} onChange={set("body")} /></label>
          <label className="field">Maks. LDM<input type="number" step="0.1" value={draft.max_ldm} onChange={set("max_ldm")} /></label>
          <label className="field">Ładowność (t)<input type="number" step="0.5" value={draft.max_weight_t} onChange={set("max_weight_t")} /></label>
          <label className="field">Start: kraj<input maxLength={2} value={draft.start_country} onChange={set("start_country")} /></label>
          <label className="field">Start: kod pocztowy<input value={draft.start_postal} onChange={set("start_postal")} /></label>
          <label className="field">Start: miejscowość<input value={draft.start_city} onChange={set("start_city")} /></label>
          <label className="field">Uwagi<input value={draft.note} onChange={set("note")} /></label>
        </div>
        <footer>
          {editing && <button className="btn-sm" onClick={() => { setEditing(undefined); setDraft(blank); }}>Nowy zamiast edycji</button>}
          <button className="btn primary" disabled={!draft.name.trim()} onClick={() => { onSave(draft, editing); setEditing(undefined); setDraft(blank); }}>
            {editing ? "Zapisz zmiany" : "Dodaj pojazd"}</button>
        </footer>
      </div>
    </div>
  );
}
