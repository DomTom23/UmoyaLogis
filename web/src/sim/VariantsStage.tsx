import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Download, Plus, RefreshCw, RotateCcw } from "lucide-react";
import { fmtDec1, fmtInt, plural } from "../format";
import { downloadCsv } from "./csv";
import { FIXED_LABEL, fixedState } from "./fixed";
import type { OrderStatus } from "./status";
import { codeMatch, parseCodes } from "./filters";
import { PointsPanel } from "./PointsPanel";
import { QuickPointDialog } from "./QuickPointDialog";
import { SavedRankings } from "./SavedRankings";
import { VariantDetail } from "./VariantDetail";
import type { AnalyzeResult, Origin, OwnedRow, PointRow, Ranking, SearchResult, SimOrder, SimStop, SimVariant, Via } from "./types";
import { CHECKS, checkName, CheckBadges } from "../checks";

type Notify = (level: "ok" | "warn" | "err", text: string) => void;
const KIND_ARROW: Record<SimStop["kind"], string> = { L: "▲", U: "▼", S: "●", W: "◆", R: "⌂" };
const eur = (v: number) => `${fmtInt(v)} EUR`;
const num2 = (v: number) => v.toFixed(2).replace(".", ",");

type RankView = "all" | "firm" | "only" | "checked";
const RANK_VIEWS: [RankView, string][] = [["all", "Zysk z szacunkami"], ["firm", "Zysk bez szacunków"], ["only", "Tylko ceny z ofert"]];

/** Podgląd rankingu (tylko widok): „all” = domyślna tabela, „firm” = wszystkie sprawdzone warianty wg zysku po odjęciu cen szacunkowych,
 *  „only” = tylko warianty bez żadnej ceny szacunkowej i z dodatnim zyskiem, „checked” = tylko warianty złożone wyłącznie ze zleceń zaufanych (Sprawdzone, Fix, własne i posiadane). */
export function rankView(main: SimVariant[], pool: SimVariant[], view: RankView, trusted: ReadonlySet<string> = new Set(), floor = 0): SimVariant[] {
  if (view === "checked") return pool.filter((v) => v.order_ids.every((id) => trusted.has(id)));
  if (view === "firm") return [...pool].sort((a, b) => (b.profit_firm ?? b.profit) - (a.profit_firm ?? a.profit));
  if (view === "only") return pool.filter((v) => !v.estimated_ids.length && v.profit > floor);
  return main;
}

/** Tekst, w którym szuka pole „Szukaj w wariantach”: zleceniodawcy, numery zleceń i miejscowości w wariancie. */
const variantText = (v: SimVariant) => [...v.order_ids, ...v.clients, ...v.stops.map((s) => `${s.city} ${s.postal} ${s.country}`)].join(" ").toLowerCase();
const signed = (x: number) => `${x > 0 ? "+" : ""}${fmtInt(x)}`;
const routeText = (v: SimVariant) => v.stops.map((s) => `${KIND_ARROW[s.kind]} ${s.kind === "S" ? "Start" : s.kind === "R" ? "Powrót" : s.order_id} ${s.country} ${s.postal}`).join(" → ");

/** Wybór wielu wartości: lista rozwijana + znaczniki do zdjęcia. */
function MultiPick({ label, options, value, onChange, help }: { label: string; options: string[]; value: string[]; onChange: (v: string[]) => void; help?: string }) {
  return (
    <div className="field multi-pick" title={help}>
      <label>{label}
        <select value="" onChange={(e) => { if (e.target.value) onChange([...value, e.target.value]); }} aria-label={label}>
          <option value="">{value.length ? `Wybrano: ${value.length}` : "Wszyscy"}</option>
          {options.filter((o) => !value.includes(o)).map((o) => <option key={o} value={o}>{o}</option>)}
        </select></label>
      {value.length > 0 && <div className="chips">{value.map((c) => <span key={c} className="chip-add">{c} <button className="link-btn" aria-label={`Zdejmij filtr ${c}`} onClick={() => onChange(value.filter((x) => x !== c))}>×</button></span>)}</div>}
    </div>
  );
}

type Col = { id: string; head: string; title?: string; all?: boolean; r?: boolean; cls?: (v: SimVariant) => string; cell: (v: SimVariant) => ReactNode; tip?: (v: SimVariant) => string; skip?: (vs: SimVariant[]) => boolean };

/** Wartości, po których sortuje się tabelę rankingu po kliknięciu nagłówka (liczby malejąco od pierwszego kliknięcia, tekst rosnąco). */
const SORT: Record<string, (v: SimVariant) => number | string> = {
  "#": (v) => v.rank, zlecenia: (v) => v.order_ids.join(" + "), liczba: (v) => v.order_ids.length, klienci: (v) => v.clients.join(", "), zysk: (v) => v.profit,
  firm: (v) => v.profit_firm ?? v.profit, dzien: (v) => v.profit_per_day, przychod: (v) => v.revenue, koszty: (v) => v.cost, km: (v) => v.km, puste: (v) => v.empty_km,
  ckm: (v) => v.eur_per_km, dni: (v) => v.days, ldm: (v) => v.ldm, t: (v) => v.weight_t, harm: (v) => v.schedule, koniec: (v) => v.end || "",
};

