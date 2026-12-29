import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, Search } from "lucide-react";
import { api } from "./api";
import { DebouncedInput } from "./DebouncedInput";
import { fmtDec1, fmtInt, fmtMoney, plural } from "./format";
import type { ArchiveOrder, ArchiveRoute, Scope, Vehicle } from "./types";

const iso = (d: string | null | undefined) => (d ? d.slice(0, 10).split("-").reverse().join(".") : "—");
const money = (v: number | null | undefined) => (v === null || v === undefined ? "—" : fmtMoney(v));
const int = (v: number | null | undefined) => (v === null || v === undefined ? "—" : fmtInt(v));
const signed = (v: number | null | undefined, text: string) => (v === null || v === undefined ? "—" : <span className={v >= 0 ? "pos" : "neg"}>{text}</span>);

interface Col<T> { key: string; label: string; get: (r: T) => string | number | null; show: (r: T) => React.ReactNode; right?: boolean; hint?: string }

const ROUTE_COLS: Col<ArchiveRoute>[] = [
  { key: "code", label: "Nr trasy", get: (r) => r.code, show: (r) => <b>{r.code}</b> },
  { key: "vehicle", label: "Pojazd", get: (r) => r.vehicle, show: (r) => r.vehicle },
  { key: "start", label: "Start", get: (r) => r.start_date, show: (r) => iso(r.start_date) },
  { key: "end", label: "Koniec", get: (r) => r.end_date, show: (r) => iso(r.end_date) },
  { key: "from", label: "Skąd", get: (r) => r.from_place, show: (r) => r.from_place ?? "—" },
  { key: "to", label: "Dokąd", get: (r) => r.to_place, show: (r) => r.to_place ?? "—" },
  { key: "orders", label: "Zleceń", get: (r) => r.n_orders, show: (r) => r.n_orders, right: true },
  { key: "days", label: "Dni", get: (r) => r.days, show: (r) => int(r.days), right: true },
  { key: "km", label: "Km", get: (r) => r.km, show: (r) => int(r.km), right: true },
  { key: "revenue", label: "Przychód (€)", get: (r) => r.revenue_eur, show: (r) => money(r.revenue_eur), right: true },
  { key: "cost", label: "Koszt (€)", get: (r) => r.cost_eur, show: (r) => money(r.cost_eur), right: true },
  { key: "profit", label: "Marża (€)", get: (r) => r.profit_eur, show: (r) => signed(r.profit_eur, money(r.profit_eur)), right: true },
  { key: "margin", label: "Marża %", get: (r) => r.margin_pct, show: (r) => signed(r.margin_pct, `${fmtDec1(r.margin_pct ?? 0)} %`), right: true },
  { key: "perkm", label: "€/km", get: (r) => r.profit_per_km, show: (r) => signed(r.profit_per_km, money(r.profit_per_km)), right: true, hint: "Marża na kilometr trasy" },
  { key: "perday", label: "€/dzień", get: (r) => r.profit_per_day, show: (r) => signed(r.profit_per_day, money(r.profit_per_day)), right: true, hint: "Marża na dzień trasy" },
  { key: "variant", label: "Wariant", get: (r) => r.variant_label, show: (r) => <>{r.variant_label}{r.n_variants > 1 && <span className="small muted"> (z {r.n_variants})</span>}</> },
  { key: "done", label: "Zakończono", get: (r) => r.finished_at, show: (r) => <span title={r.finished_by ? `Zakończył(a): ${r.finished_by}` : undefined}>{iso(r.finished_at)}</span> },
  { key: "quality", label: "Dokładność", get: (r) => r.routing_ok, show: (r) => (r.routing_ok ? <span className="muted">po drogach</span> : <span className="neg" title="Trasy nie wyznaczono po drogach - km i koszty są przybliżone">przybliżone</span>) },
];

