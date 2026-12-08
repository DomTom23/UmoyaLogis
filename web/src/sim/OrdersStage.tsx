import { useMemo, useState } from "react";
import { AlertTriangle, Info, RotateCcw, X } from "lucide-react";
import { fmtInt } from "../format";
import type { AnalyzeResult, SimOrder } from "./types";

type SortKey = "id" | "client" | "from" | "to" | "load_date" | "ldm" | "weight_t" | "dist" | "price_eur" | "used" | "profit";
const dist = (o: SimOrder) => o.distance_km ?? o.distance_est_km ?? null;
const sortVal = (o: SimOrder, k: SortKey): string | number | null => {
  switch (k) {
    case "from": return `${o.start_country} ${o.start_postal}`;
    case "to": return `${o.end_country} ${o.end_postal}`;
    case "dist": return dist(o);
    case "used": return o.price_used_eur ?? null;
    case "profit": return o.profit_single_eur ?? null;
    default: return (o[k] as string | number | null) ?? null;
  }
};
const place = (c: string, p: string, city: string) => <span className="chip-place"><b>{c}</b><span>{p}{city ? ` ${city}` : ""}</span></span>;
const dateText = (d: string | null) => (d ? `${d.slice(8, 10)}.${d.slice(5, 7)}` : "—");

/** Komórka liczbowa do poprawienia: zmiana zatwierdza się po wyjściu z pola i uruchamia nową kwalifikację. */
function NumCell({ value, onCommit, label }: { value: number | null | undefined; onCommit: (v: number | null) => void; label: string }) {
  const [text, setText] = useState<string | null>(null);
  const shown = text ?? (value === null || value === undefined ? "" : String(value));
  const commit = () => {
    if (text === null) return;
    const n = text.trim() === "" ? null : Number(text.replace(",", "."));
    setText(null);
    if (n === null || Number.isFinite(n)) { if (n !== (value ?? null)) onCommit(n); }
  };
  return <input className="cell-num" inputMode="decimal" value={shown} aria-label={label}
                onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />;
}

