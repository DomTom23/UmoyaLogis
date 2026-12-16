import type { Cell } from "./types";

export type Kind = "paid" | "code" | "place" | "text" | "money" | "int" | "dec1" | "rate" | "date" | "margin" | "pay" | "person" | "term" | "check" | "driver";
export interface Col {
  key: string;            // nazwa kolumny w tabeli z API (ltl/route_sheet.COLUMNS)
  label: string;
  width: number;
  kind: Kind;
  edit?: "text" | "money" | "select" | "check";   // edytowalne w wierszu zlecenia
  field?: string;         // pole zlecenia w API przy edycji
  align?: "right";
  place?: "start" | "end";                        // kolumna miejsca zlecenia: kraj, kod i miejscowość edytowalne po kliknięciu (PlaceEditor)
  hint?: string;          // podpowiedź w nagłówku kolumny
  data?: { field: string; type: "num" | "date" }; // wartość zlecenia edytowana w komórce przez „dane zlecenia” (PATCH .../data); serwer przelicza położenie i trasę
}

export const COLS: Col[] = [
  { key: "Nr trasy/zlecenia", label: "Nr trasy/zlecenia", width: 230, kind: "code" },
  { key: "Skąd", label: "Skąd", width: 150, kind: "place", place: "start" },
  { key: "Dokąd", label: "Dokąd", width: 150, kind: "place", place: "end" },
  { key: "Dni trasy", label: "Dni trasy", width: 80, kind: "int", align: "right" },
  { key: "Start/Załadunek", label: "Start/Załadunek", width: 120, kind: "date", data: { field: "load_date", type: "date" } },
  { key: "Koniec/Rozładunek", label: "Koniec/Rozładunek", width: 130, kind: "date", data: { field: "unload_date", type: "date" } },
  { key: "Zleceniodawca", label: "Zleceniodawca", width: 190, kind: "text", edit: "text", field: "client" },
  { key: "Frachty (€)", label: "Frachty (€)", width: 110, kind: "money", edit: "money", field: "price_eur", align: "right" },
  { key: "Anulowane", label: "Anulowane", width: 95, kind: "check", edit: "check", field: "cancelled" },
  { key: "Dodatkowe wynagrodzenie (€)", label: "Dodatkowe wynagrodzenie (€)", width: 130, kind: "money", edit: "money", field: "extra_pay_eur", align: "right" },
  { key: "Łącznie (€)", label: "Łącznie (€)", width: 110, kind: "money", align: "right" },
  { key: "Dyspozytor", label: "Dyspozytor", width: 160, kind: "person", edit: "text", field: "dispatcher" },
  { key: "Kierowca", label: "Kierowca", width: 150, kind: "driver", hint: "Kierowca trasy (lista rozwijana, listę prowadzisz w „Kierowcy…”). Przy trasach tego samego auta, z których jedna kończy się dnia, w którym zaczyna się następna, dniówka kierowcy jest naliczona raz - chyba że na trasach są dwaj różni kierowcy." },
  { key: "Płatność status", label: "Płatność status", width: 130, kind: "pay", edit: "select", field: "pay_status" },
  { key: "Termin płatności", label: "Termin płatności", width: 120, kind: "term", edit: "select", field: "pay_term_days" },
  { key: "Płatność do", label: "Płatność do", width: 110, kind: "date" },
  { key: "Km", label: "Km", width: 75, kind: "int", align: "right", data: { field: "distance_km", type: "num" } },
  { key: "Stawka €/km", label: "Stawka €/km", width: 95, kind: "rate", align: "right" },
  { key: "LDM", label: "LDM", width: 70, kind: "dec1", align: "right", data: { field: "ldm", type: "num" } },
  { key: "€/LDM", label: "€/LDM", width: 80, kind: "rate", align: "right" },
  { key: "Waga (t)", label: "Waga (t)", width: 80, kind: "dec1", align: "right", data: { field: "weight_t", type: "num" } },
  { key: "Marża €/km", label: "Marża €/km", width: 100, kind: "margin", align: "right" },
  { key: "Marża łącznie (€)", label: "Marża łącznie (€)", width: 125, kind: "margin", align: "right" },
  { key: "Koszt razem (€)", label: "Koszt razem (€)", hint: "Wiersz trasy: koszt całej trasy. Wiersz zlecenia: udział wg km zlecenia (km zlecenia / km trasy), jak w marży zlecenia; reszta to puste km i dojazd.", width: 120, kind: "money", align: "right" },
  { key: "Koszt dzienny (€)", label: "Koszt dzienny (€)", hint: "Wiersz trasy: koszt razem / dni trasy. Wiersz zlecenia: koszt zlecenia / dni zlecenia (od załadunku do rozładunku).", width: 120, kind: "money", align: "right" },
  { key: "Paliwo (€)", label: "Paliwo (€)", hint: "Wiersz trasy: koszt całej trasy. Wiersz zlecenia: udział wg km zlecenia (km zlecenia / km trasy), jak w marży zlecenia; reszta to puste km i dojazd.", width: 100, kind: "money", align: "right" },
  { key: "Opłaty drogowe (€)", label: "Opłaty drogowe (€)", hint: "Wiersz trasy: koszt całej trasy. Wiersz zlecenia: udział wg km zlecenia (km zlecenia / km trasy), jak w marży zlecenia; reszta to puste km i dojazd.", width: 130, kind: "money", align: "right" },
  { key: "Prom/tunel (€)", label: "Prom/tunel (€)", hint: "Wiersz trasy: koszt całej trasy. Wiersz zlecenia: udział wg km zlecenia (km zlecenia / km trasy), jak w marży zlecenia; reszta to puste km i dojazd.", width: 150, kind: "paid", align: "right" },
];

export const displayText = (c: Cell): string => (c === null || c === undefined ? "" : String(c));
