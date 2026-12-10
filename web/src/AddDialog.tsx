import { DebouncedInput } from "./DebouncedInput";
import { useEffect, useMemo, useState } from "react";
import { X } from "lucide-react";
import { api } from "./api";
import { fmtMoney } from "./format";
import type { PoolOrder, RouteSheet, Scope } from "./types";

interface Props {
  routes: RouteSheet[];
  fmt: string;
  defaultRouteId: number | "new";
  onClose: () => void;
  /** target: istniejący wariant albo nowa trasa (null) */
  onSubmit: (target: { variantId: number; version: number } | null, orderIds: string[], manual: Record<string, unknown>[]) => void;
}

const emptyManual = { client: "", start_country: "DE", start_postal: "", start_city: "", end_country: "PL", end_postal: "", end_city: "",
  ldm: "", weight_t: "", price_eur: "", load_date: "", unload_date: "" };

export function AddDialog({ routes, fmt, defaultRouteId, onClose, onSubmit }: Props) {
  const [tab, setTab] = useState<"pool" | "manual">("pool");
  const [pool, setPool] = useState<PoolOrder[] | null>(null);
  const [savedAt, setSavedAt] = useState("");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [target, setTarget] = useState<number | "new">(defaultRouteId);
  const [m, setM] = useState<Record<string, string>>(emptyManual);

  useEffect(() => { api.pool(fmt).then((r) => { setPool(r.orders); setSavedAt(r.saved_at); }).catch(() => setPool([])); }, [fmt]);
  const inRoute = useMemo(() => new Set(routes.flatMap((r) => r.children.map((c) => c.order_id))), [routes]);
  const list = useMemo(() => (pool ?? []).filter((o) => {
    const hay = `${o.id} ${o.client ?? ""} ${o.start_postal} ${o.end_postal} ${o.start_city ?? ""} ${o.end_city ?? ""}`.toLowerCase();
    return hay.includes(q.toLowerCase());
  }).slice(0, 300), [pool, q]);

  const route = target === "new" ? null : routes.find((r) => r.route_id === target) ?? null;
  const submit = () => {
    const tgt = route ? { variantId: route.variant_id, version: route.version } : null;
    if (tab === "pool") onSubmit(tgt, [...picked], []);
    else {
      const num = (s: string) => (s === "" ? 0 : Number(s.replace(",", ".")));
      onSubmit(tgt, [], [{ ...m, ldm: num(m.ldm), weight_t: num(m.weight_t), price_eur: num(m.price_eur),
        load_date: m.load_date || null, unload_date: m.unload_date || null }]);
    }
  };
  const manualOk = m.start_country.length === 2 && m.start_postal && m.end_country.length === 2 && m.end_postal;
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => setM({ ...m, [k]: e.target.value });

  return (
    <div className="modal-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal">
        <header><h2>Dodaj zlecenie</h2><button className="icon-btn" onClick={onClose}><X size={18} /></button></header>
        <label className="field">Do trasy
          <select value={target} onChange={(e) => setTarget(e.target.value === "new" ? "new" : Number(e.target.value))}>
            <option value="new">➕ Nowa trasa</option>
            {routes.map((r) => <option key={r.route_id} value={r.route_id}>{r.code} · wariant „{r.label}”</option>)}
          </select>
        </label>
        <div className="tabs-mini">
          <button className={tab === "pool" ? "on" : ""} onClick={() => setTab("pool")}>Z wyszukiwania ({pool?.length ?? "…"})</button>
          <button className={tab === "manual" ? "on" : ""} onClick={() => setTab("manual")}>Ręcznie</button>
        </div>
        {tab === "pool" ? (
          <>
            <DebouncedInput className="search" placeholder="Szukaj (nr, zleceniodawca, kod, miasto)" value={q} onCommit={setQ} />
            {pool && pool.length === 0 && <p className="muted small">Brak zleceń. Wczytaj oferty i wyszukaj doładunki w Symulatorze - lista pojawi się tu sama{savedAt ? "" : "."}</p>}
            {savedAt && <p className="small muted">Pula z wyszukiwania w Symulatorze: {savedAt.replace("T", " ")}</p>}
            <div className="pool-list">
              {list.map((o) => {
                const used = inRoute.has(o.id);
                return (
                  <label key={o.id} className={`pool-item ${used ? "used" : ""}`}>
                    <input type="checkbox" disabled={used} checked={picked.has(o.id)}
                           onChange={() => { const n = new Set(picked); n.has(o.id) ? n.delete(o.id) : n.add(o.id); setPicked(n); }} />
                    <span><b>{o.id}</b> · {o.client || "—"}<br />
                      <span className="small muted">{o.start_country} {o.start_postal} → {o.end_country} {o.end_postal} · {o.ldm} LDM · {o.weight_t} t · {o.price_kind === "szacunek" ? "~" : ""}{fmtMoney(o.price_used_eur ?? o.price_eur)} €{o.price_kind === "szacunek" ? <> <span className="badge est" title={o.price_note}>szac.</span></> : ""}{used ? " · już na trasie" : ""}</span></span>
                  </label>
                );
              })}
            </div>
          </>
        ) : (
          <div className="form-grid">
            <label className="field">Zleceniodawca<input value={m.client} onChange={set("client")} /></label>
            <span />
            <label className="field">Załadunek: kraj<input maxLength={2} value={m.start_country} onChange={set("start_country")} /></label>
            <label className="field">Załadunek: kod pocztowy<input value={m.start_postal} onChange={set("start_postal")} /></label>
            <label className="field">Załadunek: miejscowość<input value={m.start_city} onChange={set("start_city")} /></label>
            <label className="field">Data załadunku<input type="date" value={m.load_date} onChange={set("load_date")} /></label>
            <label className="field">Rozładunek: kraj<input maxLength={2} value={m.end_country} onChange={set("end_country")} /></label>
            <label className="field">Rozładunek: kod pocztowy<input value={m.end_postal} onChange={set("end_postal")} /></label>
            <label className="field">Rozładunek: miejscowość<input value={m.end_city} onChange={set("end_city")} /></label>
            <label className="field">Data rozładunku<input type="date" value={m.unload_date} onChange={set("unload_date")} /></label>
            <label className="field">LDM<input type="number" step="0.1" value={m.ldm} onChange={set("ldm")} /></label>
            <label className="field">Waga (t)<input type="number" step="0.1" value={m.weight_t} onChange={set("weight_t")} /></label>
            <label className="field">Fracht (€)<input type="number" step="0.01" value={m.price_eur} onChange={set("price_eur")} /></label>
          </div>
        )}
        <footer>
          <button className="btn-sm" onClick={onClose}>Anuluj</button>
          <button className="btn primary" disabled={tab === "pool" ? picked.size === 0 : !manualOk} onClick={submit}>
            {tab === "pool" ? `Dodaj wybrane (${picked.size})` : "Dodaj zlecenie"}</button>
        </footer>
      </div>
    </div>
  );
}
export type { Scope };
