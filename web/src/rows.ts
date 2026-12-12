import type { Child, Row, RouteSheet, RouteStatus } from "./types";

export type RowKind = "route" | "variant" | "order";

export interface TRow {
  id: string;
  kind: RowKind;
  cells: Row;
  /** Arkusz, z którego pochodzi wiersz. Wiersz wariantu: arkusz tego wariantu (a dopóki się nie wczytał - arkusz trasy). */
  route: RouteSheet;
  status: RouteStatus;
  orderId?: string;
  index?: number;
  /** Tylko wiersz wariantu (trasa robocza): nazwa, czy to wariant wybrany (⭐) i czy arkusz wariantu jest już wczytany. */
  variant?: { id: number; label: string; chosen: boolean; n_orders: number; loaded: boolean };
  children?: TRow[];
}

const orderRows = (sheet: RouteSheet, idPrefix: string, status: RouteStatus): TRow[] =>
  sheet.children.map((c: Child, i) => ({ id: `${idPrefix}-${c.order_id}`, kind: "order", cells: c, route: sheet, status, orderId: c.order_id, index: i }));

/**
 * Trasy auta jako drzewo. Trasa robocza: wiersz trasy -> jej warianty -> zlecenia wariantu (arkusze pozostałych wariantów dochodzą z ``variantSheets``
 * po ich wczytaniu). Trasa w trakcie i zakończona ma jeden wariant, więc zlecenia są od razu pod wierszem trasy.
 */
export function buildRows(routes: RouteSheet[], variantSheets: Record<number, RouteSheet[]> = {}): TRow[] {
  return routes.map((r) => {
    const status: RouteStatus = r.status ?? "draft";
    const base: TRow = { id: `r${r.route_id}`, kind: "route", cells: r.row, route: r, status };
    if (status !== "draft") return { ...base, children: orderRows(r, `r${r.route_id}-v${r.variant_id}`, status) };
    const loaded = variantSheets[r.route_id] ?? [];
    return {
      ...base,
      children: r.variants.map((v): TRow => {
        const sheet = v.id === r.variant_id ? r : loaded.find((x) => x.variant_id === v.id);
        const id = `r${r.route_id}-v${v.id}`;
        return {
          id, kind: "variant", cells: sheet?.row ?? {}, route: sheet ?? r, status,
          variant: { id: v.id, label: v.label, chosen: v.id === r.active_variant_id, n_orders: v.n_orders, loaded: !!sheet },
          children: sheet ? orderRows(sheet, id, status) : [],
        };
      }),
    };
  });
}

/** Domyślne rozwinięcie: trasy robocze i w trakcie pokazują zawartość, zakończone są zwinięte; z wariantów otwarty jest tylko wybrany (⭐). */
export function defaultExpanded(t: TRow): boolean {
  if (t.kind === "variant") return !!t.variant?.chosen;
  return t.status !== "done";
}

/** Wszystkie rozwijalne wiersze drzewa (mają dzieci) - do liczenia stanu „rozwiń / zwiń wszystko”. */
export function expandable(rows: TRow[]): TRow[] {
  const out: TRow[] = [];
  const walk = (t: TRow) => { if (t.children?.length) { out.push(t); t.children.forEach(walk); } };
  rows.forEach(walk);
  return out;
}
