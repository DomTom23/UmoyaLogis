import { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import type { PaidSection } from "./types";
import { NumInput } from "./num";

/** Lista płatnych odcinków trasy (prom / pociąg / tunel / inny): rodzaj z listy rozwijanej, opis i koszt. */
export function PaidEditor({ sections, kinds, onSave, compact }: {
  sections: PaidSection[]; kinds: string[]; onSave: (s: PaidSection[]) => void; compact?: boolean;
}) {
  const [paid, setPaid] = useState<PaidSection[]>(sections);
  useEffect(() => { setPaid(sections); }, [JSON.stringify(sections)]);   // eslint-disable-line react-hooks/exhaustive-deps
  const upd = (i: number, patch: Partial<PaidSection>) => setPaid(paid.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const dirty = JSON.stringify(paid) !== JSON.stringify(sections);
  return (
    <div className={compact ? "paid compact" : "paid"}>
      {paid.length > 0 && (
        <div className="x-scroll"><table className="mini">
          <thead><tr><th>Rodzaj</th><th>Odcinek / opis</th><th>Koszt (€)</th><th /></tr></thead>
          <tbody>
            {paid.map((p, i) => (
              <tr key={i}>
                <td><select value={p.kind} onChange={(e) => upd(i, { kind: e.target.value })}>{kinds.map((k) => <option key={k}>{k}</option>)}</select></td>
                <td><input value={p.name} placeholder="np. Dover–Calais" onChange={(e) => upd(i, { name: e.target.value })} /></td>
                <td><NumInput min={0} value={p.cost_eur} onValue={(n) => upd(i, { cost_eur: n ?? 0 })} aria-label={`Koszt odcinka ${i + 1}`} /></td>
                <td><button className="icon-btn sm" title="Usuń odcinek" onClick={() => setPaid(paid.filter((_, j) => j !== i))}><Trash2 size={14} /></button></td>
              </tr>
            ))}
          </tbody>
        </table></div>
      )}
      <div className="row-actions">
        <button className="btn-sm" onClick={() => setPaid([...paid, { kind: kinds[0], name: "", cost_eur: 0 }])}><Plus size={14} /> Dodaj płatny odcinek</button>
        <button className="btn-sm primary" disabled={!dirty} onClick={() => onSave(paid)}>Zapisz</button>
      </div>
    </div>
  );
}
