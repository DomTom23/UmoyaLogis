import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderOpen, Trash2 } from "lucide-react";
import { simApi } from "../api";
import type { SimOrder } from "./types";

/** Zapisane tabele zleceń (z poprawkami): wczytanie do pracy albo usunięcie. */
export function TablesPanel({ busy, onLoad, notify }: {
  busy: boolean; onLoad: (name: string, orders: SimOrder[]) => void; notify: (level: "ok" | "warn" | "err", text: string) => void;
}) {
  const qc = useQueryClient();
  const tables = useQuery({ queryKey: ["sim-tables"], queryFn: simApi.tables, staleTime: 5000 });
  const list = tables.data?.tables ?? [];
  const [choice, setChoice] = useState("");
  const [confirmDel, setConfirmDel] = useState(false);
  const name = list.some((t) => t.name === choice) ? choice : list[0]?.name ?? "";

  const load = async () => {
    try { const r = await simApi.loadTable(name); onLoad(name, r.orders); }
    catch (e) { notify("err", e instanceof Error ? e.message : String(e)); }
  };
  const remove = async () => {
    try { const r = await simApi.deleteTable(name); qc.setQueryData(["sim-tables"], { tables: r.tables }); notify("ok", `Usunięto tabelę „${name}”.`); setConfirmDel(false); }
    catch (e) { notify("err", e instanceof Error ? e.message : String(e)); }
  };
  return (
    <details className="card sim-fold">
      <summary><FolderOpen size={15} /> Zapisane tabele zleceń ({list.length})</summary>
      <div className="sim-fold-body">
        {list.length === 0 ? <p className="small muted">Nic jeszcze nie zapisano. Po wczytaniu danych użyj „Zapisz tabelę” w zakładce „Zlecenia”.</p> : (
          <div className="row-actions">
            <label className="field grow-field">Wybierz zapisaną tabelę
              <select value={name} onChange={(e) => { setChoice(e.target.value); setConfirmDel(false); }}>
                {list.map((t) => <option key={t.name} value={t.name}>{t.name} · {t.n_rows} zleceń · {t.updated_at.replace("T", " ")}</option>)}
              </select></label>
            <button className="btn" disabled={busy || !name} onClick={load}><FolderOpen size={15} /> Wczytaj</button>
            <label className="sim-check"><input type="checkbox" checked={confirmDel} onChange={(e) => setConfirmDel(e.target.checked)} /><span>Potwierdzam usunięcie</span></label>
            <button className="btn" disabled={!confirmDel || !name} onClick={remove}><Trash2 size={15} /> Usuń</button>
          </div>
        )}
      </div>
    </details>
  );
}
