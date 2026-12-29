import { DebouncedInput } from "../DebouncedInput";
import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, Download, Info, MapPin, Plus, RefreshCw, RotateCcw, Save, Search, Trash2, X } from "lucide-react";
import { simApi } from "../api";
import { fmtDec1, fmtInt, heavyTitle, plural } from "../format";
import { PlaceEditor } from "../PlaceEditor";
import { AddOrderDialog } from "./AddOrderDialog";
import { QuickPointDialog } from "./QuickPointDialog";
import { STATUS_HELP, StatusSelect, statusOf, type OrderStatus } from "./status";
import { downloadCsv } from "./csv";
import { NumCell, TextCell, WindowCell } from "./cells";
import { codeMatch, parseCodes } from "./filters";
import type { AnalyzeResult, PointRow, SimOrder, Unlocated } from "./types";
import { CheckNotes, checksOf } from "../checks";

type Notify = (level: "ok" | "warn" | "err", text: string) => void;
type SortKey = "id" | "client" | "from" | "to" | "load_date" | "ldm" | "weight_t" | "dist" | "price_eur" | "used" | "profit";
const PAGE = 200;                 // tyle wierszy rysujemy naraz (setki wierszy z polami edycji spowalniałyby stronę)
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

/** Kody bez dokładnej lokalizacji: lista, ponowna próba i ręczne podanie współrzędnych (zapamiętywane na stałe). */
function UnlocatedPanel({ codes, onRetry, onSaved, notify }: { codes: Unlocated[]; onRetry: () => void; onSaved: () => void; notify: Notify }) {
  const [coords, setCoords] = useState<Record<string, { lat: string; lon: string }>>({});
  const key = (c: Unlocated) => `${c.country} ${c.postal}`;
  const filled = codes.filter((c) => coords[key(c)]?.lat && coords[key(c)]?.lon);
  const save = async () => {
    const res = await simApi.manualCoords(filled.map((c) => ({ country: c.country, postal: c.postal, lat: Number(coords[key(c)]!.lat.replace(",", ".")), lon: Number(coords[key(c)]!.lon.replace(",", ".")) })));
    res.errors.forEach((e) => notify("err", e));
    if (res.saved) { notify("ok", `Zapisano współrzędne (${res.saved}).`); setCoords({}); onSaved(); }
  };
  const nCenter = codes.filter((c) => c.src === "kraj").length;
  return (
    <details className="card sim-fold" open={codes.length <= 12}>
      <summary><MapPin size={15} /> Kody bez dokładnej lokalizacji ({codes.length})</summary>
      <div className="sim-fold-body">
        <div className="alert warn"><AlertTriangle size={14} /> {codes.length} {plural(codes.length, "kod pocztowy", "kody pocztowe", "kodów pocztowych")} nie udało się ustalić dokładnie: {nCenter} dostało środek kraju, reszta przybliżenie z podobnych kodów.
          Odległości i trasy tych ofert są przybliżone. Możesz ponowić próbę albo podać współrzędne ręcznie (np. z mapy: prawy klik na miejscu → pierwsza linia z liczbami) - zapamiętamy je na stałe.</div>
        <table className="mini"><thead><tr><th>Kraj</th><th>Kod</th><th>Miejscowość</th><th>Zlecenia</th><th>Użyto</th><th>Szerokość (lat)</th><th>Długość (lon)</th></tr></thead>
          <tbody>{codes.map((c) => (
            <tr key={key(c)}><td>{c.country}</td><td>{c.postal}</td><td>{c.city || "—"}</td><td>{c.ids.join(", ")}</td><td>{c.src === "kraj" ? "środek kraju" : "przybliżone z podobnych kodów"}</td>
              <td><input inputMode="decimal" placeholder="52.2297" aria-label={`Szerokość ${key(c)}`} value={coords[key(c)]?.lat ?? ""} onChange={(e) => setCoords((p) => ({ ...p, [key(c)]: { lat: e.target.value, lon: p[key(c)]?.lon ?? "" } }))} /></td>
              <td><input inputMode="decimal" placeholder="21.0122" aria-label={`Długość ${key(c)}`} value={coords[key(c)]?.lon ?? ""} onChange={(e) => setCoords((p) => ({ ...p, [key(c)]: { lon: e.target.value, lat: p[key(c)]?.lat ?? "" } }))} /></td></tr>
          ))}</tbody></table>
        <div className="sim-actions nopad">
          <button className="btn primary" disabled={!filled.length} onClick={save}><Save size={15} /> Zapisz podane współrzędne</button>
          <button className="btn" onClick={onRetry} title="Pyta usługi o te kody od nowa (po chwilowych błędach sieci)."><RefreshCw size={15} /> Spróbuj ustalić ponownie</button>
        </div>
      </div>
    </details>
  );
}

