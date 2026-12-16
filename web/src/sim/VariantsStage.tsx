import { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Download, RotateCcw, Search, Send, Trash2 } from "lucide-react";
import { simApi } from "../api";
import { fmtDec1, fmtInt, heavyTitle, plural } from "../format";
import { downloadCsv } from "./csv";
import { PointsPanel } from "./PointsPanel";
import type { AnalyzeResult, Origin, PointRow, Ranking, SearchResult, SimOrder, SimStop, SimVariant } from "./types";

const SimMap = lazy(() => import("./SimMap").then((m) => ({ default: m.SimMap })));

const KIND: Record<SimStop["kind"], string> = { L: "▲", U: "▼", S: "●", W: "◆" };
const eur = (v: number) => `${fmtInt(v)} EUR`;

function Chain({ stops }: { stops: SimStop[] }) {
  return (
    <div className="chain" aria-label="Kolejność punktów">
      {stops.map((s, i) => (
        <span key={i} className={`stop k-${s.kind}`} title={`${s.country} ${s.postal} ${s.city}`}>
          <i>{KIND[s.kind]}</i>{s.kind === "S" ? "Start" : s.order_id}<small>{s.country} {s.postal}</small>
          {i < stops.length - 1 && <ArrowRight size={12} className="arr" />}
        </span>
      ))}
    </div>
  );
}

