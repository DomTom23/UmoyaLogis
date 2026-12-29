import { createContext, useContext } from "react";
import type { Config, PaidSection, RouteSheet } from "./types";
import type { TRow } from "./rows";

export interface TableCtx {
  config: Config;
  /** Zapis zmiany pola zlecenia (inline). */
  onEdit: (row: TRow, field: string, value: string | number | boolean | null) => void;
  /** Zapis kilku pól danych zlecenia (kody, daty, LDM, waga, km): serwer ustala położenie od nowa i przelicza trasę; z „Cofnij”. */
  onEditData: (row: TRow, fields: Record<string, string | number | null>) => void;
  onOpenRoute: (row: TRow) => void;
  onSavePaid: (route: RouteSheet, sections: PaidSection[]) => void;
  dispatchers: string[];
  /** Nowa nazwa wariantu (zmiana w tabeli). */
  onRenameVariant: (variantId: number, label: string) => void;
  /** Wybór wariantu trasy roboczej (⭐): to jego plan liczy się dla trasy. */
  onChooseVariant: (routeId: number, variantId: number) => void;
  /** Wybór kierowcy trasy z listy rozwijanej (pusty = brak). */
  onSetDriver: (routeId: number, driver: string) => void;
  /** Otwiera okno „Kierowcy” (dodawanie i usuwanie z listy). */
  onManageDrivers: () => void;
}
export const Ctx = createContext<TableCtx | null>(null);
export const useTableCtx = () => {
  const c = useContext(Ctx);
  if (!c) throw new Error("brak kontekstu tabeli");
  return c;
};
