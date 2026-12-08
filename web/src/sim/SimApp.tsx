import { useCallback, useEffect, useMemo, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, SlidersHorizontal } from "lucide-react";
import { ApiError, simApi } from "../api";
import { DataStage, type Upload } from "./DataStage";
import { OrdersStage } from "./OrdersStage";
import { SendDialog } from "./SendDialog";
import { SettingsPanel } from "./SettingsPanel";
import { VariantsStage } from "./VariantsStage";
import { useSimSettings } from "./useSimSettings";
import type { ParseResult, SimOrder, SimVariant } from "./types";

type Stage = "dane" | "zlecenia" | "ltl" | "ftl";

/** Stan roboczy (wczytane oferty i usunięcia) przeżywa odświeżenie strony - w pamięci karty przeglądarki. */
function useSession<T>(key: string, init: T): [T, (v: T | ((p: T) => T)) => void] {
  const [v, setV] = useState<T>(() => {
    try { const s = sessionStorage.getItem(key); return s === null ? init : (JSON.parse(s) as T); } catch { return init; }
  });
  const set = useCallback((n: T | ((p: T) => T)) => setV((p) => {
    const next = typeof n === "function" ? (n as (p: T) => T)(p) : n;
    try { sessionStorage.setItem(key, JSON.stringify(next)); } catch { /* pamięć karty pełna albo niedostępna */ }
    return next;
  }), [key]);
  return [v, set];
}

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function SimApp({ fmt, toast, onFormatChange, streamlitUrl }: {
  fmt: string; toast: (level: "ok" | "warn" | "err", text: string) => void; onFormatChange: (name: string) => void;
  streamlitUrl: string;
}) {
  const qc = useQueryClient();
  const sim = useSimSettings(fmt, true);
  const settings = sim.settings;
  const effFmt = settings?.format ?? fmt;
  const [stage, setStage] = useState<Stage>("dane");
  const [base, setBase] = useSession<SimOrder[]>("ltl_sim_base", []);
  const [removed, setRemoved] = useSession<string[]>("ltl_sim_removed", []);
  const [banned, setBanned] = useSession<string[]>("ltl_sim_banned", []);
  const [baseRev, setBaseRev] = useState(0);
  const [report, setReport] = useState<ParseResult | null>(null);
  const [parsing, setParsing] = useState(false);
  const [sendFor, setSendFor] = useState<SimVariant | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);          // wąski ekran: ustawienia w rozwijanym panelu
  const online = settings?.import.opt_online ?? true;

  // kwalifikacja zleceń: od nowa po zmianie danych, usunięć albo ustawień wpływających na wyniki
  const analysis = useQuery({
    queryKey: ["sim-analyze", effFmt, baseRev, removed.join(","), online, sim.serverSig],
    queryFn: () => simApi.analyze(effFmt, base, online, removed),
    enabled: !!settings && base.length > 0, staleTime: Infinity, placeholderData: keepPreviousData, retry: 0,
  });
  const aid = analysis.data?.analysis_id ?? null;
  const origin = useMemo(() => ({ country: String(settings?.import.origin_country ?? ""), postal: String(settings?.import.origin_postal ?? "") }), [settings?.import.origin_country, settings?.import.origin_postal]);
  const originSent = origin.postal.trim() && origin.country.length === 2 ? origin : null;
  const search = useQuery({
    queryKey: ["sim-search", aid, originSent?.country, originSent?.postal, banned.join(",")],
    queryFn: () => simApi.search(effFmt, aid!, originSent, null, banned),
    enabled: !!aid && (stage === "ltl" || stage === "ftl") && !analysis.isPlaceholderData, staleTime: Infinity, retry: 0,
  });
  // analiza wygasła na serwerze (restart): przeliczamy od nowa
  useEffect(() => {
    if (search.error instanceof ApiError && search.error.status === 410) qc.invalidateQueries({ queryKey: ["sim-analyze"] });
  }, [search.error, qc]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && settingsOpen && !sendFor) setSettingsOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [settingsOpen, sendFor]);

  const submit = async (text: string, files: Upload[], append: boolean) => {
    setParsing(true);
    try {
      const res = await simApi.parse({ format: effFmt, text, files, drop_no_price: settings?.import.opt_drop ?? false,
        keep_history: settings?.import.opt_history ?? true, current: append ? base : undefined });
      setReport(res);
      if (res.orders.length) {
        setBase(res.orders); if (!append) { setRemoved([]); setBanned([]); }
        setBaseRev((r) => r + 1); setStage("zlecenia");
      }
    } catch (e) { toast("err", msg(e)); } finally { setParsing(false); }
  };
  const clear = () => { setBase([]); setRemoved([]); setBanned([]); setReport(null); qc.removeQueries({ queryKey: ["sim-analyze"] }); qc.removeQueries({ queryKey: ["sim-search"] }); };
  const edit = (id: string, field: string, value: number | null) => { setBase((rows) => rows.map((r) => (r.id === id ? { ...r, [field]: value } : r))); setBaseRev((r) => r + 1); };
  const createFormat = async (name: string) => {
    try { const s = await simApi.createFormat(name, effFmt); qc.invalidateQueries({ queryKey: ["config"] }); onFormatChange(s.format); toast("ok", `Utworzono format „${s.format}”.`); }
    catch (e) { toast("err", msg(e)); }
  };
  const deleteFormat = async () => {
    if (!confirm(`Usunąć format „${effFmt}”?`)) return;
    try { await simApi.deleteFormat(effFmt); qc.invalidateQueries({ queryKey: ["config"] }); onFormatChange("Domyślny"); toast("ok", "Usunięto format."); }
    catch (e) { toast("err", msg(e)); }
  };

  const sum = analysis.data?.summary;
  const tabs: [Stage, string][] = [["dane", "1 · Dane"], ["zlecenia", `2 · Zlecenia${sum ? ` (${sum.used}/${sum.total})` : ""}`],
    ["ltl", `3 · Warianty${search.data ? ` (${search.data.ltl.variants.length})` : ""}`], ["ftl", `4 · Warianty FTL${search.data?.n_ftl ? ` (${search.data.ftl.variants.length})` : ""}`]];
  const source = [...new Set(base.map((o) => o.source))].join(", ");
  const searchError = search.isError && !(search.error instanceof ApiError && search.error.status === 410) ? msg(search.error) : "";

  if (!settings) return <main className="page"><div className="empty">{sim.loading ? "Ładowanie ustawień…" : "Nie udało się wczytać ustawień."}</div></main>;
  return (
    <main className="page sim">
      <div className="page-head">
        <div><h1>Symulator</h1><p>Wklej oferty z giełdy, a aplikacja znajdzie najbardziej opłacalne doładunki: naczepa 13,6 LDM / 24 t, terminy i trasy po drogach.</p></div>
        <div className="head-actions">
          <button className="btn sim-settings-toggle" onClick={() => setSettingsOpen(!settingsOpen)} aria-expanded={settingsOpen}><SlidersHorizontal size={16} /> Ustawienia</button>
          <a className="btn" href={streamlitUrl} title="Dotychczasowy Symulator (Streamlit): ma jeszcze punkty dodatkowe, własne ładunki i daty wyjazdu."><ExternalLink size={16} /> Pełny Symulator (Streamlit)</a>
        </div>
      </div>
      <div className={`sim-layout ${settingsOpen ? "settings-open" : ""}`}>
        <SettingsPanel settings={settings} saving={sim.saving} error={sim.error} onChange={(c) => sim.change(c)} onRules={(r) => sim.change({}, r)}
                       onCreateFormat={createFormat} onDeleteFormat={deleteFormat} canDelete={effFmt !== "Domyślny"} />
        <div className="sim-main">
          <nav className="tabs" role="tablist" aria-label="Etapy">
            {tabs.map(([k, label]) => <button key={k} role="tab" aria-selected={stage === k} className={stage === k ? "on" : ""} onClick={() => setStage(k)}>{label}</button>)}
          </nav>
          {analysis.isError && <div className="alert warn">Nie udało się przeliczyć zleceń: {msg(analysis.error)}</div>}
          {stage === "dane" && <DataStage settings={settings} busy={parsing} hasData={base.length > 0} report={report} onChangeImport={(c) => sim.change(c)}
                                           onSubmit={submit} onExample={async () => (await simApi.example()).text} onClear={clear} />}
          {stage === "zlecenia" && <OrdersStage result={analysis.data} loading={analysis.isFetching} removed={removed} source={source} onEdit={edit}
                                                 onRemove={(id) => setRemoved((r) => [...new Set([...r, id])])} onRestore={() => setRemoved([])} />}
          {(stage === "ltl" || stage === "ftl") && (
            <VariantsStage kind={stage} ranking={search.data?.[stage]} meta={search.data} loading={search.isFetching || analysis.isFetching} error={searchError}
                           analysis={analysis.data} aid={aid} banned={banned} origin={origin}
                           onOrigin={(o) => sim.change({ origin_country: o.country, origin_postal: o.postal })}
                           onBan={(k) => setBanned((b) => [...new Set([...b, k])])} onRestore={() => setBanned([])} onSend={setSendFor} />
          )}
        </div>
      </div>
      {sendFor && <SendDialog variant={sendFor} fmt={effFmt} onClose={() => setSendFor(null)}
                              onDone={(m) => { setSendFor(null); toast("ok", m); qc.invalidateQueries({ queryKey: ["vehicles"] }); }} />}
      {!sendFor && base.length > 0 && stage !== "dane" && sum && sum.used === 0 && (
        <div className="small muted sim-pad">Żadne zlecenie nie wchodzi do wyszukiwania - sprawdź powody w zakładce „Zlecenia”.</div>
      )}
    </main>
  );
}
