import { DebouncedInput } from "./DebouncedInput";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ColumnDef, ColumnFiltersState, SortingState, Table, VisibilityState,
  getCoreRowModel, getExpandedRowModel, getFilteredRowModel, getPaginationRowModel, getSortedRowModel, useReactTable,
} from "@tanstack/react-table";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownUp, CheckCircle2, ChevronDown, ChevronRight, Columns3, Download, Eye, GitCompare, GripVertical, MoreVertical, Play, Plus, RotateCcw, Rows3, Search, Star } from "lucide-react";
import { api } from "./api";
import { type DragPayload, dragHandle, getDrag, setDrag, useDrag } from "./dnd";
import { STATUS_NAMES, type RouteStatus, type TableView } from "./types";
import { ACTIONS_W, COLS, COL_BY_KEY, DCOLS, GROUPS, type Col, type DCol, displayText } from "./columns";
import { CellView, heavyHint } from "./Cells";
import { PopMenu } from "./PopMenu";
import { parsePlDate, plural } from "./format";
import { type TRow, defaultExpanded, expandable } from "./rows";

export interface RowAction { label: string; icon: "start" | "finish" | "resume"; run: () => void }

export interface TableSection { status: RouteStatus; rows: TRow[] }

interface Props {
  /** Trzy grupy tras: robocze (u góry), w trakcie, zakończone - każda z własnym nagłówkiem, odcieniem i stronicowaniem; kolumny, filtry i sortowanie są wspólne. */
  sections: TableSection[];
  onOpen: (row: TRow) => void;
  rowMenu: (row: TRow, close: () => void) => React.ReactNode;
  /** Główna akcja zmiany statusu w wierszu trasy (rozpocznij / zakończ / wznów); null = brak przycisku. */
  rowAction?: (row: TRow) => RowAction | null;
  /** Wiersz „Warianty trasy” pod rozwiniętą trasą roboczą: porównanie wariantów i nowy wariant (kopia wybranego albo pusty). */
  variants?: { onCompare: (routeId: number) => void; onNew: (routeId: number, copyFrom: number | null) => void };
  /** Eksport do Excela wszystkich tras auta (serwer); undefined = brak przycisku. */
  onExportXlsx?: () => void;
  notify?: (level: "ok" | "warn" | "err", text: string) => void;
  /** Przeciąganie: przeniesienie zlecenia na trasę, dodanie zleceń z puli, zmiana kolejności tras, utworzenie nowej trasy. */
  dnd?: {
    onMoveOrder: (p: Extract<DragPayload, { t: "order" }>, targetRouteId: number) => void;
    onAddPool: (ids: string[], targetRouteId: number) => void;
    onReorder: (routeId: number, index: number) => void;
    onNewRoute: (p: DragPayload) => void;
  };
  /** Przejście do archiwum (analizy zakończonych tras). */
  onArchive?: () => void;
}

const sortValue = (row: TRow, key: string, kind: string) => {
  const v = row.cells[key];
  if (kind === "date") return parsePlDate(v)?.getTime() ?? 0;
  if (typeof v === "number") return v;
  return displayText(v).toLowerCase();
};

/** Gotowe widoki: układ domyślny ma 27 kolumn, więc marża i koszty są za prawą krawędzią - te widoki pokazują tylko to, co dla danego zadania potrzebne. */
const PRESETS: Record<string, { label: string; show: string[] }> = {      // identyfikatory = kolumny wyświetlane (DCOLS)
  "__preset:kompakt": { label: "Kompaktowy (bez płatności i kosztów szczegółowych)", show: DCOLS.filter((d) => !d.detail).map((d) => d.id) },
  "__preset:marza": { label: "Marża i koszty", show: ["Nr trasy/zlecenia", "Skąd", "Start/Załadunek", "Frachty (€)", "Km", "Marża łącznie (€)", "Koszt razem (€)", "Paliwo (€)", "Prom/tunel (€)"] },
  "__preset:platnosci": { label: "Płatności", show: ["Nr trasy/zlecenia", "Zleceniodawca", "Dyspozytor", "Frachty (€)", "Łącznie (€)", "Płatność status"] },
};
const isPreset = (name: string) => name in PRESETS;

const SECTION_HELP: Record<RouteStatus, string> = {
  draft: "plany do uzgodnienia: warianty, zlecenia i punkty zmieniasz swobodnie",
  active: "trasy w drodze: edytujesz wybrany wariant (np. doładunki)",
  done: "historia: liczby zamrożone, zmieniasz tylko płatności - dane trafiają do archiwum",
};
const ACTION_ICONS = { start: Play, finish: CheckCircle2, resume: RotateCcw };

