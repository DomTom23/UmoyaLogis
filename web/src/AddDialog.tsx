import { DebouncedInput } from "./DebouncedInput";
import { useEffect, useMemo, useRef, useState } from "react";
import { X } from "lucide-react";
import { api } from "./api";
import { fmtMoney } from "./format";
import { badNumbers, badNumbersText, formatDecimal, numberIn } from "./num";
import type { ParsedOffer, PoolOrder, RouteSheet, Scope } from "./types";

interface Props {
  routes: RouteSheet[];
  fmt: string;
  defaultRouteId: number | "new";
  /** terminy płatności do wyboru (z konfiguracji) */
  payTerms: number[];
  /** tekst skopiowany z giełdy (wklejony poza oknem): okno otwiera się od razu na zakładce „Wklej z giełdy” */
  initialText?: string;
  onClose: () => void;
  /** target: istniejący wariant albo nowa trasa (null) */
  onSubmit: (target: { variantId: number; version: number } | null, orderIds: string[], manual: Record<string, unknown>[]) => void;
}

const emptyManual: Record<string, string> = { client: "", start_country: "DE", start_postal: "", start_city: "", end_country: "PL", end_postal: "", end_city: "",
  ldm: "", weight_t: "", price_eur: "", load_date: "", unload_date: "", distance_km: "", pay_term_days: "", note: "", description: "", load_type: "", source: "",
  load_from: "", load_to: "", unload_from: "", unload_to: "" };

const str = (v: unknown) => (v === null || v === undefined ? "" : String(v));

/** Pola formularza z oferty rozpoznanej z giełdy (to, czego w tekście nie było, zostaje puste - użytkownik dopisze). */
function fromOffer(o: ParsedOffer): Record<string, string> {
  return { ...emptyManual, client: o.client, start_country: o.start_country, start_postal: o.start_postal, start_city: o.start_city,
    end_country: o.end_country, end_postal: o.end_postal, end_city: o.end_city, ldm: formatDecimal(o.ldm), weight_t: formatDecimal(o.weight_t), price_eur: formatDecimal(o.price_eur),
    load_date: str(o.load_date), unload_date: str(o.unload_date), distance_km: formatDecimal(o.distance_km), pay_term_days: str(o.pay_term_days),
    description: o.description, load_type: o.load_type, source: o.source, load_from: str(o.load_from), load_to: str(o.load_to),
    unload_from: str(o.unload_from), unload_to: str(o.unload_to) };
}

