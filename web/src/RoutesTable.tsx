import { DebouncedInput } from "./DebouncedInput";
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import {
  ColumnDef, ColumnFiltersState, ExpandedState, PaginationState, SortingState, VisibilityState,
  getCoreRowModel, getExpandedRowModel, getFilteredRowModel, getPaginationRowModel, getSortedRowModel, useReactTable,
} from "@tanstack/react-table";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownUp, ChevronDown, ChevronRight, Columns3, Download, Eye, GripVertical, MoreVertical, Plus, Rows3, Search, Star } from "lucide-react";
import { api } from "./api";
import { type DragPayload, dragHandle, getDrag, setDrag, useDrag } from "./dnd";
import type { TableView } from "./types";
import { COLS, displayText } from "./columns";
import { CellView } from "./Cells";
import { PopMenu } from "./PopMenu";
import { parsePlDate } from "./format";
import type { TRow } from "./rows";

interface Props {
  rows: TRow[];
  onOpen: (row: TRow) => void;
  rowMenu: (row: TRow, close: () => void) => React.ReactNode;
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
}

const sortValue = (row: TRow, key: string, kind: string) => {
  const v = row.cells[key];
  if (kind === "date") return parsePlDate(v)?.getTime() ?? 0;
  if (typeof v === "number") return v;
  return displayText(v).toLowerCase();
};

/** Gotowe widoki: układ domyślny ma 27 kolumn, więc marża i koszty są za prawą krawędzią - te widoki pokazują tylko to, co dla danego zadania potrzebne. */
const PRESETS: Record<string, { label: string; show: string[] }> = {      // suma szerokości kolumn musi mieścić się na ekranie ok. 1300 px (test_usability.py)
  "__preset:marza": { label: "Marża i koszty", show: ["Nr trasy/zlecenia", "Skąd", "Dokąd", "Dni trasy", "Start/Załadunek", "Frachty (€)", "Km", "Marża €/km", "Marża łącznie (€)", "Koszt razem (€)"] },
  "__preset:platnosci": { label: "Płatności", show: ["Nr trasy/zlecenia", "Zleceniodawca", "Frachty (€)", "Łącznie (€)", "Dyspozytor", "Płatność status", "Termin płatności", "Płatność do"] },
};
const isPreset = (name: string) => name in PRESETS;

