import { DebouncedInput } from "../DebouncedInput";
import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, History, Save } from "lucide-react";
import { simApi } from "../api";
import { fmtDec1, fmtInt } from "../format";
import { PlaceEditor } from "../PlaceEditor";
import { MultiPick } from "./cells";
import { NumInput } from "../num";
import { downloadCsv } from "./csv";
import type { HistoryFilter, HistoryRow } from "./types";

const PAGE = 150;                 // tyle wierszy historii rysujemy naraz (każdy ma kilkanaście pól do edycji - tysiące wierszy spowalniałyby stronę)
const EMPTY: HistoryFilter = { clients: [], text: "", from_countries: [], to_countries: [], date_from: null, date_to: null, outcome: "", from_codes: "", to_codes: "", limit: 3000 };
/** Pola zlecenia, które można poprawić w historii - zapisują się w jednej bazie zleceń (też w zapisanych tabelach i trasach Kalkulatora). */
const ORDER_KEYS = ["client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city", "load_date", "unload_date", "weight_t", "ldm", "distance_km", "price_eur"] as const;
const HIST_KEYS = ["realized_price_eur", "outcome", "note"] as const;
type OrderKey = typeof ORDER_KEYS[number];
type Edit = Partial<Pick<HistoryRow, OrderKey | typeof HIST_KEYS[number]>>;
const dayOf = (v: string | null | undefined) => (v ? String(v).slice(0, 10) : "");

