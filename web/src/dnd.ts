import { useSyncExternalStore } from "react";
import type { DragEvent } from "react";

/** Co jest właśnie przeciągane (natywne przeciąganie HTML5, bez dodatkowych bibliotek). Podczas ``dragover`` przeglądarka nie zdradza danych,
 *  dlatego bieżący ładunek trzymamy tu - cele upuszczania wiedzą, czy go przyjąć. */
export type DragPayload =
  | { t: "order"; routeId: number; variantId: number; orderId: string }     // zlecenie z trasy (przenoszenie na inną trasę)
  | { t: "pool"; ids: string[] }                                            // zlecenia z listy „Zlecenia z wyszukiwania”
  | { t: "route"; routeId: number };                                        // cała trasa (zmiana kolejności)

let current: DragPayload | null = null;
const subs = new Set<() => void>();
export const setDrag = (p: DragPayload | null) => { current = p; subs.forEach((f) => f()); };
export const useDrag = (): DragPayload | null =>
  useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => current);

/** Uchwyt przeciągania: element ``draggable``, który na obraz przeciągania pokazuje cały wiersz tabeli. */
export function dragHandle(payload: DragPayload, label: string) {
  return {
    draggable: true,
    onDragStart: (e: DragEvent<HTMLElement>) => {
      e.dataTransfer.setData("text/plain", label);                          // Firefox nie zacznie przeciągania bez danych
      e.dataTransfer.effectAllowed = "move";
      const row = e.currentTarget.closest("tr");
      if (row) e.dataTransfer.setDragImage(row, 12, 12);
      setDrag(payload);
    },
    onDragEnd: () => setDrag(null),
  };
}
