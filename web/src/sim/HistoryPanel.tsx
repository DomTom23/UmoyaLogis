import { DebouncedInput } from "../DebouncedInput";
import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, History, Save } from "lucide-react";
import { simApi } from "../api";
import { fmtDec1, fmtInt } from "../format";
import { downloadCsv } from "./csv";
import type { HistoryFilter, HistoryRow } from "./types";

const EMPTY: HistoryFilter = { clients: [], text: "", from_countries: [], to_countries: [], date_from: null, date_to: null, outcome: "", from_codes: "", to_codes: "", limit: 3000 };
type Edit = Pick<HistoryRow, "realized_price_eur" | "outcome" | "note">;

/** Historia ofert: filtry, statystyki cen i poprawianie ceny zrealizowanej, wyniku i notatki. */
export function HistoryPanel({ notify, refreshKey }: { notify: (level: "ok" | "warn" | "err", text: string) => void; refreshKey: number }) {
  const qc = useQueryClient();
  const count = useQuery({ queryKey: ["sim-history-count", refreshKey], queryFn: simApi.historyCount, staleTime: 5000 });
  const total = count.data?.total ?? 0;
  const [open, setOpen] = useState(false);
  const [f, setF] = useState<HistoryFilter>(EMPTY);
  const [edits, setEdits] = useState<Record<number, Edit>>({});
  const [debounced, setDebounced] = useState(f);
  useEffect(() => { const t = window.setTimeout(() => setDebounced(f), 350); return () => window.clearTimeout(t); }, [f]);
  const h = useQuery({ queryKey: ["sim-history", debounced], queryFn: () => simApi.history(debounced), enabled: open, staleTime: 5000, placeholderData: (p) => p });
  const rows = useMemo(() => h.data?.rows ?? [], [h.data]);
  const set = <K extends keyof HistoryFilter>(k: K, v: HistoryFilter[K]) => setF((p) => ({ ...p, [k]: v }));
  const val = (r: HistoryRow): Edit => edits[r.id] ?? { realized_price_eur: r.realized_price_eur, outcome: r.outcome, note: r.note };
  const patch = (r: HistoryRow, e: Partial<Edit>) => setEdits((p) => ({ ...p, [r.id]: { ...val(r), ...e } }));
  const changed = rows.filter((r) => { const e = edits[r.id]; return e && (e.realized_price_eur !== r.realized_price_eur || e.outcome !== r.outcome || e.note !== r.note); });

  const save = async () => {
    try {
      const res = await simApi.updateHistory(changed.map((r) => ({ id: r.id, ...edits[r.id]! })));
      notify("ok", `Zapisano zmiany w historii (${res.updated}).`); setEdits({});
      qc.invalidateQueries({ queryKey: ["sim-history"] });
    } catch (e) { notify("err", e instanceof Error ? e.message : String(e)); }
  };
  const st = h.data?.stats;
  return (
    <details className="card sim-fold" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary><History size={15} /> Historia ofert ({total})</summary>
      <div className="sim-fold-body">
        {total === 0 ? <p className="small muted">Historia jest pusta. Oferty zapisują się automatycznie przy każdym wyszukiwaniu (opcja „Zapisz oferty w historii”).</p> : (
          <>
            <div className="offers-filters nopad">
              <label>Szukaj<DebouncedInput className="search" value={f.text} onCommit={(v) => set("text", v)} placeholder="zleceniodawca, miasto, kod" aria-label="Szukaj w historii" /></label>
              <label>Zleceniodawca
                <select value={f.clients[0] ?? ""} onChange={(e) => set("clients", e.target.value ? [e.target.value] : [])} aria-label="Zleceniodawca w historii">
                  <option value="">Wszyscy</option>{(h.data?.clients ?? []).map((c) => <option key={c}>{c}</option>)}</select></label>
              <label>Kraj zał.<select value={f.from_countries[0] ?? ""} onChange={(e) => set("from_countries", e.target.value ? [e.target.value] : [])} aria-label="Kraj załadunku w historii">
                <option value="">Dowolny</option>{(h.data?.from_countries ?? []).map((c) => <option key={c}>{c}</option>)}</select></label>
              <label>Kraj rozł.<select value={f.to_countries[0] ?? ""} onChange={(e) => set("to_countries", e.target.value ? [e.target.value] : [])} aria-label="Kraj rozładunku w historii">
                <option value="">Dowolny</option>{(h.data?.to_countries ?? []).map((c) => <option key={c}>{c}</option>)}</select></label>
              <label>Wynik<select value={f.outcome} onChange={(e) => set("outcome", e.target.value)} aria-label="Wynik w historii">
                <option value="">(wszystkie)</option>{(h.data?.outcomes ?? []).map((o) => <option key={o}>{o}</option>)}</select></label>
              <label>Od<input type="date" value={f.date_from ?? ""} onChange={(e) => set("date_from", e.target.value || null)} /></label>
              <label>Do<input type="date" value={f.date_to ?? ""} onChange={(e) => set("date_to", e.target.value || null)} /></label>
              <label>Kod zał.<input value={f.from_codes} onChange={(e) => set("from_codes", e.target.value)} placeholder="DE 20, FR 77" /></label>
              <label>Kod rozł.<input value={f.to_codes} onChange={(e) => set("to_codes", e.target.value)} placeholder="PL 00, GB M" /></label>
            </div>
            <div className="sim-cards">
              <div className="kpi"><span>Oferty</span><b>{st?.count ?? 0}</b></div>
              <div className="kpi"><span>Mediana ceny</span><b>{st?.median != null ? `${fmtInt(st.median)} EUR` : "—"}</b></div>
              <div className="kpi"><span>Śr. EUR / LDM</span><b>{st?.per_ldm != null ? fmtInt(st.per_ldm) : "—"}</b></div>
              <div className="kpi"><span>Śr. EUR / km</span><b>{st?.per_km != null ? fmtDec1(st.per_km) : "—"}</b></div>
            </div>
            <div className="table-scroll small-scroll tall">
              <table className="mini sim-hist">
                <thead><tr><th>Zobaczono</th><th>Zleceniodawca</th><th>Skąd</th><th>Dokąd</th><th>Data zał.</th><th className="r">LDM</th><th className="r">Km</th><th className="r">Cena oferty</th>
                  <th>Cena zrealizowana</th><th>Wynik</th><th>Notatka</th><th className="r">Razy</th></tr></thead>
                <tbody>{rows.map((r) => (
                  <tr key={r.id}>
                    <td className="nowrap">{r.first_seen_at.slice(0, 16).replace("T", " ")}</td><td>{r.client || "—"}</td>
                    <td className="nowrap">{r.start_country} {r.start_postal} {r.start_city}</td><td className="nowrap">{r.end_country} {r.end_postal} {r.end_city}</td>
                    <td className="nowrap">{r.load_date ?? "—"}</td><td className="r">{r.ldm != null ? fmtDec1(r.ldm) : "—"}</td><td className="r">{r.distance_km != null ? fmtInt(r.distance_km) : "—"}</td>
                    <td className="r">{r.price_eur != null ? fmtInt(r.price_eur) : "—"}</td>
                    <td><input type="number" min={0} value={val(r).realized_price_eur ?? ""} aria-label={`Cena zrealizowana ${r.id}`}
                               onChange={(e) => patch(r, { realized_price_eur: e.target.value === "" ? null : Number(e.target.value) })} /></td>
                    <td><select value={val(r).outcome} aria-label={`Wynik ${r.id}`} onChange={(e) => patch(r, { outcome: e.target.value })}>
                      <option value="" />{(h.data?.outcomes ?? []).map((o) => <option key={o}>{o}</option>)}</select></td>
                    <td><input value={val(r).note} aria-label={`Notatka ${r.id}`} onChange={(e) => patch(r, { note: e.target.value })} /></td>
                    <td className="r">{r.seen_count}</td>
                  </tr>
                ))}
                {!rows.length && <tr><td colSpan={12} className="empty">{h.isFetching ? "Wczytywanie…" : "Brak ofert spełniających filtr."}</td></tr>}</tbody>
              </table>
            </div>
            <div className="sim-actions nopad">
              <button className="btn primary" disabled={!changed.length} onClick={save}><Save size={15} /> Zapisz zmiany{changed.length ? ` (${changed.length})` : ""}</button>
              <button className="btn" disabled={!rows.length} onClick={() => downloadCsv("historia_ofert.csv",
                ["Zobaczono", "Zleceniodawca", "Kraj zał.", "Kod zał.", "Miasto zał.", "Kraj rozł.", "Kod rozł.", "Miasto rozł.", "Data zał.", "LDM", "Km", "Cena oferty", "Cena zrealizowana", "Wynik", "Notatka", "Razy"],
                rows.map((r) => [r.first_seen_at, r.client, r.start_country, r.start_postal, r.start_city, r.end_country, r.end_postal, r.end_city, r.load_date, r.ldm, r.distance_km, r.price_eur, r.realized_price_eur, r.outcome, r.note, r.seen_count]))}>
                <Download size={15} /> Pobierz CSV</button>
              <span className="small muted">Kolumny „Cena zrealizowana”, „Wynik” i „Notatka” można edytować - przydadzą się do analizy cen.</span>
            </div>
          </>
        )}
      </div>
    </details>
  );
}
