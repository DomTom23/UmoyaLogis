import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Loader2, SlidersHorizontal, Undo2 } from "lucide-react";
import { ApiError, simApi } from "../api";
import { plural } from "../format";
import { DataStage, type Upload } from "./DataStage";
import { HistoryPanel } from "./HistoryPanel";
import { OrdersStage } from "./OrdersStage";
import { SendDialog } from "./SendDialog";
import { SettingsPanel } from "./SettingsPanel";
import { TablesPanel } from "./TablesPanel";
import { TranseuDialog } from "./TranseuDialog";
import { FromCalculatorBanner } from "./FromCalculatorBanner";
import { PostalCheckPanel } from "./PostalCheckPanel";
import { VariantsStage } from "./VariantsStage";
import { dropSnaps, hashOf, readSnap, writeSnap } from "./snapshot";
import { useSimSettings } from "./useSimSettings";
import { useWorkspace } from "./useWorkspace";
import { type OrderStatus } from "./status";
import type { AnalyzeResult, Fx, ManualVariant, OwnedRow, ParseResult, PointRow, SearchResult, SimOrder, SimVariant, Via } from "./types";

type Stage = "dane" | "zlecenia" | "ltl" | "ftl";
type Notify = (level: "ok" | "warn" | "err", text: string) => void;