interface NoteChip { key: string; label: string; count: number; why?: boolean; cls?: string; test: (o: SimOrder) => boolean }
/** Powód zaczynający się od podanego tekstu (powody w ``exclusion`` rozdziela przecinek). */
const hasReason = (o: SimOrder, start: string) => { const x = o.exclusion ?? ""; return x.startsWith(start) || x.includes(`, ${start}`); };

function noteChips(s: AnalyzeResult["summary"] | undefined, orders: SimOrder[]): NoteChip[] {
  if (!s) return [];
  const why: NoteChip[] = s.reasons.flatMap((r) => (r.reason === "bez ceny" && s.no_price?.length
    ? s.no_price.map((p) => ({ key: `w:${p.label}`, label: p.label, count: p.count, why: true,
        test: (o: SimOrder) => hasReason(o, p.match) && (p.match !== "bez ceny" || !s.no_price!.some((x) => x !== p && hasReason(o, x.match))) }))
    : [{ key: `w:${r.reason}`, label: r.reason, count: r.count, why: true, test: (o: SimOrder) => hasReason(o, r.reason) }]));
  const marks: Omit<NoteChip, "count">[] = [
    { key: "m:est", label: "cena szacunkowa", cls: "est", test: (o) => o.price_kind === "szacunek" },
    { key: "m:check", label: "do sprawdzenia ⚠", cls: "flag", test: (o) => !o.exclusion && checksOf(o).length > 0 },
    { key: "m:heavy", label: "dużo ton na 1 LDM", cls: "red", test: (o) => !!o.heavy },
    { key: "m:recalc", label: "LDM przeliczone z wagi", test: (o) => o.ldm_orig != null },
    { key: "m:dates", label: "rozładunek przed załadunkiem", cls: "red", test: (o) => !!o.date_issue },
    { key: "m:swap", label: "zamieniona waga i LDM", cls: "red", test: (o) => !!o.swapped },
  ];
  return [...why.sort((a, b) => b.count - a.count), ...marks.map((m) => ({ ...m, count: orders.filter(m.test).length })).filter((m) => m.count > 0)];
}

function NoteChips({ title, hint, chips, focus, onFocus }: { title: string; hint: string; chips: NoteChip[]; focus: string; onFocus: (key: string) => void }) {
  if (!chips.length) return null;
  return (
    <div className="note-row" role="group" aria-label={title}>
      <b title={hint}>{title}</b>
      <div className="chips">{chips.map((c) => (
        <button key={c.key} className={`chip ${c.cls ?? ""} ${focus === c.key ? "on" : ""}`} aria-pressed={focus === c.key} title={hint} onClick={() => onFocus(c.key)}>{c.label} <b>{c.count}</b></button>))}</div>
    </div>
  );
}