export function AddDialog({ routes, fmt, defaultRouteId, payTerms, initialText, onClose, onSubmit }: Props) {
  const [tab, setTab] = useState<"pool" | "paste" | "manual">(initialText ? "paste" : "pool");
  const [pool, setPool] = useState<PoolOrder[] | null>(null);
  const [savedAt, setSavedAt] = useState("");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [target, setTarget] = useState<number | "new">(defaultRouteId);
  const [m, setM] = useState<Record<string, string>>(emptyManual);
  // wklejony tekst z giełdy: rozpoznane oferty, wybrana i to, co trzeba dopisać
  const [text, setText] = useState(initialText ?? "");
  const [offers, setOffers] = useState<ParsedOffer[]>([]);
  const [sel, setSel] = useState(0);
  const [parsing, setParsing] = useState(false);
  const [parseErr, setParseErr] = useState("");
  const seq = useRef(0);

  useEffect(() => { api.pool(fmt).then((r) => { setPool(r.orders); setSavedAt(r.saved_at); }).catch(() => setPool([])); }, [fmt]);
  const inRoute = useMemo(() => new Set(routes.flatMap((r) => r.children.map((c) => c.order_id))), [routes]);
  const list = useMemo(() => (pool ?? []).filter((o) => {
    const hay = `${o.id} ${o.client ?? ""} ${o.start_postal} ${o.end_postal} ${o.start_city ?? ""} ${o.end_city ?? ""}`.toLowerCase();
    return hay.includes(q.toLowerCase());
  }).slice(0, 300), [pool, q]);

  // rozpoznawanie wklejonego tekstu (po krótkiej przerwie w pisaniu); odpowiedź spóźniona względem nowszego tekstu jest pomijana
  useEffect(() => {
    if (!text.trim()) { setOffers([]); setParseErr(""); setParsing(false); return; }
    const n = ++seq.current;
    setParsing(true);
    const t = window.setTimeout(() => {
      api.parseOrderText(text, fmt).then((r) => {
        if (n !== seq.current) return;
        setOffers(r.orders); setSel(0); setParseErr(""); setParsing(false);
        if (r.orders.length) setM(fromOffer(r.orders[0]!));
      }).catch((e) => { if (n === seq.current) { setParseErr(e instanceof Error ? e.message : String(e)); setParsing(false); } });
    }, initialText && n === 1 ? 0 : 450);
    return () => window.clearTimeout(t);
  }, [text, fmt, initialText]);

  const route = target === "new" ? null : routes.find((r) => r.route_id === target) ?? null;
  const submit = () => {
    const tgt = route ? { variantId: route.variant_id, version: route.version } : null;
    if (tab === "pool") onSubmit(tgt, [...picked], []);
    else {
      const num = (s: string, max?: number) => numberIn(s, 0, max) ?? 0;
      const orNull = (s: string, max?: number) => numberIn(s, 0, max) ?? null;
      onSubmit(tgt, [], [{ ...m, ldm: num(m.ldm, 100), weight_t: num(m.weight_t, 200), price_eur: num(m.price_eur), distance_km: orNull(m.distance_km),
        pay_term_days: orNull(m.pay_term_days), load_date: m.load_date || null, unload_date: m.unload_date || null,
        load_from: m.load_from || null, load_to: m.load_to || null, unload_from: m.unload_from || null, unload_to: m.unload_to || null }]);
    }
  };
  const bad = badNumbers({ LDM: [m.ldm, 0, 100], waga: [m.weight_t, 0, 200], fracht: [m.price_eur, 0], dystans: [m.distance_km, 0] });
  const datesBack = !!(m.load_date && m.unload_date && m.unload_date < m.load_date);
  const manualOk = m.start_country.length === 2 && m.start_postal && m.end_country.length === 2 && m.end_postal && !bad.length && !datesBack;
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setM({ ...m, [k]: e.target.value });
  const offer = offers[sel];
  const need = (k: string, label: string) => tab === "paste" && !!offer && offer.missing.includes(label) && !m[k];    // pole, które trzeba dopisać

  const fields = (
    <div className="form-grid">
      <label className={`field ${need("client", "zleceniodawca") ? "need" : ""}`}>Zleceniodawca<input value={m.client} onChange={set("client")} />
        {need("client", "zleceniodawca") && <span className="need-hint">dopisz</span>}</label>
      <label className="field">Typ ładunku
        <select value={m.load_type} onChange={set("load_type")}><option value="">—</option><option>LTL</option><option>FTL</option></select></label>
      <label className="field">Załadunek: kraj<input maxLength={2} value={m.start_country} onChange={set("start_country")} /></label>
      <label className="field">Załadunek: kod pocztowy<input value={m.start_postal} onChange={set("start_postal")} /></label>
      <label className="field">Załadunek: miejscowość<input value={m.start_city} onChange={set("start_city")} /></label>
      <label className={`field ${need("load_date", "data załadunku") ? "need" : ""}`}>Data załadunku<input type="date" value={m.load_date} onChange={set("load_date")} /></label>
      <label className="field">Rozładunek: kraj<input maxLength={2} value={m.end_country} onChange={set("end_country")} /></label>
      <label className="field">Rozładunek: kod pocztowy<input value={m.end_postal} onChange={set("end_postal")} /></label>
      <label className="field">Rozładunek: miejscowość<input value={m.end_city} onChange={set("end_city")} /></label>
      <label className={`field ${need("unload_date", "data rozładunku") ? "need" : ""}`}>Data rozładunku<input type="date" value={m.unload_date} onChange={set("unload_date")} /></label>
      <label className="field">LDM<input inputMode="decimal" value={m.ldm} onChange={set("ldm")} /></label>
      <label className="field">Waga (t)<input inputMode="decimal" value={m.weight_t} onChange={set("weight_t")} /></label>
      <label className={`field ${need("price_eur", "fracht") ? "need" : ""}`}>Fracht (€)<input inputMode="decimal" value={m.price_eur} onChange={set("price_eur")} />
        {need("price_eur", "fracht") && <span className="need-hint">dopisz</span>}</label>
      <label className="field">Dystans (km)<input inputMode="decimal" value={m.distance_km} onChange={set("distance_km")} placeholder="puste = szacunek z kodów" /></label>
      {(bad.length > 0 || datesBack) && <p className="small neg wide" role="alert">{[badNumbersText(bad), datesBack ? "Data rozładunku jest przed datą załadunku." : ""].filter(Boolean).join(" ")}</p>}
      <label className="field">Termin płatności
        <select value={m.pay_term_days} onChange={set("pay_term_days")}><option value="">— wybierz —</option>
          {payTerms.map((d) => <option key={d} value={d}>{d} dni</option>)}</select></label>
      <span />
      <label className="field wide">Uwaga<input value={m.note} onChange={set("note")} placeholder="np. rampa, godziny, numer zlecenia klienta" /></label>
      <label className="field wide">Opis ładunku i pojazdu<input value={m.description} onChange={set("description")} /></label>
      <details className="wide" open={!!(m.load_from || m.load_to || m.unload_from || m.unload_to)}>
        <summary className="small">Okna godzinowe (opcjonalnie; liczą się, gdy w kosztach włączone są okna czasowe)</summary>
        <div className="form-grid">
          <label className="field">Załadunek od<input type="datetime-local" value={m.load_from} onChange={set("load_from")} /></label>
          <label className="field">Załadunek do<input type="datetime-local" value={m.load_to} onChange={set("load_to")} /></label>
          <label className="field">Rozładunek od<input type="datetime-local" value={m.unload_from} onChange={set("unload_from")} /></label>
          <label className="field">Rozładunek do<input type="datetime-local" value={m.unload_to} onChange={set("unload_to")} /></label>
        </div>
      </details>
    </div>
  );

  return (
    <div className="modal-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal">
        <header><h2>Dodaj zlecenie</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij"><X size={18} /></button></header>
        <label className="field">Do trasy
          <select value={target} onChange={(e) => setTarget(e.target.value === "new" ? "new" : Number(e.target.value))}>
            <option value="new">➕ Nowa trasa</option>
            {routes.map((r) => <option key={r.route_id} value={r.route_id}>{r.code} · wariant „{r.label}”</option>)}
          </select>
        </label>
        <div className="tabs-mini">
          <button className={tab === "pool" ? "on" : ""} onClick={() => setTab("pool")}>Z wyszukiwania ({pool?.length ?? "…"})</button>
          <button className={tab === "paste" ? "on" : ""} onClick={() => setTab("paste")}>Wklej z giełdy</button>
          <button className={tab === "manual" ? "on" : ""} onClick={() => setTab("manual")}>Ręcznie</button>
        </div>
        {tab === "pool" && (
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
        )}
        {tab === "paste" && (
          <>
            <label className="field">Oferta skopiowana z giełdy (Timocom albo Trans.eu)
              <textarea className="paste-box" rows={6} value={text} onChange={(e) => setText(e.target.value)} autoFocus
                        placeholder="Skopiuj kartę lub wiersz oferty z giełdy i wklej tutaj (Ctrl+V). Aplikacja odczyta kody, daty, wagę, LDM, km, cenę i resztę danych, a Ty dopiszesz brakujące." /></label>
            {parsing && <p className="small muted">Rozpoznawanie oferty…</p>}
            {parseErr && <div className="alert warn">{parseErr}</div>}
            {!parsing && text.trim() && !parseErr && offers.length === 0 && (
              <div className="alert warn">Nie rozpoznano oferty. Skopiuj całą kartę lub wiersz z giełdy (lokalizacja załadunku i rozładunku, daty, waga, cena) albo wpisz dane w zakładce „Ręcznie”.</div>
            )}
            {offers.length > 1 && (
              <div className="offer-pick" role="radiogroup" aria-label="Rozpoznane oferty">
                <p className="small muted">Rozpoznano {offers.length} ofert - wybierz, którą dodać (resztę dodasz kolejnym wklejeniem).</p>
                {offers.map((o, i) => (
                  <label key={i} className="pool-item">
                    <input type="radio" name="offer" checked={sel === i} onChange={() => { setSel(i); setM(fromOffer(o)); }} />
                    <span><b>{o.start_country} {o.start_postal} {o.start_city}</b> → <b>{o.end_country} {o.end_postal} {o.end_city}</b>
                      <br /><span className="small muted">{o.ldm ?? "?"} LDM · {o.weight_t ?? "?"} t{o.distance_km ? ` · ${o.distance_km} km` : ""} · {o.price_eur != null ? `${fmtMoney(o.price_eur)} €` : "bez ceny"}{o.client ? ` · ${o.client}` : ""}</span></span>
                  </label>
                ))}
              </div>
            )}
            {offer && (
              <div className="alert ok" role="status">
                Rozpoznano ofertę z {offer.source}: {offer.start_country} {offer.start_postal} → {offer.end_country} {offer.end_postal}
                {offer.price_cur && offer.price_orig != null ? ` · cena ${fmtMoney(offer.price_orig)} ${offer.price_cur} przeliczona na EUR po bieżącym kursie` : ""}.
                {offer.defaults.filter((d) => !d.startsWith("cena z ")).length > 0 && <> Uzupełniono automatycznie: {offer.defaults.filter((d) => !d.startsWith("cena z ")).join(", ")}.</>}
                {offer.missing.length > 0 && <> <b>Dopisz:</b> {offer.missing.join(", ")}.</>}
              </div>
            )}
            {offer && fields}
          </>
        )}
        {tab === "manual" && fields}
        <footer>
          <button className="btn-sm" onClick={onClose}>Anuluj</button>
          <button className="btn primary" disabled={tab === "pool" ? picked.size === 0 : (!manualOk || (tab === "paste" && !offer))} onClick={submit}>
            {tab === "pool" ? `Dodaj wybrane (${picked.size})` : "Dodaj zlecenie"}</button>
        </footer>
      </div>
    </div>
  );
}
export type { Scope };
