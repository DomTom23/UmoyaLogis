import type { Row, RouteSheet } from "./types";

export interface TRow {
  id: string;
  kind: "route" | "order";
  cells: Row;
  route: RouteSheet;
  orderId?: string;
  index?: number;
  children?: TRow[];
}

/** Trasy auta jako drzewo: wiersz trasy (podsumowanie) z wierszami jej zleceń. */
export function buildRows(routes: RouteSheet[]): TRow[] {
  return routes.map((r) => ({
    id: `r${r.route_id}`, kind: "route", cells: r.row, route: r,
    children: r.children.map((c, i) => ({ id: `r${r.route_id}-${c.order_id}`, kind: "order", cells: c, route: r, orderId: c.order_id, index: i })),
  }));
}
