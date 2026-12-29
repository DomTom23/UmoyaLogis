import { DebouncedInput } from "./DebouncedInput";
import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, GripVertical, Plus, RotateCcw } from "lucide-react";
import { api } from "./api";
import { Editable } from "./Cells";
import { dragHandle, getDrag, setDrag, useDrag } from "./dnd";
import { fmtDec1, fmtInt, heavyTitle, plural } from "./format";
import { PlaceEditor } from "./PlaceEditor";
import type { PoolOrder, RouteSheet } from "./types";
import { CheckNotes, checksOf } from "./checks";

type SortKey = "id" | "client" | "from" | "to" | "load" | "ldm" | "weight" | "price" | "km" | "ekm";
interface Filters {
  q: string; fromCountry: string; toCountry: string; maxLdm: string; maxWeight: string; minPrice: string; minEkm: string;
  dateFrom: string; dateTo: string; hideUsed: boolean;
}
const NO_FILTERS: Filters = { q: "", fromCountry: "", toCountry: "", maxLdm: "", maxWeight: "", minPrice: "", minEkm: "", dateFrom: "", dateTo: "", hideUsed: false };

const num = (s: string) => (s.trim() === "" ? null : Number(s.replace(",", ".")));
const priceOf = (o: PoolOrder) => o.price_used_eur ?? o.price_eur ?? 0;
const kmOf = (o: PoolOrder): number | null => {
  const k = o.distance_km ?? o.distance_est_km;
  return typeof k === "number" && k > 0 ? k : null;
};
const ekmOf = (o: PoolOrder): number | null => { const k = kmOf(o); return k ? priceOf(o) / k : null; };
const day = (s?: string | null) => (s ? s.slice(0, 10) : "");
const plDate = (s?: string | null) => { const d = day(s); return d ? `${d.slice(8, 10)}.${d.slice(5, 7)}` : "—"; };
const place = (c: string, p: string, city?: string) => `${c} ${p}${city ? ` ${city}` : ""}`;

const SHORT_KM = 30;
const SORTERS: Record<SortKey, (o: PoolOrder) => string | number | null> = {
  id: (o) => o.id, client: (o) => (o.client ?? "").toLowerCase(), from: (o) => place(o.start_country, o.start_postal), to: (o) => place(o.end_country, o.end_postal),
  load: (o) => day(o.load_date) || null, ldm: (o) => o.ldm, weight: (o) => o.weight_t, price: priceOf, km: kmOf,
  ekm: (o) => ((kmOf(o) ?? 0) >= SHORT_KM ? ekmOf(o) : null),            // przy paru kilometrach stawka za km nic nie mówi (404 €/km): takie oferty są na końcu
};

