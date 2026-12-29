import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useIsFetching, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, CalendarDays, Calculator, HelpCircle, Inbox, KeyRound, LayoutDashboard, List, LogOut, Map as MapIcon, Plus, Search, SlidersHorizontal, Truck, User, Users } from "lucide-react";
import { ApiError, api, setApiUser } from "./api";
import { AccountsDialog, PasswordDialog } from "./AccountsDialog";
import { AddDialog } from "./AddDialog";
import { SuggestDialog } from "./SuggestDialog";
import { CostsDialog } from "./CostsDialog";
import { DriversDialog } from "./DriversDialog";
import { ToSimDialog } from "./ToSimDialog";
import { AuthScreen, nextUrl } from "./AuthScreen";
import { CalendarTab } from "./CalendarTab";
import { OffersTab } from "./OffersTab";
import { Ctx } from "./ctx";
import { RouteDrawer } from "./Drawer";
import { Dashboard } from "./Dashboard";
import { ShortcutsDialog } from "./ShortcutsDialog";
import type { DragPayload } from "./dnd";
import { RoutesTable, type RowAction } from "./RoutesTable";
import { StatusDialog } from "./StatusDialog";
import { VehiclesDialog } from "./VehiclesDialog";
import { buildRows, type TRow } from "./rows";
import { initials } from "./format";
import type { LdmRecalc, PaidSection, RouteSheet, Scope, Suggestion } from "./types";
import { ArchiveTab } from "./ArchiveTab";

// ciężkie widoki z mapą (Leaflet) i wykresami ładują się dopiero przy pierwszym użyciu - lista tras startuje szybciej
const MapTab = lazy(() => import("./MapTab").then((m) => ({ default: m.MapTab })));
const RouteEditor = lazy(() => import("./RouteEditor").then((m) => ({ default: m.RouteEditor })));
const CompareDialog = lazy(() => import("./CompareDialog").then((m) => ({ default: m.CompareDialog })));
const SimApp = lazy(() => import("./sim/SimApp").then((m) => ({ default: m.SimApp })));
import { ErrorBoundary } from "./sim/ErrorBoundary";
const Loading = () => <div className="empty">Ładowanie widoku…</div>;

function usePersisted<T>(key: string, init: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(() => {
    try { const s = localStorage.getItem(key); return s === null ? init : (JSON.parse(s) as T); } catch { return init; }
  });
  return [v, (n: T) => { setV(n); try { localStorage.setItem(key, JSON.stringify(n)); } catch { /* brak dostępu do pamięci przeglądarki */ } }];
}

interface ToastAction { label: string; fn: () => void }
interface Toast { id: number; level: "ok" | "warn" | "err"; text: string; action?: ToastAction }
/** Odwrócenie zmiany („Cofnij”): opis do komunikatu i wywołanie przywracające poprzedni stan. */
interface UndoItem { label: string; run: () => Promise<unknown> }
type Tab = "pulpit" | "lista" | "zlecenia" | "kalendarz" | "mapa" | "archiwum";

/** „Odświeżanie…” przy pobieraniu tras. Osobny komponent: gdyby ``App`` czytał ``fleet.isFetching``, każde odpytanie (co 8 s) przerysowywałoby
 *  całą tabelę dwa razy (start i koniec pobierania) - bez żadnej zmiany danych. */
function FleetFetching() {
  const n = useIsFetching({ queryKey: ["fleet"] });
  return n > 0 ? <span className="small muted">Odświeżanie…</span> : null;
}