/** Historia ofert: filtry, statystyki cen i poprawianie zleceń (zleceniodawca, miejsca, daty, LDM, waga, km, cena oferty) oraz ceny zrealizowanej, wyniku i notatki. */
export function HistoryPanel({ notify, refreshKey }: { notify: (level: "ok" | "warn" | "err", text: string) => void; refreshKey: number }) {
  const qc = useQueryClient();
  const count = useQuery({ queryKey: ["sim-history-count", refreshKey], queryFn: simApi.historyCount, staleTime: 5000 });
  const total = count.data?.total ?? 0;
  const [open, setOpen] = useState(false);
  const [f, setF] = useState<HistoryFilter>(EMPTY);
  const [edits, setEdits] = useState<Record<number, Edit>>({});
  const [limit, setLimit] = useState(PAGE);
  const [debounced, setDebounced] = useState(f);
  useEffect(() => { const t = window.setTimeout(() => setDebounced(f), 350); return () => window.clearTimeout(t); }, [f]);
  useEffect(() => setLimit(PAGE), [debounced]);
  const h = useQuery({ queryKey: ["sim-history", debounced], queryFn: () => simApi.history(debounced), enabled: open, staleTime: 5000, placeholderData: (p) => p });
  const rows = useMemo(() => h.data?.rows ?? [], [h.data]);
  const set = <K extends keyof HistoryFilter>(k: K, v: HistoryFilter[K]) => setF((p) => ({ ...p, [k]: v }));
  const val = <K extends keyof Edit>(r: HistoryRow, k: K): HistoryRow[K & keyof HistoryRow] => ((edits[r.id] && k in edits[r.id]! ? edits[r.id]![k] : r[k as keyof HistoryRow]) as HistoryRow[K & keyof HistoryRow]);
  const patch = (r: HistoryRow, e: Edit) => setEdits((p) => ({ ...p, [r.id]: { ...p[r.id], ...e } }));
  const diff = (r: HistoryRow, keys: readonly (OrderKey | typeof HIST_KEYS[number])[]) => {
    const e = edits[r.id];
    return e ? keys.filter((k) => k in e && ((e[k] ?? null) !== ((r[k as keyof HistoryRow] as unknown) ?? null))) : [];
  };
  const changed = rows.filter((r) => diff(r, ORDER_KEYS).length || diff(r, HIST_KEYS).length);

  const save = async () => {
    let done = 0, plans = 0;
    const errors: string[] = [];
    const hist = changed.filter((r) => diff(r, HIST_KEYS).length);
    try {
      if (hist.length) await simApi.updateHistory(hist.map((r) => ({ id: r.id, realized_price_eur: (val(r, "realized_price_eur") as number | null) ?? null, outcome: String(val(r, "outcome") ?? ""), note: String(val(r, "note") ?? "") })));
    } catch (e) { errors.push(e instanceof Error ? e.message : String(e)); }
    for (const r of changed) {
      const keys = diff(r, ORDER_KEYS);
      if (!keys.length) { done += 1; continue; }
      try {
        const res = await simApi.editOrderDb(r.uid, Object.fromEntries(keys.map((k) => [k, (val(r, k) as string | number | null) ?? null])), "history");
        plans += res.updated.plans; done += 1;
      } catch (e) { errors.push(`${r.client || r.uid.slice(0, 8)}: ${e instanceof Error ? e.message : String(e)}`); }
    }
    if (done) notify("ok", `Zapisano zmiany w historii (${done})${plans ? `; poprawiono też ${plans} ${plans === 1 ? "zlecenie" : "zleceń"} w trasach Kalkulatora` : ""}.`);
    if (errors.length) notify("warn", `Nie zapisano ${errors.length}: ${errors[0]}`);
    setEdits({});
    qc.invalidateQueries({ queryKey: ["sim-history"] });
    qc.invalidateQueries({ queryKey: ["sim-ws"] });                          // poprawka mogła zmienić wczytane oferty innej karty
  };
  const st = h.data?.stats;
  const txt = (r: HistoryRow, k: OrderKey, label: string, w = 130) => (
    <input value={String(val(r, k) ?? "")} aria-label={`${label} ${r.id}`} style={{ minWidth: w }} onChange={(e) => patch(r, { [k]: e.target.value })} />);
  const num = (r: HistoryRow, k: OrderKey, label: string, max?: number) => (
    <NumInput className="r" min={0} max={max} value={val(r, k) as number | null} aria-label={`${label} ${r.id}`} onValue={(n) => patch(r, { [k]: n })} />);
  const date = (r: HistoryRow, k: OrderKey, label: string) => (
    <input type="date" value={dayOf(val(r, k) as string | null)} aria-label={`${label} ${r.id}`} onChange={(e) => patch(r, { [k]: e.target.value || null })} />);
  return (
    <details className="card sim-fold" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary><History size={15} /> Historia ofert ({total})</summary>
      <div className="sim-fold-body">
        {total === 0 ? <p className="small muted">Historia jest pusta. Oferty zapisują się automatycznie przy każdym wyszukiwaniu (opcja „Zapisz oferty w historii”).</p> : (
          <>
            <div className="offers-filters nopad">
              <label>Szukaj<DebouncedInput className="search" value={f.text} onCommit={(v) => set("text", v)} placeholder="zleceniodawca, miasto, kod" aria-label="Szukaj w historii" /></label>
              <MultiPick label="Zleceniodawca" options={h.data?.clients ?? []} selected={f.clients} onChange={(v) => set("clients", v)} />
              <MultiPick label="Kraj zał." options={h.data?.from_countries ?? []} selected={f.from_countries} onChange={(v) => set("from_countries", v)} all="Dowolny" />
              <MultiPick label="Kraj rozł." options={h.data?.to_countries ?? []} selected={f.to_countries} onChange={(v) => set("to_countries", v)} all="Dowolny" />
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
                <thead><tr><th>Zobaczono</th><th>Zleceniodawca</th><th>Skąd</th><th>Dokąd</th><th>Data zał.</th><th>Data rozł.</th><th className="r">LDM</th><th className="r">Waga (t)</th><th className="r">Km</th><th className="r">Cena oferty</th>
                  <th>Cena zrealizowana</th><th>Wynik</th><th>Notatka</th><th className="r">Razy</th><th>Ostatnio</th></tr></thead>
                <tbody>{rows.slice(0, limit).map((r) => (
                  <tr key={r.id} className={diff(r, ORDER_KEYS).length || diff(r, HIST_KEYS).length ? "edited" : ""}>
                    <td className="nowrap" title={r.edited_at ? `Poprawiono ${r.edited_at.slice(0, 16).replace("T", " ")}` : undefined}>{r.first_seen_at.slice(0, 16).replace("T", " ")}{r.edited_at && <span className="badge" title={`Poprawiono ${r.edited_at.slice(0, 16).replace("T", " ")}`}> ✎</span>}</td>
                    <td>{txt(r, "client", "Zleceniodawca", 150)}</td>
                    <td className="nowrap"><PlaceEditor label={`Załadunek ${r.id}`} value={{ country: String(val(r, "start_country") ?? ""), postal: String(val(r, "start_postal") ?? ""), city: String(val(r, "start_city") ?? "") }}
                      onSave={(p) => patch(r, { start_country: p.country, start_postal: p.postal, start_city: p.city })}>{String(val(r, "start_country") ?? "")} {String(val(r, "start_postal") ?? "")} {String(val(r, "start_city") ?? "")}</PlaceEditor></td>
                    <td className="nowrap"><PlaceEditor label={`Rozładunek ${r.id}`} value={{ country: String(val(r, "end_country") ?? ""), postal: String(val(r, "end_postal") ?? ""), city: String(val(r, "end_city") ?? "") }}
                      onSave={(p) => patch(r, { end_country: p.country, end_postal: p.postal, end_city: p.city })}>{String(val(r, "end_country") ?? "")} {String(val(r, "end_postal") ?? "")} {String(val(r, "end_city") ?? "")}</PlaceEditor></td>
                    <td>{date(r, "load_date", "Data załadunku")}</td><td>{date(r, "unload_date", "Data rozładunku")}</td>
                    <td className="r">{num(r, "ldm", "LDM", 100)}</td><td className="r">{num(r, "weight_t", "Waga", 200)}</td><td className="r">{num(r, "distance_km", "Km")}</td><td className="r">{num(r, "price_eur", "Cena oferty")}</td>
                    <td><NumInput min={0} value={val(r, "realized_price_eur") as number | null} aria-label={`Cena zrealizowana ${r.id}`}
                               onValue={(n) => patch(r, { realized_price_eur: n })} /></td>
                    <td><select value={String(val(r, "outcome") ?? "")} aria-label={`Wynik ${r.id}`} onChange={(e) => patch(r, { outcome: e.target.value })}>
                      <option value="" />{(h.data?.outcomes ?? []).map((o) => <option key={o}>{o}</option>)}</select></td>
                    <td><input value={String(val(r, "note") ?? "")} aria-label={`Notatka ${r.id}`} onChange={(e) => patch(r, { note: e.target.value })} /></td>
                    <td className="r">{r.seen_count}</td><td className="nowrap">{r.last_seen_at.slice(0, 16).replace("T", " ")}</td>
                  </tr>
                ))}
                {!rows.length && <tr><td colSpan={15} className="empty">{h.isFetching ? "Wczytywanie…" : "Brak ofert spełniających filtr."}</td></tr>}</tbody>
              </table>
            </div>
            {rows.length > limit && (
              <div className="card-foot"><span className="small muted">Pokazano {limit} z {rows.length} ofert (filtry, statystyki i eksport CSV obejmują wszystkie).</span>
                <button className="btn-sm" onClick={() => setLimit((l) => l + PAGE)}>Pokaż więcej</button></div>
            )}
            <div className="sim-actions nopad">
              <button className="btn primary" disabled={!changed.length} onClick={save}><Save size={15} /> Zapisz zmiany{changed.length ? ` (${changed.length})` : ""}</button>
              <button className="btn" disabled={!rows.length} onClick={() => downloadCsv("historia_ofert.csv",
                ["Zobaczono", "Zleceniodawca", "Kraj zał.", "Kod zał.", "Miasto zał.", "Kraj rozł.", "Kod rozł.", "Miasto rozł.", "Data zał.", "Data rozł.", "LDM", "Waga (t)", "Km", "Cena oferty", "Cena zrealizowana", "Wynik", "Notatka", "Razy", "Ostatnio",
                  "Źródło", "Typ", "Pojazdy", "Nadwozie", "Dodatki", "Opis oferty", "Zał. od", "Zał. do", "Rozł. od", "Rozł. do"],
                rows.map((r) => [r.first_seen_at, r.client, r.start_country, r.start_postal, r.start_city, r.end_country, r.end_postal, r.end_city, r.load_date, r.unload_date, r.ldm, r.weight_t, r.distance_km, r.price_eur, r.realized_price_eur, r.outcome, r.note, r.seen_count, r.last_seen_at,
                  r.source, r.load_type, r.vehicles, r.body, r.extras, r.description, r.load_from, r.load_to, r.unload_from, r.unload_to]))}>
                <Download size={15} /> Pobierz CSV</button>
              <span className="small muted">Wszystkie pola zlecenia można poprawić - poprawka zapisuje się w bazie zleceń (także w zapisanych tabelach i w trasach Kalkulatora, o ile nie są zakończone). „Cena zrealizowana”, „Wynik” i „Notatka” zostają tylko w historii.</span>
            </div>
          </>
        )}
      </div>
    </details>
  );
}