/** Lista wszystkich zleceń z ostatniego wyszukiwania w Symulatorze: filtry, sortowanie i dodanie do trasy jednym kliknięciem. */
export function OffersTab({ routes, fmt, busy, onAdd, notify }: {
  routes: RouteSheet[]; fmt: string; busy: boolean;
  /** target: numer trasy albo "new"; zwraca numer nowo utworzonej trasy (gdy target = "new") */
  onAdd: (target: number | "new", orderIds: string[]) => Promise<number | null | void>;
  notify: (level: "ok" | "warn" | "err", text: string) => void;
}) {
  const qc = useQueryClient();
  const pool = useQuery({ queryKey: ["pool", fmt], queryFn: () => api.pool(fmt), refetchInterval: 15000 });
  const [f, setF] = useState<Filters>(NO_FILTERS);
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "ekm", desc: true });
  const [target, setTarget] = useState<number | "new" | null>(null);          // null = ostatnia trasa auta
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [limit, setLimit] = useState(200);
  const [adding, setAdding] = useState(false);
  const drag = useDrag();
  const [overCard, setOverCard] = useState<number | "new" | null>(null);

  const orders = pool.data?.orders ?? [];
  const where = useMemo(() => {            // zlecenie -> kod trasy, na której już jest
    const m = new Map<string, string>();
    routes.forEach((r) => r.children.forEach((c) => m.set(c.order_id, r.code)));
    return m;
  }, [routes]);
  const countries = useMemo(() => ({
    from: [...new Set(orders.map((o) => o.start_country))].sort(), to: [...new Set(orders.map((o) => o.end_country))].sort(),
  }), [orders]);
  const eff: number | "new" = target !== null && (target === "new" || routes.some((r) => r.route_id === target))
    ? target : (routes[routes.length - 1]?.route_id ?? "new");

  const list = useMemo(() => {
    const q = f.q.trim().toLowerCase();
    const maxLdm = num(f.maxLdm), maxW = num(f.maxWeight), minP = num(f.minPrice), minE = num(f.minEkm);
    const out = orders.filter((o) => {
      if (q && !`${o.id} ${o.client ?? ""} ${o.start_country} ${o.start_postal} ${o.start_city ?? ""} ${o.end_country} ${o.end_postal} ${o.end_city ?? ""}`.toLowerCase().includes(q)) return false;
      if (f.fromCountry && o.start_country !== f.fromCountry) return false;
      if (f.toCountry && o.end_country !== f.toCountry) return false;
      if (maxLdm !== null && o.ldm > maxLdm) return false;
      if (maxW !== null && o.weight_t > maxW) return false;
      if (minP !== null && priceOf(o) < minP) return false;
      if (minE !== null && (ekmOf(o) ?? -1) < minE) return false;
      if (f.dateFrom && day(o.load_date) && day(o.load_date) < f.dateFrom) return false;
      if (f.dateTo && day(o.load_date) && day(o.load_date) > f.dateTo) return false;
      if (f.hideUsed && where.has(o.id)) return false;
      return true;
    });
    const get = SORTERS[sort.key];
    return out.sort((a, b) => {
      const x = get(a), y = get(b);
      if (x === null && y === null) return 0;
      if (x === null) return 1;                     // brak wartości zawsze na końcu
      if (y === null) return -1;
      return (x < y ? -1 : x > y ? 1 : 0) * (sort.desc ? -1 : 1);
    });
  }, [orders, f, sort, where]);

  const marks = ([["dużo ton na 1 LDM", (o) => !!o.heavy], ["rozładunek przed załadunkiem", (o) => !!o.date_issue], ["zamieniona waga i LDM", (o) => !!o.swapped],
    ["cena szacunkowa", (o) => o.price_kind === "szacunek"], ["do sprawdzenia ⚠", (o) => checksOf(o).length > 0]] as [string, (o: PoolOrder) => boolean][])
    .map(([t, test]) => [orders.filter(test).length, t] as [number, string]).filter(([n]) => n > 0);
  const set = <K extends keyof Filters>(k: K, v: Filters[K]) => { setF({ ...f, [k]: v }); setLimit(200); };
  const th = (key: SortKey, label: string, cls = "") => (
    <th className={cls} onClick={() => setSort(sort.key === key ? { key, desc: !sort.desc } : { key, desc: key === "ekm" || key === "price" })}
        style={{ cursor: "pointer" }}>{label}{sort.key === key && (sort.desc ? <ArrowDown size={12} /> : <ArrowUp size={12} />)}</th>
  );
  /** Poprawka w komórce tabeli: zapis w puli i w ofertach Symulatora (serwer), a wiersz w tabeli od razu dostaje zapisane wartości. */
  const edit = async (o: PoolOrder, fields: Record<string, unknown>) => {
    const expect = { start_country: o.start_country, start_postal: o.start_postal, end_country: o.end_country, end_postal: o.end_postal };
    try {
      const res = await api.editPoolOrder(o.id, expect, fields, fmt);
      qc.setQueryData(["pool", fmt], (old: typeof pool.data) => old && ({ ...old, orders: old.orders.map((x) => (x.id === o.id ? res.order : x)) }));
      if (res.ldm_recalc) notify("warn", `Zlecenie ${o.id}: LDM przeliczone z wagi (${res.ldm_recalc.weight_t} t ÷ ${String(res.ldm_recalc.t_per_ldm).replace(".", ",")} t/LDM): ${res.ldm_recalc.from ?? "brak"} → ${res.ldm_recalc.to}.`);
      else notify("ok", `Zapisano zlecenie ${o.id} - poprawka jest też w ofertach Symulatora.`);
    } catch (e) {
      notify("err", e instanceof Error ? e.message : String(e));
      void qc.invalidateQueries({ queryKey: ["pool", fmt] });
    }
  };
  const add = async (ids: string[]) => {
    if (!ids.length || adding) return;
    setAdding(true);
    try {
      const created = await onAdd(eff, ids);
      if (typeof created === "number") setTarget(created);
      setPicked(new Set());
    } finally { setAdding(false); }
  };
  /** Upuszczenie zleceń z listy na kartę trasy (albo „Nowa trasa”): dodajemy je tam, a karta zostaje wybranym celem. */
  const dropAdd = async (t: number | "new", ids: string[]) => {
    setOverCard(null); setDrag(null);
    if (!ids.length || adding) return;
    setAdding(true);
    try {
      const created = await onAdd(t, ids);
      setTarget(typeof created === "number" ? created : t);
      setPicked(new Set());
    } finally { setAdding(false); }
  };
  const dragIds = (id: string) => (picked.has(id) && picked.size > 1 ? [...picked].filter((x) => !where.has(x)) : [id]);
  const addable = list.filter((o) => !where.has(o.id));
  const sel = [...picked].filter((id) => !where.has(id));
  const targetCode = eff === "new" ? "nowej trasy" : routes.find((r) => r.route_id === eff)?.code ?? "";
  const filtered = JSON.stringify(f) !== JSON.stringify(NO_FILTERS);

  return (
    <div className="offers-split">
    <div className="card offers">
      <div className="offers-bar">
        <label className="small">Dodawaj do:
          <select className="sel wide" value={String(eff)} onChange={(e) => setTarget(e.target.value === "new" ? "new" : Number(e.target.value))}>
            <option value="new">➕ Nowa trasa (każde kliknięcie tworzy ją raz)</option>
            {routes.map((r) => <option key={r.route_id} value={r.route_id}>{r.code} · wariant „{r.label}” ({r.children.length} {plural(r.children.length, "zlecenie", "zlecenia", "zleceń")})</option>)}
          </select></label>
        <span className="small muted">
          {pool.data?.saved_at ? `Wyszukiwanie z ${pool.data.saved_at.replace("T", " ").slice(0, 16)} · ` : ""}{list.length} z {orders.length} zleceń
        </span>

        <span className="grow" />
        <button className="btn-sm primary" disabled={!sel.length || adding || busy} onClick={() => add(sel)}>Dodaj zaznaczone ({sel.length}) do {targetCode}</button>
      </div>
      {orders.length > 0 && <div className="small muted offers-hint">Kliknij wartość w tabeli, aby ją poprawić (zleceniodawca, miejsca, daty, LDM, waga, fracht, km) - zmiana zapisuje się też w ofertach Symulatora. Zlecenia już dodane do tras poprawisz w tabeli tras.</div>}
      {marks.length > 0 && (
        <details className="notes-help offers-notes"><summary><b>Oznaczone oferty:</b> {marks.map(([n, t]) => `${t} - ${n}`).join(" · ")} <span className="link-btn">co to znaczy</span></summary>
      {orders.some((o) => o.heavy) && (
        <div className="alert heavy" role="note"><b>{orders.filter((o) => o.heavy).length} {plural(orders.filter((o) => o.heavy).length, "zlecenie ma", "zlecenia mają", "zleceń ma")} dużo ton na 1 LDM</b> (więcej niż norma z ustawień) -
          waga i LDM są zaznaczone jasną czerwienią. Takie zlecenia nie są wykluczane, tylko oznaczone.</div>
      )}
      {orders.some((o) => o.date_issue || o.swapped) && (
        <div className="alert heavy" role="note">
          {orders.some((o) => o.date_issue) && <div><b>{orders.filter((o) => o.date_issue).length} {plural(orders.filter((o) => o.date_issue).length, "zlecenie ma", "zlecenia mają", "zleceń ma")} rozładunek przed załadunkiem</b> (daty zaznaczone jasną czerwienią) -
            najpewniej błąd danych z giełdy. Zlecenia nie są wykluczane, a data rozładunku jest pomijana przy sprawdzaniu okien czasowych.</div>}
          {orders.some((o) => o.swapped) && <div><b>{orders.filter((o) => o.swapped).length} {plural(orders.filter((o) => o.swapped).length, "zlecenie miało", "zlecenia miały", "zleceń miało")} zamienioną wagę i LDM</b> (wartości zamieniono miejscami; zaznaczone jasną czerwienią).</div>}
        </div>
      )}
      {orders.some((o) => o.price_kind === "szacunek") && (
        <div className="alert est" role="note"><b>{orders.filter((o) => o.price_kind === "szacunek").length} zleceń ma cenę szacunkową</b> (<span className="badge est">szac.</span>, „~”, żółte tło) - to nie ceny z ofert, tylko wyliczenia
          wg reguł z Symulatora; najedź na cenę, aby zobaczyć opis. Po dodaniu do trasy zlecenie zachowuje oznaczenie, dopóki nie wpiszesz ceny ręcznie.</div>
      )}
        </details>
      )}
      <div className="offers-filters">
        <DebouncedInput className="search" placeholder="Szukaj: nr, klient, kod, miasto" value={f.q} onCommit={(v) => set("q", v)} />
        <label>Załadunek<select value={f.fromCountry} onChange={(e) => set("fromCountry", e.target.value)}><option value="">wszystkie</option>
          {countries.from.map((c) => <option key={c}>{c}</option>)}</select></label>
        <label>Rozładunek<select value={f.toCountry} onChange={(e) => set("toCountry", e.target.value)}><option value="">wszystkie</option>
          {countries.to.map((c) => <option key={c}>{c}</option>)}</select></label>
        <label>Załadunek od<input type="date" value={f.dateFrom} onChange={(e) => set("dateFrom", e.target.value)} /></label>
        <label>do<input type="date" value={f.dateTo} onChange={(e) => set("dateTo", e.target.value)} /></label>
        <label>LDM do<input inputMode="decimal" value={f.maxLdm} onChange={(e) => set("maxLdm", e.target.value)} /></label>
        <label>Waga do (t)<input inputMode="decimal" value={f.maxWeight} onChange={(e) => set("maxWeight", e.target.value)} /></label>
        <label>Fracht od (€)<input inputMode="decimal" value={f.minPrice} onChange={(e) => set("minPrice", e.target.value)} /></label>
        <label>€/km od<input inputMode="decimal" value={f.minEkm} onChange={(e) => set("minEkm", e.target.value)} /></label>
        <label className="check-l"><input type="checkbox" checked={f.hideUsed} onChange={(e) => set("hideUsed", e.target.checked)} /> ukryj dodane do tras</label>
        {filtered && <button className="btn-sm" onClick={() => { setF(NO_FILTERS); setLimit(200); }}><RotateCcw size={12} /> Wyczyść filtry</button>}
      </div>
      {pool.isLoading && <div className="empty">Wczytywanie…</div>}
      {pool.isSuccess && orders.length === 0 && (
        <div className="empty">Brak zleceń z wyszukiwania. Wczytaj oferty i wyszukaj doładunki w Symulatorze - lista pojawi się tu sama.</div>
      )}
      {orders.length > 0 && (
        <div className="table-scroll">
          <table className="grid offers-grid">
            <thead><tr>
              <th style={{ width: 22 }} />
              <th style={{ width: 30 }}><input type="checkbox" className="check" title="Zaznacz widoczne (jeszcze niedodane)"
                checked={addable.length > 0 && addable.slice(0, limit).every((o) => picked.has(o.id))}
                onChange={(e) => setPicked(e.target.checked ? new Set(addable.slice(0, limit).map((o) => o.id)) : new Set())} /></th>
              {th("id", "Nr")}{th("client", "Zleceniodawca")}{th("from", "Załadunek")}{th("to", "Rozładunek")}{th("load", "Data zał.")}
              {th("ldm", "LDM", "num")}{th("weight", "Waga t", "num")}{th("price", "Fracht €", "num")}{th("km", "km", "num")}{th("ekm", "€/km", "num")}<th />
            </tr></thead>
            <tbody>
              {list.slice(0, limit).map((o) => {
                const used = where.get(o.id);
                const e = ekmOf(o);
                return (
                  <tr key={o.id} className={`${used ? "used" : ""} ${drag?.t === "pool" && drag.ids.includes(o.id) ? "dragging" : ""}`}>
                    <td className="grip-cell">{!used && !busy && <span className="grip" {...dragHandle({ t: "pool", ids: dragIds(o.id) }, dragIds(o.id).length > 1 ? `${dragIds(o.id).length} zleceń` : `Zlecenie ${o.id}`)}
                      title="Przeciągnij na trasę po prawej, aby dodać zlecenie (zaznaczone: wszystkie zaznaczone)" aria-label={`Przeciągnij zlecenie ${o.id}`}><GripVertical size={14} /></span>}</td>
                    <td><input type="checkbox" className="check" disabled={!!used} checked={picked.has(o.id)}
                               onChange={() => { const n = new Set(picked); n.has(o.id) ? n.delete(o.id) : n.add(o.id); setPicked(n); }} /></td>
                    <td className="strong">{o.id}<CheckNotes o={o} /></td>
                    <td>{used ? (o.client || "—") : <Editable label={`Zleceniodawca, zlecenie ${o.id}`} display={o.client || "—"} raw={o.client ?? ""} type="text" onCommit={(v) => void edit(o, { client: v })} />}</td>
                    <td>{(() => {
                      const chip = <><span className="cc">{o.start_country}</span> {o.start_postal} <span className="muted">{o.start_city}</span></>;
                      return used ? chip : <PlaceEditor label={`Miejsce załadunku, zlecenie ${o.id}`} value={{ country: o.start_country, postal: o.start_postal, city: o.start_city ?? "" }}
                                                       onSave={(p) => void edit(o, { start_country: p.country, start_postal: p.postal, start_city: p.city })}>{chip}</PlaceEditor>;
                    })()}</td>
                    <td>{(() => {
                      const chip = <><span className="cc">{o.end_country}</span> {o.end_postal} <span className="muted">{o.end_city}</span></>;
                      return used ? chip : <PlaceEditor label={`Miejsce rozładunku, zlecenie ${o.id}`} value={{ country: o.end_country, postal: o.end_postal, city: o.end_city ?? "" }}
                                                       onSave={(p) => void edit(o, { end_country: p.country, end_postal: p.postal, end_city: p.city })}>{chip}</PlaceEditor>;
                    })()}</td>
                    <td className={`nowrap ${o.date_issue ? "warn-cell" : ""}`} title={o.date_issue ? o.quality_note : undefined}>{used ? <>{plDate(o.load_date)}{o.unload_date ? ` → ${plDate(o.unload_date)}` : ""}</> : <>
                      <Editable label={`Data załadunku, zlecenie ${o.id}`} display={plDate(o.load_date)} raw={day(o.load_date)} type="date" onCommit={(v) => void edit(o, { load_date: v || null })} />
                      {" → "}<Editable label={`Data rozładunku, zlecenie ${o.id}`} display={o.unload_date ? plDate(o.unload_date) : "—"} raw={day(o.unload_date)} type="date" onCommit={(v) => void edit(o, { unload_date: v || null })} /></>}</td>
                    <td className={`num ${o.heavy || o.swapped ? "heavy-cell" : ""}`} title={o.swapped ? o.quality_note : o.heavy ? heavyTitle(o.weight_t, o.ldm) : undefined}>
                      {used ? fmtDec1(o.ldm) : <Editable label={`LDM, zlecenie ${o.id}`} display={fmtDec1(o.ldm)} raw={String(o.ldm)} type="money" title={o.heavy ? `${heavyTitle(o.weight_t, o.ldm)} Kliknij, aby edytować.` : undefined}
                                                         onCommit={(v) => void edit(o, { ldm: v === "" ? null : Number(v) })} />}</td>
                    <td className={`num ${o.heavy || o.swapped ? "heavy-cell" : ""}`} title={o.swapped ? o.quality_note : o.heavy ? heavyTitle(o.weight_t, o.ldm) : undefined}>
                      {used ? fmtDec1(o.weight_t) : <Editable label={`Waga, zlecenie ${o.id}`} display={fmtDec1(o.weight_t)} raw={String(o.weight_t)} type="money" title={o.heavy ? `${heavyTitle(o.weight_t, o.ldm)} Kliknij, aby edytować.` : undefined}
                                                              onCommit={(v) => void edit(o, { weight_t: v === "" ? null : Number(v) })} />}</td>
                    <td className={`num ${o.price_kind === "szacunek" ? "est-cell" : ""}`} title={o.price_kind === "szacunek" ? o.price_note : undefined}>
                      {(() => {
                        const shown = o.price_kind === "szacunek"
                          ? <><span className="est-price" aria-label={`Cena szacunkowa ${fmtInt(priceOf(o))} EUR. ${o.price_note ?? ""}`}>~{fmtInt(priceOf(o))}</span><span className="badge est">szac.</span>
                              {o.price_rule && <div className="est-note">{o.price_rule}</div>}</>
                          : fmtInt(priceOf(o));
                        return used ? shown : <Editable label={`Fracht, zlecenie ${o.id}`} display={shown} raw={String(priceOf(o) || "")} type="money" title={o.price_kind === "szacunek" ? "Cena szacunkowa - wpisanie ceny zastępuje szacunek. Kliknij, aby edytować." : undefined}
                                                         onCommit={(v) => void edit(o, { price_eur: v === "" ? null : Number(v) })} />;
                      })()}</td>
                    <td className="num">{used ? (kmOf(o) ? fmtInt(kmOf(o)!) : "—") : <Editable label={`Dystans, zlecenie ${o.id}`} display={kmOf(o) ? fmtInt(kmOf(o)!) : "—"} raw={String(o.distance_km ?? "")} type="money"
                                                                                           title={o.distance_km ? undefined : "Dystans szacunkowy z położenia kodów - wpisz własny, jeśli oferta go podaje. Kliknij, aby edytować."} onCommit={(v) => void edit(o, { distance_km: v === "" ? null : Number(v) })} />}</td>
                    <td className="num">{e !== null ? fmtDec1(e) : "—"}</td>
                    <td className="nowrap">
                      {used ? <span className="badge used-b" title="To zlecenie jest już na trasie">na trasie {used}</span>
                        : <button className="btn-sm primary" disabled={adding || busy} onClick={() => add([o.id])} title={`Dodaj zlecenie ${o.id} do ${targetCode}`}><Plus size={12} /> Dodaj</button>}
                    </td>
                  </tr>
                );
              })}
              {list.length === 0 && <tr><td colSpan={13} className="empty">Żadne zlecenie nie pasuje do filtrów.</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      {list.length > limit && (
        <div className="card-foot"><button className="btn-sm" onClick={() => setLimit(limit + 200)}>Pokaż więcej ({list.length - limit} pozostałych)</button></div>
      )}
    </div>
    <aside className="card offers-routes" aria-label="Trasy - cele przeciągania">
      <h3 className="h4">Trasy</h3>
      <p className="small muted">Przeciągnij zlecenie (uchwyt ⠿) na trasę, żeby je dodać. Klik wybiera trasę dla przycisków „Dodaj”.</p>
      {[{ key: "new" as const, title: "➕ Nowa trasa", sub: "upuść, aby utworzyć" }, ...routes.map((r) => ({ key: r.route_id, title: r.code, sub: `wariant „${r.label}” · ${r.children.length} ${plural(r.children.length, "zlecenie", "zlecenia", "zleceń")}` }))].map((c) => (
        <div key={String(c.key)} role="button" tabIndex={0} aria-pressed={eff === c.key} data-route={String(c.key)}
             className={`route-card ${eff === c.key ? "sel" : ""} ${overCard === c.key && drag?.t === "pool" ? "over" : ""} ${drag?.t === "pool" ? "ready" : ""}`}
             onClick={() => setTarget(c.key)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setTarget(c.key); } }}
             onDragEnter={(e) => { if (getDrag()?.t === "pool") e.preventDefault(); }}
             onDragOver={(e) => { if (getDrag()?.t === "pool") { e.preventDefault(); e.dataTransfer.dropEffect = "move"; setOverCard(c.key); } }}
             onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOverCard((o) => (o === c.key ? null : o)); }}
             onDrop={(e) => { const d = getDrag(); if (d?.t === "pool") { e.preventDefault(); void dropAdd(c.key, d.ids); } }}>
          <b>{c.title}</b><span className="small muted">{c.sub}</span>
        </div>
      ))}
    </aside>
    </div>
  );
}