export function RoutesTable({ rows, onOpen, rowMenu, onExportXlsx, notify, dnd }: Props) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const [filters, setFilters] = useState<ColumnFiltersState>([]);
  const [expanded, setExpanded] = useState<ExpandedState>(true);
  const [pagination, setPagination] = useState<PaginationState>({ pageIndex: 0, pageSize: 25 });
  const [visibility, setVisibility] = useState<VisibilityState>({});        // domyślnie wszystkie kolumny arkusza
  const [colAnchor, setColAnchor] = useState<HTMLElement | null>(null);       // menu „Kolumny” i „Eksport” (kotwica = przycisk)
  const [expAnchor, setExpAnchor] = useState<HTMLElement | null>(null);
  const closeCol = useCallback(() => setColAnchor(null), []);
  const closeExp = useCallback(() => setExpAnchor(null), []);
  const [viewName, setViewName] = useState("");
  const qc = useQueryClient();
  const views = useQuery({ queryKey: ["views"], queryFn: api.views });
  const [defaultApplied, setDefaultApplied] = useState(false);
  const applyView = (v: TableView) => {
    setVisibility(v.visibility ?? {}); setFilters((v.filters ?? []) as ColumnFiltersState); setSorting((v.sorting ?? []) as SortingState);
    setPagination({ pageIndex: 0, pageSize: v.pageSize || 25 });
  };
  const current = (): TableView => ({ visibility, filters: filters as TableView["filters"], sorting: sorting as TableView["sorting"], pageSize: pagination.pageSize });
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
  const [overRow, setOverRow] = useState<string | null>(null);
  const [overNew, setOverNew] = useState(false);
  const drag = useDrag();
  const canReorder = sorting.length === 0 && filters.length === 0 && !globalFilter;          // przy sortowaniu i filtrach kolejność na ekranie nie jest kolejnością tras
  const accepts = (t: TRow): boolean => {
    const d = getDrag();
    return !!dnd && !!d && (
      (d.t === "order" && d.routeId !== t.route.route_id) || d.t === "pool" ||
      (d.t === "route" && t.kind === "route" && canReorder && d.routeId !== t.route.route_id));
  };
  const dropOn = (t: TRow) => {
    const p = getDrag();
    setOverRow(null); setDrag(null);
    if (!dnd || !p) return;
    if (p.t === "order") dnd.onMoveOrder(p, t.route.route_id);
    else if (p.t === "pool") dnd.onAddPool(p.ids, t.route.route_id);
    else if (p.t === "route") dnd.onReorder(p.routeId, rows.findIndex((r) => r.route.route_id === t.route.route_id));
  };

  const columns = useMemo<ColumnDef<TRow>[]>(() => COLS.map((c) => ({
    id: c.key,
    header: c.label,
    accessorFn: (r) => sortValue(r, c.key, c.kind),
    filterFn: (r, _id, value: string) => displayText(r.original.cells[c.key]).toLowerCase().includes(String(value).toLowerCase()),
    size: c.width,
    meta: c,
  })), []);

  const table = useReactTable({
    data: rows, columns, getRowId: (r) => r.id, getSubRows: (r) => r.children,
    state: { sorting, columnFilters: filters, expanded, pagination, columnVisibility: visibility, globalFilter },
    onGlobalFilterChange: setGlobalFilter,
    globalFilterFn: (row, _id, value: string) => Object.values(row.original.cells).map((v) => displayText(v)).join(" ").toLowerCase().includes(String(value).toLowerCase()),
    onSortingChange: setSorting, onColumnFiltersChange: setFilters, onExpandedChange: setExpanded,
    onPaginationChange: setPagination, onColumnVisibilityChange: setVisibility,
    getCoreRowModel: getCoreRowModel(), getExpandedRowModel: getExpandedRowModel(), getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(), getPaginationRowModel: getPaginationRowModel(),
    filterFromLeafRows: true, paginateExpandedRows: false, autoResetPageIndex: false, autoResetExpanded: false,
  });

  const exportCsv = () => {
    const cols = table.getVisibleLeafColumns();
    const esc = (v: unknown) => {
      const t = typeof v === "number" ? String(v).replace(".", ",") : v === null || v === undefined ? "" : typeof v === "boolean" ? (v ? "TAK" : "") : String(v);
      return /[;"\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
    };
    const lines = [cols.map((c) => esc((c.columnDef.meta as typeof COLS[number]).label)).join(";")];
    for (const r of table.getSortedRowModel().rows) {
      const walk = (x: typeof r) => { lines.push(cols.map((c) => esc(x.original.cells[c.id])).join(";")); x.subRows.forEach(walk); };
      walk(r);
    }
    const blob = new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `trasy_widok_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const total = rows.length;
  const filteredTop = table.getFilteredRowModel().rows.length;       // wiersze najwyższego poziomu po filtrowaniu
  const from = filteredTop === 0 ? 0 : pagination.pageIndex * pagination.pageSize + 1;
  const to = Math.min(filteredTop, (pagination.pageIndex + 1) * pagination.pageSize);
  const allExpanded = expanded === true;
  const visibleCols = table.getVisibleLeafColumns();
  const totalWidth = visibleCols.reduce((s, c) => s + c.getSize(), 0) + 90;

  return (
    <div className="card">
      <div className="card-head">
        <span className="small">Wyświetlanie {from} do {to} z {filteredTop} {filteredTop === total ? "wpisów" : `wpisów (z ${total})`}</span>
        <div className="toolbar">
          <div className="filter global" title="Szukaj w całej tabeli (skrót: /)">
            <Search size={13} />
            <DebouncedInput id="global-search" placeholder="Szukaj w trasach i zleceniach…" aria-label="Szukaj w trasach i zleceniach" value={globalFilter}
                            onCommit={(v) => { setGlobalFilter(v); setPagination((p) => ({ ...p, pageIndex: 0 })); }} />
          </div>
          <span className="sep" />
          <span className="small">Widok</span>
          <select className="sel" value={viewName} title="Zapisane widoki tabeli (kolumny, filtry, sortowanie)"
                  onChange={(e) => {
                    const name = e.target.value, v = views.data?.find((x) => x.name === name);
                    setViewName(name);
                    if (isPreset(name)) { setVisibility(Object.fromEntries(COLS.filter((c) => !PRESETS[name]!.show.includes(c.key)).map((c) => [c.key, false]))); setFilters([]); setSorting([]); setPagination((p) => ({ ...p, pageIndex: 0 })); }
                    else if (v) applyView(v.data); else { setVisibility({}); setFilters([]); setSorting([]); }
                  }}>
            <option value="">— domyślny układ (wszystkie kolumny) —</option>
            <optgroup label="Gotowe widoki">{Object.entries(PRESETS).map(([k, p]) => <option key={k} value={k}>{p.label}</option>)}</optgroup>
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
              {onExportXlsx && <button className="menu-item" onClick={() => { closeExp(); onExportXlsx(); }}>Excel (.xlsx) - wszystkie trasy auta</button>}
              <button className="menu-item" onClick={() => { closeExp(); exportCsv(); }}>CSV - bieżący widok (filtry i kolumny)</button>
            </PopMenu>
          )}
          <span className="sep" />
          <span className="small">Wierszy na stronę</span>
          <select className="sel" value={pagination.pageSize} onChange={(e) => setPagination({ pageIndex: 0, pageSize: Number(e.target.value) })}>
            {[10, 25, 50, 100].map((n) => <option key={n}>{n}</option>)}
          </select>
          <button className="icon-btn" title={allExpanded ? "Zwiń zlecenia" : "Rozwiń zlecenia"} onClick={() => setExpanded(allExpanded ? {} : true)}>
            <Rows3 size={16} />
          </button>
          <button className={`icon-btn ${colAnchor ? "on" : ""}`} title="Kolumny" aria-label="Wybór kolumn" aria-haspopup="menu" aria-expanded={!!colAnchor}
                  onClick={(e) => { const el = e.currentTarget; setColAnchor(colAnchor ? null : el); }}><Columns3 size={16} /></button>
          {colAnchor && (
            <PopMenu anchor={colAnchor} onClose={closeCol} label="Kolumny tabeli">
              {table.getAllLeafColumns().map((c) => (
                <label key={c.id} className="pop-item">
                  <input type="checkbox" checked={c.getIsVisible()} disabled={c.id === COLS[0].key} onChange={c.getToggleVisibilityHandler()} /> {(c.columnDef.meta as typeof COLS[number]).label}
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
      <div className="table-scroll">
        <table className="grid" style={{ width: totalWidth }}>
          <thead>
            <tr className="h-labels">
              {table.getHeaderGroups()[0].headers.map((h) => {
                const col = h.column.columnDef.meta as typeof COLS[number];
                const sorted = h.column.getIsSorted();
                // <wbr> po „/" pozwala zawinąć długie nagłówki (START/ZAŁADUNEK) zamiast je uciąć; klik w nagłówek = sortowanie
                return <th key={h.id} style={{ width: h.getSize() }} onClick={h.column.getToggleSortingHandler()} title={col.hint ? `${col.hint}\n\nKliknij, aby sortować` : "Kliknij, aby sortować"}
                           className={`${h.id === COLS[0].key ? "sticky-l" : ""} ${col.align === "right" ? "r" : ""} sortable`}>
                  {col.label.split("/").map((part, i, a) => <Fragment key={i}>{part}{i < a.length - 1 && <>/<wbr /></>}</Fragment>)}
                  {sorted && <span className="sort-ind">{sorted === "asc" ? " ▲" : " ▼"}</span>}</th>;
              })}
              <th className="sticky-r actions-h" style={{ width: 90 }} />
            </tr>
            <tr className="h-filters">
              {table.getHeaderGroups()[0].headers.map((h) => (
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
          <tbody>
            {table.getRowModel().rows.map((row) => {
              const t = row.original;
              const childRow = t.kind === "order";
              return (
                <tr key={row.id} className={`${childRow ? "row-child" : "row-route"} ${overRow === row.id && accepts(t) ? "drop-over" : ""} ${drag && ((drag.t === "order" && childRow && drag.routeId === t.route.route_id && drag.orderId === t.orderId) || (drag.t === "route" && drag.routeId === t.route.route_id && !childRow)) ? "dragging" : ""}`}
                    onDragEnter={(e) => { if (accepts(t)) e.preventDefault(); }}
                    onDragOver={(e) => { if (accepts(t)) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; if (overRow !== row.id) setOverRow(row.id); } }}
                    onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOverRow((o) => (o === row.id ? null : o)); }}
                    onDrop={(e) => { if (accepts(t)) { e.preventDefault(); dropOn(t); } }}>
                  {row.getVisibleCells().map((cell) => {
                    const col = cell.column.columnDef.meta as typeof COLS[number];
                    const first = cell.column.id === COLS[0].key;
                    return (
                      <td key={cell.id} className={`${first ? "sticky-l" : ""} ${col.align === "right" ? "r" : ""}`}>
                        {first && dnd && (childRow || canReorder) && (
                          <span className="grip" {...dragHandle(childRow ? { t: "order", routeId: t.route.route_id, variantId: t.route.variant_id, orderId: t.orderId! } : { t: "route", routeId: t.route.route_id },
                                                                childRow ? `Zlecenie ${t.orderId}` : `Trasa ${t.route.code}`)}
                                title={childRow ? "Przeciągnij na inną trasę, aby przenieść zlecenie" : "Przeciągnij na inną trasę, aby zmienić kolejność tras"}
                                aria-label={childRow ? `Przeciągnij zlecenie ${t.orderId}` : `Przeciągnij trasę ${t.route.code}`}><GripVertical size={14} /></span>
                        )}
                        {first && !childRow && (
                          <button className="chev" onClick={row.getToggleExpandedHandler()} disabled={!row.getCanExpand()}
                                  aria-label={`${row.getIsExpanded() ? "Zwiń" : "Rozwiń"} zlecenia trasy ${t.route.code}`} aria-expanded={row.getIsExpanded()}>
                            {row.getIsExpanded() ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                          </button>
                        )}
                        {first && childRow && <span className="tree-line" />}
                        <span className={first ? "first-cell" : ""}><CellView col={col} row={t} /></span>
                      </td>
                    );
                  })}
                  <td className="sticky-r actions">
                    <button className="icon-btn sm" title="Szczegóły trasy" onClick={() => onOpen(t)}><Eye size={15} /></button>
                    <button className="icon-btn sm" title="Więcej" aria-label={`Więcej akcji: ${childRow ? `zlecenie ${t.orderId}` : `trasa ${t.route.code}`}`} aria-haspopup="menu"
                            aria-expanded={menu?.id === row.id} onClick={(e) => { const el = e.currentTarget; setMenu(menu?.id === row.id ? null : { id: row.id, el }); }}><MoreVertical size={15} /></button>
                    {menu?.id === row.id && <PopMenu anchor={menu.el} onClose={closeMenu} label="Akcje trasy">{rowMenu(t, closeMenu)}</PopMenu>}
                  </td>
                </tr>
              );
            })}
            {table.getRowModel().rows.length === 0 && (
              <tr><td colSpan={visibleCols.length + 1} className="empty">Brak tras do wyświetlenia.</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {filteredTop > pagination.pageSize && (
        <div className="card-foot">
          <button className="btn-sm" disabled={!table.getCanPreviousPage()} onClick={() => table.previousPage()}>Poprzednia</button>
          <span className="small">Strona {pagination.pageIndex + 1} z {table.getPageCount()}</span>
          <button className="btn-sm" disabled={!table.getCanNextPage()} onClick={() => table.nextPage()}>Następna</button>
        </div>
      )}
    </div>
  );
}