const ORDER_COLS: Col<ArchiveOrder>[] = [
  { key: "route", label: "Nr trasy", get: (r) => r.route_code, show: (r) => <b>{r.route_code}</b> },
  { key: "vehicle", label: "Pojazd", get: (r) => r.vehicle, show: (r) => r.vehicle },
  { key: "order", label: "Zlecenie", get: (r) => r.order_code, show: (r) => <>{r.order_code}<div className="small muted">z oferty {r.order_id}</div></> },
  { key: "client", label: "Zleceniodawca", get: (r) => r.client, show: (r) => r.client || "—" },
  { key: "from", label: "Skąd", get: (r) => `${r.from_country} ${r.from_city}`, show: (r) => `${r.from_country} · ${r.from_city || r.from_postal}` },
  { key: "to", label: "Dokąd", get: (r) => `${r.to_country} ${r.to_city}`, show: (r) => `${r.to_country} · ${r.to_city || r.to_postal}` },
  { key: "load", label: "Załadunek", get: (r) => r.load_date, show: (r) => iso(r.load_date) },
  { key: "unload", label: "Rozładunek", get: (r) => r.unload_date, show: (r) => iso(r.unload_date) },
  { key: "ldm", label: "LDM", get: (r) => r.ldm, show: (r) => (r.ldm === null ? "—" : fmtDec1(r.ldm)), right: true },
  { key: "km", label: "Km", get: (r) => r.km, show: (r) => int(r.km), right: true },
  { key: "total", label: "Łącznie (€)", get: (r) => r.total_eur, show: (r) => money(r.total_eur), right: true },
  { key: "cost", label: "Koszt (€)", get: (r) => r.cost_eur, show: (r) => money(r.cost_eur), right: true },
  { key: "margin", label: "Marża (€)", get: (r) => r.margin_eur, show: (r) => signed(r.margin_eur, money(r.margin_eur)), right: true },
  { key: "perkm", label: "Stawka €/km", get: (r) => r.rate_per_km, show: (r) => money(r.rate_per_km), right: true },
  { key: "pay", label: "Płatność", get: (r) => r.pay_status, show: (r) => r.pay_status },
  { key: "due", label: "Płatność do", get: (r) => r.pay_due, show: (r) => iso(r.pay_due) },
  { key: "dispatcher", label: "Dyspozytor", get: (r) => r.dispatcher, show: (r) => r.dispatcher || "—" },
];

