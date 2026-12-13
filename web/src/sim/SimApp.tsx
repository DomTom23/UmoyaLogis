import { useCallback, useEffect, useMemo, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink, Loader2, SlidersHorizontal } from "lucide-react";
import { ApiError, simApi } from "../api";
import { DataStage, type Upload } from "./DataStage";
import { HistoryPanel } from "./HistoryPanel";
import { OrdersStage } from "./OrdersStage";
import { SendDialog } from "./SendDialog";
import { SettingsPanel } from "./SettingsPanel";
import { TablesPanel } from "./TablesPanel";
import { TranseuDialog } from "./TranseuDialog";
import { VariantsStage } from "./VariantsStage";
import { useSimSettings } from "./useSimSettings";
import { useWorkspace } from "./useWorkspace";
import type { Fx, ParseResult, PointRow, SimOrder, SimVariant } from "./types";

type Stage = "dane" | "zlecenia" | "ltl" | "ftl";
type Notify = (level: "ok" | "warn" | "err", text: string) => void;

const NO_POINTS: PointRow[] = [];
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const FX_LABEL: Record<keyof Fx, string> = { pln: "PLN", gbp: "GBP", chf: "CHF" };

export function SimApp({ fmt, toast, onFormatChange, streamlitUrl }: {
  fmt: string; toast: Notify; onFormatChange: (name: string) => void; streamlitUrl: string;
}) {
  const qc = useQueryClient();
  const sim = useSimSettings(fmt, true);
  const settings = sim.settings;
  const effFmt = settings?.format ?? fmt;
  const work = useWorkspace(fmt, true);
  const ws = work.ws;
  // zakładka: zapamiętana w karcie; w nowej karcie z wczytanymi już ofertami zaczynamy od zleceń
  const [chosen, setChosen] = useState<Stage | null>(() => { try { return sessionStorage.getItem("ltl_sim_stage") as Stage | null; } catch { return null; } });
  const go = useCallback((s: Stage) => { setChosen(s); try { sessionStorage.setItem("ltl_sim_stage", s); } catch { /* brak dostępu do pamięci karty */ } }, []);
  const [report, setReport] = useState<ParseResult | null>(null);
  const [parsing, setParsing] = useState(false);
  const [sendFor, setSendFor] = useState<SimVariant | null>(null);
  const [transeuFor, setTranseuFor] = useState<SimOrder[] | null>(null);          // zlecenia do ponownego znalezienia na Trans.eu
  const [settingsOpen, setSettingsOpen] = useState(false);          // wąski ekran: ustawienia w rozwijanym panelu
  const online = settings?.import.opt_online ?? true;
  const base = ws?.base ?? [];
  const stage: Stage = chosen ?? (base.length ? "zlecenia" : "dane");
  const removed = ws?.removed ?? [];
  const banned = ws?.banned ?? [];
  const points = ws?.points ?? NO_POINTS;

  // kwalifikacja zleceń: od nowa po zmianie danych, usunięciach albo ustawień wpływających na wyniki
  const analysis = useQuery({
    queryKey: ["sim-analyze", effFmt, work.dataRev, online, sim.serverSig],
    queryFn: () => simApi.analyze(effFmt, base, online, removed),
    enabled: !!settings && !!ws && base.length > 0, staleTime: Infinity, placeholderData: keepPreviousData, retry: 0,
  });
  const aid = analysis.data?.analysis_id ?? null;
  const origin = useMemo(() => ({ country: String(settings?.import.origin_country ?? ""), postal: String(settings?.import.origin_postal ?? "") }), [settings?.import.origin_country, settings?.import.origin_postal]);
  const originSent = origin.postal.trim() && origin.country.length === 2 ? origin : null;
  const startAt = ws?.startManual && ws.startAt ? ws.startAt : null;
  const pointsKey = JSON.stringify(points);
  const search = useQuery({
    queryKey: ["sim-search", aid, originSent?.country, originSent?.postal, startAt, banned.join(","), pointsKey],
    queryFn: () => simApi.search(effFmt, aid!, originSent, startAt, banned, points),
    enabled: !!aid && (stage === "ltl" || stage === "ftl") && !analysis.isPlaceholderData, staleTime: Infinity, retry: 0,
  });
  // sesja wygasła (401): wróć do ekranu logowania zamiast pokazywać błąd w widoku
  useEffect(() => {
    const e = [analysis.error, search.error].find((x) => x instanceof ApiError && x.status === 401);
    if (e) qc.invalidateQueries({ queryKey: ["session"] });
  }, [analysis.error, search.error, qc]);
  // analiza wygasła na serwerze (restart): przeliczamy od nowa
  useEffect(() => {
    if (search.error instanceof ApiError && search.error.status === 410) qc.invalidateQueries({ queryKey: ["sim-analyze"] });
  }, [search.error, qc]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && settingsOpen && !sendFor && !transeuFor) setSettingsOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [settingsOpen, sendFor, transeuFor]);

  const fxNow = useMemo<Fx | null>(() => settings ? ({ pln: Number(settings.values.s_pln), gbp: Number(settings.values.s_gbp), chf: Number(settings.values.s_chf) }) : null, [settings]);
  const fxChanged = ws?.fx && fxNow ? (Object.keys(FX_LABEL) as (keyof Fx)[]).filter((k) => Math.abs((ws.fx as Fx)[k] - fxNow[k]) > 1e-9) : [];
  // serwer przelicza ceny w PLN/GBP/CHF po bieżących kursach (poza poprawionymi ręcznie): zapamiętujemy wynik w tabeli wczytanych ofert,
  // żeby kolejne analizy, zapisane tabele i inne karty miały już te ceny (bez ponownej analizy: ceny w wynikach są te same)
  const repriced = analysis.data?.repriced;
  useEffect(() => {
    if (!repriced?.length || analysis.isPlaceholderData || !fxNow) return;
    const fix = new Map(repriced.map((r) => [r.id, r]));
    work.update((w) => ({ base: w.base.map((r) => { const f = fix.get(r.id); return f ? { ...r, price_eur: f.price_eur, price_auto: f.price_auto, status: f.status, defaults_used: f.defaults_used } : r; }), fx: fxNow }), false);
    toast("ok", `Kurs walut zmieniony: przeliczono ceny ${repriced.length} ofert w PLN/GBP/CHF. Ceny poprawione ręcznie zostały bez zmian.`);
  }, [repriced]);                                                    // eslint-disable-line react-hooks/exhaustive-deps
  // oferty w walucie wczytane starszą wersją (bez zapamiętanej kwoty) serwer przeliczyć nie umie - tylko one wymagają ponownego wczytania
  const nLegacy = analysis.data?.summary.fx_legacy ?? 0;
  const fxNotice = fxChanged.length && base.length && nLegacy
    ? `Kurs walut zmieniony od wczytania ofert (${fxChanged.map((k) => `${FX_LABEL[k]}: ${(ws!.fx as Fx)[k]} → ${fxNow![k]}`).join(", ")}) - ${nLegacy} ofert w walucie wczytano starszą wersją, ich ceny są liczone starym kursem.` : "";

  const loadOrders = (orders: SimOrder[], extra: Partial<NonNullable<typeof ws>> = {}) => {
    work.update({ base: orders, removed: [], banned: [], ...extra });
    go("zlecenia");
  };
  const submit = async (text: string, files: Upload[], append: boolean): Promise<boolean> => {
    setParsing(true);
    try {
      await sim.flushNow();                                           // ustawienia (np. kurs walut) muszą być już na serwerze
      const res = await simApi.parse({ format: effFmt, text, files, drop_no_price: settings?.import.opt_drop ?? false,
        keep_history: settings?.import.opt_history ?? true, current: append ? base : undefined });
      setReport(res);
      if (res.orders.length) {
        const fx = res.fx.pln ? ({ pln: res.fx.pln, gbp: res.fx.gbp, chf: res.fx.chf } as Fx) : null;
        if (append && ws) {
          work.update({ base: res.orders, sources: [...ws.sources, ...res.sources], reparsable: ws.reparsable && res.reparsable, fx: ws.fx ?? fx });
          go("zlecenia");
        } else loadOrders(res.orders, { sources: res.sources, reparsable: res.reparsable, fx });
        return true;
      }
    } catch (e) { toast("err", msg(e)); } finally { setParsing(false); }
    return false;                                                  // nic nie wczytano: tekst i pliki zostają w polach
  };
  const reparse = async () => {
    if (!ws) return;
    setParsing(true);
    try {
      await sim.flushNow();
      const res = await simApi.parse({ format: effFmt, text: "", files: [], sources: ws.sources, drop_no_price: settings?.import.opt_drop ?? false, keep_history: false });
      if (res.orders.length) {
        work.update({ base: res.orders, removed: [], banned: [], fx: res.fx.pln ? ({ pln: res.fx.pln, gbp: res.fx.gbp, chf: res.fx.chf } as Fx) : ws.fx });
        toast("ok", `Wczytano oferty od nowa z bieżącymi kursami walut (${res.orders.length}).`);
      } else toast("warn", "Nie rozpoznano żadnych zleceń w zapamiętanych źródłach.");
    } catch (e) { toast("err", msg(e)); } finally { setParsing(false); }
  };
  const clear = () => {
    work.update({ base: [], removed: [], banned: [], sources: [], reparsable: true, fx: null }); setReport(null);
    qc.removeQueries({ queryKey: ["sim-analyze"] }); qc.removeQueries({ queryKey: ["sim-search"] });
  };
  const edit = (id: string, field: string, value: number | string | null) => work.update((w) => ({ base: w.base.map((r) => (r.id === id ? { ...r, [field]: value } : r)) }));
  const editMany = (id: string, patch: Record<string, string | number | null>) => work.update((w) => ({ base: w.base.map((r) => (r.id === id ? { ...r, ...patch } : r)) }));      // kilka pól naraz = jedno przeliczenie
  const addOrder = (o: Partial<SimOrder>) => work.update((w) => {
    let n = 1;
    const taken = new Set(w.base.map((r) => r.id));
    while (taken.has(`M${n}`)) n += 1;
    const row = { id: `M${n}`, source: "Ręcznie", status: "", defaults_used: "", load_type: "", client: "", ...o } as SimOrder;
    return { base: [...w.base, row], reparsable: w.reparsable };
  });
  const saveTable = async (name: string, overwrite: boolean) => {
    try {
      const r = await simApi.saveTable(name, base, overwrite);
      qc.setQueryData(["sim-tables"], { tables: r.tables });
      toast("ok", `Zapisano tabelę „${r.name}” (${base.length} zleceń).`);
    } catch (e) { toast("warn", msg(e)); throw e; }
  };
  const createFormat = async (name: string) => {
    try { const s = await simApi.createFormat(name, effFmt); qc.invalidateQueries({ queryKey: ["config"] }); onFormatChange(s.format); toast("ok", `Utworzono format „${s.format}”.`); }
    catch (e) { toast("err", msg(e)); }
  };
  const deleteFormat = async () => {
    if (!confirm(`Usunąć format „${effFmt}”?`)) return;
    try { await simApi.deleteFormat(effFmt); qc.invalidateQueries({ queryKey: ["config"] }); onFormatChange("Domyślny"); toast("ok", "Usunięto format."); }
    catch (e) { toast("err", msg(e)); }
  };
  const retryGeo = () => { work.update({}); qc.invalidateQueries({ queryKey: ["sim-analyze"] }); };

  const sum = analysis.data?.summary;
  const tabs: [Stage, string][] = [["dane", "1 · Dane"], ["zlecenia", `2 · Zlecenia${sum ? ` (${sum.used}/${sum.total})` : ""}`],
    ["ltl", `3 · Warianty${search.data ? ` (${search.data.ltl.variants.length})` : ""}`], ["ftl", `4 · Warianty FTL${search.data?.n_ftl ? ` (${search.data.ftl.variants.length})` : ""}`]];
  const source = [...new Set(base.map((o) => o.source))].join(", ");
  const searchError = search.isError && !(search.error instanceof ApiError && search.error.status === 410) ? msg(search.error) : "";

  if (!settings || !ws) return <main className="page"><div className="empty">{sim.loading || work.loading ? "Ładowanie…" : "Nie udało się wczytać ustawień."}</div></main>;
  return (
    <main className="page sim">
      <div className="page-head">
        <div><h1>Symulator</h1><p>Wklej oferty z giełdy, a aplikacja znajdzie najbardziej opłacalne doładunki: zestaw do {String(settings.values.s_maxldm ?? 15.6).replace(".", ",")} LDM / {String(settings.values.s_maxt ?? 26).replace(".", ",")} t, terminy i trasy po drogach.</p></div>
        <div className="head-actions">
          <button className="btn sim-settings-toggle" onClick={() => setSettingsOpen(!settingsOpen)} aria-expanded={settingsOpen}><SlidersHorizontal size={16} /> Ustawienia</button>
          <a className="btn" href={streamlitUrl} title="Dotychczasowy Symulator (Streamlit)."><ExternalLink size={16} /> Pełny Symulator (Streamlit)</a>
        </div>
      </div>
      <div className={`sim-layout ${settingsOpen ? "settings-open" : ""}`}>
        <SettingsPanel settings={settings} saving={sim.saving} error={sim.error} onChange={(c) => sim.change(c)} onRules={(r) => sim.change({}, r)}
                       onCreateFormat={createFormat} onDeleteFormat={deleteFormat} canDelete={effFmt !== "Domyślny"} />
        <div className="sim-main">
          <div className="sim-tabbar">
            <nav className="tabs" role="tablist" aria-label="Etapy">
              {tabs.map(([k, label]) => <button key={k} role="tab" aria-selected={stage === k} className={stage === k ? "on" : ""} onClick={() => go(k)}>{label}</button>)}
            </nav>
            <span className="small muted ws-status" role="status" title="Wczytane oferty i poprawki zapisują się na serwerze: zobaczysz je po odświeżeniu, w nowej karcie i na innym urządzeniu.">
              {work.saveError ? <span className="neg">Nie zapisano: {work.saveError}</span> : work.saving ? <><Loader2 size={13} className="spin" /> Zapisywanie…</> : base.length ? <><Check size={13} /> Zapisane na serwerze</> : null}
            </span>
          </div>
          <div role="tabpanel" aria-label={tabs.find(([k]) => k === stage)?.[1]} className="sim-panel">
          {analysis.isError && <div className="alert warn">Nie udało się przeliczyć zleceń: {msg(analysis.error)}</div>}
          {stage === "dane" && (
            <>
              <DataStage settings={settings} busy={parsing} hasData={base.length > 0} report={report} onChangeImport={(c) => sim.change(c)}
                         onSubmit={submit} onExample={async () => (await simApi.example()).text} onClear={clear} />
              <TablesPanel busy={parsing} notify={toast} onLoad={(name, orders) => { loadOrders(orders, { sources: [], reparsable: false, fx: null }); toast("ok", `Wczytano tabelę „${name}” (${orders.length} zleceń).`); }} />
              <HistoryPanel notify={toast} refreshKey={work.dataRev} />
            </>
          )}
          {stage === "zlecenia" && <OrdersStage result={analysis.data} loading={analysis.isFetching} removed={removed} source={source} fxNotice={fxNotice} tpl={Number(settings.values.s_tpl) || 1.75}
                                                 onReparse={ws.reparsable && ws.sources.length ? reparse : null} onEdit={edit} onEditMany={editMany} onAdd={addOrder} onSaveTable={saveTable}
                                                 onRemove={(id) => work.update((w) => ({ removed: [...new Set([...w.removed, id])] }))}
                                                 onRestore={() => work.update({ removed: [] })} onRetryGeo={retryGeo} onTranseu={(o) => setTranseuFor(o)} notify={toast} />}
          {(stage === "ltl" || stage === "ftl") && (
            <VariantsStage kind={stage} ranking={search.data?.[stage]} meta={search.data} loading={search.isFetching || analysis.isFetching} error={searchError}
                           analysis={analysis.data} aid={aid} banned={banned} origin={origin}
                           onOrigin={(o) => sim.change({ origin_country: o.country, origin_postal: o.postal })}
                           startManual={ws.startManual} startAt={ws.startAt} onStart={(manual, at) => work.update({ startManual: manual, startAt: at }, false)}
                           points={points} onPoints={(p: PointRow[]) => work.update({ points: p }, false)}
                           onBan={(k) => work.update((w) => ({ banned: [...new Set([...w.banned, k])] }), false)} onRestore={() => work.update({ banned: [] }, false)} onSend={setSendFor} onTranseu={(o) => setTranseuFor(o)} />
          )}
          </div>
        </div>
      </div>
      {transeuFor && <TranseuDialog orders={transeuFor} template={String(settings.values.s_transeu_url ?? "")} onClose={() => setTranseuFor(null)} notify={toast} />}
      {sendFor && <SendDialog variant={sendFor} fmt={effFmt} startAt={startAt} onClose={() => setSendFor(null)}
                              onDone={(m) => { setSendFor(null); toast("ok", m); qc.invalidateQueries({ queryKey: ["vehicles"] }); }} />}
    </main>
  );
}
