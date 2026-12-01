import { useMemo, useState } from "react";
import {
  ColumnDef, ColumnFiltersState, ExpandedState, PaginationState, SortingState, VisibilityState, flexRender,
  getCoreRowModel, getExpandedRowModel, getFilteredRowModel, getPaginationRowModel, getSortedRowModel, useReactTable,
} from "@tanstack/react-table";
import { ArrowDownUp, ChevronDown, ChevronRight, Columns3, Eye, MoreVertical, Rows3, Search } from "lucide-react";
import { COLS, displayText } from "./columns";
import { CellView } from "./Cells";
import { parsePlDate } from "./format";
import type { TRow } from "./rows";

interface Props {
  rows: TRow[];
  onOpen: (row: TRow) => void;
  rowMenu: (row: TRow, close: () => void) => React.ReactNode;
}

const sortValue = (row: TRow, key: string, kind: string) => {
  const v = row.cells[key];
  if (kind === "date") return parsePlDate(v)?.getTime() ?? 0;
  if (typeof v === "number") return v;
  return displayText(v).toLowerCase();
};

export function RoutesTable({ rows, onOpen, rowMenu }: Props) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const [filters, setFilters] = useState<ColumnFiltersState>([]);
  const [expanded, setExpanded] = useState<ExpandedState>(true);
  const [pagination, setPagination] = useState<PaginationState>({ pageIndex: 0, pageSize: 25 });
  const [visibility, setVisibility] = useState<VisibilityState>({
    "Dni trasy": true, "Płatność do": true, "Koszt dzienny (€)": false, "Paliwo (€)": false, "Opłaty drogowe (€)": false,
    "Prom/tunel (€)": false, "Stawka €/km": false, "€/LDM": false, "Waga (t)": false,
  });
  const [colMenu, setColMenu] = useState(false);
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
                return <th key={h.id} style={{ width: h.getSize() }} className={`${h.id === COLS[0].key ? "sticky-l" : ""} ${col.align === "right" ? "r" : ""}`}>
                  {flexRender(h.column.columnDef.header, h.getContext())}</th>;
              })}
              <th className="sticky-r actions-h" style={{ width: 90 }} />
            </tr>
            <tr className="h-filters">
              {table.getHeaderGroups()[0].headers.map((h) => (
                <th key={h.id} className={h.id === COLS[0].key ? "sticky-l" : ""}>
                  <div className="filter">
                    <Search size={13} />
                    <input placeholder="Wszystko" value={(h.column.getFilterValue() as string) ?? ""} onChange={(e) => h.column.setFilterValue(e.target.value || undefined)} />
                    <button className={`sort ${h.column.getIsSorted() ? "on" : ""}`} title="Sortuj" onClick={h.column.getToggleSortingHandler()}>
                      <ArrowDownUp size={13} />
                    </button>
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
