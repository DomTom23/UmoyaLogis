import { Fragment, useEffect, useMemo, useState } from "react";
import {
  ColumnDef, ColumnFiltersState, ExpandedState, PaginationState, SortingState, VisibilityState, flexRender,
  getCoreRowModel, getExpandedRowModel, getFilteredRowModel, getPaginationRowModel, getSortedRowModel, useReactTable,
} from "@tanstack/react-table";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownUp, ChevronDown, ChevronRight, Columns3, Download, Eye, MoreVertical, Rows3, Search, Star } from "lucide-react";
import { api } from "./api";
import type { TableView } from "./types";
import { COLS, displayText } from "./columns";
import { CellView } from "./Cells";
import { parsePlDate } from "./format";
import type { TRow } from "./rows";

interface Props {
  rows: TRow[];
  onOpen: (row: TRow) => void;
  rowMenu: (row: TRow, close: () => void) => React.ReactNode;
  /** Eksport do Excela wszystkich tras auta (serwer); undefined = brak przycisku. */
  onExportXlsx?: () => void;
  notify?: (level: "ok" | "warn" | "err", text: string) => void;
}

const sortValue = (row: TRow, key: string, kind: string) => {
  const v = row.cells[key];
  if (kind === "date") return parsePlDate(v)?.getTime() ?? 0;
  if (typeof v === "number") return v;
  return displayText(v).toLowerCase();
};

export function RoutesTable({ rows, onOpen, rowMenu, onExportXlsx, notify }: Props) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const [filters, setFilters] = useState<ColumnFiltersState>([]);
  const [expanded, setExpanded] = useState<ExpandedState>(true);
  const [pagination, setPagination] = useState<PaginationState>({ pageIndex: 0, pageSize: 25 });
  const [visibility, setVisibility] = useState<VisibilityState>({});        // domyślnie wszystkie kolumny arkusza
  const [colMenu, setColMenu] = useState(false);
  const [expMenu, setExpMenu] = useState(false);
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
    const name = prompt("Nazwa widoku (kolumny, filtry i sortowanie zapiszą się dla Twojego konta):", viewName || "");
    if (name && name.trim()) viewAct(async () => { const r = await api.saveView(name.trim(), current(), false); setViewName(r.name); }, "Zapisano widok.");
  };
  const [menuRow, setMenuRow] = useState<string | null>(null);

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
    state: { sorting, columnFilters: filters, expanded, pagination, columnVisibility: visibility },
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
          <span className="small">Widok</span>
          <select className="sel" value={viewName} title="Zapisane widoki tabeli (kolumny, filtry, sortowanie)"
                  onChange={(e) => { const v = views.data?.find((x) => x.name === e.target.value); setViewName(e.target.value); if (v) applyView(v.data); else { setVisibility({}); setFilters([]); setSorting([]); } }}>
            <option value="">— domyślny układ —</option>
            {views.data?.map((v) => <option key={v.name} value={v.name}>{v.is_default ? "★ " : ""}{v.name}</option>)}
          </select>
          <button className="btn-sm" onClick={saveView} title="Zapisz bieżące kolumny, filtry i sortowanie jako widok">{viewName ? "Zapisz widok…" : "Zapisz jako widok…"}</button>
          {viewName && (
            <>
              <button className="icon-btn sm" title="Ustaw jako widok startowy (stosowany po wejściu na stronę)"
                      onClick={() => viewAct(() => api.defaultView(views.data?.find((v) => v.name === viewName)?.is_default ? null : viewName), "Zmieniono widok startowy.")}>
                <Star size={14} className={views.data?.find((v) => v.name === viewName)?.is_default ? "star" : ""} /></button>
              <button className="btn-sm" onClick={() => confirm(`Usunąć widok „${viewName}”?`) && viewAct(async () => { await api.deleteView(viewName); setViewName(""); }, "Usunięto widok.")}>Usuń</button>
            </>
          )}
          <span className="sep" />
          <div className="pop-wrap">
            <button className={`btn-sm ${expMenu ? "on" : ""}`} onClick={() => setExpMenu(!expMenu)}><Download size={14} /> Eksport</button>
            {expMenu && (
              <div className="popover right" onMouseLeave={() => setExpMenu(false)}>
                {onExportXlsx && <button className="menu-item" onClick={() => { setExpMenu(false); onExportXlsx(); }}>Excel (.xlsx) - wszystkie trasy auta</button>}
                <button className="menu-item" onClick={() => { setExpMenu(false); exportCsv(); }}>CSV - bieżący widok (filtry i kolumny)</button>
              </div>
            )}
          </div>
          <span className="sep" />
          <span className="small">Wierszy na stronę</span>
          <select className="sel" value={pagination.pageSize} onChange={(e) => setPagination({ pageIndex: 0, pageSize: Number(e.target.value) })}>
            {[10, 25, 50, 100].map((n) => <option key={n}>{n}</option>)}
          </select>
          <button className="icon-btn" title={allExpanded ? "Zwiń zlecenia" : "Rozwiń zlecenia"} onClick={() => setExpanded(allExpanded ? {} : true)}>
            <Rows3 size={16} />
          </button>
          <div className="pop-wrap">
            <button className={`icon-btn ${colMenu ? "on" : ""}`} title="Kolumny" onClick={() => setColMenu(!colMenu)}><Columns3 size={16} /></button>
            {colMenu && (
              <div className="popover" onMouseLeave={() => setColMenu(false)}>
                {table.getAllLeafColumns().map((c) => (
                  <label key={c.id} className="pop-item">
                    <input type="checkbox" checked={c.getIsVisible()} disabled={c.id === COLS[0].key} onChange={c.getToggleVisibilityHandler()} /> {(c.columnDef.meta as typeof COLS[number]).label}
                  </label>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
      <div className="table-scroll">
        <table className="grid" style={{ width: totalWidth }}>
          <thead>
            <tr className="h-labels">
              {table.getHeaderGroups()[0].headers.map((h) => {
                const col = h.column.columnDef.meta as typeof COLS[number];
                const sorted = h.column.getIsSorted();
                // <wbr> po „/" pozwala zawinąć długie nagłówki (START/ZAŁADUNEK) zamiast je uciąć; klik w nagłówek = sortowanie
                return <th key={h.id} style={{ width: h.getSize() }} onClick={h.column.getToggleSortingHandler()} title="Kliknij, aby sortować"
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
                    <input placeholder={h.getSize() < 140 ? "Filtr" : "Wszystko"} value={(h.column.getFilterValue() as string) ?? ""} onChange={(e) => h.column.setFilterValue(e.target.value || undefined)} />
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
                <tr key={row.id} className={childRow ? "row-child" : "row-route"}>
                  {row.getVisibleCells().map((cell) => {
                    const col = cell.column.columnDef.meta as typeof COLS[number];
                    const first = cell.column.id === COLS[0].key;
                    return (
                      <td key={cell.id} className={`${first ? "sticky-l" : ""} ${col.align === "right" ? "r" : ""}`}>
                        {first && !childRow && (
                          <button className="chev" onClick={row.getToggleExpandedHandler()} disabled={!row.getCanExpand()}>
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
                    <div className="pop-wrap">
                      <button className="icon-btn sm" title="Więcej" onClick={() => setMenuRow(menuRow === row.id ? null : row.id)}><MoreVertical size={15} /></button>
                      {menuRow === row.id && <div className="popover right" onMouseLeave={() => setMenuRow(null)}>{rowMenu(t, () => setMenuRow(null))}</div>}
                    </div>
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