export default function App() {
  const qc = useQueryClient();
  const urlUser = new URLSearchParams(location.search).get("u") ?? "";
  const [user, setUser] = usePersisted<string>("ltl_user", urlUser);
  const [scope, setScope] = usePersisted<Scope>("ltl_scope", "group");
  const [fmt, setFmt] = usePersisted<string>("ltl_fmt", "");
  const [vehicleId, setVehicleId] = usePersisted<number | null>("ltl_vehicle", null);
  const [startDashboard, setStartDashboard] = usePersisted<boolean>("ltl_start_dashboard", true);       // ekran startowy: pulpit albo od razu lista tras
  const [tab, setTab] = useState<Tab>(startDashboard ? "pulpit" : "lista");
  const [drawerRoute, setDrawerRoute] = useState<number | null>(null);
  const [mapRoute, setMapRoute] = useState<number | null>(null);                  // trasa pokazana na mapie: ostatnio otwarta w tabeli albo wybrana na samej mapie
  useEffect(() => { if (drawerRoute !== null) setMapRoute(drawerRoute); }, [drawerRoute]);
  const [drawerVariant, setDrawerVariant] = useState<number | null>(null);          // wariant pokazany w szufladzie (null = wybrany wariant trasy)
  const [statusFor, setStatusFor] = useState<{ mode: "start" | "finish"; routeId: number } | null>(null);   // okno rozpoczęcia / zakończenia trasy
  const [addFor, setAddFor] = useState<number | "new" | null>(null);
  const [pasteText, setPasteText] = useState<string | undefined>(undefined);        // oferta wklejona poza oknem: „Dodaj zlecenie” otwiera się z nią od razu
  const [compareRoute, setCompareRoute] = useState<number | null>(null);
  const [editRoute, setEditRoute] = useState<number | null>(null);
  const [suggestFor, setSuggestFor] = useState<number | null>(null);             // „Znajdź doładunek do tej trasy”
  const [costsOpen, setCostsOpen] = useState(false);                              // okno „Koszty i czas”
  const [driversOpen, setDriversOpen] = useState(false);                          // okno „Kierowcy”
  const [toSim, setToSim] = useState<{ variantId: number; code: string; label: string } | null>(null);          // okno „Pracuj dalej w Symulatorze”
  const [vehiclesOpen, setVehiclesOpen] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [accountsOpen, setAccountsOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [userMenu, setUserMenu] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const routesRef = useRef<RouteSheet[]>([]);                       // aktualna lista tras dla funkcji wywoływanych z zamkniętych kontekstów (cofanie, przeciąganie)
  // dwa moduły w jednej aplikacji: Kalkulator (trasy, adres /) i Symulator (wyszukiwanie doładunków, adres /symulator)
  const [mode, setMode] = useState<"calc" | "sim">(location.pathname.startsWith("/symulator") ? "sim" : "calc");
  const goMode = useCallback((m: "calc" | "sim") => { history.pushState({}, "", m === "sim" ? "/symulator" : "/"); setMode(m); }, []);
  useEffect(() => {
    const onPop = () => setMode(location.pathname.startsWith("/symulator") ? "sim" : "calc");
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const toast = useCallback((level: Toast["level"], text: string, action?: ToastAction) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, level, text, action }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), action ? 8000 : level === "ok" ? 3500 : 7000);
  }, []);

  /** Po dodaniu zleceń serwer zwraca problemy planu (przeładowanie naczepy, brak LDM i wagi): pokazujemy je od razu, a nie dopiero w szufladzie trasy. */
  const warnProblems = useCallback(<T extends { problems?: string[] }>(res: T): T => { if (res.problems?.length) toast("warn", `Uwaga: ${res.problems.join(" ")}`); return res; }, [toast]);

  const session = useQuery({ queryKey: ["session"], queryFn: api.session });
  const authed = session.data?.authenticated ?? false;
  const account = session.data?.user ?? null;                        // zalogowane konto (null w trybie otwartym)
  setApiUser(account ? "" : user);                                   // z kontem tożsamość ustala serwer (ciasteczko), nie nagłówek
  const config = useQuery({ queryKey: ["config", fmt], queryFn: () => api.config(fmt || undefined), enabled: authed });
  const effFmt = config.data?.format ?? fmt;
  const needName = scope === "personal" && !account && !user.trim();
  const vehicles = useQuery({ queryKey: ["vehicles", scope, user], queryFn: () => api.vehicles(scope), enabled: authed && !needName && mode === "calc",
    refetchInterval: 15000 });
  const vehicleList = vehicles.data ?? [];
  const vid = vehicleList.find((v) => v.id === vehicleId)?.id ?? vehicleList[0]?.id ?? null;
  const fleet = useQuery({
    queryKey: ["fleet", vid, scope, user, effFmt],
    queryFn: () => api.fleet(vid!, scope, effFmt, ""),
    enabled: authed && !needName && vid !== null && !!config.data && mode === "calc",
    // poprzednie dane zostają na ekranie tylko przy odświeżeniu tego samego auta i trybu (nie pokazujemy tras z innego trybu/auta)
    placeholderData: (prev, prevQuery) => (prevQuery && prevQuery.queryKey[1] === vid && prevQuery.queryKey[2] === scope && prevQuery.queryKey[3] === user ? prev : undefined),
    refetchInterval: 8000,                                    // zmiany innych osób (praca grupowa) pojawiają się same
  });
  const routes: RouteSheet[] = fleet.data?.routes ?? [];                  // trasy robocze i w trakcie (kolejność jazdy)
  routesRef.current = routes;
  // zakończone trasy to zamrożone migawki z archiwum - osobne zapytanie, bez odpytywania co kilka sekund (odświeża je każda zmiana i powrót do okna)
  const doneQ = useQuery({
    queryKey: ["done", vid, scope, user, effFmt],
    queryFn: () => api.done(vid!, scope, effFmt),
    enabled: authed && !needName && vid !== null && !!config.data && mode === "calc",
    staleTime: 30000,
    placeholderData: (prev, prevQuery) => (prevQuery && prevQuery.queryKey[1] === vid && prevQuery.queryKey[2] === scope && prevQuery.queryKey[3] === user ? prev : undefined),
  });
  const doneRoutes: RouteSheet[] = doneQ.data?.routes ?? [];
  const draftRoutes = useMemo(() => routes.filter((r) => r.status === "draft"), [routes]);
  const activeRoutes = useMemo(() => routes.filter((r) => r.status === "active"), [routes]);
  // arkusze pozostałych wariantów tras roboczych (wiersze wariantów) - liczą się osobno, żeby lista tras pojawiała się od razu
  const multi = useMemo(() => draftRoutes.filter((r) => r.variants.length > 1), [draftRoutes]);
  const cmp = useQueries({
    queries: multi.map((r) => ({ queryKey: ["compare", r.route_id, effFmt], queryFn: () => api.compare(r.route_id, effFmt), enabled: authed && tab === "lista", staleTime: 4000, refetchInterval: 15000 })),
  });
  const cmpSig = cmp.map((q) => q.dataUpdatedAt).join(",");
  const variantSheets = useMemo(() => Object.fromEntries(multi.map((r, i) => [r.route_id, cmp[i]?.data?.variants ?? []])) as Record<number, RouteSheet[]>,
    [multi, cmpSig]);    // eslint-disable-line react-hooks/exhaustive-deps
  const sections = useMemo(() => [
    { status: "draft" as const, rows: buildRows(draftRoutes, variantSheets) },
    { status: "active" as const, rows: buildRows(activeRoutes) },
    { status: "done" as const, rows: buildRows(doneRoutes) },
  ], [draftRoutes, activeRoutes, doneRoutes, variantSheets]);
  const vehicle = vehicleList.find((v) => v.id === vid);

  useEffect(() => { document.title = `${mode === "sim" ? "Symulator" : "Kalkulator"} - Symulator tras LTL`; }, [mode]);
  // konto ma własny format ustawień: po zalogowaniu (zmianie konta) przełączamy się na niego
  useEffect(() => { if (account) setFmt(account.format_name); }, [account?.username]);   // eslint-disable-line react-hooks/exhaustive-deps
  // strona /login otwarta przez zalogowanego (np. z linku w Symulatorze): wróć od razu pod adres z ?next=
  useEffect(() => { if (authed && location.pathname === "/login") location.href = nextUrl() ?? "/"; }, [authed]);

  /** Trasa, do której domyślnie dodajemy zlecenie: ostatnia robocza, a bez niej ostatnia w trakcie (null = nowa trasa). */
  const lastRouteId = () => {
    const rs = routesRef.current;
    return ([...rs].reverse().find((r) => r.status === "draft") ?? [...rs].reverse().find((r) => r.status === "active"))?.route_id ?? null;
  };

  /** Wykonuje zmianę; konflikt wersji (ktoś zapisał wcześniej) = ostrzeżenie i odświeżenie. */
  const undoStack = useRef<UndoItem[]>([]);
  const doneDirty = useRef(false);                                   // ostatnia zmiana dotknęła zakończonej trasy (płatności, wznowienie)
  const undoRef = useRef<() => void>(() => undefined);
  const run = useCallback(async (fn: () => Promise<unknown>, ok?: string, undo?: UndoItem) => {
    try {
      await fn();
      if (undo) {                                                   // zmiana do cofnięcia: komunikat z przyciskiem „Cofnij” i Ctrl+Z
        undoStack.current = [...undoStack.current.slice(-9), undo];
        toast("ok", ok ?? "Zapisano.", { label: "Cofnij", fn: () => undoRef.current() });
      } else if (ok) toast("ok", ok);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) { qc.invalidateQueries({ queryKey: ["session"] }); }
      else if (e instanceof ApiError && e.conflict) toast("warn", `${e.message}. Wczytano najnowszą wersję - ponów zmianę.`);
      else toast("err", e instanceof Error ? e.message : String(e));
    } finally {
      qc.invalidateQueries({ queryKey: ["fleet"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["vehicles"] });
      qc.invalidateQueries({ queryKey: ["map"] });
      qc.invalidateQueries({ queryKey: ["compare"] });
      if (doneDirty.current) {                                       // zakończone trasy to duży, zamrożony zestaw - odświeżamy go tylko po zmianie, która go dotyczy
        doneDirty.current = false;
        qc.invalidateQueries({ queryKey: ["done"] });
        qc.invalidateQueries({ queryKey: ["archive"] });
      }
      qc.invalidateQueries({ queryKey: ["pool"] });                 // edycje zleceń wracają też na listę zleceń (pula), a dodane zlecenia znikają z podpowiedzi
    }
  }, [qc, toast]);

  // Zmiany wariantu idą po kolei (jedna po drugiej) i każda używa wersji zwróconej przez poprzednią - dzięki temu dwie szybkie
  // zmiany tej samej osoby (np. status i termin płatności) nie kończą się fałszywym konfliktem wersji.
  const queues = useRef<Record<number, Promise<unknown>>>({});
  const versions = useRef<Record<number, number>>({});
  const mutate = useCallback((r: RouteSheet, call: (version: number) => Promise<{ version: number }>, ok?: string, undo?: UndoItem) => {
    if (r.status === "done") doneDirty.current = true;
    return run(() => {
      const next = (queues.current[r.variant_id] ?? Promise.resolve()).catch(() => undefined).then(async () => {
        const res = await call(Math.max(r.version, versions.current[r.variant_id] ?? 0));
        versions.current[r.variant_id] = res.version;
        return res;
      });
      queues.current[r.variant_id] = next;
      return next;
    }, ok, undo);
  }, [run]);

  /** Najświeższa wersja wariantu (z ostatniej odpowiedzi serwera albo z listy) - odwrócenia i przenoszenia nie mogą używać starej. */
  const verOf = (variantId: number) => Math.max(routesRef.current.find((x) => x.variant_id === variantId)?.version ?? 0, versions.current[variantId] ?? 0);
  const setVer = (variantId: number, v: number) => { versions.current[variantId] = v; };
  const undoLast = useCallback(async () => {
    const it = undoStack.current.pop();
    if (!it) { toast("warn", "Nie ma czego cofać."); return; }
    await run(it.run, `Cofnięto: ${it.label}.`);
  }, [run, toast]);
  undoRef.current = () => { void undoLast(); };

  /** Dodanie zleceń z listy wyszukiwania jednym kliknięciem: do wybranej trasy (kolejka wersji) albo do nowej trasy. */
  const addFromPool = useCallback(async (target: number | "new", orderIds: string[]): Promise<number | null> => {
    const r = target === "new" ? undefined : routes.find((x) => x.route_id === target);
    const what = orderIds.length === 1 ? `Dodano zlecenie ${orderIds[0]}` : `Dodano zlecenia (${orderIds.length})`;
    const undoAdd = (variantId: number): UndoItem => ({          // cofnięcie dodania: usuń dodane zlecenia (po kolei, z aktualnymi wersjami)
      label: `dodanie ${orderIds.length === 1 ? `zlecenia ${orderIds[0]}` : `zleceń (${orderIds.length})`}`,
      run: async () => { for (const id of orderIds) setVer(variantId, (await api.removeOrder(variantId, id, verOf(variantId), scope)).version); qc.invalidateQueries({ queryKey: ["pool"] }); },
    });
    if (r) {
      await mutate(r, async (v) => warnProblems(await api.addOrders(r.variant_id, v, orderIds, [], effFmt, scope)), `${what} do ${r.code}.`, undoAdd(r.variant_id));
      qc.invalidateQueries({ queryKey: ["pool"] });
      return null;
    }
    let newId: number | null = null;
    await run(async () => {
      const created = await api.createRoute(vid!, scope);
      newId = created.route_id;
      warnProblems(await api.addOrders(created.variant_id, 1, orderIds, [], effFmt, scope));
    }, `${what} do nowej trasy.`, { label: `utworzenie trasy z ${orderIds.length} zleceń`, run: async () => { await api.deleteRoute(newId!); qc.invalidateQueries({ queryKey: ["pool"] }); } });
    return newId;
  }, [routes, mutate, run, effFmt, scope, vid, qc, warnProblems]);

  /** Przeniesienie zlecenia na inną trasę (przeciągnięcie wiersza): jedna atomowa zmiana obu tras. */
  const moveOrder = useCallback((p: Extract<DragPayload, { t: "order" }>, toRouteId: number) => {
    const from = routesRef.current.find((x) => x.route_id === p.routeId), to = routesRef.current.find((x) => x.route_id === toRouteId);
    if (!from || !to || from.variant_id === to.variant_id) return;
    let was: { order: number; stop: number } | undefined;          // dawne miejsce zlecenia: „Cofnij” przywraca je dokładnie tam
    const go = async (a: RouteSheet, b: RouteSheet, at?: { order: number; stop: number }) => {
      const res = await api.moveOrder(a.variant_id, b.variant_id, p.orderId, verOf(a.variant_id), verOf(b.variant_id), scope, at);
      setVer(a.variant_id, res.version); setVer(b.variant_id, res.to_version);
      return res.at;
    };
    void run(async () => { was = await go(from, to); }, `Przeniesiono ${p.orderId}: ${from.code} → ${to.code}.`, { label: `przeniesienie ${p.orderId}`, run: () => go(to, from, was) });
  }, [run, scope]);          // eslint-disable-line react-hooks/exhaustive-deps
  const reorderRoute = useCallback((routeId: number, index: number) => {
    const status = routesRef.current.find((x) => x.route_id === routeId)?.status;
    const group = routesRef.current.filter((x) => x.status === status);          // kolejność dotyczy tras o tym samym statusie (robocze, w trakcie)
    const old = group.findIndex((x) => x.route_id === routeId);
    const code = group[old]?.code ?? "";
    if (old < 0 || old === index) return;
    void run(() => api.reorderRoute(routeId, index), `Przeniesiono trasę ${code} na pozycję ${index + 1}.`, { label: `kolejność tras (${code})`, run: () => api.reorderRoute(routeId, old) });
  }, [run]);
  const dropNewRoute = useCallback(async (p: DragPayload) => {
    if (p.t === "pool") { await addFromPool("new", p.ids); return; }
    if (p.t !== "order" || vid === null) return;
    const from = routesRef.current.find((x) => x.route_id === p.routeId);
    if (!from) return;
    let created: { route_id: number; variant_id: number } | null = null;
    let was: { order: number; stop: number } | undefined;
    await run(async () => {
      created = await api.createRoute(vid, scope);
      const res = await api.moveOrder(from.variant_id, created.variant_id, p.orderId, verOf(from.variant_id), 1, scope);
      setVer(from.variant_id, res.version); setVer(created.variant_id, res.to_version); was = res.at;
    }, `Zlecenie ${p.orderId} przeniesiono do nowej trasy.`, { label: `nowa trasa z zleceniem ${p.orderId}`, run: async () => {
      const res = await api.moveOrder(created!.variant_id, from.variant_id, p.orderId, verOf(created!.variant_id), verOf(from.variant_id), scope, was);
      setVer(from.variant_id, res.to_version); await api.deleteRoute(created!.route_id);
    } });
  }, [run, addFromPool, vid, scope]);          // eslint-disable-line react-hooks/exhaustive-deps

  const ctx = useMemo(() => config.data && ({
    config: config.data,
    onEdit: (row: TRow, field: string, value: string | number | boolean | null) =>
      mutate(row.route, (v) => api.editOrders(row.route.variant_id, v, [{ order_id: row.orderId, [field]: value }], scope, effFmt)),
    onEditData: (row: TRow, fields: Record<string, string | number | null>) => {
      const r = row.route, oid = row.orderId!;
      const before = r.orders.find((x) => x.id === oid) ?? {};
      const prev = Object.fromEntries(Object.keys(fields).map((k) => [k, (before as Record<string, unknown>)[k] ?? null]));
      let recalc: LdmRecalc | undefined;                 // waga większa niż wynika z LDM podnosi LDM (1 LDM = 1,75 t): informujemy i przy cofnięciu przywracamy dawny LDM
      return mutate(r, async (v) => {
        const res = await api.orderData(r.variant_id, oid, v, fields, effFmt, scope);
        recalc = res.ldm_recalc;
        if (recalc) toast("warn", `Zlecenie ${oid}: LDM przeliczone z wagi (${recalc.weight_t} t ÷ ${String(recalc.t_per_ldm).replace(".", ",")} t/LDM): ${recalc.from ?? "brak"} → ${recalc.to}.`);
        return res;
      }, `Zapisano zlecenie ${oid} - trasa przeliczona.`,
        { label: `zmianę zlecenia ${oid}`, run: async () => {
          const back = recalc && recalc.from != null ? { ...prev, ldm: recalc.from } : prev;
          setVer(r.variant_id, (await api.orderData(r.variant_id, oid, verOf(r.variant_id), back, effFmt, scope)).version);
        } });
    },
    onOpenRoute: (row: TRow) => { setDrawerRoute(row.route.route_id); setDrawerVariant(row.kind === "variant" ? row.variant!.id : null); },
    onSavePaid: (r: RouteSheet, sections: PaidSection[]) =>
      mutate(r, (v) => api.paidSections(r.variant_id, v, sections, scope), "Zapisano płatne odcinki."),
    dispatchers: [...new Set(routes.flatMap((r) => r.children.map((c) => String(c["Dyspozytor"] ?? ""))).concat(user.trim() ? [user.trim()] : []).filter(Boolean))],
    onRenameVariant: (variantId: number, label: string) => void run(() => api.renameVariant(variantId, label), "Zmieniono nazwę wariantu."),
    onChooseVariant: (routeId: number, variantId: number) => void run(() => api.activate(routeId, variantId), "Wybrano wariant trasy (⭐)."),
    onSetDriver: (routeId: number, driver: string) => void run(async () => { const r = await api.setRouteDriver(routeId, driver); qc.invalidateQueries({ queryKey: ["config"] }); return r; }, driver ? `Kierowca trasy: ${driver}.` : "Zdjęto kierowcę z trasy."),
    onManageDrivers: () => setDriversOpen(true),
  }), [config.data, run, mutate, scope, routes, user, effFmt, toast]);

  // Esc zamyka najwyższe okno: edytor trasy, porównanie, dodawanie, pojazdy, konta, hasło albo szufladę trasy
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || (e.target as HTMLElement | null)?.closest?.(".leaflet-container")) return;
      if (helpOpen) setHelpOpen(false);
      else if (statusFor !== null) setStatusFor(null);
      else if (editRoute !== null) setEditRoute(null);
      else if (compareRoute !== null) setCompareRoute(null);
      else if (toSim !== null) setToSim(null);
      else if (driversOpen) setDriversOpen(false);
      else if (costsOpen) setCostsOpen(false);
      else if (suggestFor !== null) setSuggestFor(null);
      else if (addFor !== null) setAddFor(null);
      else if (vehiclesOpen) setVehiclesOpen(false);
      else if (accountsOpen) setAccountsOpen(false);
      else if (passwordOpen) setPasswordOpen(false);
      else if (drawerRoute !== null) setDrawerRoute(null);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [helpOpen, statusFor, editRoute, compareRoute, addFor, suggestFor, costsOpen, driversOpen, toSim, vehiclesOpen, accountsOpen, passwordOpen, drawerRoute]);

  useEffect(() => { if (addFor === null) setPasteText(undefined); }, [addFor]);          // zamknięcie okna (też Esc) zapomina wklejony tekst

  // Ctrl+V poza polami tekstowymi: oferta skopiowana z giełdy otwiera „Dodaj zlecenie” z odczytanymi danymi (inny tekst jest ignorowany)
  useEffect(() => {
    if (mode !== "calc" || !authed) return;
    const onPaste = (e: ClipboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable)) return;
      if (helpOpen || statusFor !== null || addFor !== null || suggestFor !== null || costsOpen || driversOpen || toSim !== null || editRoute !== null || compareRoute !== null || vehiclesOpen || accountsOpen || passwordOpen) return;
      const text = e.clipboardData?.getData("text") ?? "";
      if (text.trim().length < 25 || !vid) return;
      void api.parseOrderText(text, effFmt).then((r) => {
        if (r.orders.length) { setPasteText(text); setAddFor(lastRouteId() ?? "new"); }
      }).catch(() => undefined);
    };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, [mode, authed, vid, effFmt, helpOpen, statusFor, addFor, suggestFor, costsOpen, driversOpen, toSim, editRoute, compareRoute, vehiclesOpen, accountsOpen, passwordOpen]);

  // Skróty klawiszowe Kalkulatora (poza polami tekstowymi): ? pomoc, / szukaj, N nowa trasa, A dodaj zlecenie, 1-4 zakładki, Ctrl+Z cofnij
  useEffect(() => {
    if (mode !== "calc") return;
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !e.shiftKey) {
        if (typing) return;                                         // w polu tekstowym Ctrl+Z cofa wpisywanie
        e.preventDefault(); void undoLast(); return;
      }
      if (typing || e.ctrlKey || e.metaKey || e.altKey || helpOpen || statusFor !== null || addFor !== null || suggestFor !== null || costsOpen || driversOpen || toSim !== null || editRoute !== null || compareRoute !== null || vehiclesOpen || accountsOpen || passwordOpen) return;
      const k = e.key;
      if (k === "?") { e.preventDefault(); setHelpOpen(true); }
      else if (k === "/") { e.preventDefault(); setTab("lista"); setTimeout(() => document.getElementById("global-search")?.focus(), 0); }
      else if (k === "n" || k === "N") { if (vid !== null) { e.preventDefault(); void run(() => api.createRoute(vid, scope), "Utworzono nową trasę."); } }
      else if (k === "a" || k === "A") { if (vid !== null) { e.preventDefault(); setAddFor(lastRouteId() ?? "new"); } }
      else if (k === "0") setTab("pulpit");
      else if (k >= "1" && k <= "5") setTab((["lista", "zlecenia", "kalendarz", "mapa", "archiwum"] as const)[Number(k) - 1]!);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [mode, undoLast, helpOpen, statusFor, addFor, editRoute, compareRoute, vehiclesOpen, accountsOpen, passwordOpen, vid, scope, run]);

  if (session.isLoading) return <div className="boot">Ładowanie…</div>;
  if (session.data && !authed) return <AuthScreen session={session.data} onDone={() => qc.invalidateQueries({ queryKey: ["session"] })} />;

  const drawerBase = [...routes, ...doneRoutes].find((r) => r.route_id === drawerRoute);
  const drawer = drawerBase && drawerVariant !== null && drawerVariant !== drawerBase.variant_id
    ? (variantSheets[drawerBase.route_id] ?? []).find((v) => v.variant_id === drawerVariant) ?? drawerBase : drawerBase;          // wiersz wariantu: szuflada tego wariantu

  /** „Optymalizuj trasę”: serwer proponuje najlepszą kolejność punktów, my zapisujemy ją z kontrolą wersji i z „Cofnij”. */
  const optimizeRoute = async (r: RouteSheet) => {
    try {
      const res = await api.optimizeStops(r.variant_id, effFmt);
      if (!res.changed || !res.order) { toast("ok", res.message); return; }
      const order = res.order, inverse = order.map((_, i) => order.indexOf(i));
      await mutate(r, (v) => {
        if (v !== res.version) throw new Error("Trasa zmieniła się w międzyczasie - spróbuj jeszcze raz.");
        return api.setStops(r.variant_id, v, order, [], {}, scope);
      }, res.message, { label: "kolejność punktów", run: async () => { setVer(r.variant_id, (await api.setStops(r.variant_id, verOf(r.variant_id), inverse, [], {}, scope)).version); } });
    } catch (e) { toast("err", e instanceof Error ? e.message : String(e)); }
  };

  /** Dodanie zlecenia z podpowiedzi „Znajdź doładunek”: dokładnie w wyliczone miejsce kolejności (z kontrolą, że trasa się nie zmieniła) i z „Cofnij”. */
  const addSuggested = async (r: RouteSheet, s: Suggestion, version: number) => {
    setSuggestFor(null);
    await mutate(r, (v) => {
      if (v !== version) throw new Error("Trasa zmieniła się w międzyczasie - otwórz podpowiedzi jeszcze raz.");
      return api.addOrders(r.variant_id, v, [s.id], [], effFmt, scope, undefined, { order_id: s.id, load_at: s.load_at, unload_at: s.unload_at });
    }, `Dodano zlecenie ${s.id} do ${r.code} w najlepsze miejsce trasy (${s.delta_profit >= 0 ? "+" : ""}${Math.round(s.delta_profit)} € marży).`,
    { label: `dodanie zlecenia ${s.id}`, run: async () => { setVer(r.variant_id, (await api.removeOrder(r.variant_id, s.id, verOf(r.variant_id), scope)).version); qc.invalidateQueries({ queryKey: ["pool"] }); } });
    qc.invalidateQueries({ queryKey: ["pool"] });
  };

  // ---- status trasy: rozpocznij / zakończ / wznów / cofnij do roboczych
  const startRoute = (r: RouteSheet) => {
    if (r.variants.length > 1) { setStatusFor({ mode: "start", routeId: r.route_id }); return; }        // kilka wariantów: najpierw wybór, który jedzie
    void run(() => api.setStatus(r.route_id, "active", { fmt: effFmt }), `Trasa ${r.code} jest w trakcie.`,
             { label: `rozpoczęcie trasy ${r.code}`, run: async () => { await api.setStatus(r.route_id, "draft", { fmt: effFmt }); } });
  };
  const reopenRoute = (r: RouteSheet, to: "draft" | "active") => {
    if (r.status === "done") doneDirty.current = true;
    const back = r.status === "done" ? "wznowiona" : "cofnięta do roboczych";
    void run(() => api.setStatus(r.route_id, to, { fmt: effFmt }), to === "active" ? `Trasa ${r.code} wznowiona (w trakcie).` : `Trasa ${r.code} ${back}.`,
             r.status === "active" ? { label: `cofnięcie trasy ${r.code} do roboczych`, run: async () => { await api.setStatus(r.route_id, "active", { fmt: effFmt }); } } : undefined);
  };
  const rowAction = (t: TRow): RowAction | null => {
    const r = t.route;
    if (t.kind !== "route") return null;
    if (r.status === "draft") return r.children.length ? { label: "Rozpocznij trasę (przenieś do „W trakcie”)", icon: "start", run: () => startRoute(r) } : null;
    if (r.status === "active") return { label: "Zakończ trasę (zamroź liczby i zapisz w archiwum)", icon: "finish", run: () => setStatusFor({ mode: "finish", routeId: r.route_id }) };
    return { label: "Wznów trasę (wróć do „W trakcie”)", icon: "resume", run: () => reopenRoute(r, "active") };
  };

  const rowMenu = (t: TRow, close: () => void) => {
    const r = t.route;
    const item = (label: string, fn: () => void, danger = false) =>
      <button key={label} className={`menu-item ${danger ? "danger" : ""}`} onClick={() => { close(); fn(); }}>{label}</button>;
    if (t.kind === "order") {
      if (t.status === "done") return [item("Szczegóły trasy", () => setDrawerRoute(r.route_id))];            // zakończona: płatności zmieniasz w komórkach, reszta jest zamrożona
      return [
        item("Szczegóły trasy", () => { setDrawerRoute(r.route_id); setDrawerVariant(r.variant_id); }),
        item("Usuń zlecenie z trasy", () => {                       // bez pytania o potwierdzenie: jest „Cofnij” (przywraca zlecenie z danymi)
          let removed: Record<string, unknown> = {};
          void mutate(r, async (v) => { const res = await api.removeOrder(r.variant_id, t.orderId!, v, scope); removed = res.removed; return res; },
            `Usunięto zlecenie ${t.orderId} z trasy ${r.code}.`,
            { label: `usunięcie zlecenia ${t.orderId}`, run: async () => { setVer(r.variant_id, (await api.addOrders(r.variant_id, verOf(r.variant_id), [], [removed], effFmt, scope)).version); qc.invalidateQueries({ queryKey: ["pool"] }); } });
        }, true),
      ];
    }
    if (t.kind === "variant") {
      const v = t.variant!;
      const base = routes.find((x) => x.route_id === r.route_id);
      return [
        item("Szczegóły wariantu", () => { setDrawerRoute(r.route_id); setDrawerVariant(v.id); }),
        !v.chosen ? item("Wybierz ten wariant (⭐)", () => void run(() => api.activate(r.route_id, v.id), `Wybrano wariant „${v.label}”.`)) : null,
        item("Nowy wariant (kopia tego)", () => void run(() => api.addVariant(r.route_id, v.id, scope), "Dodano wariant.")),
        (base?.variants.length ?? 0) > 1 ? item("Porównaj warianty", () => setCompareRoute(r.route_id)) : null,
        item("Pracuj dalej w Symulatorze…", () => setToSim({ variantId: v.id, code: r.code, label: v.label })),
        (base?.variants.length ?? 0) > 1 ? item("Usuń ten wariant", () => confirm(`Usunąć wariant „${v.label}”?`) && void run(() => api.deleteVariant(v.id), "Usunięto wariant."), true) : null,
      ];
    }
    const group = routes.filter((x) => x.status === r.status);
    const pos = group.findIndex((x) => x.route_id === r.route_id);
    if (r.status === "done") {
      return [
        item("Szczegóły i koszty", () => setDrawerRoute(r.route_id)),
        item("Wznów trasę (wróć do „W trakcie”)", () => reopenRoute(r, "active")),
        item("Cofnij do roboczych (wznów edycję)", () => reopenRoute(r, "draft")),
        item("Kopiuj jako nową trasę roboczą", () => void run(() => api.copyVariant(r.variant_id, scope, scope), "Skopiowano do nowej trasy roboczej.")),
        item("Pracuj dalej w Symulatorze… (trasa powrotna)", () => setToSim({ variantId: r.variant_id, code: r.code, label: r.label })),
      ];
    }
    return [
      item("Szczegóły i koszty", () => setDrawerRoute(r.route_id)),
      item("Dodaj zlecenie do tej trasy", () => setAddFor(r.route_id)),
      item("Optymalizuj trasę (kolejność punktów)", () => void optimizeRoute(r)),
      item("Znajdź doładunek do tej trasy", () => setSuggestFor(r.route_id)),
      r.children.length ? item("Pracuj dalej w Symulatorze… (zlecenia z trasy, trasa powrotna)", () => setToSim({ variantId: r.variant_id, code: r.code, label: r.label })) : null,
      item("Edytuj przebieg trasy (drogi na mapie)", () => setEditRoute(r.route_id)),
      r.status === "draft" && r.variants.length > 1 ? item("Porównaj warianty", () => setCompareRoute(r.route_id)) : null,
      r.status === "draft" ? item("Nowy wariant (kopia wybranego)", () => void run(() => api.addVariant(r.route_id, r.variant_id, scope), "Dodano wariant.")) : null,
      r.status === "draft" && r.children.length ? item("Rozpocznij trasę (przenieś do „W trakcie”)", () => startRoute(r)) : null,
      item("Zakończ trasę (zamroź liczby i zapisz w archiwum)", () => setStatusFor({ mode: "finish", routeId: r.route_id })),
      r.status === "active" ? item("Cofnij do roboczych", () => reopenRoute(r, "draft")) : null,
      pos > 0 ? item("Przesuń trasę wcześniej", () => run(() => api.moveRoute(r.route_id, -1))) : null,
      pos < group.length - 1 ? item("Przesuń trasę później", () => run(() => api.moveRoute(r.route_id, 1))) : null,
      item("Usuń trasę", () => confirm(r.status === "active" ? `Trasa ${r.code} jest w trakcie. Usunąć ją razem ze zleceniami?` : `Usunąć trasę ${r.code} razem ze wszystkimi wariantami?`) &&
        run(() => api.deleteRoute(r.route_id), "Usunięto trasę."), true),
    ];
  };

  const statusRoute = statusFor ? routes.find((x) => x.route_id === statusFor.routeId) : undefined;

  return (
    <div className="shell">
      <header className="topbar">
        <div className="top-left">
          <nav className="seg modes" aria-label="Moduły">
            <button className={mode === "sim" ? "on" : ""} aria-current={mode === "sim" ? "page" : undefined} onClick={() => goMode("sim")}
                    title="Symulator: wyszukiwanie doładunków z ofert giełdowych"><Search size={15} /> Symulator</button>
            <button className={mode === "calc" ? "on" : ""} aria-current={mode === "calc" ? "page" : undefined} onClick={() => goMode("calc")}
                    title="Kalkulator: układanie tras, warianty, koszty i marża"><Calculator size={15} /> Kalkulator</button>
          </nav>
        </div>
        <div className="top-right">
          {mode === "calc" && (
            <div className="seg" title="Praca osobista widoczna jest tylko dla Ciebie (po imieniu); grupowa - dla całej firmy.">
              <button className={scope === "personal" ? "on" : ""} onClick={() => setScope("personal")}>Osobista</button>
              <button className={scope === "group" ? "on" : ""} onClick={() => setScope("group")}>Grupowa</button>
            </div>
          )}
          {account ? (
            <div className="pop-wrap">
              <button className="user-chip" onClick={() => setUserMenu(!userMenu)} title="Konto">
                <span className="avatar">{initials(account.display_name)}</span>{account.display_name}
              </button>
              {userMenu && (
                <div className="popover right" onMouseLeave={() => setUserMenu(false)}>
                  <div className="small muted pad">Zalogowano jako <b>{account.username}</b> ({account.role === "admin" ? "administrator" : "użytkownik"})</div>
                  <button className="menu-item" onClick={() => { setUserMenu(false); setPasswordOpen(true); }}><KeyRound size={14} /> Zmień hasło</button>
                  {account.role === "admin" && <button className="menu-item" onClick={() => { setUserMenu(false); setAccountsOpen(true); }}><Users size={14} /> Konta użytkowników{!!session.data?.pending_count && <span className="badge-count">{session.data.pending_count}</span>}</button>}
                  <button className="menu-item" onClick={async () => { await api.logout(); qc.invalidateQueries({ queryKey: ["session"] }); }}><LogOut size={14} /> Wyloguj</button>
                </div>
              )}
            </div>
          ) : (
            <label className="user-box"><User size={15} /><input placeholder="Twoje imię" value={user} onChange={(e) => setUser(e.target.value)} /></label>
          )}
          <select className="sel" value={effFmt} onChange={(e) => setFmt(e.target.value)} title="Format ustawień (koszty i silnik tras)">
            {(config.data?.formats ?? []).map((f) => <option key={f}>{f}</option>)}
          </select>
          <button className="icon-btn outline" title="Skróty klawiszowe i wskazówki (?)" aria-label="Skróty klawiszowe i wskazówki" onClick={() => setHelpOpen(true)}><HelpCircle size={16} /></button>
        </div>
      </header>

      {mode === "sim" ? (
        <Suspense fallback={<main className="page"><Loading /></main>}>
          <ErrorBoundary><SimApp fmt={effFmt} toast={toast} onFormatChange={setFmt} onCalculator={() => goMode("calc")} /></ErrorBoundary>
        </Suspense>
      ) : (
      <main className="page">
        <nav className="crumbs"><a role="button" tabIndex={0} onClick={() => setTab("pulpit")}>Pulpit</a> <span>/</span> Trasy/Zlecenia</nav>
        <div className="page-head">
          <div>
            <h1>{tab === "pulpit" ? "Pulpit" : "Trasy/Zlecenia"}</h1>
            <p>{tab === "pulpit" ? "Trasy w drodze, płatności do pilnowania i wolne auta." : "Planuj trasy, warianty i marżę każdego zlecenia z jednej listy."}</p>
          </div>
          <div className="head-actions grid2">
            <button className="btn" onClick={() => setCostsOpen(true)} title="Stawki kosztów (paliwo, myto, dzień pracy…) i czas pracy - zmiana przelicza wszystkie trasy"><SlidersHorizontal size={16} /> Koszty…</button>
            <button className="btn" onClick={() => setDriversOpen(true)} title="Lista kierowców do wyboru na trasie"><Users size={16} /> Kierowcy…</button>
            <button className="btn" onClick={() => setVehiclesOpen(true)}><Truck size={16} /> Pojazdy</button>
            <button className="btn" disabled={!vehicle} onClick={() => run(() => api.createRoute(vid!, scope), "Utworzono nową trasę.")}><Plus size={16} /> Nowa trasa</button>
            <button className="btn primary" disabled={!vehicle} onClick={() => setAddFor(lastRouteId() ?? "new")}><Plus size={16} /> Dodaj zlecenie</button>
          </div>
        </div>

        <div className="vehicle-bar" hidden={tab === "pulpit"}>
          <label>Auto
            <select className="sel wide" value={vid ?? ""} onChange={(e) => setVehicleId(Number(e.target.value))}>
              {vehicleList.map((v) => <option key={v.id} value={v.id}>{v.name} · tras: {v.n_routes} · zleceń: {v.n_orders}{v.n_done ? ` · zakończonych: ${v.n_done}` : ""}</option>)}
            </select>
          </label>
          {vehicle && <span className="small muted">Limit {String(vehicle.max_ldm).replace(".", ",")} LDM / {String(vehicle.max_weight_t).replace(".", ",")} t · start: {[vehicle.start_country, vehicle.start_postal, vehicle.start_city].filter(Boolean).join(" ") || "—"}</span>}
          <FleetFetching />
          {fleet.isError && fleet.data && <span className="small neg">Brak połączenia z serwerem - pokazuję ostatnio wczytane dane.</span>}
        </div>

        <div className="tabs">
          <button className={tab === "pulpit" ? "on" : ""} onClick={() => setTab("pulpit")}><LayoutDashboard size={15} /> Pulpit</button>
          <button className={tab === "lista" ? "on" : ""} onClick={() => setTab("lista")}><List size={15} /> Lista</button>
          <button className={tab === "zlecenia" ? "on" : ""} onClick={() => setTab("zlecenia")}><Inbox size={15} /> Zlecenia z wyszukiwania</button>
          <button className={tab === "kalendarz" ? "on" : ""} onClick={() => setTab("kalendarz")}><CalendarDays size={15} /> Kalendarz</button>
          <button className={tab === "mapa" ? "on" : ""} onClick={() => setTab("mapa")}><MapIcon size={15} /> Mapa</button>
          <button className={tab === "archiwum" ? "on" : ""} onClick={() => setTab("archiwum")} title="Zakończone trasy z danymi do analiz i eksportem"><Archive size={15} /> Archiwum</button>
        </div>

        {needName ? <div className="card"><div className="empty">Wpisz swoje imię (u góry), aby korzystać z pracy osobistej.</div></div>
          : vehicles.isSuccess && vehicleList.length === 0 ? (
            <div className="card"><div className="empty">Najpierw dodaj pojazdy. <button className="btn-sm primary" onClick={() => setVehiclesOpen(true)}>Dodaj auto</button></div></div>
          ) : tab === "pulpit" ? (
            <Dashboard scope={scope} startHere={startDashboard} onStartHere={setStartDashboard}
              onVehicle={(id) => { setVehicleId(id); setTab("lista"); }}
              onOpen={(vehicleId, routeId) => { setVehicleId(vehicleId); setTab("lista"); setDrawerVariant(null); setDrawerRoute(routeId); }} />
          ) : fleet.isError && !fleet.data ? <div className="card"><div className="empty">Nie udało się wczytać tras: {(fleet.error as Error).message}</div></div>
          : (
            <>
              {tab === "lista" && ctx && (
                <Ctx.Provider value={ctx}>
                  <datalist id="dispatchers">{ctx.dispatchers.map((d) => <option key={d} value={d} />)}</datalist>
                  {routes.length === 0 && doneRoutes.length === 0 && fleet.isSuccess && doneQ.isSuccess && <div className="hint">To auto nie ma jeszcze tras. Użyj „Nowa trasa” albo „Dodaj zlecenie”.</div>}
                  <RoutesTable sections={sections} onOpen={(t) => { setDrawerRoute(t.route.route_id); setDrawerVariant(t.kind === "variant" ? t.variant!.id : null); }} rowMenu={rowMenu} rowAction={rowAction} notify={toast}
                    onArchive={() => setTab("archiwum")}
                    variants={{ onCompare: setCompareRoute, onNew: (rid, copyFrom) => void run(() => api.addVariant(rid, copyFrom, scope), copyFrom ? "Dodano wariant (kopia wybranego)." : "Dodano pusty wariant.") }}
                    dnd={{ onMoveOrder: moveOrder, onAddPool: (ids, rid) => { void addFromPool(rid, ids); }, onReorder: reorderRoute, onNewRoute: (p) => { void dropNewRoute(p); } }}
                    onExportXlsx={() => run(async () => {
                      const blob = await api.exportFleet(vid!, scope, effFmt, "");
                      const a = document.createElement("a");
                      a.href = URL.createObjectURL(blob);
                      a.download = `trasy_${(vehicle?.name ?? "auto").replace(/[^A-Za-z0-9]+/g, "_")}_${new Date().toISOString().slice(0, 10)}.xlsx`;
                      a.click();
                      URL.revokeObjectURL(a.href);
                    }, "Pobrano plik Excel.")} />
                </Ctx.Provider>
              )}
              {tab === "zlecenia" && <OffersTab routes={routes} fmt={effFmt} busy={!vehicle} onAdd={addFromPool} notify={toast} />}
              {tab === "kalendarz" && <CalendarTab routes={[...routes, ...doneRoutes]} />}
              {tab === "mapa" && <Suspense fallback={<Loading />}><MapTab routes={routes} fmt={effFmt} selectedId={mapRoute} onSelect={setMapRoute} onEdit={setEditRoute} /></Suspense>}
              {tab === "archiwum" && <ArchiveTab scope={scope} vehicles={vehicleList} vehicleId={vid} notify={toast} />}
            </>
          )}
      </main>
      )}

      {drawer && config.data && (
        <RouteDrawer route={drawer} config={config.data} fmt={effFmt} scope={scope} canPersonal={!!account || !!user.trim()}
          onClose={() => { setDrawerRoute(null); setDrawerVariant(null); }} onCompare={() => { setDrawerRoute(null); setCompareRoute(drawer.route_id); }}
          onEditRoute={() => { setDrawerRoute(null); setEditRoute(drawer.route_id); }}
          actions={{
            onLocated: () => run(async () => { await api.recalc(drawer.variant_id); }, "Zapisano położenie, trasa przeliczona."),
            onSavePaid: (s) => mutate(drawer, (v) => api.paidSections(drawer.variant_id, v, s, scope), "Zapisano płatne odcinki."),
            onSaveSettings: (b) => mutate(drawer, (v) => api.settings(drawer.variant_id, v, b, scope), "Zapisano ustawienia wariantu."),
            onStops: (order, remove, notes, prev) => mutate(drawer, (v) => api.setStops(drawer.variant_id, v, order, remove, notes, scope), "Zapisano kolejność punktów.",
              prev && !remove.length ? { label: "kolejność punktów", run: async () => { setVer(drawer.variant_id, (await api.setStops(drawer.variant_id, verOf(drawer.variant_id), prev, [], {}, scope)).version); } } : undefined),
            onOptimize: () => optimizeRoute(drawer),
            onSuggest: () => { setDrawerRoute(null); setSuggestFor(drawer.route_id); },
            onStart: (b) => mutate(drawer, (v) => api.setStart(drawer.variant_id, v, b, effFmt, scope), "Zapisano punkt startowy i wyjazd."),
            onWaypoint: (w) => mutate(drawer, (v) => api.addWaypoint(drawer.variant_id, v, w, effFmt, scope), "Dodano punkt dodatkowy."),
            onOrderData: (oid, f) => mutate(drawer, (v) => api.orderData(drawer.variant_id, oid, v, f, effFmt, scope), "Zapisano dane zlecenia."),
            onClear: () => mutate(drawer, (v) => api.clearVariant(drawer.variant_id, v, scope), "Wyczyszczono wariant."),
            onCopy: (to) => run(() => api.copyVariant(drawer.variant_id, to, scope), to === "group" ? "Skopiowano do pracy grupowej." : "Skopiowano do pracy osobistej."),
          }} />
      )}
      {statusFor && statusRoute && (
        <StatusDialog mode={statusFor.mode} route={statusRoute} fmt={effFmt} onClose={() => setStatusFor(null)}
                      onDone={(m) => { setStatusFor(null); toast("ok", m); for (const k of ["fleet", "done", "vehicles", "compare", "archive", "map"]) qc.invalidateQueries({ queryKey: [k] }); }} />
      )}
      {costsOpen && <CostsDialog fmt={effFmt} onClose={() => setCostsOpen(false)} />}
      {driversOpen && <DriversDialog onClose={() => setDriversOpen(false)} />}
      {toSim && <ToSimDialog variantId={toSim.variantId} code={toSim.code} label={toSim.label} fmt={effFmt} onClose={() => setToSim(null)}
                             onDone={(res, mode) => {
                               setToSim(null);
                               try { sessionStorage.setItem("ltl_sim_stage", res.n_base > 0 ? "ltl" : "dane"); } catch { /* brak dostępu do pamięci karty */ }
                               for (const k of ["sim-ws", "sim-settings"]) qc.invalidateQueries({ queryKey: [k] });
                               for (const k of ["sim-analyze", "sim-search"]) qc.removeQueries({ queryKey: [k] });
                               if (res.format !== effFmt) setFmt(res.format);
                               goMode("sim");
                               toast("ok", mode === "return" ? "Trasa powrotna: Symulator startuje w miejscu ostatniego rozładunku." : `Zlecenia trasy są w Symulatorze obowiązkowe w każdym wariancie${res.hidden.length ? ` (${res.hidden.length} powtarzających się ofert ukryto)` : ""}.`);
                             }} />}
      {suggestFor !== null && (() => {
        const r = routes.find((x) => x.route_id === suggestFor);
        return r ? <SuggestDialog route={r} fmt={effFmt} onClose={() => setSuggestFor(null)} onAdd={(s, ver) => void addSuggested(r, s, ver)} /> : null;
      })()}
      {addFor !== null && (
        <AddDialog routes={routes} fmt={effFmt} defaultRouteId={addFor} payTerms={config.data?.pay_terms ?? []} initialText={pasteText}
          onClose={() => { setAddFor(null); setPasteText(undefined); }}
          onSubmit={(target, orderIds, manual) => {
            setAddFor(null); setPasteText(undefined);
            run(async () => {
              let t = target;
              if (!t) {
                const created = await api.createRoute(vid!, scope);
                t = { variantId: created.variant_id, version: 1 };
              }
              warnProblems(await api.addOrders(t.variantId, t.version, orderIds, manual, effFmt, scope));
            }, "Dodano zlecenia.");
          }} />
      )}
      {editRoute !== null && routes.find((r) => r.route_id === editRoute) && (() => {
        const r = routes.find((x) => x.route_id === editRoute)!;
        return <Suspense fallback={<div className="modal-shade"><div className="modal"><Loading /></div></div>}>
          <RouteEditor route={r} fmt={effFmt} onClose={() => setEditRoute(null)}
            onVia={(ev) => mutate(r, (v) => api.via(r.variant_id, v, ev, effFmt, scope))}
            onRecalc={() => run(async () => { await api.recalc(r.variant_id); }, "Trasa przeliczona ponownie.")} /></Suspense>;
      })()}
      {compareRoute !== null && (
        <Suspense fallback={<div className="modal-shade"><div className="modal"><Loading /></div></div>}>
          <CompareDialog routeId={compareRoute} code={routes.find((r) => r.route_id === compareRoute)?.code ?? ""} fmt={effFmt}
            onClose={() => setCompareRoute(null)} onSelect={(variantId) => void run(() => api.activate(compareRoute, variantId), "Wybrano wariant trasy (⭐).")} /></Suspense>
      )}
      {vehiclesOpen && (
        <VehiclesDialog vehicles={vehicleList} onClose={() => setVehiclesOpen(false)}
          onSave={(d, id) => run(() => api.saveVehicle(d, id), "Zapisano pojazd.")}
          onRetire={(id) => run(() => api.retireVehicle(id), "Wycofano pojazd.")} />
      )}
      {accountsOpen && config.data && <AccountsDialog formats={config.data.formats} onClose={() => { setAccountsOpen(false); qc.invalidateQueries({ queryKey: ["session"] }); }} notify={toast} />}
      {passwordOpen && <PasswordDialog onClose={() => setPasswordOpen(false)} notify={toast} />}
      {helpOpen && <ShortcutsDialog onClose={() => setHelpOpen(false)} />}
      <div className="toasts" role="status" aria-live="polite">{toasts.map((t) => (
        <div key={t.id} className={`toast ${t.level}`}>{t.text}
          {t.action && <button className="toast-action" onClick={() => { t.action!.fn(); setToasts((x) => x.filter((y) => y.id !== t.id)); }}>{t.action.label}</button>}</div>))}</div>
    </div>
  );
}