export function VariantsStage({ kind, ranking, meta, loading, progress, error, analysis, aid, banned, removed, origin, onOrigin, returnTo, onReturn, startManual, startAt, onStart, points, onPoints, owned, onOwned,
                                fixed, fixedApplied, checked, hasManual, onStatus, onRecompute, vias, onVias, onBan, onBanWithOrders, onRemoveOrders, onRestore, onRestoreSome, onSend, onTranseu,
                                onEdit, onReorder, onEditOrder, onEditMany, notify, tpl }: {
  kind: "ltl" | "ftl"; ranking: Ranking | undefined; meta: SearchResult | undefined; loading: boolean; progress?: string; error: string;
  analysis: AnalyzeResult | undefined; aid: string | null; banned: string[]; removed: string[]; origin: Origin; onOrigin: (o: Origin) => void;
  returnTo: Origin | null; onReturn: (r: Origin | null) => void;
  startManual: boolean; startAt: string; onStart: (manual: boolean, at: string) => void; points: PointRow[]; onPoints: (p: PointRow[]) => void;
  owned: OwnedRow[]; onOwned: (o: OwnedRow[]) => void; fixed: string[]; fixedApplied: string[]; checked: string[]; hasManual: boolean; onStatus: (ids: string[], st: OrderStatus) => void; onRecompute: () => void;
  vias: Record<string, Via[]>; onVias: (key: string, v: Via[]) => void;
  onBan: (key: string) => void; onBanWithOrders: (key: string, ids: string[]) => void; onRemoveOrders: (ids: string[]) => void; onRestore: () => void;
  onRestoreSome: (orders: string[], variants: string[]) => void; onSend: (v: SimVariant) => void; onTranseu: (orders: SimOrder[]) => void;
  onEdit: (kind: "ltl" | "ftl", key: string, ids: string[]) => Promise<{ error?: string; key?: string }>; onReorder: (kind: "ltl" | "ftl", key: string, stops: { kind: string; order_id: string }[]) => Promise<string>; onEditOrder: (id: string, field: string, value: number | string | null) => void; onEditMany: (id: string, patch: Record<string, string | number | null>) => void; notify: Notify; tpl: number;
}) {
  const [selKey, setSelKey] = useState<string | null>(null);
  const [addPoint, setAddPoint] = useState(false);
  const [view, setView] = useState<RankView>("all");                      // podgląd tabeli: nie zmienia rankingu ani obliczeń
  const [fClients, setFClients] = useState<string[]>([]);
  const [fText, setFText] = useState("");
  const [fCodes, setFCodes] = useState("");
  const [allCols, setAllCols] = useState(false);
  const [sort, setSort] = useState<{ id: string; desc: boolean } | null>(null);                 // sortowanie klikiem w nagłówek (jak w tabelach Streamlita); bez niego kolejność rankingu
  const [pickOrders, setPickOrders] = useState<Set<string>>(new Set());
  const [pickVariants, setPickVariants] = useState<Set<string>>(new Set());
  const variants = useMemo(() => ranking?.variants ?? [], [ranking]);
  const pool = useMemo(() => [...variants, ...(ranking?.more ?? [])], [variants, ranking]);              // wszystkie sprawdzone na drogach
  const trusted = useMemo(() => new Set([...checked, ...fixed, ...fixedApplied, ...(meta?.forced ?? [])]), [checked, fixed, fixedApplied, meta?.forced]);     // zlecenia, którym ufamy: Sprawdzone, Fix, własne i posiadane
  const empty = ranking?.empty_run ?? null;                                   // trasa z powrotem: z czym porównać (pusty przejazd)
  const floor = empty ? -empty.cost : 0;
  const ranked = useMemo(() => rankView(variants, pool, view, trusted, floor), [variants, pool, view, trusted, floor]);
  const orders = useMemo(() => [...(analysis?.orders ?? []), ...(meta?.own_orders ?? [])], [analysis, meta]);
  const usable = useMemo(() => orders.filter((o) => !o.exclusion), [orders]);                             // zlecenia biorące udział w wyszukiwaniu
  const codes = useMemo(() => parseCodes(fCodes), [fCodes]);
  const clientOptions = useMemo(() => [...new Set(ranked.flatMap((v) => v.clients))].sort((a, b) => a.localeCompare(b, "pl")), [ranked]);
  const q = fText.trim().toLowerCase();
  const filtered = useMemo(() => ranked.filter((v) => (!fClients.length || v.clients.some((c) => fClients.includes(c))) && (!q || variantText(v).includes(q))
                                                       && (!codes.length || v.stops.some((s) => (s.kind === "L" || s.kind === "U") && codeMatch(s.country, s.postal, codes)))), [ranked, fClients, q, codes]);
  const filterMiss = ranked.length > 0 && filtered.length === 0;
  const shown = filterMiss ? ranked : filtered;                         // żaden wariant nie pasuje do filtra = pokazujemy wszystkie (jak w Streamlicie)
  const sel = shown.find((v) => v.key === selKey) ?? shown[0];
  const sorted = useMemo(() => {
    const get = sort ? SORT[sort.id] : undefined;
    if (!sort || !get) return shown;
    const dir = sort.desc ? -1 : 1;
    return [...shown].sort((a, b) => { const x = get(a), y = get(b); return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), "pl", { numeric: true })) * dir || a.rank - b.rank; });
  }, [shown, sort]);
  useEffect(() => { if (selKey && !pool.some((v) => v.key === selKey)) setSelKey(null); }, [pool, selKey]);

  const pend = fixed.filter((i) => usable.some((o) => o.id === i));
  const pendingChanged = pend.slice().sort().join("|") !== fixedApplied.slice().sort().join("|");
  const originBar = kind === "ltl" && (
    <PointsPanel origin={origin} onOrigin={onOrigin} returnTo={returnTo} onReturn={onReturn} endNote={meta?.end_note ?? ""} startManual={startManual} startAt={startAt} onStart={onStart} points={points} onPoints={onPoints} owned={owned} onOwned={onOwned}
                 originNote={meta?.origin_note ?? ""} pointNotes={meta?.point_notes ?? []} maxLdm={meta?.max_ldm ?? 15.6} maxT={meta?.max_t ?? 26} />
  );

  const estIds = useMemo(() => new Set(orders.filter((o) => o.price_kind === "szacunek").map((o) => o.id)), [orders]);
  const cols: Col[] = [
    { id: "#", head: "#", cell: (v) => v.rank, cls: () => "strong" },
    { id: "zlecenia", head: "Zlecenia", cell: (v) => <>{v.manual ? <span title="Wariant zmieniony ręcznie: zostaje w rankingu (także poza pierwszymi pozycjami i gdy jest stratny).">✏️ </span> : null}<span className="nowrap">{v.order_ids.join(" + ")}</span>{!v.feasible && <span className="neg" title={`Poza oknami czasowymi: ${v.schedule}`} aria-label="Poza oknami czasowymi"> ⏰</span>}<CheckBadges items={v.checks} withId /></>, cls: () => "strong" },
    { id: "liczba", head: "Liczba", title: "Ile zleceń jedzie na naczepie.", all: true, r: true, cell: (v) => v.order_ids.length },
    { id: "klienci", head: "Zleceniodawcy", cls: () => "clients-col", tip: (v) => v.clients.join(", "), cell: (v) => v.clients.join(", ") || "—", skip: (vs) => vs.every((v) => !v.clients.length) },
    { id: "szac", head: "Ceny szac.", title: "Zlecenia, których cena jest szacunkowa (oferta bez ceny).", all: true, cell: (v) => v.estimated_ids.join(", ") || "—", skip: (vs) => vs.every((v) => !v.estimated_ids.length) },
    { id: "spr", head: "Sprawdzone", title: "Ile zleceń wariantu ma status Sprawdzone, Fix albo jest własne / posiadane (zaufane).", r: true, skip: () => !trusted.size,
      cell: (v) => <span className={v.order_ids.every((i) => trusted.has(i)) ? "badge checked" : ""}>{v.order_ids.filter((i) => trusted.has(i)).length}/{v.order_ids.length}</span> },
    { id: "zysk", head: "Zysk", r: true, cls: (v) => `profit-col ${v.profit < 0 ? "neg" : v.profit > 0 ? "pos" : ""}`,
      cell: (v) => <>{fmtInt(v.profit)}{empty && <span className={`profit-sub ${v.profit - floor < 0 ? "neg" : ""}`} title="O ile ten wariant jest lepszy niż powrót bez ładunku">{signed(v.profit - floor)} vs pusty</span>}{v.profit_firm != null && <span className={`profit-sub ${v.profit_firm < 0 ? "neg" : ""}`} title="Zysk po odjęciu przychodu z cen szacunkowych (tylko ceny z ofert)">bez szac. {fmtInt(v.profit_firm)}</span>}</> },
    { id: "firm", head: "Bez szac.", title: "Zysk po odjęciu przychodu z cen szacunkowych (widoczny w podglądzie rankingu).", r: true, cls: (v) => ((v.profit_firm ?? v.profit) < 0 ? "neg" : ""),
      cell: (v) => fmtInt(v.profit_firm ?? v.profit), skip: () => view === "all" },
    { id: "dzien", head: "Zysk/dzień", r: true, cls: (v) => (v.profit_per_day < 0 ? "neg" : v.profit_per_day > 0 ? "pos" : ""), cell: (v) => fmtInt(v.profit_per_day) },
    { id: "przychod", head: "Przychód", r: true, cls: (v) => (v.estimated_ids.length ? "est-cell" : ""),
      cell: (v) => <>{v.estimated_ids.length ? "~" : ""}{fmtInt(v.revenue)}{v.estimated_ids.length > 0 && <span className="badge est" title={v.estimated?.length ? `Ceny szacunkowe w przychodzie: ${v.estimated.map((e) => `${e.id} ~${fmtInt(e.price)} € (${e.rule})`).join("; ")}` : undefined}>szac. {v.estimated_ids.length}/{v.order_ids.length}</span>}</> },
    { id: "koszty", head: "Koszty", r: true, cell: (v) => fmtInt(v.cost) },
    { id: "km", head: "Km", title: "Cały przejechany dystans (z pustymi kilometrami).", r: true, cell: (v) => fmtInt(v.km) },
    { id: "puste", head: "Puste", title: "Kilometry bez ładunku.", all: true, r: true, cell: (v) => fmtInt(v.empty_km) },
    { id: "ckm", head: "€/km", all: true, title: "Przychód ze wszystkich zleceń podzielony przez cały przejechany dystans (z pustymi kilometrami).", r: true, cell: (v) => num2(v.eur_per_km) },
    { id: "dni", head: "Dni", title: "Czas trasy w dniach.", r: true, cell: (v) => fmtDec1(v.days) },
    { id: "ldm", head: "LDM", all: true, title: "Maks. zajęte metry ładowne.", r: true, cell: (v) => fmtDec1(v.ldm) },
    { id: "t", head: "Ładunek (t)", title: "Maks. masa ładunku na naczepie.", all: true, r: true, cell: (v) => fmtDec1(v.weight_t) },
    { id: "harm", head: "Harmonogram", all: true, cls: (v) => (v.feasible ? "small" : "small neg"), cell: (v) => v.schedule },
    { id: "koniec", head: "Zakończenie", all: true, cell: (v) => v.end || "—" },
    { id: "trasa", head: "Trasa", all: true, title: "▲ załadunek, ▼ rozładunek.", cls: () => "small route-col", cell: (v) => routeText(v), tip: routeText },
    { id: "przeprawy", head: "Przeprawy i tunele", all: true, cls: () => "small", cell: (v) => v.crossings || "—", skip: (vs) => vs.every((v) => !v.crossings || v.crossings === "—") },
  ];
  const visible = cols.filter((c) => (allCols || !c.all || (c.id === "przeprawy" && shown.some((v) => v.crossings && v.crossings !== "—"))) && !c.skip?.(shown));

  let body;
  let detailEl: ReactNode = null;
  let savedEl: ReactNode = null;
  if (error) body = <div className="alert warn">{error}</div>;
  else if (!aid && !loading) body = <div className="card"><div className="empty">Najpierw wczytaj oferty w zakładce „Dane”.</div></div>;      // trwa liczenie (np. po F5) = poniżej komunikat o szukaniu
  else if (loading && !ranking) body = <div className="card"><div className="empty">Szukanie najlepszych doładunków i wyznaczanie tras po drogach…{progress && <div className="small muted">{progress}</div>}</div></div>;
  else if (!variants.length) {
    body = (
      <div className="card"><div className="empty">
        {kind === "ftl" && !meta?.ftl_allowed ? "Wyszukiwanie FTL jest wyłączone w ustawieniach („Zestaw i oferty” → „Łącz też oferty FTL”)."
          : kind === "ftl" && !(meta?.n_ftl_all ?? meta?.n_ftl) ? "Wśród ofert nie ma FTL (typ FTL albo więcej niż 11,9 LDM)."
          : kind === "ftl" ? `Znaleziono ${meta?.n_ftl_all ?? meta?.n_ftl} ${plural(meta?.n_ftl_all ?? meta?.n_ftl ?? 0, "ofertę", "oferty", "ofert")} FTL, ale żaden wariant z FTL nie spełnia warunków.${meta?.n_ftl_noprice ? ` ${meta.n_ftl_noprice} z nich nie ma ceny - ceny szacunkowe nie dotyczą FTL, więc takie oferty są pomijane.` : ""} Sprawdź też limit odchylenia, daty załadunku i okna czasowe w ustawieniach.`
          : `Nie znaleziono doładunków spełniających warunki. Potrzeba co najmniej ${meta?.returns ? "1 oferty" : "2 ofert"} z ceną, a ich trasy muszą mieścić się w limicie odchylenia - spróbuj go zwiększyć w ustawieniach.`
            + (meta?.windows ? " Okna czasowe są włączone: warianty muszą mieścić się w terminach z ofert, więc sprawdź datę wyjazdu (oferty z datami w przeszłości się nie zmieszczą), tolerancję spóźnienia albo wyłącz „Uwzględniaj okna czasowe ofert” w ustawieniach." : "")
            + (meta?.forced?.length ? " Masz własny ładunek albo zlecenie posiadane: jest w każdym wariancie, więc sprawdź jego datę odbioru (zlecenia z giełdy muszą mieć załadunek w limicie dni od niej), miejsce zrzutu i LDM." : "")
            + (meta?.fixed_applied?.length ? " Zafixowane zlecenia są obowiązkowe w każdym wariancie - jeśli któreś się nie mieści z resztą albo nie ma pasujących zleceń, odznacz zafixowanie (📌 w tabeli „Zlecenia w wariancie”) i kliknij „Ponów obliczenia”." : "")}
      </div></div>
    );
  } else {
    const best = variants[0]!;
    const st = ranking?.stats ?? {};
    body = (
      <>
        {ranking?.all_loss && <div className="alert warn">{empty ? "Żaden wariant nie jest lepszy niż powrót bez ładunku" : "Wszystkie znalezione warianty są stratne (zysk ≤ 0)"} - pokazuję je, ale warto zmienić limity wyszukiwania albo uzupełnić ceny.</div>}
        {empty && <div className="alert info empty-run" role="note">Powrót bez ładunku kosztuje {eur(empty.cost)} ({fmtInt(empty.km)} km, {fmtDec1(empty.days)} dnia). Wariant ze stratą mniejszą niż ta kwota i tak się opłaca - kolumna „Zysk” pokazuje pod spodem, o ile jest lepszy („vs pusty”).</div>}
        {ranking?.estimated && <div className="alert warn">Silnik tras jest niedostępny - ranking jest szacunkowy (linia prosta × 1,3). Sprawdź ustawienia silnika tras.</div>}
        {ranking?.truncated && <div className="alert info">Przy tylu ofertach sprawdzono najlepsze kombinacje, a nie wszystkie możliwe (limit czasu obliczeń). Wyniki są wiarygodne, ale żeby nie przeoczyć nic ciekawego, zawęź dane albo zwiększ „Maks. odchylenie”.</div>}
        {meta?.windows && !best.feasible && <div className="alert warn">⏰ Żaden z wariantów nie mieści się w oknach czasowych ofert - pokazuję najlepsze z ostrzeżeniem w kolumnie „Harmonogram”. Zmień datę wyjazdu, zwiększ tolerancję spóźnienia albo wyłącz „Uwzględniaj okna czasowe ofert” w ustawieniach.</div>}
        <div className="best-banner" role="note">
          <div className="big">🏆 Najlepszy wariant: {best.order_ids.length} {plural(best.order_ids.length, "zlecenie", "zlecenia", "zleceń")} ({best.order_ids.join(" + ")}) · zysk {eur(best.profit)}{empty ? ` (${signed(best.profit - floor)} € wobec pustego powrotu)` : ""} · {fmtDec1(best.days)} dnia · {eur(best.profit_per_day)}/dzień</div>
          <div className="small muted">naczepa {fmtDec1(best.ldm)}/{String(meta?.max_ldm ?? 15.6).replace(".", ",")} LDM, {fmtDec1(best.weight_t)}/{String(meta?.max_t ?? 26).replace(".", ",")} t{ranking?.estimated ? "" : " · trasa po drogach dla ciężarówek"}. Kliknij wiersz w tabeli, aby wybrać inny wariant.</div>
          {!!best.checks?.length && (
            <div className="bb-est bb-check">⚠ <b>Do sprawdzenia przez spedytora:</b> {best.checks.map((c) => `${checkName(c.code)}${c.id ? ` ${c.id}` : ""} (${c.why})`).join("; ")}.</div>
          )}
          {best.profit_firm != null && (
            <div className={`bb-est ${best.profit_firm < 0 ? "bad" : ""}`}>
              ⚠ Ten zysk zawiera ceny szacunkowe ({best.estimated_ids.join(", ")}{best.estimated_revenue ? `: ${eur(best.estimated_revenue)}` : ""}), nie z ofert.
              {" "}<b>Bez nich: {eur(best.profit_firm)}</b>{best.profit_firm < floor ? (empty ? " - gorzej niż powrót bez ładunku, jeśli nie uzyskasz tych cen." : " - wariant jest stratny, jeśli nie uzyskasz tych cen.") : "."}
            </div>
          )}
        </div>
        <div className="card">
          <div className="sim-toolbar"><span className="small muted">{shown.length} {plural(shown.length, "wariant", "warianty", "wariantów")}, {view === "firm" ? "od największego zysku bez szacunków" : "od najbardziej zyskownego"} ({ranking?.estimated ? "szacunek: linie proste" : "po rzeczywistych trasach"}). Kliknij wiersz, aby zobaczyć trasę na mapie.</span>
            {pool.length > 0 && (
              <div className="seg" role="radiogroup" aria-label="Podgląd rankingu" title="Tylko podgląd: nie zmienia rankingu ani obliczeń. Pokazuje te same warianty sprawdzone na drogach w innej kolejności albo tylko te na cenach z ofert.">
                {[...RANK_VIEWS, ...(checked.length || view === "checked" ? [["checked", "Tylko sprawdzone"] as [RankView, string]] : [])].map(([k, label]) => <button key={k} role="radio" aria-checked={view === k} className={view === k ? "on" : ""} onClick={() => setView(k)}>{label}</button>)}
              </div>
            )}
            <label className="sim-check" title="Domyślnie tabela pokazuje najważniejsze kolumny: zlecenia, zysk, koszty, dystans, cena/km, czas i trasę."><input type="checkbox" checked={allCols} onChange={(e) => setAllCols(e.target.checked)} /><span>Pokaż wszystkie kolumny tabeli</span></label>
            {kind === "ltl" && <button className="btn-sm" onClick={() => setAddPoint(true)} title="Miejsce, które trasa musi zahaczyć po drodze (kraj i kod pocztowy); opcjonalnie z ładunkiem. Ranking przeliczy się od razu."><Plus size={14} /> Dodaj punkt dodatkowy{points.length ? ` (${points.length})` : ""}</button>}
            <button className="btn-sm" onClick={() => downloadCsv(`warianty_${kind}.csv`, ["#", "Zlecenia", "Zleceniodawcy", "Zysk", "Zysk bez szacunków", "Zysk/dzień", "Przychód", "Koszty", "Km", "Km puste", "Dni", "LDM", "Waga t", "Harmonogram", "Przeprawy", "Do sprawdzenia"],
              shown.map((v) => [v.rank, v.order_ids.join(" + "), v.clients.join(", "), Math.round(v.profit), Math.round(v.profit_firm ?? v.profit), Math.round(v.profit_per_day), Math.round(v.revenue), Math.round(v.cost), Math.round(v.km), Math.round(v.empty_km), v.days, v.ldm, v.weight_t, v.schedule, v.crossings, (v.checks ?? []).map((c) => `${c.id ?? ""} ${CHECKS[c.code].name}: ${c.why}`.trim()).join("; ")]))}>
              <Download size={14} /> CSV</button></div>
          {view !== "all" && (
            <div className="small muted rank-view-note" role="note">
              Podgląd: {view === "firm" ? "kolejność wg zysku po odjęciu przychodu z cen szacunkowych" : view === "checked" ? "tylko warianty złożone wyłącznie ze zleceń Sprawdzonych, Fix, własnych i posiadanych" : "tylko warianty bez cen szacunkowych (przychód wyłącznie z ofert)"}
              {" "}- spośród {pool.length} {plural(pool.length, "wariantu", "wariantów", "wariantów")} sprawdzonych na drogach (liczbę zmienia ustawienie „Dokładność”). Ranking i obliczenia się nie zmieniają.
            </div>
          )}
          <div className="sim-filters" role="search" aria-label="Filtry wariantów">
            <MultiPick label="Filtr: zleceniodawca w wariancie" options={clientOptions} value={fClients} onChange={setFClients} help="Pokazuje warianty, w których jest zlecenie wybranego zleceniodawcy." />
            <label className="field" title="Szuka po zleceniodawcy, numerze zlecenia i miejscowościach w wariancie.">Szukaj w wariantach
              <input value={fText} onChange={(e) => setFText(e.target.value)} placeholder="zleceniodawca, nr, miasto" aria-label="Szukaj w wariantach" /></label>
            <label className="field" title="Warianty, w których któryś załadunek lub rozładunek zaczyna się od podanego kodu (z krajem lub bez). Kilka kodów rozdziel przecinkiem.">Kod pocztowy w wariancie
              <input value={fCodes} onChange={(e) => setFCodes(e.target.value)} placeholder="np. DE 20, FR 77" aria-label="Kod pocztowy w wariancie" /></label>
          </div>
          {filterMiss && <div className="alert info">Żaden wariant nie pasuje do filtra - pokazuję wszystkie.</div>}
          {!filterMiss && shown.length < ranked.length && <div className="small muted rank-view-note">Widok: {shown.length} z {ranked.length} wariantów.</div>}
          <div className="table-scroll">
            <table className="grid sim-grid ranking">
              <thead><tr>{visible.map((c) => SORT[c.id]
                  ? <th key={c.id} title={c.title ? `${c.title} Kliknij, aby posortować.` : "Kliknij, aby posortować."} className={`sortable ${c.r ? "r" : ""} ${c.id === "zysk" ? "profit-col" : ""}`} aria-sort={sort?.id === c.id ? (sort.desc ? "descending" : "ascending") : "none"}
                        onClick={() => setSort((p) => (p?.id !== c.id ? { id: c.id, desc: c.r === true } : p.desc === (c.r === true) ? { id: c.id, desc: !(c.r === true) } : null))}>
                      {c.head}{sort?.id === c.id && <span className="sort-ind"> {sort.desc ? "▼" : "▲"}</span>}</th>
                  : <th key={c.id} title={c.title} className={`${c.r ? "r" : ""} ${c.id === "zysk" ? "profit-col" : ""}`}>{c.head}</th>)}</tr></thead>
              <tbody>
                {shown.length === 0 && <tr><td colSpan={visible.length} className="empty">Brak wariantów w tym podglądzie - wszystkie sprawdzone warianty mają ceny szacunkowe albo są stratne.</td></tr>}
                {sorted.map((v) => (
                  <tr key={v.key} className={v.key === sel?.key ? "sel" : ""} onClick={() => setSelKey(v.key)} tabIndex={0} aria-selected={v.key === sel?.key}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelKey(v.key); }
                        else if (e.key === "ArrowDown" || e.key === "ArrowUp") {                      // strzałki: poprzedni / następny wariant (fokus idzie za zaznaczeniem)
                          e.preventDefault();
                          const i = sorted.findIndex((x) => x.key === v.key), next = sorted[i + (e.key === "ArrowDown" ? 1 : -1)];
                          const row = e.currentTarget as HTMLElement, sib = (e.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling) as HTMLElement | null;
                          if (next) { setSelKey(next.key); sib?.focus(); }
                        }
                      }}>
                    {visible.map((c) => <td key={c.id} data-label={c.head} className={`${c.r ? "r" : ""} ${c.cls?.(v) ?? ""}`} title={c.tip?.(v)}>{c.cell(v)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="small muted rank-view-note">
            {st.evaluated != null ? <>Sprawdzono {fmtInt(st.evaluated)} kombinacji z {fmtInt(st.candidates ?? null)} ofert{(st.eligible ?? 0) > (st.candidates ?? 0) ? ` (z ${fmtInt(st.eligible ?? null)} kwalifikujących się - zbadano ${fmtInt(st.candidates ?? null)} o najlepszej cenie za km)` : ""}; </> : null}
            na drogach policzono {ranking?.checked ?? pool.length} najlepszych{ranking?.n_hidden ? `, ukryto ${ranking.n_hidden} ${empty ? "gorszych niż pusty powrót" : "stratnych"}` : ""}. ▲ załadunek, ▼ rozładunek. W wariancie maks. {meta?.max_orders ?? "—"} zleceń, a zestaw nie może przekroczyć {String(meta?.max_ldm ?? 15.6).replace(".", ",")} LDM / {String(meta?.max_t ?? 26).replace(".", ",")} t w żadnym punkcie trasy.
          </div>
        </div>
      </>
    );
    savedEl = aid ? <SavedRankings aid={aid} kind={kind} keys={shown.map((v) => v.key)} firm={view !== "all"} notify={notify} /> : null;
    detailEl = sel && aid && analysis ? (
          <VariantDetail v={sel} aid={aid} kind={kind} orders={orders} all={usable} mandatory={meta?.forced ?? []} fixed={fixed} fixedApplied={fixedApplied} checked={checked} onStatus={onStatus}
                         vias={vias[`${kind}:${sel.key}`] ?? []} onVias={(x) => onVias(`${kind}:${sel.key}`, x)} onBan={() => onBan(sel.key)} onBanWithOrders={(ids) => onBanWithOrders(sel.key, ids)}
                         onRemoveOrders={onRemoveOrders} onSend={() => onSend(sel)} onTranseu={onTranseu} onEditOrder={onEditOrder} onEditMany={onEditMany} onSelectRank={(rank) => { const t = pool.find((x) => x.rank === rank); if (t) setSelKey(t.key); }} notify={notify} tpl={tpl}
                         onEdit={async (ids) => { const r = await onEdit(kind, sel.key, ids); if (r.error) return r.error; if (r.key) setSelKey(r.key); return ""; }} onReorder={(stops) => onReorder(kind, sel.key, stops)} />
        ) : null;
  }

  const nBack = removed.length + banned.length;
  return (
    <div className="sim-variants">
      {addPoint && <QuickPointDialog points={points} onPoints={onPoints} maxLdm={meta?.max_ldm ?? 15.6} maxT={meta?.max_t ?? 26} onClose={() => setAddPoint(false)} />}
      {body}
      {aid && (
        <div className="vs-row">
      {aid && (
        <div className="recompute-row">
          <button className="btn" onClick={onRecompute} title="Liczy ranking od nowa: zafixowane zlecenia (📌 w tabeli „Zlecenia w wariancie”) stają się obowiązkowe w każdym wariancie, a ręcznie zmienione warianty (✏️) są oceniane razem z pozostałymi i wchodzą na właściwe miejsce w rankingu."><RefreshCw size={15} /> Ponów obliczenia</button>
          {pendingChanged ? <div className="alert warn" role="status">📌 Zmieniono zafixowane zlecenia - kliknij <b>Ponów obliczenia</b>, żeby ranking uwzględnił je jako obowiązkowe (do czasu odznaczenia).</div>
            : fixedApplied.length ? <span className="small muted">📌 Obowiązkowe (zafixowane) zlecenia w każdym wariancie: {[...fixedApplied].sort().join(", ")}. Odznacz zafixowanie (📌) w tabeli „Zlecenia w wariancie” albo na liście „Zafixowane zlecenia” i ponów obliczenia, żeby je zwolnić.</span>
            : hasManual ? <span className="small muted">✏️ Ręcznie zmienione warianty zostają w rankingu; „Ponów obliczenia” przeliczy cały ranking od nowa z ich udziałem.</span> : null}
        </div>
      )}
      {(fixed.length > 0 || fixedApplied.length > 0) && (
        <section className="fixed-panel" aria-label="Zafixowane zlecenia">
          <b>📌 Zafixowane zlecenia ({[...new Set([...fixed, ...fixedApplied])].length})</b>
          <span className="small muted"> - zostają w pamięci aplikacji (także po odświeżeniu strony) razem ze statusem; lista „Dodaj” w edycji wariantu zaczyna się od nich.</span>
          <ul>{[...new Set([...fixed, ...fixedApplied])].map((id) => {
            const o = orders.find((x) => x.id === id), st = fixedState(id, fixed, fixedApplied)!;
            return (
              <li key={id} className={`fixed-item ${st}`}>
                <span className={`badge fixed ${st}`}>{FIXED_LABEL[st]}</span> <b>{id}</b>
                {o ? <span className="small"> {o.client || "—"} · {o.start_country} {o.start_postal} → {o.end_country} {o.end_postal} · {fmtDec1(o.ldm)} LDM · {fmtInt(o.price_used_eur ?? o.price_eur)} EUR</span>
                   : <span className="small neg"> (poza wyszukiwaniem - usunięte albo wykluczone)</span>}
                {fixed.includes(id) && <button className="link-btn" onClick={() => onStatus([id], "")} aria-label={`Odfixuj ${id}`} title="Zdejmuje zafixowanie (zmianę wprowadza „Ponów obliczenia”).">✕</button>}
              </li>
            );
          })}</ul>
        </section>
      )}
          {savedEl && <div className="card vmod" data-mod="zapisane">{savedEl}</div>}
        </div>
      )}
      {nBack > 0 && (
        <details className="alert info removed-box" open={false}>
          <summary>♻️ Usunięte z wyszukiwania: {removed.length} {plural(removed.length, "zlecenie", "zlecenia", "zleceń")}, {banned.length} {plural(banned.length, "wariant", "warianty", "wariantów")}</summary>
          {removed.length > 0 && (
            <div className="restore-group"><b>Zlecenia:</b> {removed.map((id) => (
              <label key={id} className="sim-check"><input type="checkbox" checked={pickOrders.has(id)} onChange={(e) => setPickOrders((s) => { const n = new Set(s); if (e.target.checked) n.add(id); else n.delete(id); return n; })} /><span>{id}</span></label>))}
              <button className="btn-sm" disabled={!pickOrders.size} onClick={() => { onRestoreSome([...pickOrders], []); setPickOrders(new Set()); }}>♻️ Przywróć zaznaczone zlecenia</button></div>
          )}
          {banned.length > 0 && (
            <div className="restore-group"><b>Warianty (zestawy zleceń):</b> {banned.map((k) => (
              <label key={k} className="sim-check"><input type="checkbox" checked={pickVariants.has(k)} onChange={(e) => setPickVariants((s) => { const n = new Set(s); if (e.target.checked) n.add(k); else n.delete(k); return n; })} /><span>{k}</span></label>))}
              <button className="btn-sm" disabled={!pickVariants.size} onClick={() => { onRestoreSome([], [...pickVariants]); setPickVariants(new Set()); }}>♻️ Przywróć zaznaczone warianty</button></div>
          )}
          <button className="link-btn" onClick={onRestore} title="Wraca do pełnej listy zleceń i wariantów; ranking przeliczy się od nowa."><RotateCcw size={12} /> Przywróć wszystko</button>
        </details>
      )}
      {detailEl}
      {originBar}
    </div>
  );
}