/** Która sekcja jest zwinięta - zapamiętane w przeglądarce (domyślnie zwinięte są tylko zakończone). */
function useCollapsed(): [Record<RouteStatus, boolean>, (s: RouteStatus) => void] {
  const [c, setC] = useState<Record<RouteStatus, boolean>>(() => {
    try { const raw = localStorage.getItem("ltl_sections"); if (raw) return { draft: false, active: false, done: true, ...JSON.parse(raw) }; } catch { /* brak dostępu do pamięci przeglądarki */ }
    return { draft: false, active: false, done: true };
  });
  const toggle = useCallback((s: RouteStatus) => setC((x) => {
    const n = { ...x, [s]: !x[s] };
    try { localStorage.setItem("ltl_sections", JSON.stringify(n)); } catch { /* jw. */ }
    return n;
  }), []);
  return [c, toggle];
}

interface Shared {
  columns: ColumnDef<TRow>[]; sorting: SortingState; filters: ColumnFiltersState; visibility: VisibilityState; globalFilter: string; pageSize: number;
  toggled: Record<string, boolean>; setToggled: (u: (t: Record<string, boolean>) => Record<string, boolean>) => void;
}

interface SectionProps extends Pick<Props, "onOpen" | "rowMenu" | "rowAction" | "variants" | "dnd" | "onArchive"> {
  status: RouteStatus; rows: TRow[]; shared: Shared; open: boolean; onToggleOpen: () => void; colCount: number;
  menu: { id: string; el: HTMLElement } | null; setMenu: (m: { id: string; el: HTMLElement } | null) => void; closeMenu: () => void;
  register: (status: RouteStatus, table: Table<TRow>) => void;
}

/** Czy wartość ma być pokazana w komórce wielowierszowej danego wiersza (puste i nieedytowalne wartości nie zajmują miejsca). */
function partShown(col: Col, t: TRow, primary: boolean): boolean {
  if (t.kind === "variant" && !t.variant?.loaded) return primary;                       // arkusz wariantu jeszcze się liczy: jedno „…”
  if (col.kind === "check" || col.key === "Dyspozytor" || col.kind === "pay" || col.kind === "term") return t.kind === "order";
  if (col.kind === "driver") return t.kind === "route";
  const v = t.cells[col.key];
  const editable = t.kind === "order" && !!(col.edit || col.data);
  return editable || primary || (v !== null && v !== undefined && v !== "");
}

/** Komórka tabeli: jedna lub kilka powiązanych wartości jedna pod drugą (np. fracht / dodatkowe / anulowanie); każda zachowuje własną edycję w komórce. */
function StackCell({ dcol, row }: { dcol: DCol; row: TRow }) {
  if (dcol.parts.length === 1) return <CellView col={COL_BY_KEY[dcol.parts[0]!]!} row={row} />;
  const lines = dcol.parts.map((key, i) => ({ col: COL_BY_KEY[key]!, primary: i === 0 })).filter(({ col, primary }) => partShown(col, row, primary));
  if (!lines.length) return <span className="muted">—</span>;
  return (
    <div className={`stack ${dcol.align === "right" ? "r" : ""}`}>
      {lines.map(({ col, primary }) => {
        const heavy = heavyHint(row, col);                                              // ciężka oferta: jasna czerwień przy LDM i wadze (nie jest wykluczana)
        return (
          <div key={col.key} className={`line k-${col.kind} ${primary ? "main" : "second"} ${heavy ? "heavy-cell" : ""}`}>
            {col.pfx && <span className={`pfx ${col.pfx === "▲" ? "pfx-l" : col.pfx === "▼" ? "pfx-u" : ""}`}>{col.pfx}</span>}
            <CellView col={col} row={row} />
            {col.sub && <span className="sfx">{col.sub}</span>}
          </div>
        );
      })}
    </div>
  );
}