const NO_POINTS: PointRow[] = [];
const NO_OWNED: OwnedRow[] = [];
const NO_IDS: string[] = [];
const NO_MANUAL: ManualVariant[] = [];
const NO_VIAS: Record<string, Via[]> = {};
const setKey = (ids: string[]) => [...ids].sort().join("+");
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));
/** Pola zlecenia, które poprawka z tabeli zapisuje też w jednej bazie zleceń (reszta pól - okna, typ, opis - zostaje tylko w stanie roboczym). */
const DB_FIELDS = new Set(["client", "start_country", "start_postal", "start_city", "end_country", "end_postal", "end_city", "load_date", "unload_date", "ldm", "weight_t", "price_eur", "distance_km"]);
const newProgressId = () => `p${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;       // identyfikator postępu: nadaje go przeglądarka, serwer pod nim trzyma stan
const FIELD_LABEL: Record<string, string> = { client: "zleceniodawca", price_eur: "cena", ldm: "LDM", weight_t: "waga", distance_km: "dystans", load_date: "data załadunku", unload_date: "data rozładunku",
  start_country: "miejsce załadunku", start_postal: "miejsce załadunku", start_city: "miejsce załadunku", end_country: "miejsce rozładunku", end_postal: "miejsce rozładunku", end_city: "miejsce rozładunku",
  load_type: "typ", load_from: "okno załadunku", load_to: "okno załadunku", unload_from: "okno rozładunku", unload_to: "okno rozładunku", vehicles: "pojazdy", body: "nadwozie", extras: "dodatki", description: "opis" };
const FX_LABEL: Record<keyof Fx, string> = { pln: "PLN", gbp: "GBP", chf: "CHF" };

export function SimApp({ fmt, toast, onFormatChange, onCalculator }: {
  fmt: string; toast: Notify; onFormatChange: (name: string) => void; onCalculator: () => void;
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
  const [hideSettings, setHideSettings] = useState(() => { try { return localStorage.getItem("ltl_sim_settings") === "hidden"; } catch { return false; } });      // szeroki ekran: więcej miejsca na tabele
  const toggleSettings = (hide: boolean) => {
    setHideSettings(hide);
    try { localStorage.setItem("ltl_sim_settings", hide ? "hidden" : "shown"); } catch { /* brak dostępu do pamięci przeglądarki */ }
  };
  const [settingsOpen, setSettingsOpen] = useState(false);          // wąski ekran: ustawienia w rozwijanym panelu
  const online = settings?.import.opt_online ?? true;
  const base = ws?.base ?? [];
  const stage: Stage = chosen ?? (base.length ? "zlecenia" : "dane");
  const removed = ws?.removed ?? [];
  const banned = ws?.banned ?? [];
  const points = ws?.points ?? NO_POINTS;
  const owned = ws?.owned ?? NO_OWNED;
  const fixed = ws?.fixed ?? NO_IDS;
  const fixedApplied = ws?.fixedApplied ?? NO_IDS;
  const checked = ws?.checked ?? NO_IDS;
  const prefer = useMemo(() => [...new Set([...fixedApplied, ...checked])].sort(), [fixedApplied, checked]);          // zlecenia ze statusem: przy duplikacie zostają
  const preferKey = prefer.join(",");
  const manual = ws?.manual ?? NO_MANUAL;
  const vias = ws?.vias ?? NO_VIAS;
  const returnTo = ws?.returnTo ?? null;                                   // trasa powrotna: dokąd pojazd wraca po ostatnim rozładunku
  const [recompute, setRecompute] = useState(0);                          // „Ponów obliczenia”: nowy numer = ranking liczony od nowa (z przypiętymi i ręcznymi wariantami)
  const manualRef = useRef(manual);
  manualRef.current = manual;                                              // ręczne warianty biorą udział w rankingu przy jego liczeniu, ale nie wywołują go same

  const [progressId, setProgressId] = useState("");
  const [progressOn, setProgressOn] = useState(false);
  const progress = useQuery({ queryKey: ["sim-progress", progressId], queryFn: () => simApi.progress(progressId), enabled: !!progressId && progressOn, refetchInterval: 400, staleTime: 0, retry: 0, gcTime: 0 });
  // odcisk danych i ustawień, od których zależy kwalifikacja: pod nim pamiętamy w karcie migawkę wyniku (po odświeżeniu strony tabele są od razu)
  const analysisSig = useMemo(() => (base.length ? hashOf(JSON.stringify([effFmt, online, sim.serverSig, removed, base, preferKey])) : ""), [effFmt, online, sim.serverSig, removed, base, preferKey]);
  const freshAnalysis = useRef(false);                                    // „Ponów ustalanie położenia”: serwer ma policzyć od nowa, a nie oddać zapamiętany wynik
  // kwalifikacja zleceń: od nowa po zmianie danych, usunięciach albo ustawień wpływających na wyniki (te same dane = wynik z pamięci serwera, np. po F5)
  const analysis = useQuery({
    queryKey: ["sim-analyze", effFmt, work.dataRev, online, sim.serverSig, preferKey],
    queryFn: async () => {
      const id = newProgressId(); setProgressId(id);
      const fresh = freshAnalysis.current; freshAnalysis.current = false;
      const res = await simApi.analyze(effFmt, base, online, removed, id, fresh, prefer);
      if (analysisSig) writeSnap("a", effFmt, analysisSig, res);
      return res;
    },
    enabled: !!settings && !!ws && base.length > 0, staleTime: Infinity, retry: 0,
    placeholderData: (prev: AnalyzeResult | undefined) => prev ?? (analysisSig ? readSnap<AnalyzeResult>("a", effFmt, analysisSig) : undefined),
  });
  const aid = analysis.data?.analysis_id ?? null;
  const origin = useMemo(() => ({ country: String(settings?.import.origin_country ?? ""), postal: String(settings?.import.origin_postal ?? "") }), [settings?.import.origin_country, settings?.import.origin_postal]);
  const originSent = origin.postal.trim() && origin.country.length === 2 ? origin : null;
  const startAt = ws?.startManual && ws.startAt ? ws.startAt : null;
  const pointsKey = JSON.stringify(points);
  const ownedKey = JSON.stringify(owned);
  const searchKey = ["sim-search", aid, originSent?.country, originSent?.postal, startAt, banned.join(","), pointsKey, ownedKey, fixedApplied.join(","), recompute, returnTo?.country, returnTo?.postal];
  const endSent = returnTo?.postal.trim() && returnTo.country.length === 2 ? returnTo : null;
  const searchSigOf = (manualNow: ManualVariant[]) => (analysisSig ? hashOf(JSON.stringify([analysisSig, originSent, startAt, banned, points, owned, fixedApplied, endSent, manualNow])) : "");
  const search = useQuery({
    queryKey: searchKey,
    queryFn: async () => {
      const id = newProgressId(); setProgressId(id);
      const manualNow = manualRef.current, sig = searchSigOf(manualNow);
      const res = await simApi.search(effFmt, aid!, originSent, startAt, banned, points, owned, fixedApplied, manualNow, endSent, id);
      if (sig) writeSnap("s", effFmt, sig, res);
      return res;
    },
    enabled: !!aid && (stage === "ltl" || stage === "ftl") && !analysis.isPlaceholderData, staleTime: Infinity, retry: 0,
    // po odświeżeniu strony ranking jest od razu (migawka dla dokładnie tych samych danych), a serwer w tle potwierdza go z pamięci; po zmianie danych migawka nie pasuje
    placeholderData: () => { const sig = searchSigOf(manualRef.current); return sig ? readSnap<SearchResult>("s", effFmt, sig) : undefined; },
  });
  const busyCalc = analysis.isFetching || search.isFetching;
  useEffect(() => { setProgressOn(busyCalc); }, [busyCalc]);
  const pr = progress.data;
  const progressText = busyCalc && pr?.total ? `${pr.phase === "geo" ? "Kody pocztowe" : "Trasy po drogach"}: ${pr.done ?? 0}/${pr.total}` : "";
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
  // stały identyfikator zlecenia (uid): starsze wczytane oferty go nie mają - serwer nadaje go przy analizie, a my zapisujemy go w tabeli wczytanych ofert
  const newUids = analysis.data?.new_uids;
  useEffect(() => {
    if (!newUids || !Object.keys(newUids).length || analysis.isPlaceholderData) return;
    work.update((w) => ({ base: w.base.map((r) => (!r.uid && newUids[r.id] ? { ...r, uid: newUids[r.id] } : r)) }), false);
  }, [newUids]);                                                       // eslint-disable-line react-hooks/exhaustive-deps
  // oferty w walucie wczytane starszą wersją (bez zapamiętanej kwoty) serwer przeliczyć nie umie - tylko one wymagają ponownego wczytania
  const nLegacy = analysis.data?.summary.fx_legacy ?? 0;
  const fxNotice = fxChanged.length && base.length && nLegacy
    ? `Kurs walut zmieniony od wczytania ofert (${fxChanged.map((k) => `${FX_LABEL[k]}: ${(ws!.fx as Fx)[k]} → ${fxNow![k]}`).join(", ")}) - ${nLegacy} ofert w walucie wczytano starszą wersją, ich ceny są liczone starym kursem.` : "";

  const loadOrders = (orders: SimOrder[], extra: Partial<NonNullable<typeof ws>> = {}) => {
    work.update({ base: orders, removed: [], banned: [], fixed: [], fixedApplied: [], checked: [], manual: [], vias: {}, ...extra });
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
        work.update({ base: res.orders, removed: [], banned: [], fixed: [], fixedApplied: [], checked: [], manual: [], vias: {}, fx: res.fx.pln ? ({ pln: res.fx.pln, gbp: res.fx.gbp, chf: res.fx.chf } as Fx) : ws.fx });
        toast("ok", `Wczytano oferty od nowa z bieżącymi kursami walut (${res.orders.length}).`);
      } else toast("warn", "Nie rozpoznano żadnych zleceń w zapamiętanych źródłach.");
    } catch (e) { toast("err", msg(e)); } finally { setParsing(false); }
  };
  const clear = () => {
    work.update({ base: [], removed: [], banned: [], sources: [], reparsable: true, fx: null, points: [], owned: [], fixed: [], fixedApplied: [], checked: [], manual: [], vias: {} }); setReport(null);
    qc.removeQueries({ queryKey: ["sim-analyze"] }); qc.removeQueries({ queryKey: ["sim-search"] }); dropSnaps();
  };
  // jedna baza zleceń: poprawka wartości zlecenia trafia (po stałym identyfikatorze) także do historii ofert, zapisanych tabel i planów tras w Kalkulatorze;
  // własny stan roboczy i pulę Symulatora zmienia ta karta (poniżej) i kolejna analiza
  const writeThrough = (id: string, fields: Record<string, string | number | null>) => {
    const uid = base.find((r) => r.id === id)?.uid;
    const f = Object.fromEntries(Object.entries(fields).filter(([k]) => DB_FIELDS.has(k)));
    if (!uid || !Object.keys(f).length) return;
    simApi.editOrderDb(uid, f, "sim", effFmt).then((r) => {
      if (r.updated.plans > 0) toast("ok", `Poprawka zapisana też w ${r.updated.plans} ${plural(r.updated.plans, "zleceniu w trasie", "zleceniach w trasach", "zleceniach w trasach")} Kalkulatora.`);
    }).catch((e) => toast("warn", `Nie zapisano w bazie zleceń: ${msg(e)}`));
  };
  // Cofnij (przycisk i Ctrl+Z): poprawki wartości zleceń zapisują się teraz w jednej bazie, więc ostatnie z nich (do 10) można odwrócić - przywrócenie też idzie do bazy
  const undoStack = useRef<{ id: string; before: Record<string, string | number | null>; label: string }[]>([]);
  const [undoLabel, setUndoLabel] = useState("");
  const pushUndo = (id: string, patch: Record<string, string | number | null>) => {
    const o = base.find((r) => r.id === id);
    if (!o) return;
    const before = Object.fromEntries(Object.keys(patch).map((k) => [k, (o[k] ?? null) as string | number | null]));
    if (Object.keys(patch).every((k) => before[k] === patch[k])) return;
    const label = `${id}: ${[...new Set(Object.keys(patch).map((k) => FIELD_LABEL[k] ?? k))].join(", ")}`;
    undoStack.current = [...undoStack.current.slice(-9), { id, before, label }];
    setUndoLabel(label);
  };
  const applyEdit = (id: string, patch: Record<string, string | number | null>) => { work.update((w) => ({ base: w.base.map((r) => (r.id === id ? { ...r, ...patch } : r)) })); writeThrough(id, patch); };
  const edit = (id: string, field: string, value: number | string | null) => { pushUndo(id, { [field]: value }); applyEdit(id, { [field]: value }); };
  const editMany = (id: string, patch: Record<string, string | number | null>) => { pushUndo(id, patch); applyEdit(id, patch); };      // kilka pól naraz = jedno przeliczenie
  const undoLast = () => {
    const u = undoStack.current.pop();
    setUndoLabel(undoStack.current.at(-1)?.label ?? "");
    if (!u) return;
    if (!base.some((r) => r.id === u.id)) { toast("warn", `Zlecenia ${u.id} już nie ma w tabeli - nie ma czego cofnąć.`); return; }
    applyEdit(u.id, u.before);
    toast("ok", `Cofnięto zmianę zlecenia ${u.label}.`);
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z" && !(t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) && undoStack.current.length) {
        e.preventDefault(); undoLast();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });
  const deleteOrder = (id: string) => work.update((w) => ({ base: w.base.filter((r) => r.id !== id), removed: w.removed.filter((x) => x !== id), fixed: w.fixed.filter((x) => x !== id), fixedApplied: w.fixedApplied.filter((x) => x !== id), checked: (w.checked ?? []).filter((x) => x !== id) }));      // jak usunięcie wiersza w edytorze Streamlita
  const addOrder = (o: Partial<SimOrder>) => work.update((w) => {
    let n = 1;
    const taken = new Set(w.base.map((r) => r.id));
    while (taken.has(`M${n}`)) n += 1;
    const row = { id: `M${n}`, uid: `m${(crypto.randomUUID?.() ?? `${Date.now()}${Math.random()}`).replace(/[^a-z0-9]/gi, "").slice(0, 15)}`, source: "Ręcznie", status: "", defaults_used: "", load_type: "", client: "", ...o } as SimOrder;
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
  const retryGeo = () => { freshAnalysis.current = true; work.update({}); qc.invalidateQueries({ queryKey: ["sim-analyze"] }); };

  // --- warianty: usuwanie, przywracanie, przypinanie, ręczna zmiana składu, punkty pośrednie (stan roboczy zapisuje się na serwerze)
  const dropFrom = (w: { manual: ManualVariant[]; fixed: string[]; fixedApplied: string[]; checked?: string[]; vias: Record<string, Via[]> }, ids: string[], keys: string[]) => ({
    manual: w.manual.filter((m) => !keys.includes(setKey(m.ids)) && !m.ids.some((i) => ids.includes(i))),            // usunięty wariant albo zlecenie znika też z ręcznie zmienionych
    fixed: w.fixed.filter((i) => !ids.includes(i)), fixedApplied: w.fixedApplied.filter((i) => !ids.includes(i)), checked: (w.checked ?? []).filter((i) => !ids.includes(i)),
  });
  const banVariant = (key: string) => work.update((w) => ({ banned: [...new Set([...w.banned, key])], manual: dropFrom(w, [], [key]).manual }), false);
  const removeOrders = (ids: string[], banKey?: string) => work.update((w) => ({
    removed: [...new Set([...w.removed, ...ids])], banned: banKey ? [...new Set([...w.banned, banKey])] : w.banned, ...dropFrom(w, ids, banKey ? [banKey] : []) }));
  const restoreSome = (orderIds: string[], variantKeys: string[]) => work.update((w) => ({
    removed: w.removed.filter((i) => !orderIds.includes(i)), banned: w.banned.filter((k) => !variantKeys.includes(k)) }), orderIds.length > 0);
  const restoreAll = () => work.update({ removed: [], banned: [] });
  // status zlecenia z listy rozwijanej: działa od razu (Fix = obowiązkowe w rankingu bez „Ponów obliczenia”, Sprawdzone = pierwszeństwo przy duplikacie); jedno z dwóch naraz
  const setStatus = (ids: string[], st: OrderStatus) => work.update((w) => {
    const hit = new Set(ids), out = (list: string[]) => list.filter((i) => !hit.has(i));
    const fixedNext = st === "fix" ? [...new Set([...w.fixed, ...ids])] : out(w.fixed);
    return { fixed: fixedNext, fixedApplied: fixedNext, checked: st === "checked" ? [...new Set([...(w.checked ?? []), ...ids])] : out(w.checked ?? []) };
  }, false);
  const recomputeNow = () => { work.update((w) => ({ fixedApplied: w.fixed }), false); setRecompute((n) => n + 1); };
  const setVias = (key: string, list: Via[]) => work.update((w) => { const next = { ...w.vias }; if (list.length) next[key] = list; else delete next[key]; return { vias: next }; }, false);
  const editVariant = async (kind: "ltl" | "ftl", key: string, ids: string[]): Promise<{ error?: string; key?: string }> => {
    if (!aid) return { error: "Brak analizy." };
    try {
      const r = await simApi.editVariant(aid, kind, key, ids);
      if (r.error || !r.ranking || !r.key) return { error: r.error ?? "Nie udało się zmienić wariantu." };
      qc.setQueryData<SearchResult>(searchKey, (old) => (old ? { ...old, [kind]: r.ranking! } : old));              // wariant zmienia się w miejscu: ranking nie jest przestawiany
      const newKey = r.key, oldKey = key;
      work.update((w) => ({ manual: [...w.manual.filter((m) => m.kind !== kind || ![oldKey, newKey].includes(setKey(m.ids))), { kind, ids: r.ids ?? ids }],
                            vias: Object.fromEntries(Object.entries(w.vias).filter(([k]) => k !== `${kind}:${oldKey}`)) }), false);
      toast("ok", "Zapisano zmiany w wariancie. Ranking zostaje bez zmian - „Ponów obliczenia” przeliczy go z tym wariantem.");
      return { key: newKey };
    } catch (e) { return { error: msg(e) }; }
  };

  const reorderVariant = async (kind: "ltl" | "ftl", key: string, stops: { kind: string; order_id: string }[]): Promise<string> => {
    if (!aid) return "Brak analizy.";
    try {
      const r = await simApi.reorderVariant(aid, kind, key, stops);
      if (r.error || !r.ranking) return r.error ?? "Nie udało się zmienić kolejności.";
      qc.setQueryData<SearchResult>(searchKey, (old) => (old ? { ...old, [kind]: r.ranking! } : old));              // wariant zmienia się w miejscu, jego klucz zostaje
      work.update((w) => ({ manual: [...w.manual.filter((m) => m.kind !== kind || setKey(m.ids) !== key), { kind, ids: r.ids ?? [], stops: r.stops ?? stops }],
                            vias: Object.fromEntries(Object.entries(w.vias).filter(([k]) => k !== `${kind}:${key}`)) }), false);        // punkty pośrednie dotyczyły starych odcinków
      qc.invalidateQueries({ queryKey: ["sim-detail", aid, kind, key] });                                             // szczegóły (mapa, tabela, harmonogram) liczą się od nowa
      return "";
    } catch (e) { return msg(e); }
  };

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
          {hideSettings && <button className="btn sim-settings-show" onClick={() => toggleSettings(false)}><SlidersHorizontal size={16} /> Pokaż ustawienia</button>}
        </div>
      </div>
      {undoLabel && <button className="undo-bar" onClick={undoLast} title="Cofa ostatnią poprawkę wartości zlecenia (też w bazie zleceń). Skrót: Ctrl+Z poza polami tekstowymi."><Undo2 size={15} /> Cofnij zmianę {undoLabel}</button>}
      <div className={`sim-layout ${settingsOpen ? "settings-open" : ""} ${hideSettings ? "settings-hidden" : ""}`}>
        <SettingsPanel onHide={() => toggleSettings(true)} settings={settings} saving={sim.saving} error={sim.error} onChange={(c) => sim.change(c)} onRules={(r) => sim.change({}, r)}
                       onCreateFormat={createFormat} onDeleteFormat={deleteFormat} canDelete={effFmt !== "Domyślny"} />
        <div className="sim-main">
          {ws.fromCalculator && <FromCalculatorBanner info={ws.fromCalculator} nBase={base.length} onGo={go} onCalculator={onCalculator} onClose={() => work.update({ fromCalculator: null }, false)} />}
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
              <PostalCheckPanel online={online} />
              <TablesPanel busy={parsing} notify={toast} onLoad={(name, orders) => { loadOrders(orders, { sources: [], reparsable: false, fx: null }); toast("ok", `Wczytano tabelę „${name}” (${orders.length} zleceń).`); }} />
              <HistoryPanel notify={toast} refreshKey={work.dataRev} />
            </>
          )}
          {stage === "zlecenia" && <OrdersStage result={analysis.data} loading={analysis.isFetching} progress={progressText} removed={removed} source={source} fxNotice={fxNotice} tpl={Number(settings.values.s_tpl) || 1.75}
                                                 points={points} onPoints={(p: PointRow[]) => work.update({ points: p }, false)} maxLdm={Number(settings.values.s_maxldm) || 15.6} maxT={Number(settings.values.s_maxt) || 26}
                                                 onReparse={ws.reparsable && ws.sources.length ? reparse : null} onEdit={edit} onEditMany={editMany} onDelete={deleteOrder} onAdd={addOrder} onSaveTable={saveTable} onNext={() => go("ltl")}
                                                 onRemove={(id) => work.update((w) => ({ removed: [...new Set([...w.removed, id])] }))}
                                                 onRestore={() => work.update({ removed: [] })} onRetryGeo={retryGeo} onTranseu={(o) => setTranseuFor(o)} notify={toast}
                                                 fixed={fixed} checked={checked} onStatus={setStatus} />}
          {(stage === "ltl" || stage === "ftl") && (
            <VariantsStage kind={stage} ranking={search.data?.[stage]} meta={search.data} loading={search.isFetching || analysis.isFetching} progress={progressText} error={searchError}
                           analysis={analysis.data} aid={search.isPlaceholderData ? null : aid} banned={banned} removed={removed} origin={origin}
                           onOrigin={(o) => sim.change({ origin_country: o.country, origin_postal: o.postal })}
                           startManual={ws.startManual} startAt={ws.startAt} onStart={(manual, at) => work.update({ startManual: manual, startAt: at }, false)}
                           returnTo={returnTo} onReturn={(r) => work.update({ returnTo: r }, false)}
                           points={points} onPoints={(p: PointRow[]) => work.update({ points: p }, false)} owned={owned} onOwned={(o: OwnedRow[]) => work.update({ owned: o }, false)}
                           fixed={fixed} fixedApplied={fixedApplied} checked={checked} hasManual={manual.some((m) => m.kind === stage)} onStatus={setStatus} onRecompute={recomputeNow}
                           vias={vias} onVias={setVias} onBan={banVariant} onBanWithOrders={(k, ids) => removeOrders(ids, k)} onRemoveOrders={(ids) => removeOrders(ids)}
                           onRestore={restoreAll} onRestoreSome={restoreSome} onSend={setSendFor} onTranseu={(o) => setTranseuFor(o)} onEdit={editVariant} onReorder={reorderVariant} onEditOrder={edit} onEditMany={editMany} notify={toast}
                           tpl={Number(settings.values.s_tpl) || 1.75} />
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