function Detail({ v, aid, kind, orders, onBan, onSend, onTranseu }: {
  v: SimVariant; aid: string; kind: "ltl" | "ftl"; orders: SimOrder[]; onBan: () => void; onSend: () => void; onTranseu: (orders: SimOrder[]) => void;
}) {
  const [showGhosts, setShowGhosts] = useState(true);
  const map = useQuery({ queryKey: ["sim-map", aid, kind, v.key], queryFn: () => simApi.variantMap(aid, kind, v.key), staleTime: Infinity });
  const ghosts = useQuery({ queryKey: ["sim-ghosts", aid, kind, v.key], queryFn: () => simApi.ghosts(aid, kind, v.key), staleTime: Infinity, enabled: showGhosts });
  const rows = v.order_ids.map((id) => orders.find((o) => o.id === id)).filter(Boolean) as SimOrder[];
  return (
    <div className="card sim-detail">
      <div className="card-head">
        <div><h3 className="h3">Wariant #{v.rank}: {v.order_ids.join(" + ")}</h3><p className="small muted">{v.clients.join(", ") || "—"}</p></div>
        <div className="toolbar">
          <button className="btn" onClick={() => onTranseu(rows)} title="Kryteria zleceń tego wariantu do skopiowania i wklejenia w wyszukiwarkę Trans.eu"><Search size={15} /> Znajdź na Trans.eu</button>
          <button className="btn primary" onClick={onSend}><Send size={15} /> Wyślij do Kalkulatora</button>
          <button className="btn" onClick={onBan} title="Usuwa wariant z rankingu (na jego miejsce wejdzie kolejny)."><Trash2 size={15} /> Usuń wariant</button>
        </div>
      </div>
      <div className="sim-cards sim-pad">
        <div className={`kpi profit ${v.profit < 0 ? "negative" : ""}`}><span>Zysk</span><b className={v.profit < 0 ? "neg" : ""}>{eur(v.profit)}</b>
          <em><span className={v.profit_per_day < 0 ? "neg" : ""}>{eur(v.profit_per_day)} / dzień</span>
            {v.profit_firm != null && <> · <span className={`kpi-sub ${v.profit_firm < 0 ? "neg" : ""}`} title="Zysk po odjęciu przychodu z cen szacunkowych: tylko ceny z ofert">bez cen szac. {eur(v.profit_firm)}</span></>}</em></div>
        <div className="kpi"><span>Przychód</span><b>{eur(v.revenue)}</b><em>{fmtDec1(v.eur_per_km)} EUR/km</em></div>
        <div className="kpi"><span>Koszty</span><b>{eur(v.cost)}</b>
          <em>{[v.fuel != null && `paliwo ${fmtInt(v.fuel)}`, v.tolls != null && `myto ${fmtInt(v.tolls)}`, v.labor != null && `praca ${fmtInt(v.labor)}`].filter(Boolean).join(" · ") || " "}</em></div>
        <div className="kpi"><span>Dystans</span><b>{fmtInt(v.km)} km</b><em>puste {fmtInt(v.empty_km)} km</em></div>
        <div className="kpi"><span>Czas</span><b>{fmtDec1(v.days)} dni</b><em>{v.end ? `koniec ${v.end}` : " "}</em></div>
        <div className="kpi"><span>Naczepa</span><b>{fmtDec1(v.ldm)} LDM</b><em>{fmtDec1(v.weight_t)} t</em></div>
      </div>
      <div className="sim-pad"><Chain stops={v.stops} />
        {v.schedule && v.schedule !== "—" && <div className={`small ${v.feasible ? "muted" : "neg"}`}>Harmonogram: {v.schedule}</div>}
        {v.crossings && v.crossings !== "—" && <div className="small muted">Przeprawy i tunele: {v.crossings}</div>}
        {v.estimated_ids.length > 0 && (
          <div className="alert est" role="note">
            <b>W przychodzie są ceny szacunkowe</b> ({v.estimated_ids.length} z {v.order_ids.length} zleceń{v.estimated_revenue != null && v.revenue > 0 ? `, ${eur(v.estimated_revenue)} z ${eur(v.revenue)} = ${Math.round((100 * v.estimated_revenue) / v.revenue)}% przychodu` : ""}) -
            zysk wariantu jest tyle wart, na ile trafne są te szacunki.
            <ul className="est-rules">{(v.estimated ?? []).map((e) => <li key={e.id}><b>{e.id}: ~{eur(e.price)}</b> <span className="muted">({e.rule || "reguła"})</span><div className="small">{e.note}</div></li>)}</ul>
          </div>
        )}</div>
      <div className="sim-detail-grid">
        <div>
          {map.isLoading && <div className="empty">Ładowanie trasy…</div>}
          {map.data && <Suspense fallback={<div className="empty">Ładowanie mapy…</div>}><SimMap data={map.data} ghosts={showGhosts ? ghosts.data?.ghosts ?? [] : []} /></Suspense>}
          <label className="sim-check map-opt"><input type="checkbox" checked={showGhosts} onChange={(e) => setShowGhosts(e.target.checked)} />
            <span>Pokaż pozostałe warianty z rankingu (szare, podpisane numerem #)</span></label>
          {map.isError && <div className="alert warn">Nie udało się pobrać trasy wariantu.</div>}
        </div>
        <div className="table-scroll small-scroll">
          <table className="mini">
            <thead><tr><th>Nr</th><th>Zleceniodawca</th><th>Skąd</th><th>Dokąd</th><th className="r">LDM</th><th className="r">Waga t</th><th className="r">Cena</th></tr></thead>
            <tbody>{rows.map((o) => (
              <tr key={o.id}><td className={`strong ${o.date_issue ? "warn-cell" : ""}`} title={o.date_issue ? o.quality_note : undefined}>{o.id}{o.dup_also && <div className="dup-also" title="Ta sama oferta na drugiej giełdzie (wykluczony duplikat).">też: {o.dup_also}</div>}</td><td>{o.client || "—"}</td><td>{o.start_country} {o.start_postal}</td><td>{o.end_country} {o.end_postal}</td>
                <td className={`r ${o.heavy || o.swapped ? "heavy-cell" : ""}`} title={o.swapped ? o.quality_note : o.heavy || o.ldm_orig != null ? heavyTitle(o.weight_t, o.ldm, o.ldm_orig) : undefined}>{fmtDec1(o.ldm)}{o.swapped && <div className="heavy-note">zamienione z wagą</div>}{o.ldm_orig != null && <div className="heavy-note">z oferty: {fmtDec1(o.ldm_orig)}</div>}</td>
                <td className={`r ${o.heavy || o.swapped ? "heavy-cell" : ""}`} title={o.swapped ? o.quality_note : o.heavy ? heavyTitle(o.weight_t, o.ldm, o.ldm_orig) : undefined}>{fmtDec1(o.weight_t)}</td>
                <td className={`r ${o.price_kind === "szacunek" ? "est-cell" : ""}`} title={o.price_kind === "szacunek" ? o.price_note : undefined}>
                  {o.price_used_eur != null ? <>{o.price_kind === "szacunek" ? "~" : ""}{fmtInt(o.price_used_eur)}</> : "—"}{o.price_kind === "szacunek" && <span className="badge est">szac.</span>}
                  {o.price_kind === "szacunek" && o.price_rule && <div className="est-note">{o.price_rule}</div>}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

type RankView = "all" | "firm" | "only";
const RANK_VIEWS: [RankView, string][] = [["all", "Zysk z szacunkami"], ["firm", "Zysk bez szacunków"], ["only", "Tylko ceny z ofert"]];

/** Podgląd rankingu (tylko widok): „all” = domyślna tabela, „firm” = wszystkie sprawdzone warianty wg zysku po odjęciu cen szacunkowych,
 *  „only” = tylko warianty bez żadnej ceny szacunkowej i z dodatnim zyskiem. */
export function rankView(main: SimVariant[], pool: SimVariant[], view: RankView): SimVariant[] {
  if (view === "firm") return [...pool].sort((a, b) => (b.profit_firm ?? b.profit) - (a.profit_firm ?? a.profit));
  if (view === "only") return pool.filter((v) => !v.estimated_ids.length && v.profit > 0);
  return main;
}

export function VariantsStage({ kind, ranking, meta, loading, error, analysis, aid, banned, origin, onOrigin, startManual, startAt, onStart, points, onPoints, onBan, onRestore, onSend, onTranseu }: {
  kind: "ltl" | "ftl"; ranking: Ranking | undefined; meta: SearchResult | undefined; loading: boolean; error: string;
  analysis: AnalyzeResult | undefined; aid: string | null; banned: string[]; origin: Origin; onOrigin: (o: Origin) => void;
  startManual: boolean; startAt: string; onStart: (manual: boolean, at: string) => void; points: PointRow[]; onPoints: (p: PointRow[]) => void;
  onBan: (key: string) => void; onRestore: () => void; onSend: (v: SimVariant) => void; onTranseu: (orders: SimOrder[]) => void;
}) {
  const [selKey, setSelKey] = useState<string | null>(null);
  const [view, setView] = useState<RankView>("all");                      // podgląd tabeli: nie zmienia rankingu ani obliczeń
  const variants = useMemo(() => ranking?.variants ?? [], [ranking]);
  const pool = useMemo(() => [...variants, ...(ranking?.more ?? [])], [variants, ranking]);              // wszystkie sprawdzone na drogach
  const shown = useMemo(() => rankView(variants, pool, view), [variants, pool, view]);
  const sel = shown.find((v) => v.key === selKey) ?? shown[0];
  useEffect(() => { if (selKey && !pool.some((v) => v.key === selKey)) setSelKey(null); }, [pool, selKey]);
  const orders = useMemo(() => [...(analysis?.orders ?? []), ...(meta?.own_orders ?? [])], [analysis, meta]);
  const originBar = kind === "ltl" && (
    <PointsPanel origin={origin} onOrigin={onOrigin} startManual={startManual} startAt={startAt} onStart={onStart} points={points} onPoints={onPoints}
                 originNote={meta?.origin_note ?? ""} pointNotes={meta?.point_notes ?? []} />
  );

  let body;
  if (error) body = <div className="alert warn">{error}</div>;
  else if (!aid) body = <div className="card"><div className="empty">Najpierw wczytaj oferty w zakładce „Dane”.</div></div>;
  else if (loading && !ranking) body = <div className="card"><div className="empty">Szukanie najlepszych doładunków i wyznaczanie tras po drogach…</div></div>;
  else if (!variants.length) {
    body = (
      <div className="card"><div className="empty">
        {kind === "ftl" && !meta?.ftl_allowed ? "Wyszukiwanie FTL jest wyłączone w ustawieniach („Zestaw i oferty” → „Łącz też oferty FTL”)."
          : kind === "ftl" && !meta?.n_ftl ? "Wśród ofert nie ma FTL (typ FTL albo więcej niż 11,9 LDM)."
          : kind === "ftl" ? "Żaden wariant z FTL nie spełnia warunków. Ceny szacunkowe nie dotyczą FTL, więc oferty FTL bez ceny są pomijane. Sprawdź limit odchylenia i daty."
          : "Nie znaleziono doładunków spełniających warunki. Potrzeba co najmniej 2 ofert z ceną, a ich trasy muszą mieścić się w limicie odchylenia - spróbuj go zwiększyć w ustawieniach."
            + (meta?.windows ? " Okna czasowe są włączone: warianty muszą mieścić się w terminach z ofert (oferty z datami w przeszłości się nie zmieszczą)." : "")}
      </div></div>
    );
  } else {
    body = (
      <>
        {ranking?.all_loss && <div className="alert warn">Wszystkie znalezione warianty są stratne (zysk ≤ 0) - pokazuję je, ale warto zmienić limity wyszukiwania albo uzupełnić ceny.</div>}
        {ranking?.estimated && <div className="alert warn">Silnik tras jest niedostępny - ranking jest szacunkowy (linia prosta × 1,3). Sprawdź ustawienia silnika tras.</div>}
        {ranking?.truncated && <div className="alert info">Przy tylu ofertach sprawdzono najlepsze kombinacje, a nie wszystkie możliwe (limit czasu obliczeń). Zawęź dane albo zwiększ „Maks. odchylenie”.</div>}
        <div className="card">
          <div className="sim-toolbar"><span className="small muted">{shown.length} {plural(shown.length, "wariant", "warianty", "wariantów")}, {view === "firm" ? "od największego zysku bez szacunków" : "od najbardziej zyskownego"} ({ranking?.estimated ? "szacunek: linie proste" : "po rzeczywistych trasach"}). Kliknij wiersz, aby zobaczyć trasę na mapie.</span>
            {pool.length > 0 && (
              <div className="seg" role="radiogroup" aria-label="Podgląd rankingu" title="Tylko podgląd: nie zmienia rankingu ani obliczeń. Pokazuje te same warianty sprawdzone na drogach w innej kolejności albo tylko te na cenach z ofert.">
                {RANK_VIEWS.map(([k, label]) => <button key={k} role="radio" aria-checked={view === k} className={view === k ? "on" : ""} onClick={() => setView(k)}>{label}</button>)}
              </div>
            )}
            <button className="btn-sm" onClick={() => downloadCsv(`warianty_${kind}.csv`, ["#", "Zlecenia", "Zleceniodawcy", "Zysk", "Zysk bez szacunków", "Zysk/dzień", "Przychód", "Koszty", "Km", "Km puste", "Dni", "LDM", "Waga t", "Harmonogram", "Przeprawy"],
              shown.map((v) => [v.rank, v.order_ids.join(" + "), v.clients.join(", "), Math.round(v.profit), Math.round(v.profit_firm ?? v.profit), Math.round(v.profit_per_day), Math.round(v.revenue), Math.round(v.cost), Math.round(v.km), Math.round(v.empty_km), v.days, v.ldm, v.weight_t, v.schedule, v.crossings]))}>
              <Download size={14} /> CSV</button></div>
          {view !== "all" && (
            <div className="small muted rank-view-note" role="note">
              Podgląd: {view === "firm" ? "kolejność wg zysku po odjęciu przychodu z cen szacunkowych" : "tylko warianty bez cen szacunkowych (przychód wyłącznie z ofert)"}
              {" "}- spośród {pool.length} {plural(pool.length, "wariantu", "wariantów", "wariantów")} sprawdzonych na drogach (liczbę zmienia ustawienie „Dokładność”). Ranking i obliczenia się nie zmieniają.
            </div>
          )}
          <div className="table-scroll">
            <table className="grid sim-grid ranking">
              <thead><tr><th>#</th><th>Zlecenia</th><th>Zleceniodawcy</th><th className="r profit-col">Zysk</th><th className="r">Zysk/dzień</th><th className="r">Przychód</th><th className="r">Koszty</th>
                <th className="r">Km</th><th className="r">Puste</th><th className="r">Dni</th><th className="r">LDM</th><th>Harmonogram</th></tr></thead>
              <tbody>
                {shown.length === 0 && <tr><td colSpan={12} className="empty">Brak wariantów w tym podglądzie - wszystkie sprawdzone warianty mają ceny szacunkowe albo są stratne.</td></tr>}
                {shown.map((v) => (
                  <tr key={v.key} className={v.key === sel?.key ? "sel" : ""} onClick={() => setSelKey(v.key)} tabIndex={0} aria-selected={v.key === sel?.key}
                      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelKey(v.key); } }}>
                    <td className="strong">{v.rank}</td><td className="strong">{v.order_ids.join(" + ")}</td><td>{v.clients.join(", ") || "—"}</td>
                    <td className={`r profit-col ${v.profit < 0 ? "neg" : v.profit > 0 ? "pos" : ""}`}>{fmtInt(v.profit)}
                      {v.profit_firm != null && <span className={`profit-sub ${v.profit_firm < 0 ? "neg" : ""}`} title="Zysk po odjęciu przychodu z cen szacunkowych (tylko ceny z ofert)">bez szac. {fmtInt(v.profit_firm)}</span>}</td>
                    <td className={`r ${v.profit_per_day < 0 ? "neg" : v.profit_per_day > 0 ? "pos" : ""}`}>{fmtInt(v.profit_per_day)}</td>
                    <td className={`r ${v.estimated_ids.length ? "est-cell" : ""}`}
                        title={v.estimated?.length ? `Ceny szacunkowe w przychodzie: ${v.estimated.map((e) => `${e.id} ~${fmtInt(e.price)} € (${e.rule})`).join("; ")}` : undefined}>
                      {v.estimated_ids.length ? "~" : ""}{fmtInt(v.revenue)}{v.estimated_ids.length > 0 && <span className="badge est">szac. {v.estimated_ids.length}/{v.order_ids.length}</span>}</td>
                    <td className="r">{fmtInt(v.cost)}</td><td className="r">{fmtInt(v.km)}</td><td className="r">{fmtInt(v.empty_km)}</td>
                    <td className="r">{fmtDec1(v.days)}</td><td className="r">{fmtDec1(v.ldm)}</td><td className={`small ${v.feasible ? "" : "neg"}`}>{v.schedule}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        {sel && aid && analysis && <Detail v={sel} aid={aid} kind={kind} orders={orders} onBan={() => onBan(sel.key)} onSend={() => onSend(sel)} onTranseu={onTranseu} />}
      </>
    );
  }

  return (
    <div className="sim-variants">
      {originBar}
      {banned.length > 0 && (
        <div className="alert info">Usunięte warianty: {banned.join("; ")}.{" "}
          <button className="link-btn" onClick={onRestore}><RotateCcw size={12} /> Przywróć wszystkie</button></div>
      )}
      {body}
    </div>
  );
}