function Grid<T extends { route_id: number }>({ cols, rows, rowKey }: { cols: Col<T>[]; rows: T[]; rowKey: (r: T) => string }) {
  const [sort, setSort] = useState<{ key: string; desc: boolean } | null>(null);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = cols.find((c) => c.key === sort.key);
    if (!col) return rows;
    const cmp = (a: T, b: T) => {
      const x = col.get(a), y = col.get(b);
      if (x === y) return 0;
      if (x === null || x === undefined) return 1;                       // puste zawsze na końcu
      if (y === null || y === undefined) return -1;
      return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), "pl")) * (sort.desc ? -1 : 1);
    };
    return [...rows].sort(cmp);
  }, [rows, sort, cols]);
  return (
    <div className="table-scroll archive-scroll">
      <table className="archive-grid">
        <thead><tr>{cols.map((c) => (
          <th key={c.key} className={`sortable ${c.right ? "r" : ""}`} title={c.hint ? `${c.hint}\n\nKliknij, aby sortować` : "Kliknij, aby sortować"} onClick={() => setSort((s) => (s?.key === c.key ? (s.desc ? null : { key: c.key, desc: true }) : { key: c.key, desc: false }))}>
            {c.label}{sort?.key === c.key && <span className="sort-ind">{sort.desc ? " ▼" : " ▲"}</span>}</th>))}</tr></thead>
        <tbody>{sorted.map((r) => <tr key={rowKey(r)}>{cols.map((c) => <td key={c.key} className={c.right ? "r" : ""}>{c.show(r)}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

/** Archiwum zakończonych tras: tabela do analiz (trasy albo zlecenia), sumy, filtry (auto, daty, tekst) i eksport do Excela / CSV. */
export function ArchiveTab({ scope, vehicles, vehicleId, notify }: {
  scope: Scope; vehicles: Vehicle[]; vehicleId: number | null; notify: (level: "ok" | "warn" | "err", text: string) => void;
}) {
  const [veh, setVeh] = useState<"all" | "this">("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [kind, setKind] = useState<"routes" | "orders">("routes");
  const [text, setText] = useState("");
  const vid = veh === "this" ? vehicleId : null;
  const q = useQuery({
    queryKey: ["archive", scope, vid, from, to, kind], staleTime: 15000,
    queryFn: () => api.archive({ vehicleId: vid, from: from || undefined, to: to || undefined, orders: kind === "orders" }, scope),
  });
  const t = q.data?.totals;
  const match = (r: object) => !text.trim() || Object.values(r).some((v) => typeof v === "string" && v.toLowerCase().includes(text.trim().toLowerCase()));
  const routes = useMemo(() => (q.data?.routes ?? []).filter(match), [q.data, text]);       // eslint-disable-line react-hooks/exhaustive-deps
  const orders = useMemo(() => (q.data?.orders ?? []).filter(match), [q.data, text]);       // eslint-disable-line react-hooks/exhaustive-deps
  const filter = { vehicleId: vid, from: from || undefined, to: to || undefined };
  const download = async (what: "xlsx" | "routes" | "orders") => {
    try {
      const blob = await api.archiveFile(what, filter, scope);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = what === "xlsx" ? `archiwum_tras_${new Date().toISOString().slice(0, 10)}.xlsx` : `archiwum_${what}_${new Date().toISOString().slice(0, 10)}.csv`;
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (e) { notify("err", e instanceof Error ? e.message : String(e)); }
  };
  const name = vehicles.find((v) => v.id === vehicleId)?.name;
  return (
    <div className="card archive">
      <div className="card-head">
        <div>
          <b>Archiwum zakończonych tras</b>
          <div className="small muted">Liczby tras (km, koszty, przychód, marża) są zamrożone w chwili zakończenia - tabela jest gotowa do analiz i eksportu.</div>
        </div>
        <div className="toolbar">
          <button className="btn-sm" onClick={() => download("xlsx")} title="Arkusze: Trasy, Zlecenia, Założenia (stawki kosztów każdej trasy)"><Download size={14} /> Excel (.xlsx)</button>
          <button className="btn-sm" onClick={() => download("routes")}>CSV tras</button>
          <button className="btn-sm" onClick={() => download("orders")}>CSV zleceń</button>
        </div>
      </div>
      <div className="archive-filters">
        <label>Auto
          <select className="sel" value={veh} onChange={(e) => setVeh(e.target.value as "all" | "this")}>
            <option value="all">Wszystkie auta</option>
            <option value="this" disabled={vehicleId === null}>Tylko {name ?? "wybrane auto"}</option>
          </select></label>
        <label>Zakończone od<input type="date" className="sel" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>do<input type="date" className="sel" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} /></label>
        <div className="seg" role="radiogroup" aria-label="Rodzaj tabeli">
          <button role="radio" aria-checked={kind === "routes"} className={kind === "routes" ? "on" : ""} onClick={() => setKind("routes")}>Trasy</button>
          <button role="radio" aria-checked={kind === "orders"} className={kind === "orders" ? "on" : ""} onClick={() => setKind("orders")}>Zlecenia</button>
        </div>
        <div className="filter global"><Search size={13} /><DebouncedInput placeholder="Szukaj w archiwum…" aria-label="Szukaj w archiwum" value={text} onCommit={setText} /></div>
      </div>
      {q.isError && <div className="alert warn">Nie udało się wczytać archiwum: {(q.error as Error).message}</div>}
      {t && t.routes > 0 && (
        <div className="kpis archive-kpis">
          <div className="kpi"><span>Trasy</span><b>{t.routes}</b><em>{t.orders} {plural(t.orders, "zlecenie", "zlecenia", "zleceń")} · {fmtInt(t.days)} dni</em></div>
          <div className="kpi"><span>Przychód</span><b>{fmtMoney(t.revenue_eur)} €</b><em>koszty {fmtMoney(t.cost_eur)} €</em></div>
          <div className="kpi"><span>Marża łącznie</span><b className={t.profit_eur >= 0 ? "pos" : "neg"}>{fmtMoney(t.profit_eur)} €</b><em>{t.margin_pct === null ? "—" : `${fmtDec1(t.margin_pct)} % przychodu`}</em></div>
          <div className="kpi"><span>Kilometry</span><b>{fmtInt(t.km)} km</b><em>{t.profit_per_km === null ? "—" : `${fmtMoney(t.profit_per_km)} € marży na km`}</em></div>
        </div>
      )}
      {q.isLoading && <div className="empty">Wczytywanie archiwum…</div>}
      {q.isSuccess && (q.data.routes.length === 0
        ? <div className="empty">Archiwum jest puste{from || to || veh === "this" ? " dla tych filtrów" : ""}. Zakończ trasę (przycisk ✓ w jej wierszu), a trafi tu z zamrożonymi liczbami.</div>
        : kind === "routes"
          ? <Grid cols={ROUTE_COLS} rows={routes} rowKey={(r) => String(r.route_id)} />
          : <Grid cols={ORDER_COLS} rows={orders} rowKey={(r) => `${r.route_id}-${r.pos}`} />)}
    </div>
  );
}
