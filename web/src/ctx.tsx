import { createContext, useContext } from "react";
import type { Config, PaidSection, RouteSheet } from "./types";
import type { TRow } from "./rows";

export interface TableCtx {
  config: Config;
  /** Zapis zmiany pola zlecenia (inline). */
  onEdit: (row: TRow, field: string, value: string | number | boolean | null) => void;
  onOpenRoute: (row: TRow) => void;
  onSavePaid: (route: RouteSheet, sections: PaidSection[]) => void;
  dispatchers: string[];
  onSelectVariant: (routeId: number, variantId: number) => void;
}
export const Ctx = createContext<TableCtx | null>(null);
export const useTableCtx = () => {
  const c = useContext(Ctx);
  if (!c) throw new Error("brak kontekstu tabeli");
  return c;
};
