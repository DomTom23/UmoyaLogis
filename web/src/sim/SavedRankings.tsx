import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Save, Trash2 } from "lucide-react";
import { ApiError, simApi } from "../api";
import { fmtInt } from "../format";

type Notify = (level: "ok" | "warn" | "err", text: string) => void;

/** Zapisane rankingi: zapis widocznej tabeli wariantów pod nazwą (wartości z chwili zapisu), podgląd i usuwanie zapisanych. */
export function SavedRankings({ aid, kind, keys, firm, notify }: { aid: string; kind: "ltl" | "ftl"; keys: string[]; firm: boolean; notify: Notify }) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [overwrite, setOverwrite] = useState(false);
  const [pick, setPick] = useState("");
  const list = useQuery({ queryKey: ["sim-rankings"], queryFn: () => simApi.rankings(), staleTime: 30000 });
  const rankings = list.data?.rankings ?? [];
  const current = pick && rankings.some((r) => r.name === pick) ? pick : rankings[0]?.name ?? "";
  const view = useQuery({ queryKey: ["sim-ranking", current], queryFn: () => simApi.loadRanking(current), enabled: !!current, staleTime: Infinity });
  const save = async () => {
    try {
      const r = await simApi.saveRanking({ analysis_id: aid, kind, keys, name, overwrite, firm });
      qc.setQueryData(["sim-rankings"], { rankings: r.rankings }); qc.invalidateQueries({ queryKey: ["sim-ranking"] });
      setPick(r.name); setName(""); notify("ok", `Zapisano ranking „${r.name}”.`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) notify("warn", `Ranking „${name.trim()}” już istnieje - zaznacz „Nadpisz” albo zmień nazwę.`);
      else notify("warn", e instanceof Error ? e.message : String(e));
    }
  };
  const remove = async () => {
    if (!current || !confirm(`Usunąć zapisany ranking „${current}”?`)) return;
    const r = await simApi.deleteRanking(current);
    qc.setQueryData(["sim-rankings"], { rankings: r.rankings }); qc.removeQueries({ queryKey: ["sim-ranking", current] }); setPick("");
  };
  return (
    <details className="sim-fold saved-rankings">
      <summary>💾 Zapisz ranking pod nazwą / zobacz zapisane rankingi</summary>
      <div className="sim-fold-body">
        <div className="sim-actions nopad">
          <label className="field">Nazwa rankingu<input value={name} onChange={(e) => setName(e.target.value)} placeholder="np. Ranking tydzień 42" aria-label="Nazwa rankingu"
                                                         title="Zapisuje widoczną powyżej tabelę wariantów (wartości z chwili zapisu)." onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) void save(); }} /></label>
          <label className="sim-check"><input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} /><span>Nadpisz, jeśli nazwa już istnieje</span></label>
          <button className="btn primary" disabled={!name.trim() || !keys.length} onClick={() => void save()}><Save size={15} /> Zapisz ranking</button>
        </div>
        {!rankings.length ? <div className="small muted">Brak zapisanych rankingów.</div> : (
          <>
            <div className="sim-actions nopad">
              <label className="field">Zapisane rankingi
                <select value={current} onChange={(e) => setPick(e.target.value)} aria-label="Zapisane rankingi">
                  {rankings.map((r) => <option key={r.name} value={r.name}>{r.name} · {r.n_rows} wariantów · {r.updated_at.replace("T", " ")}</option>)}
                </select></label>
              <button className="btn" onClick={() => void remove()}><Trash2 size={15} /> Usuń ten ranking</button>
            </div>
            {view.data && (
              <div className="table-scroll detail-scroll"><table className="mini">
                <thead><tr>{view.data.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                <tbody>{view.data.rows.map((r, i) => <tr key={i}>{view.data!.columns.map((c) => <td key={c}>{typeof r[c] === "number" && !c.includes("/") && c !== "#" ? fmtInt(r[c] as number) : String(r[c] ?? "—")}</td>)}</tr>)}</tbody>
              </table></div>
            )}
          </>
        )}
      </div>
    </details>
  );
}