export function OrdersStage({ result, loading, removed, source, onEdit, onRemove, onRestore }: {
  result: AnalyzeResult | undefined; loading: boolean; removed: string[]; source: string;
  onEdit: (id: string, field: string, value: number | null) => void; onRemove: (id: string) => void; onRestore: (ids?: string[]) => void;
}) {
  const [q, setQ] = useState("");
  const [show, setShow] = useState<"all" | "used" | "excluded">("all");
  const [noPrice, setNoPrice] = useState(false);
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "id", desc: false });
  const orders = result?.orders ?? [];
  const rows = useMemo(() => {
    const t = q.trim().toLowerCase();
    const list = orders.filter((o) =>
      (show === "all" || (show === "used") === !o.exclusion) && (!noPrice || o.price_eur === null || o.price_eur === undefined) &&
      (!t || [o.id, o.client, o.start_country, o.start_postal, o.start_city, o.end_country, o.end_postal, o.end_city].join(" ").toLowerCase().includes(t)));
    const dir = sort.desc ? -1 : 1;
    return [...list].sort((a, b) => {
      const x = sortVal(a, sort.key), y = sortVal(b, sort.key);
      if (x === y) return 0;
      if (x === null) return 1;
      if (y === null) return -1;                       // puste zawsze na końcu
      return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), "pl", { numeric: true })) * dir;
    });
  }, [orders, q, show, noPrice, sort]);
  const s = result?.summary;
  const head = (key: SortKey, label: string, cls = "") => (
    <th className={`sortable ${cls}`} onClick={() => setSort((p) => ({ key, desc: p.key === key ? !p.desc : false }))}
        aria-sort={sort.key === key ? (sort.desc ? "descending" : "ascending") : "none"}>
      {label}{sort.key === key && <span className="sort-ind"> {sort.desc ? "▼" : "▲"}</span>}</th>
  );

  if (!orders.length) {
    return (
      <div className="card"><div className="empty">
        {loading ? "Przeliczanie zleceń…" : removed.length
          ? <>Wszystkie zlecenia usunięto z wyszukiwania. <button className="link-btn" onClick={() => onRestore()}><RotateCcw size={12} /> Przywróć wszystkie</button></>
          : "Brak zleceń. Wczytaj oferty w zakładce „Dane”."}
      </div></div>
    );
  }
  return (
    <div className="sim-orders">
      {s && (
        <div className="sim-cards">
          <div className="kpi"><span>Wczytane oferty</span><b>{s.total}</b><em>źródło: {source || "—"}</em></div>
          <div className="kpi accent"><span>Weszło do wyszukiwania</span><b>{s.used}</b><em>{s.total ? Math.round((100 * s.used) / s.total) : 0}% ofert</em></div>
          <div className="kpi"><span>Wykluczone</span><b>{s.excluded}</b><em>powody poniżej</em></div>
          <div className="kpi"><span>Ceny szacunkowe</span><b>{s.estimated}</b><em>oferty bez ceny z regułą</em></div>
        </div>
      )}
      {s && s.reasons.length > 0 && (
        <div className="alert info"><Info size={14} /> Wykluczone (oferta może mieć kilka powodów): {s.reasons.map((r) => `${r.reason} - ${r.count}`).join("; ")}.
          Warunki zmienisz w ustawieniach („Zestaw i oferty”, „Koszty i ceny”).</div>
      )}
      {s && s.unlocated.length > 0 && (
        <div className="alert warn"><AlertTriangle size={14} /> Nie ustalono dokładnie położenia kodów: {s.unlocated.slice(0, 12).join(", ")}{s.unlocated.length > 12 ? "…" : ""}.
          Użyto środka kraju lub przybliżenia, więc dystanse tych zleceń są przybliżone.</div>
      )}
      {removed.length > 0 && (
        <div className="alert info">Usunięte z wyszukiwania: {removed.join(", ")}.{" "}
          <button className="link-btn" onClick={() => onRestore()}><RotateCcw size={12} /> Przywróć wszystkie</button></div>
      )}
      <div className="card">
        <div className="offers-filters">
          <label>Szukaj<input className="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="zleceniodawca, miasto, kod, nr" aria-label="Szukaj zleceń" /></label>
          <label>Pokaż
            <select value={show} onChange={(e) => setShow(e.target.value as typeof show)} aria-label="Pokaż zlecenia">
              <option value="all">Wszystkie</option><option value="used">W wyszukiwaniu</option><option value="excluded">Wykluczone</option></select></label>
          <label className="check-l"><input type="checkbox" checked={noPrice} onChange={(e) => setNoPrice(e.target.checked)} />Tylko bez ceny</label>
          <span className="small muted grow">{rows.length} z {orders.length} zleceń{loading ? " · przeliczanie…" : ""}. Cenę, LDM, wagę i dystans można poprawić w tabeli.</span>
        </div>
        <div className="table-scroll">
          <table className="grid sim-grid">
            <thead><tr>
              {head("id", "Nr")}{head("client", "Zleceniodawca")}{head("from", "Załadunek")}{head("to", "Rozładunek")}{head("load_date", "Data")}
              {head("ldm", "LDM", "r")}{head("weight_t", "Waga t", "r")}{head("dist", "Km", "r")}{head("price_eur", "Cena oferty", "r")}
              {head("used", "Cena użyta", "r")}{head("profit", "Zysk samodz.", "r")}<th>Status</th><th />
            </tr></thead>
            <tbody>
              {rows.map((o) => (
                <tr key={o.id} className={o.exclusion ? "excluded" : ""}>
                  <td className="strong">{o.id}{o.load_type === "FTL" && <span className="badge ftl">FTL</span>}</td>
                  <td>{o.client || "—"}</td>
                  <td>{place(o.start_country, o.start_postal, o.start_city)}</td>
                  <td>{place(o.end_country, o.end_postal, o.end_city)}</td>
                  <td className="nowrap">{dateText(o.load_date)} → {dateText(o.unload_date)}</td>
                  <td className="r"><NumCell value={o.ldm} label={`LDM ${o.id}`} onCommit={(v) => onEdit(o.id, "ldm", v)} /></td>
                  <td className="r"><NumCell value={o.weight_t} label={`Waga ${o.id}`} onCommit={(v) => onEdit(o.id, "weight_t", v)} /></td>
                  <td className="r"><NumCell value={o.distance_km ?? null} label={`Dystans ${o.id}`} onCommit={(v) => onEdit(o.id, "distance_km", v)} />
                    {o.distance_km == null && o.distance_est_km != null && <div className="small muted">~{fmtInt(o.distance_est_km)}</div>}</td>
                  <td className="r"><NumCell value={o.price_eur ?? null} label={`Cena ${o.id}`} onCommit={(v) => onEdit(o.id, "price_eur", v)} /></td>
                  <td className="r" title={o.price_note || undefined}>
                    {o.price_used_eur != null ? <>{fmtInt(o.price_used_eur)}{o.price_kind === "szacunek" && <span className="badge est">szac.</span>}</> : <span className="muted">—</span>}</td>
                  <td className={`r ${o.profit_single_eur != null ? (o.profit_single_eur > 0 ? "pos" : "neg") : ""}`}>{o.profit_single_eur != null ? fmtInt(o.profit_single_eur) : "—"}</td>
                  <td className="small">{o.exclusion ? <span className="why" title={o.exclusion}>{o.exclusion}</span> : <span className="used-b">w wyszukiwaniu</span>}</td>
                  <td><button className="icon-btn sm" title="Usuń z wyszukiwania" aria-label={`Usuń ${o.id} z wyszukiwania`} onClick={() => onRemove(o.id)}><X size={14} /></button></td>
                </tr>
              ))}
              {!rows.length && <tr><td colSpan={13} className="empty">Brak zleceń spełniających filtr.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