export function OrdersStage({ result, loading, progress, removed, source, fxNotice, tpl, points, onPoints, maxLdm = 15.6, maxT = 26, fixed, checked, onStatus, onReparse, onEdit, onEditMany, onRemove, onDelete, onRestore, onAdd, onSaveTable, onRetryGeo, onTranseu, onNext, notify }: {
  result: AnalyzeResult | undefined; loading: boolean; progress?: string; removed: string[]; source: string; tpl?: number;
  points: PointRow[]; onPoints: (p: PointRow[]) => void; maxLdm?: number; maxT?: number;
  fixed: string[]; checked: string[]; onStatus: (ids: string[], st: OrderStatus) => void;                 // status zlecenia z listy: Fix / Sprawdzone (działa od razu)
  fxNotice: string; onReparse: (() => void) | null;
  onEdit: (id: string, field: string, value: number | string | null) => void; onEditMany: (id: string, patch: Record<string, string | number | null>) => void; onRemove: (id: string) => void; onDelete: (id: string) => void; onRestore: () => void;
  onAdd: (o: Partial<SimOrder>) => void; onSaveTable: (name: string, overwrite: boolean) => Promise<void>; onRetryGeo: () => void; onTranseu: (orders: SimOrder[]) => void; onNext: () => void; notify: Notify;
}) {
  const [q, setQ] = useState("");
  const [show, setShow] = useState<"all" | "used" | "excluded">("all");
  const [noPrice, setNoPrice] = useState(false);
  const [clients, setClients] = useState<string[]>([]);
  const [fromCodes, setFromCodes] = useState("");
  const [toCodes, setToCodes] = useState("");
  const [details, setDetails] = useState(false);
  const [adding, setAdding] = useState(false);
  const [addingPoint, setAddingPoint] = useState(false);
  const [tableName, setTableName] = useState("");
  const [overwrite, setOverwrite] = useState(false);
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "id", desc: false });
  const [limit, setLimit] = useState(PAGE);
  const [focus, setFocus] = useState("");                                   // powód wykluczenia albo znacznik wybrany w „Uwagach do ofert”
  useEffect(() => setLimit(PAGE), [focus, q, show, noPrice, clients, fromCodes, toCodes]);
  const orders = useMemo(() => result?.orders ?? [], [result]);
  const s = result?.summary;
  const chips = useMemo(() => noteChips(s, orders), [s, orders]);
  const focused = chips.find((c) => c.key === focus);                       // po poprawkach powód może zniknąć - wtedy filtr przestaje działać
  const allClients = useMemo(() => [...new Set(orders.map((o) => o.client).filter(Boolean))].sort((a, b) => a.localeCompare(b, "pl")), [orders]);
  const rows = useMemo(() => {
    const t = q.trim().toLowerCase(), fc = parseCodes(fromCodes), tc = parseCodes(toCodes);
    const list = orders.filter((o) => (!focused || focused.test(o)) &&
      (show === "all" || (show === "used") === !o.exclusion) && (!noPrice || o.price_eur === null || o.price_eur === undefined) &&
      (!clients.length || clients.includes(o.client)) && codeMatch(o.start_country, o.start_postal, fc) && codeMatch(o.end_country, o.end_postal, tc) &&
      (!t || [o.id, o.client, o.start_country, o.start_postal, o.start_city, o.end_country, o.end_postal, o.end_city].join(" ").toLowerCase().includes(t)));
    const dir = sort.desc ? -1 : 1;
    return [...list].sort((a, b) => {
      const x = sortVal(a, sort.key), y = sortVal(b, sort.key);
      if (x === y) return 0;
      if (x === null) return 1;
      if (y === null) return -1;                       // puste zawsze na końcu
      return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), "pl", { numeric: true })) * dir;
    });
  }, [orders, q, show, noPrice, clients, fromCodes, toCodes, sort, focused]);
  const pick = (k: string) => { setFocus((f) => (f === k ? "" : k)); setShow("all"); };
  const nHeavy = useMemo(() => orders.filter((o) => o.heavy).length, [orders]);
  const nRecalc = useMemo(() => orders.filter((o) => o.ldm_orig != null).length, [orders]);
  const nSwap = useMemo(() => orders.filter((o) => o.swapped).length, [orders]);
  const nDate = useMemo(() => orders.filter((o) => o.date_issue).length, [orders]);
  const head = (key: SortKey, label: string, cls = "") => (
    <th className={`sortable ${cls}`} onClick={() => setSort((p) => ({ key, desc: p.key === key ? !p.desc : false }))}
        aria-sort={sort.key === key ? (sort.desc ? "descending" : "ascending") : "none"}>
      {label}{sort.key === key && <span className="sort-ind"> {sort.desc ? "▼" : "▲"}</span>}</th>
  );
  const saveTable = async () => { try { await onSaveTable(tableName, overwrite); setTableName(""); } catch { /* komunikat pokazuje rodzic */ } };

  if (!orders.length) {
    return (
      <div className="card"><div className="empty">
        {loading ? `Przeliczanie zleceń…${progress ? ` (${progress})` : ""}` : removed.length
          ? <>Wszystkie zlecenia usunięto z wyszukiwania. <button className="link-btn" onClick={onRestore}><RotateCcw size={12} /> Przywróć wszystkie</button></>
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
          <div className="kpi"><span>Wykluczone</span><b>{s.excluded}</b><em>kliknij powód poniżej</em></div>
          <div className="kpi est"><span>Ceny szacunkowe</span><b>{s.estimated}</b><em>oferty bez ceny z regułą</em></div>
        </div>
      )}
      {!!s?.archival && (
        <div className="alert info" role="note"><Info size={14} /> <b>{s.archival} z {s.total} ofert ma minioną datę załadunku</b>, więc traktuję cały zestaw jako archiwalny i nie odrzucam ofert za datę.
          Po wczytaniu bieżących ofert minione odpadną same.</div>
      )}
      {s && chips.length > 0 && (
        <div className="card order-notes">
          <NoteChips title="Wykluczone" hint="Kliknij powód, żeby zobaczyć te oferty; jedna oferta może mieć kilka powodów. Warunki zmienisz w ustawieniach („Zestaw i oferty”, „Koszty i ceny”)."
                     chips={chips.filter((c) => c.why)} focus={focus} onFocus={pick} />
          <NoteChips title="Oznaczone" hint="Te oferty zostają w wyszukiwaniu - kliknij, żeby je przejrzeć." chips={chips.filter((c) => !c.why)} focus={focus} onFocus={pick} />
          <details className="notes-help"><summary>Co oznaczają kolory i znaczniki</summary>
            {s.estimated > 0 && (
              <div className="alert est" role="note">
                <b>Ceny szacunkowe</b> są oznaczone <span className="badge est">szac.</span>, znakiem „~” i żółtym tłem - to nie są ceny z ofert, tylko wyliczenia wg reguł
                z ustawień („Koszty i ceny” → „Ceny szacunkowe”). Najedź na cenę, aby zobaczyć dokładny opis wyliczenia.
                {!!s.est_rules?.length && <ul className="est-rules">{s.est_rules.map((r) => <li key={r.rule}><b>{r.rule}</b> - {r.count} {plural(r.count, "oferta", "oferty", "ofert")}</li>)}</ul>}
              </div>
            )}
            {nHeavy > 0 && (
              <div className="alert heavy" role="note">
                <b>{nHeavy} {plural(nHeavy, "oferta ma", "oferty mają", "ofert ma")} dużo ton na 1 LDM</b> (więcej niż norma z ustawień „Ładunek i limity naczepy”) - waga i LDM są zaznaczone jasną czerwienią,
                najedź na komórkę po opis. <b>Takie oferty nie są wykluczane</b>, tylko oznaczone.
                {nRecalc > 0 && <> W {nRecalc} {plural(nRecalc, "ofercie", "ofertach", "ofertach")} waga nie zgadzała się z LDM, więc LDM przeliczono (1 LDM = 1,75 t: LDM = tony ÷ 1,75); wartość z oferty widać pod liczbą.</>}
              </div>
            )}
            {(nSwap > 0 || nDate > 0) && (
              <div className="alert heavy" role="note">
                {nDate > 0 && <div><b>{nDate} {plural(nDate, "oferta ma", "oferty mają", "ofert ma")} datę rozładunku przed datą załadunku</b> - to najpewniej błąd danych z giełdy (data jest zaznaczona jasną czerwienią). 
                  Oferta <b>wchodzi do zleceń</b>, a jej data rozładunku jest pomijana przy sprawdzaniu okien czasowych; sprawdź daty w ofercie.</div>}
                {nSwap > 0 && <div><b>{nSwap} {plural(nSwap, "oferta miała", "oferty miały", "ofert miało")} zamienioną wagę i LDM</b> (LDM ponad limit zestawu, a waga mieści się w limicie LDM - np. „24 LDM / 13,6 t”). 
                  Wartości zamieniono miejscami i zaznaczono jasną czerwienią; najedź na komórkę po opis. Wyłączysz to w ustawieniach „Ładunek i limity naczepy”.</div>}
              </div>
            )}
          </details>
        </div>
      )}
      {fxNotice && (
        <div className="alert warn"><RefreshCw size={14} /> {fxNotice}{" "}
          {onReparse ? <><button className="link-btn" onClick={onReparse}>Przelicz oferty ponownie</button> <span className="muted">(ręczne poprawki w tabeli zostaną zastąpione)</span></>
            : <span className="muted">Oferty z tego źródła trzeba wczytać od nowa (zakładka „Dane”).</span>}</div>
      )}
      {s && s.unlocated.length > 0 && <UnlocatedPanel codes={s.unlocated} onRetry={onRetryGeo} onSaved={onRetryGeo} notify={notify} />}
      {removed.length > 0 && (
        <div className="alert info">Usunięte z wyszukiwania: {removed.join(", ")}.{" "}
          <button className="link-btn" onClick={onRestore}><RotateCcw size={12} /> Przywróć wszystkie</button></div>
      )}
      <div className="card">
        <div className="offers-filters">
          <label>Szukaj<DebouncedInput className="search" value={q} onCommit={setQ} placeholder="zleceniodawca, miasto, kod, nr" aria-label="Szukaj zleceń" /></label>
          <label>Zleceniodawca
            <details className="multi"><summary>{clients.length ? `${clients.length} wybranych` : "Wszyscy"}</summary>
              <div className="multi-list">{allClients.map((c) => (
                <label key={c} className="sim-check"><input type="checkbox" checked={clients.includes(c)} onChange={(e) => setClients((p) => (e.target.checked ? [...p, c] : p.filter((x) => x !== c)))} /><span>{c}</span></label>))}
                {clients.length > 0 && <button className="link-btn" onClick={() => setClients([])}>Wyczyść wybór</button>}</div></details></label>
          <label>Kod załadunku (początek)<input value={fromCodes} onChange={(e) => setFromCodes(e.target.value)} placeholder="np. DE 20, FR 77, PL" aria-label="Kod załadunku" /></label>
          <label>Kod rozładunku (początek)<input value={toCodes} onChange={(e) => setToCodes(e.target.value)} placeholder="np. PL 00, GB M" aria-label="Kod rozładunku" /></label>
          <label>Pokaż
            <select value={show} onChange={(e) => setShow(e.target.value as typeof show)} aria-label="Pokaż zlecenia">
              <option value="all">Wszystkie</option><option value="used">W wyszukiwaniu</option><option value="excluded">Wykluczone</option></select></label>
          <label className="check-l"><input type="checkbox" checked={noPrice} onChange={(e) => setNoPrice(e.target.checked)} />Tylko bez ceny</label>
          <label className="check-l"><input type="checkbox" checked={details} onChange={(e) => setDetails(e.target.checked)} />Szczegóły ofert</label>
        </div>
        <div className="sim-toolbar">
          <span className="small muted">{focused && <b className="focus-note">Tylko: {focused.label} <button className="link-btn" onClick={() => setFocus("")}>pokaż wszystkie</button> · </b>}{rows.length} z {orders.length} zleceń{loading ? ` · przeliczanie…${progress ? ` ${progress}` : ""}` : ""}. Zleceniodawcę, daty, LDM, wagę, dystans i cenę można poprawić w tabeli; filtry zmieniają tylko widok.</span>
          <span className="toolbar">
            <button className="btn-sm" onClick={() => setAdding(true)}><Plus size={14} /> Dodaj zlecenie</button>
            <button className="btn-sm" onClick={() => setAddingPoint(true)} title="Miejsce, które trasa musi zahaczyć po drodze (kraj i kod pocztowy); opcjonalnie z ładunkiem."><Plus size={14} /> Dodaj punkt dodatkowy{points.length ? ` (${points.length})` : ""}</button>
            <button className="btn-sm" onClick={() => downloadCsv("zlecenia.csv", ["Nr", "Zleceniodawca", "Kraj zał.", "Kod zał.", "Miasto zał.", "Kraj rozł.", "Kod rozł.", "Miasto rozł.", "Data zał.", "Data rozł.", "LDM", "Waga t", "Km", "Cena oferty", "Cena użyta", "Cena z", "Reguła szacunku", "Opis szacunku", "Zysk samodzielnie", "Powód wykluczenia"],
              rows.map((o) => [o.id, o.client, o.start_country, o.start_postal, o.start_city, o.end_country, o.end_postal, o.end_city, o.load_date, o.unload_date, o.ldm, o.weight_t, dist(o), o.price_eur, o.price_used_eur, o.price_kind, o.price_kind === "szacunek" ? o.price_rule : "", o.price_kind === "szacunek" ? o.price_note : "", o.profit_single_eur, o.exclusion]))}>
              <Download size={14} /> CSV</button>
          </span>
        </div>
        <div className="table-scroll">
          <table className="grid sim-grid">
            <thead><tr>
              {head("id", "Nr")}<th title="Giełda, z której pochodzi oferta (Timocom, Trans.eu), albo „Ręcznie”.">Źródło</th><th title="FTL = cały pojazd, LTL = ładunek częściowy. Typ można zmienić - FTL trafia do osobnego rankingu.">Typ</th>{head("client", "Zleceniodawca")}{head("from", "Załadunek")}{head("to", "Rozładunek")}{head("load_date", "Data")}
              {head("ldm", "LDM", "r")}{head("weight_t", "Waga t", "r")}{head("dist", "Km", "r")}{head("price_eur", "Cena oferty", "r")}
              {head("used", "Cena użyta", "r")}{head("profit", "Zysk samodz.", "r")}<th>Status</th><th title={STATUS_HELP}>Status zlecenia</th>
              {details && <><th>Okno załadunku (od – do)</th><th>Okno rozładunku (od – do)</th><th>Pojazdy</th><th>Nadwozie</th><th>Dodatki</th><th>Opis oferty</th><th>Uwagi</th></>}<th />
            </tr></thead>
            <tbody>
              {rows.slice(0, limit).map((o) => (
                <tr key={o.id} className={`${o.exclusion ? "excluded" : ""} ${statusOf(o.id, fixed, checked) ? `st-${statusOf(o.id, fixed, checked)}` : ""}`}>
                  <td className="strong">{o.id}
                    <CheckNotes o={o} />
                    {o.dup_also && <div className="dup-also" title="Ta sama oferta jest też na drugiej giełdzie; wykluczono ją jako duplikat (powód widać w jej wierszu), żeby przychód nie liczył się dwa razy.">też: {o.dup_also}</div>}</td>
                  <td className="small nowrap">{o.source || "—"}</td>
                  <td><select className="cell-sel" value={o.load_type === "FTL" || o.load_type === "LTL" ? o.load_type : ""} aria-label={`Typ ${o.id}`} onChange={(e) => onEdit(o.id, "load_type", e.target.value)}>
                    <option value="">—</option><option value="LTL">LTL</option><option value="FTL">FTL</option></select></td>
                  <td><TextCell value={o.client ?? ""} label={`Zleceniodawca ${o.id}`} onCommit={(v) => onEdit(o.id, "client", v)} /></td>
                  <td><PlaceEditor label={`Załadunek ${o.id}`} value={{ country: o.start_country, postal: o.start_postal, city: o.start_city ?? "" }}
                                   onSave={(p) => onEditMany(o.id, { start_country: p.country, start_postal: p.postal, start_city: p.city })}>{place(o.start_country, o.start_postal, o.start_city)}</PlaceEditor></td>
                  <td><PlaceEditor label={`Rozładunek ${o.id}`} value={{ country: o.end_country, postal: o.end_postal, city: o.end_city ?? "" }}
                                   onSave={(p) => onEditMany(o.id, { end_country: p.country, end_postal: p.postal, end_city: p.city })}>{place(o.end_country, o.end_postal, o.end_city)}</PlaceEditor></td>
                  <td className={`nowrap dates ${o.date_issue ? "warn-cell" : ""}`} title={o.date_issue ? o.quality_note : undefined}>
                    <input type="date" value={o.load_date ?? ""} aria-label={`Data załadunku ${o.id}`} onChange={(e) => onEdit(o.id, "load_date", e.target.value || null)} />
                    <input type="date" value={o.unload_date ?? ""} aria-label={`Data rozładunku ${o.id}`} onChange={(e) => onEdit(o.id, "unload_date", e.target.value || null)} /></td>
                  <td className={`r ${o.heavy || o.swapped ? "heavy-cell" : ""}`} title={o.swapped ? o.quality_note : o.heavy ? heavyTitle(o.weight_t, o.ldm, o.ldm_orig) : o.ldm_orig != null ? heavyTitle(o.weight_t, o.ldm, o.ldm_orig) : undefined}>
                    <NumCell value={o.ldm} label={`LDM ${o.id}`} onCommit={(v) => onEdit(o.id, "ldm", v)} />
                    {o.swapped && <div className="heavy-note">zamienione z wagą</div>}
                    {o.ldm_orig != null && <div className="heavy-note">z oferty: {fmtDec1(o.ldm_orig)}</div>}</td>
                  <td className={`r ${o.heavy || o.swapped ? "heavy-cell" : ""}`} title={o.swapped ? o.quality_note : o.heavy ? heavyTitle(o.weight_t, o.ldm, o.ldm_orig) : undefined}>
                    <NumCell value={o.weight_t} label={`Waga ${o.id}`} onCommit={(v) => onEdit(o.id, "weight_t", v)} />
                    {o.heavy && o.t_per_ldm != null && <div className="heavy-note">{String(o.t_per_ldm.toFixed(2)).replace(".", ",")} t/LDM</div>}</td>
                  <td className="r"><NumCell value={o.distance_km ?? null} label={`Dystans ${o.id}`} onCommit={(v) => onEdit(o.id, "distance_km", v)} />
                    {o.distance_km == null && o.distance_est_km != null && <div className="small muted">~{fmtInt(o.distance_est_km)}</div>}</td>
                  <td className="r"><NumCell value={o.price_eur ?? null} label={`Cena ${o.id}`} onCommit={(v) => onEdit(o.id, "price_eur", v)} /></td>
                  <td className={`r ${o.price_kind === "szacunek" ? "est-cell" : ""}`} title={o.price_note || undefined}>
                    {o.price_used_eur != null
                      ? o.price_kind === "szacunek"
                        ? <><span className="est-price" aria-label={`Cena szacunkowa ${fmtInt(o.price_used_eur)} EUR. ${o.price_note ?? ""}`}>~{fmtInt(o.price_used_eur)}</span><span className="badge est">szac.</span>
                            {o.price_rule && <div className="est-note">{o.price_rule}</div>}</>
                        : fmtInt(o.price_used_eur)
                      : <span className="muted">—</span>}</td>
                  <td className={`r ${o.profit_single_eur != null ? (o.profit_single_eur > 0 ? "pos" : "neg") : ""}`}>{o.profit_single_eur != null ? fmtInt(o.profit_single_eur) : "—"}</td>
                  <td className="small">{o.exclusion ? <span className="why" title={o.exclusion}>{o.exclusion}</span> : <span className="used-b">w wyszukiwaniu</span>}</td>
                  <td><StatusSelect id={o.id} value={statusOf(o.id, fixed, checked)} onChange={(i, v) => onStatus([i], v)} /></td>
                  {details && <>
                    <td className="small nowrap"><WindowCell from={o.load_from} to={o.load_to} label={`Okno załadunku ${o.id}`} onCommit={(a, b) => onEditMany(o.id, { load_from: a, load_to: b })} /></td>
                    <td className="small nowrap"><WindowCell from={o.unload_from} to={o.unload_to} label={`Okno rozładunku ${o.id}`} onCommit={(a, b) => onEditMany(o.id, { unload_from: a, unload_to: b })} /></td>
                    <td className="small"><TextCell value={String(o.vehicles ?? "")} label={`Pojazdy ${o.id}`} onCommit={(v) => onEdit(o.id, "vehicles", v)} /></td>
                    <td className="small"><TextCell value={String(o.body ?? "")} label={`Nadwozie ${o.id}`} onCommit={(v) => onEdit(o.id, "body", v)} /></td>
                    <td className="small"><TextCell value={String(o.extras ?? "")} label={`Dodatki ${o.id}`} onCommit={(v) => onEdit(o.id, "extras", v)} /></td>
                    <td className="small desc"><TextCell value={String(o.description ?? "")} label={`Opis oferty ${o.id}`} onCommit={(v) => onEdit(o.id, "description", v)} /></td>
                    <td className="small desc" title={o.defaults_used}>{o.defaults_used || "—"}</td></>}
                  <td className="actions"><button className="icon-btn sm" title="Znajdź na Trans.eu: kryteria do skopiowania" aria-label={`Znajdź ${o.id} na Trans.eu`} onClick={() => onTranseu([o])}><Search size={14} /></button>
                    <button className="icon-btn sm" title="Usuń z wyszukiwania" aria-label={`Usuń ${o.id} z wyszukiwania`} onClick={() => onRemove(o.id)}><X size={14} /></button>
                    <button className="icon-btn sm" title="Usuń z tabeli (bezpowrotnie): wiersz znika z wczytanych ofert i z zapisywanej tabeli; w historii ofert zostaje" aria-label={`Usuń ${o.id} z tabeli`}
                            onClick={() => { if (window.confirm(`Usunąć zlecenie ${o.id} z tabeli bezpowrotnie? (W historii ofert zostanie.)`)) onDelete(o.id); }}><Trash2 size={14} /></button></td>
                </tr>
              ))}
              {!rows.length && <tr><td colSpan={details ? 23 : 16} className="empty">Brak zleceń spełniających filtr.</td></tr>}
            </tbody>
          </table>
        </div>
        {rows.length > limit && (
          <div className="card-foot"><span className="small muted">Pokazano {limit} z {rows.length} zleceń (filtry i eksport CSV obejmują wszystkie).</span>
            <button className="btn-sm" onClick={() => setLimit((l) => l + PAGE)}>Pokaż więcej</button></div>
        )}
        <div className="sim-actions next-step"><button className="btn primary" onClick={onNext}>Dalej: najlepsze warianty →</button>
          <span className="small muted">Start pojazdu i punkty dodatkowe ustawisz na dole zakładki „Warianty” (krok jest opcjonalny).</span></div>
        <div className="sim-actions save-table">
          <label className="field grow-field">Nazwa tabeli (zapisuje tabelę z Twoimi poprawkami; wczytasz ją w zakładce „Dane”)
            <input value={tableName} onChange={(e) => setTableName(e.target.value)} placeholder="np. Tydzień 42 - Francja → UK" aria-label="Nazwa tabeli" /></label>
          <label className="sim-check"><input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} /><span>Nadpisz, jeśli nazwa już istnieje</span></label>
          <button className="btn" disabled={!tableName.trim()} onClick={saveTable}><Save size={15} /> Zapisz tabelę</button>
        </div>
      </div>
      {addingPoint && <QuickPointDialog points={points} onPoints={onPoints} maxLdm={maxLdm} maxT={maxT} onClose={() => setAddingPoint(false)} />}
      {adding && <AddOrderDialog tpl={tpl} onClose={() => setAdding(false)} onAdd={(o) => { setAdding(false); onAdd(o); }} />}
    </div>
  );
}