/** Jedna grupa tras (robocze / w trakcie / zakończone): własna tabela react-table na wspólnych kolumnach i filtrach, własne stronicowanie i rozwinięcia. */
function Section(p: SectionProps) {
  const { status, rows, shared, open } = p;
  const [pageIndex, setPageIndex] = useState(0);
  const [overRow, setOverRow] = useState<string | null>(null);
  const drag = useDrag();
  const searching = !!shared.globalFilter || shared.filters.length > 0;
  const expanded = useMemo(() => {
    const rec: Record<string, boolean> = {};
    for (const t of expandable(rows)) rec[t.id] = shared.toggled[t.id] ?? defaultExpanded(t);
    return rec;
  }, [rows, shared.toggled]);
  const noop = useCallback(() => undefined, []);
  const table = useReactTable({
    data: rows, columns: shared.columns, getRowId: (r) => r.id, getSubRows: (r) => r.children,
    state: { sorting: shared.sorting, columnFilters: shared.filters, expanded, pagination: { pageIndex, pageSize: shared.pageSize }, columnVisibility: shared.visibility, globalFilter: shared.globalFilter },
    onSortingChange: noop, onColumnFiltersChange: noop, onExpandedChange: noop, onPaginationChange: noop, onColumnVisibilityChange: noop, onGlobalFilterChange: noop,
    globalFilterFn: (row, _id, value: string) => Object.values(row.original.cells).map((v) => displayText(v)).join(" ").toLowerCase().includes(String(value).toLowerCase()),
    getCoreRowModel: getCoreRowModel(), getExpandedRowModel: getExpandedRowModel(), getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(), getPaginationRowModel: getPaginationRowModel(),
    filterFromLeafRows: true, paginateExpandedRows: false, autoResetPageIndex: false, autoResetExpanded: false,
  });
  p.register(status, table);
  useEffect(() => setPageIndex(0), [shared.filters, shared.globalFilter, shared.pageSize]);
  const filteredTop = table.getFilteredRowModel().rows.length;       // wiersze najwyższego poziomu po filtrowaniu
  const pageCount = Math.max(1, Math.ceil(filteredTop / shared.pageSize));
  const page = Math.min(pageIndex, pageCount - 1);
  useEffect(() => { if (page !== pageIndex) setPageIndex(page); }, [page, pageIndex]);
  const canReorder = shared.sorting.length === 0 && shared.filters.length === 0 && !shared.globalFilter && status !== "done";      // przy sortowaniu i filtrach kolejność na ekranie nie jest kolejnością tras
  const accepts = (t: TRow): boolean => {
    const d = getDrag();
    if (!p.dnd || !d || t.status === "done") return false;
    if (d.t === "route") return t.kind === "route" && canReorder && d.routeId !== t.route.route_id && rows.some((r) => r.route.route_id === d.routeId);
    if (t.kind === "variant" && !t.variant?.chosen) return false;                     // upuszczać można tylko na wariant wybrany (zlecenia lądują w nim)
    if (t.kind === "order" && t.route.variant_id !== t.route.active_variant_id) return false;
    return (d.t === "order" && d.routeId !== t.route.route_id) || d.t === "pool";
  };
  const dropOn = (t: TRow) => {
    const d = getDrag();
    setOverRow(null); setDrag(null);
    if (!p.dnd || !d) return;
    if (d.t === "order") p.dnd.onMoveOrder(d, t.route.route_id);
    else if (d.t === "pool") p.dnd.onAddPool(d.ids, t.route.route_id);
    else if (d.t === "route") p.dnd.onReorder(d.routeId, rows.findIndex((r) => r.route.route_id === t.route.route_id));
  };
  const toggleRow = (id: string, now: boolean) => shared.setToggled((t) => ({ ...t, [id]: !now }));

  const shown = searching ? filteredTop > 0 : open;                  // przy wyszukiwaniu sekcje z wynikami otwierają się same (też zwinięta „Zakończone”)
  const total = rows.length;
  const from = filteredTop === 0 ? 0 : page * shared.pageSize + 1, to = Math.min(filteredTop, (page + 1) * shared.pageSize);
  return (
    <>
      <tbody className={`sec-head st-${status}`}>
        <tr><td colSpan={p.colCount}>
          <div className="sec-bar">
            <button className="chev" onClick={p.onToggleOpen} aria-expanded={shown} aria-label={`${shown ? "Zwiń" : "Rozwiń"} sekcję ${STATUS_NAMES[status]}`}>
              {shown ? <ChevronDown size={16} /> : <ChevronRight size={16} />}</button>
            <b className="sec-title">{STATUS_NAMES[status]}</b>
            <span className="sec-count" title={searching ? "Trasy spełniające filtr / wszystkie" : undefined}>{searching ? `${filteredTop} z ${total}` : total}</span>
            <span className="small muted sec-help">{SECTION_HELP[status]}</span>
            {status === "done" && p.onArchive && <button className="btn-sm sec-link" onClick={p.onArchive} title="Zakończone trasy w jednej tabeli do analiz, z eksportem do Excela">Archiwum i analizy →</button>}
          </div>
        </td></tr>
      </tbody>
      {shown && (
        <tbody className={`sec-body st-${status}`}>
          {table.getRowModel().rows.map((row) => {
            const t = row.original;
            const isOrder = t.kind === "order", isVariant = t.kind === "variant";
            const chosenSheet = t.route.variant_id === t.route.active_variant_id;
            const dragged = !!drag && ((drag.t === "order" && isOrder && drag.routeId === t.route.route_id && drag.orderId === t.orderId) || (drag.t === "route" && drag.routeId === t.route.route_id && t.kind === "route"));
            const act = t.kind === "route" ? p.rowAction?.(t) ?? null : null;
            const isOpen = !!expanded[t.id];
            const gripOrder = !!p.dnd && isOrder && status !== "done" && chosenSheet;                // zlecenia schowanych (niewybranych) wariantów i zakończonych tras nie przeciągamy
            return (
              <Fragment key={row.id}>
                <tr className={`${isOrder ? "row-child" : isVariant ? "row-variant" : "row-route"} st-${status} ${overRow === row.id && accepts(t) ? "drop-over" : ""} ${dragged ? "dragging" : ""}`}
                    onDragEnter={(e) => { if (accepts(t)) e.preventDefault(); }}
                    onDragOver={(e) => { if (accepts(t)) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; if (overRow !== row.id) setOverRow(row.id); } }}
                    onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOverRow((o) => (o === row.id ? null : o)); }}
                    onDrop={(e) => { if (accepts(t)) { e.preventDefault(); dropOn(t); } }}>
                  {row.getVisibleCells().map((cell) => {
                    const dcol = cell.column.columnDef.meta as DCol;
                    const first = cell.column.id === DCOLS[0].id;
                    return (
                      <td key={cell.id} data-label={first ? undefined : dcol.label} className={`${first ? "sticky-l" : ""} ${dcol.align === "right" ? "r" : ""} g-${dcol.group}`}>
                        {first ? (
                          <div className="first-wrap">
                            {first && row.depth > 0 && <span className="indent" style={{ width: row.depth * 12 }} />}
                            {first && p.dnd && (gripOrder || (t.kind === "route" && canReorder)) && (
                              <span className="grip" {...dragHandle(isOrder ? { t: "order", routeId: t.route.route_id, variantId: t.route.variant_id, orderId: t.orderId! } : { t: "route", routeId: t.route.route_id },
                                                                    isOrder ? `Zlecenie ${t.orderId}` : `Trasa ${t.route.code}`)}
                                    title={isOrder ? "Przeciągnij na inną trasę, aby przenieść zlecenie" : "Przeciągnij na inną trasę, aby zmienić kolejność tras"}
                                    aria-label={isOrder ? `Przeciągnij zlecenie ${t.orderId}` : `Przeciągnij trasę ${t.route.code}`}><GripVertical size={14} /></span>
                            )}
                            {first && !isOrder && (
                              <button className="chev" onClick={() => toggleRow(t.id, isOpen)} disabled={!row.getCanExpand()}
                                      aria-label={`${isOpen ? "Zwiń" : "Rozwiń"} ${isVariant ? `zlecenia wariantu ${t.variant!.label}` : status === "draft" ? `warianty trasy ${t.route.code}` : `zlecenia trasy ${t.route.code}`}`} aria-expanded={isOpen}>
                                {isOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                              </button>
                            )}
                            {first && isOrder && <span className="tree-line" />}
                            <span className="first-cell"><StackCell dcol={dcol} row={t} /></span>
                          </div>
                        ) : <span className="stack-cell"><StackCell dcol={dcol} row={t} /></span>}
                      </td>
                    );
                  })}
                  <td className="sticky-r actions">
                    {act && (() => { const Icon = ACTION_ICONS[act.icon]; return (
                      <button className={`icon-btn sm status-act ${act.icon}`} title={act.label} aria-label={`${act.label}: ${t.route.code}`} onClick={act.run}><Icon size={15} /></button>); })()}
                    <button className="icon-btn sm" title={isVariant ? "Szczegóły wariantu" : "Szczegóły trasy"} aria-label={isVariant ? `Szczegóły wariantu ${t.variant!.label}` : undefined} onClick={() => p.onOpen(t)}><Eye size={15} /></button>
                    <button className="icon-btn sm" title="Więcej" aria-label={`Więcej akcji: ${isOrder ? `zlecenie ${t.orderId}` : isVariant ? `wariant ${t.variant!.label}` : `trasa ${t.route.code}`}`} aria-haspopup="menu"
                            aria-expanded={p.menu?.id === row.id} onClick={(e) => { const el = e.currentTarget; p.setMenu(p.menu?.id === row.id ? null : { id: row.id, el }); }}><MoreVertical size={15} /></button>
                    {p.menu?.id === row.id && <PopMenu anchor={p.menu.el} onClose={p.closeMenu} label="Akcje trasy">{p.rowMenu(t, p.closeMenu)}</PopMenu>}
                  </td>
                </tr>
                {t.kind === "route" && status === "draft" && isOpen && p.variants && (
                  <tr className="row-vhead st-draft">
                    <td colSpan={p.colCount}>
                      <div className="vhead-inner">
                        <b>Warianty trasy {t.route.code}</b>
                        <span className="small muted">({t.route.variants.length})</span>
                        <button className="btn-sm" disabled={t.route.variants.length < 2} onClick={() => p.variants!.onCompare(t.route.route_id)}
                                title={t.route.variants.length < 2 ? "Trasa ma jeden wariant - dodaj drugi, aby je porównać" : "Zalety i wady wariantów tej trasy: tabela i wykresy"}>
                          <GitCompare size={13} /> Porównaj warianty</button>
                        <button className="btn-sm" onClick={() => p.variants!.onNew(t.route.route_id, t.route.active_variant_id)} title="Nowy wariant jako kopia wybranego (⭐) - zmienisz w nim zlecenia lub kolejność"><Plus size={13} /> Nowy wariant (kopia wybranego)</button>
                        <button className="btn-sm" onClick={() => p.variants!.onNew(t.route.route_id, null)} title="Pusty wariant - dodasz do niego zlecenia z listy wyszukiwania (warianty możesz też wysłać z Symulatora)">Pusty wariant</button>
                        <span className="small muted vhead-tip">⭐ = wariant wybrany · kliknij nazwę, aby ją zmienić</span>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
          {table.getRowModel().rows.length === 0 && (
            <tr><td colSpan={p.colCount} className="empty sec-empty">{searching ? "Brak tras spełniających filtr." : status === "draft" ? "Brak tras roboczych." : status === "active" ? "Żadna trasa nie jest w trakcie - rozpocznij trasę roboczą przyciskiem ▶ w jej wierszu." : "Brak zakończonych tras."}</td></tr>
          )}
        </tbody>
      )}
      {shown && filteredTop > shared.pageSize && (
        <tbody className={`sec-foot st-${status}`}>
          <tr><td colSpan={p.colCount}>
            <div className="sec-pager">
              <button className="btn-sm" disabled={page === 0} onClick={() => setPageIndex(page - 1)}>Poprzednia</button>
              <span className="small">{STATUS_NAMES[status]}: strona {page + 1} z {pageCount} (wpisy {from}–{to} z {filteredTop})</span>
              <button className="btn-sm" disabled={page >= pageCount - 1} onClick={() => setPageIndex(page + 1)}>Następna</button>
            </div>
          </td></tr>
        </tbody>
      )}
    </>
  );
}

export function RoutesTable({ sections, onOpen, rowMenu, rowAction, variants, onExportXlsx, notify, dnd, onArchive }: Props) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const [filters, setFilters] = useState<ColumnFiltersState>([]);
  const [toggled, setToggled] = useState<Record<string, boolean>>({});          // ręczne rozwinięcia i zwinięcia wierszy (reszta wg ``defaultExpanded``)
  const [pageSize, setPageSize] = useState(25);
  const [visibility, setVisibility] = useState<VisibilityState>(() => (window.innerWidth < 1500 ? Object.fromEntries(DCOLS.filter((d) => d.detail).map((d) => [d.id, false])) : {}));        // wąskie okno: bez szczegółów kosztów (cała tabela mieści się bez przewijania)
  const [collapsed, toggleSection] = useCollapsed();
  const [colAnchor, setColAnchor] = useState<HTMLElement | null>(null);       // menu „Kolumny” i „Eksport” (kotwica = przycisk)
  const [expAnchor, setExpAnchor] = useState<HTMLElement | null>(null);
  const closeCol = useCallback(() => setColAnchor(null), []);
  const closeExp = useCallback(() => setExpAnchor(null), []);
  const [viewName, setViewName] = useState(() => (window.innerWidth < 1500 ? "__preset:kompakt" : ""));
  const qc = useQueryClient();
  const views = useQuery({ queryKey: ["views"], queryFn: api.views });
  const [defaultApplied, setDefaultApplied] = useState(false);
  const applyView = (v: TableView) => {
    setVisibility(v.visibility ?? {}); setFilters((v.filters ?? []) as ColumnFiltersState); setSorting((v.sorting ?? []) as SortingState);
    setPageSize(v.pageSize || 25);
  };
  const current = (): TableView => ({ visibility, filters: filters as TableView["filters"], sorting: sorting as TableView["sorting"], pageSize });
  useEffect(() => {                                         // widok domyślny stosujemy raz, po wejściu na stronę
    if (defaultApplied || !views.data) return;
    setDefaultApplied(true);
    const d = views.data.find((v) => v.is_default);
    if (d) { applyView(d.data); setViewName(d.name); }
  }, [views.data]);   // eslint-disable-line react-hooks/exhaustive-deps
  const viewAct = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); await qc.invalidateQueries({ queryKey: ["views"] }); notify?.("ok", ok); } catch (e) { notify?.("err", e instanceof Error ? e.message : String(e)); }
  };
  const saveView = () => {
    const name = prompt("Nazwa widoku (kolumny, filtry i sortowanie zapiszą się dla Twojego konta):", isPreset(viewName) ? "" : viewName || "");
    if (name && name.trim()) viewAct(async () => { const r = await api.saveView(name.trim(), current(), false); setViewName(r.name); }, "Zapisano widok.");
  };
  const [menu, setMenu] = useState<{ id: string; el: HTMLElement } | null>(null);       // otwarte menu „Więcej” wiersza (przycisk jest kotwicą)
  const closeMenu = useCallback(() => setMenu(null), []);
  const [globalFilter, setGlobalFilter] = useState("");
  const [overNew, setOverNew] = useState(false);
  const drag = useDrag();

  const columns = useMemo<ColumnDef<TRow>[]>(() => DCOLS.map((d) => ({
    id: d.id,
    header: d.label,
    accessorFn: (r) => sortValue(r, d.id, COL_BY_KEY[d.id]!.kind),
    filterFn: (r, _id, value: string) => d.parts.map((k) => displayText(r.original.cells[k])).join(" ").toLowerCase().includes(String(value).toLowerCase()),
    size: d.width,
    meta: d,
  })), []);

  // nagłówek wspólny dla wszystkich sekcji: tabela bez wierszy, ale z tym samym stanem kolumn, sortowania i filtrów
  const empty = useMemo<TRow[]>(() => [], []);
  const head = useReactTable({
    data: empty, columns, state: { sorting, columnFilters: filters, columnVisibility: visibility },
    onSortingChange: setSorting, onColumnFiltersChange: setFilters, onColumnVisibilityChange: setVisibility, getCoreRowModel: getCoreRowModel(),
  });
  const tables = useRef<Partial<Record<RouteStatus, Table<TRow>>>>({});
  const register = useCallback((s: RouteStatus, t: Table<TRow>) => { tables.current[s] = t; }, []);

  const exportCsv = () => {
    const cols = head.getVisibleLeafColumns().flatMap((c) => (c.columnDef.meta as DCol).parts.map((k) => ({ id: k, label: COL_BY_KEY[k]!.label })));
    const esc = (v: unknown) => {
      let t = typeof v === "number" ? String(v).replace(".", ",") : v === null || v === undefined ? "" : typeof v === "boolean" ? (v ? "TAK" : "") : String(v);
      if (typeof v === "string" && /^[=+\-@\t\r]/.test(t)) t = `'${t}`;          // dane z ofert są niezaufane: Excel nie może wykonać ich jak formuły
      return /[;"\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
    };
    const lines = [([...cols.map((c) => c.label), "Status"]).map(esc).join(";")];       // status trasy na końcu: pierwsze kolumny jak dotąd
    for (const s of sections) {
      const tb = tables.current[s.status];
      if (!tb) continue;
      const walk = (x: ReturnType<Table<TRow>["getSortedRowModel"]>["rows"][number]) => {
        const t = x.original;
        lines.push([...cols.map((c) => (c.id === COLS[0].key && t.kind === "variant" ? `Wariant: ${t.variant!.label}` : t.cells[c.id])), STATUS_NAMES[s.status]].map(esc).join(";"));
        x.subRows.forEach(walk);
      };
      tb.getSortedRowModel().rows.forEach(walk);
    }
    const blob = new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `trasy_widok_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const all = useMemo(() => sections.flatMap((s) => expandable(s.rows)), [sections]);
  const allExpanded = all.length > 0 && all.every((t) => toggled[t.id] ?? defaultExpanded(t));
  const visibleCols = head.getVisibleLeafColumns();
  const totalWidth = visibleCols.reduce((s, c) => s + c.getSize(), 0) + ACTIONS_W;
  const colCount = visibleCols.length + 1;
  const counts = Object.fromEntries(sections.map((s) => [s.status, s.rows.length])) as Record<RouteStatus, number>;
  const shared: Shared = { columns, sorting, filters, visibility, globalFilter, pageSize, toggled, setToggled };

  return (
    <div className="card">
      <div className="card-head">
        <span className="small" aria-label="Liczba tras">{counts.draft} {plural(counts.draft, "trasa robocza", "trasy robocze", "tras roboczych")} · {counts.active} w trakcie · {counts.done} {plural(counts.done, "zakończona", "zakończone", "zakończonych")}</span>
        <div className="toolbar">
          <div className="filter global" title="Szukaj w całej tabeli (skrót: /)">
            <Search size={13} />
            <DebouncedInput id="global-search" placeholder="Szukaj w trasach i zleceniach…" aria-label="Szukaj w trasach i zleceniach" value={globalFilter}
                            onCommit={(v) => setGlobalFilter(v)} />
          </div>
          <span className="sep" />
          <span className="small">Widok</span>
          <select className="sel" value={viewName} title="Zapisane widoki tabeli (kolumny, filtry, sortowanie)"
                  onChange={(e) => {
                    const name = e.target.value, v = views.data?.find((x) => x.name === name);
                    setViewName(name);
                    if (isPreset(name)) { setVisibility(Object.fromEntries(DCOLS.filter((d) => !PRESETS[name]!.show.includes(d.id)).map((d) => [d.id, false]))); setFilters([]); setSorting([]); }
                    else if (v) applyView(v.data); else { setVisibility({}); setFilters([]); setSorting([]); }
                  }}>
            <option value="">— pełny układ (wszystkie kolumny) —</option>
            <optgroup label="Gotowe widoki">{Object.entries(PRESETS).map(([k, pr]) => <option key={k} value={k}>{pr.label}</option>)}</optgroup>
            {!!views.data?.length && <optgroup label="Moje widoki">{views.data.map((v) => <option key={v.name} value={v.name}>{v.is_default ? "★ " : ""}{v.name}</option>)}</optgroup>}
          </select>
          <button className="btn-sm" onClick={saveView} title="Zapisz bieżące kolumny, filtry i sortowanie jako widok">{viewName && !isPreset(viewName) ? "Zapisz widok…" : "Zapisz jako widok…"}</button>
          {viewName && !isPreset(viewName) && (
            <>
              <button className="icon-btn sm" title="Ustaw jako widok startowy (stosowany po wejściu na stronę)"
                      onClick={() => viewAct(() => api.defaultView(views.data?.find((v) => v.name === viewName)?.is_default ? null : viewName), "Zmieniono widok startowy.")}>
                <Star size={14} className={views.data?.find((v) => v.name === viewName)?.is_default ? "star" : ""} /></button>
              <button className="btn-sm" onClick={() => confirm(`Usunąć widok „${viewName}”?`) && viewAct(async () => { await api.deleteView(viewName); setViewName(""); }, "Usunięto widok.")}>Usuń</button>
            </>
          )}
          <span className="sep" />
          <button className={`btn-sm ${expAnchor ? "on" : ""}`} aria-haspopup="menu" aria-expanded={!!expAnchor}
                  onClick={(e) => { const el = e.currentTarget; setExpAnchor(expAnchor ? null : el); }}><Download size={14} /> Eksport</button>
          {expAnchor && (
            <PopMenu anchor={expAnchor} onClose={closeExp} label="Eksport">
              {onExportXlsx && <button className="menu-item" onClick={() => { closeExp(); onExportXlsx(); }}>Excel (.xlsx) - wszystkie trasy auta (też zakończone)</button>}
              <button className="menu-item" onClick={() => { closeExp(); exportCsv(); }}>CSV - bieżący widok (filtry i kolumny)</button>
            </PopMenu>
          )}
          <span className="sep" />
          <span className="small">Wierszy na stronę</span>
          <select className="sel" value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))}>
            {[10, 25, 50, 100].map((n) => <option key={n}>{n}</option>)}
          </select>
          <button className="icon-btn" title={allExpanded ? "Zwiń zlecenia" : "Rozwiń zlecenia"} aria-label={allExpanded ? "Zwiń zlecenia" : "Rozwiń zlecenia"}
                  onClick={() => setToggled(Object.fromEntries(all.map((t) => [t.id, !allExpanded])))}>
            <Rows3 size={16} />
          </button>
          <button className={`icon-btn ${colAnchor ? "on" : ""}`} title="Kolumny" aria-label="Wybór kolumn" aria-haspopup="menu" aria-expanded={!!colAnchor}
                  onClick={(e) => { const el = e.currentTarget; setColAnchor(colAnchor ? null : el); }}><Columns3 size={16} /></button>
          {colAnchor && (
            <PopMenu anchor={colAnchor} onClose={closeCol} label="Kolumny tabeli">
              {head.getAllLeafColumns().map((c) => (
                <label key={c.id} className="pop-item">
                  <input type="checkbox" checked={c.getIsVisible()} disabled={c.id === COLS[0].key} onChange={c.getToggleVisibilityHandler()} /> {(c.columnDef.meta as DCol).label}
                </label>
              ))}
            </PopMenu>
          )}
        </div>
      </div>
      {dnd && drag && drag.t !== "route" && (
        <div className={`drop-new ${overNew ? "over" : ""}`} role="region" aria-label="Utwórz nową trasę"
             onDragOver={(e) => { e.preventDefault(); setOverNew(true); }} onDragLeave={() => setOverNew(false)}
             onDrop={(e) => { e.preventDefault(); setOverNew(false); const p = getDrag(); setDrag(null); if (p && p.t !== "route") dnd.onNewRoute(p); }}>
          <Plus size={15} /> Upuść tutaj, aby utworzyć nową trasę
        </div>
      )}
      <div className="legend-rows small" aria-label="Poziomy tabeli">
        <span><i className="lv lv-route" /> trasa</span><span><i className="lv lv-variant" /> wariant trasy</span><span><i className="lv lv-order" /> zlecenie</span>
        <span className="muted">Wartości powiązane (np. fracht, dodatkowe, anulowanie) są w jednej komórce jedna pod drugą.</span>
      </div>
      <div className="table-scroll">
        <table className="grid" style={{ width: "100%", minWidth: totalWidth }}>
          <colgroup>
            {visibleCols.map((c) => <col key={c.id} style={{ width: c.getSize() }} />)}
            <col style={{ width: ACTIONS_W }} />
          </colgroup>
          <thead>
            <tr className="h-groups" aria-hidden="true">
              {(() => {
                const bands: { g: DCol["group"]; n: number }[] = [];
                for (const c of visibleCols) { const g = (c.columnDef.meta as DCol).group; if (bands.length && bands[bands.length - 1]!.g === g) bands[bands.length - 1]!.n += 1; else bands.push({ g, n: 1 }); }
                return bands.map((x, i) => <th key={i} colSpan={x.n} className={`grp g-${x.g}`}>{GROUPS[x.g]}</th>);
              })()}
              <th className="grp sticky-r" />
            </tr>
            <tr className="h-labels">
              {head.getHeaderGroups()[0].headers.map((h) => {
                const col = h.column.columnDef.meta as DCol;
                const sorted = h.column.getIsSorted();
                return <th key={h.id} onClick={h.column.getToggleSortingHandler()} title={col.hint ? `${col.hint}\n\nKliknij, aby sortować` : "Kliknij, aby sortować"}
                           className={`${h.id === COLS[0].key ? "sticky-l" : ""} ${col.align === "right" ? "r" : ""} g-${col.group} sortable`}>
                  {col.label}
                  {sorted && <span className="sort-ind">{sorted === "asc" ? " ▲" : " ▼"}</span>}</th>;
              })}
              <th className="sticky-r actions-h" />
            </tr>
            <tr className="h-filters">
              {head.getHeaderGroups()[0].headers.map((h) => (
                <th key={h.id} className={h.id === COLS[0].key ? "sticky-l" : ""}>
                  {/* wąskie kolumny: bez ikon w polu filtra (inaczej placeholder jest ucięty); sortuje klik w nagłówek */}
                  <div className={`filter ${h.getSize() < 140 ? "narrow" : ""}`}>
                    {h.getSize() >= 140 && <Search size={13} />}
                    <DebouncedInput placeholder={h.getSize() < 140 ? "Filtr" : "Wszystko"} value={(h.column.getFilterValue() as string) ?? ""} onCommit={(v) => h.column.setFilterValue(v || undefined)} />
                    {h.getSize() >= 140 && (
                      <button className={`sort ${h.column.getIsSorted() ? "on" : ""}`} title="Sortuj" onClick={h.column.getToggleSortingHandler()}>
                        <ArrowDownUp size={13} />
                      </button>
                    )}
                  </div>
                </th>
              ))}
              <th className="sticky-r" />
            </tr>
          </thead>
          {sections.map((s) => (
            <Section key={s.status} status={s.status} rows={s.rows} shared={shared} open={!collapsed[s.status]} onToggleOpen={() => toggleSection(s.status)} colCount={colCount}
                     onOpen={onOpen} rowMenu={rowMenu} rowAction={rowAction} variants={variants} dnd={dnd} onArchive={onArchive}
                     menu={menu} setMenu={setMenu} closeMenu={closeMenu} register={register} />
          ))}
        </table>
      </div>
    </div>
  );
}
