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
  sub?: string;           // mały dopisek w komórce wielowierszowej (np. „€/km”, „t”, „dni”)
  pfx?: string;           // mały znacznik przed wartością (np. ▲ załadunek, ▼ rozładunek)
}

export const COLS: Col[] = [
  { key: "Nr trasy/zlecenia", label: "Nr trasy/zlecenia", width: 230, kind: "code" },
  { key: "Skąd", label: "Skąd", width: 150, kind: "place", place: "start" , pfx: "▲" },
  { key: "Dokąd", label: "Dokąd", width: 150, kind: "place", place: "end" , pfx: "▼" },
  { key: "Dni trasy", label: "Dni trasy", width: 80, kind: "int", align: "right" , sub: "dni" },
  { key: "Start/Załadunek", label: "Start/Załadunek", width: 120, kind: "date", data: { field: "load_date", type: "date" }, pfx: "od" },
  { key: "Koniec/Rozładunek", label: "Koniec/Rozładunek", width: 130, kind: "date", data: { field: "unload_date", type: "date" }, pfx: "do" },
  { key: "Zleceniodawca", label: "Zleceniodawca", width: 190, kind: "text", edit: "text", field: "client" },
  { key: "Frachty (€)", label: "Frachty (€)", width: 110, kind: "money", edit: "money", field: "price_eur", align: "right" },
  { key: "Anulowane", label: "Anulowane", width: 95, kind: "check", edit: "check", field: "cancelled" , sub: "anulowane" },
  { key: "Dodatkowe wynagrodzenie (€)", label: "Dodatkowe wynagrodzenie (€)", width: 130, kind: "money", edit: "money", field: "extra_pay_eur", align: "right" , sub: "dodatk." },
  { key: "Łącznie (€)", label: "Łącznie (€)", width: 110, kind: "money", align: "right" },
  { key: "Dyspozytor", label: "Dyspozytor", width: 160, kind: "person", edit: "text", field: "dispatcher" },
  { key: "Kierowca", label: "Kierowca", width: 150, kind: "driver", hint: "Kierowca trasy (lista rozwijana, listę prowadzisz w „Kierowcy…”). Przy trasach tego samego auta, z których jedna kończy się dnia, w którym zaczyna się następna, dniówka kierowcy jest naliczona raz - chyba że na trasach są dwaj różni kierowcy." },
  { key: "Płatność status", label: "Płatność status", width: 130, kind: "pay", edit: "select", field: "pay_status" },
  { key: "Termin płatności", label: "Termin płatności", width: 120, kind: "term", edit: "select", field: "pay_term_days" },
  { key: "Km", label: "Km", width: 75, kind: "int", align: "right", data: { field: "distance_km", type: "num" } , sub: "km" },
  { key: "Stawka €/km", label: "Stawka €/km", width: 95, kind: "rate", align: "right" , sub: "€/km" },
  { key: "LDM", label: "LDM", width: 70, kind: "dec1", align: "right", data: { field: "ldm", type: "num" } , sub: "LDM" },
  { key: "€/LDM", label: "€/LDM", width: 80, kind: "rate", align: "right" , sub: "€/LDM" },
  { key: "Waga (t)", label: "Waga (t)", width: 80, kind: "dec1", align: "right", data: { field: "weight_t", type: "num" } , sub: "t" },
  { key: "Marża €/km", label: "Marża €/km", width: 100, kind: "margin", align: "right" , sub: "€/km" },
  { key: "Marża łącznie (€)", label: "Marża łącznie (€)", width: 125, kind: "margin", align: "right" },
  { key: "Koszt razem (€)", label: "Koszt razem (€)", hint: "Wiersz trasy: koszt całej trasy. Wiersz zlecenia: udział wg km zlecenia (km zlecenia / km trasy), jak w marży zlecenia; reszta to puste km i dojazd.", width: 120, kind: "money", align: "right" },
  { key: "Koszt dzienny (€)", label: "Koszt dzienny (€)", hint: "Wiersz trasy: koszt razem / dni trasy. Wiersz zlecenia: koszt zlecenia / dni zlecenia (od załadunku do rozładunku).", width: 120, kind: "money", align: "right" , sub: "/ dzień" },
  { key: "Paliwo (€)", label: "Paliwo (€)", hint: "Wiersz trasy: koszt całej trasy. Wiersz zlecenia: udział wg km zlecenia (km zlecenia / km trasy), jak w marży zlecenia; reszta to puste km i dojazd.", width: 100, kind: "money", align: "right" },
  { key: "Opłaty drogowe (€)", label: "Opłaty drogowe (€)", hint: "Wiersz trasy: koszt całej trasy. Wiersz zlecenia: udział wg km zlecenia (km zlecenia / km trasy), jak w marży zlecenia; reszta to puste km i dojazd.", width: 130, kind: "money", align: "right" , sub: "myto" },
  { key: "Prom/tunel (€)", label: "Prom/tunel (€)", hint: "Wiersz trasy: koszt całej trasy. Wiersz zlecenia: udział wg km zlecenia (km zlecenia / km trasy), jak w marży zlecenia; reszta to puste km i dojazd.", width: 150, kind: "paid", align: "right" },
];

export const COL_BY_KEY: Record<string, Col> = Object.fromEntries(COLS.map((c) => [c.key, c]));

/**
 * Kolumny wyświetlane w tabeli tras: kilka powiązanych wartości jest ułożonych w jednej komórce jedna pod drugą (np. fracht, dodatkowe wynagrodzenie i anulowanie),
 * dzięki czemu cała tabela mieści się w oknie bez przewijania w bok. ``id`` = klucz pierwszej wartości (dzięki temu dawne zapisane widoki nadal działają),
 * ``parts`` = klucze wartości z ``COLS`` (każda zachowuje swoją edycję w komórce, filtr i eksport CSV), ``detail`` = szczegóły chowane w układzie kompaktowym.
 */
export interface DCol { id: string; label: string; width: number; group: GroupId; parts: string[]; align?: "right"; detail?: boolean; hint?: string }
export type GroupId = "route" | "client" | "money" | "load" | "result";
export const GROUPS: Record<GroupId, string> = { route: "Trasa", client: "Zlecenie", money: "Rozliczenie", load: "Ładunek", result: "Wynik i koszty" };

export const DCOLS: DCol[] = [
  { id: "Nr trasy/zlecenia", label: "Trasa / zlecenie", width: 164, group: "route", parts: ["Nr trasy/zlecenia"] },
  { id: "Skąd", label: "Skąd → dokąd", width: 128, group: "route", parts: ["Skąd", "Dokąd"] },
  { id: "Start/Załadunek", label: "Terminy", width: 100, group: "route", parts: ["Start/Załadunek", "Koniec/Rozładunek", "Dni trasy"], hint: "Start / załadunek, koniec / rozładunek i (w wierszu trasy) liczba dni trasy" },
  { id: "Zleceniodawca", label: "Zleceniodawca", width: 112, group: "client", parts: ["Zleceniodawca"] },
  { id: "Dyspozytor", label: "Dyspozytor / kierowca", width: 122, group: "client", parts: ["Dyspozytor", "Kierowca"], hint: "Dyspozytor zlecenia i kierowca trasy (lista rozwijana, listę prowadzisz w „Kierowcy…”). Przy trasach tego samego auta, z których jedna kończy się dnia, w którym zaczyna się następna, dniówka kierowcy jest naliczona raz - chyba że na trasach są dwaj różni kierowcy." },
  { id: "Frachty (€)", label: "Fracht (€)", width: 98, group: "money", parts: ["Frachty (€)", "Dodatkowe wynagrodzenie (€)", "Anulowane"], align: "right", hint: "Fracht, dodatkowe wynagrodzenie i znacznik anulowania (anulowane zlecenie liczy tylko dodatkowe wynagrodzenie)" },
  { id: "Łącznie (€)", label: "Łącznie (€)", width: 72, group: "money", parts: ["Łącznie (€)"], align: "right" },
  { id: "Płatność status", label: "Płatność", width: 104, group: "money", detail: true, parts: ["Płatność status", "Termin płatności"], hint: "Status płatności i termin płatności zlecenia (data płatności widoczna po najechaniu na termin)" },
  { id: "Km", label: "Dystans", width: 72, group: "load", parts: ["Km", "Stawka €/km"], align: "right" },
  { id: "LDM", label: "Ładunek", width: 78, group: "load", parts: ["LDM", "Waga (t)", "€/LDM"], align: "right" },
  { id: "Marża łącznie (€)", label: "Marża (€)", width: 82, group: "result", parts: ["Marża łącznie (€)", "Marża €/km"], align: "right" },
  { id: "Koszt razem (€)", label: "Koszt (€)", width: 82, group: "result", parts: ["Koszt razem (€)", "Koszt dzienny (€)"], align: "right", hint: "Koszt razem i koszt dzienny. Wiersz trasy: koszt całej trasy. Wiersz zlecenia: udział wg km zlecenia (km zlecenia / km trasy), jak w marży zlecenia; reszta to puste km i dojazd." },
  { id: "Paliwo (€)", label: "Paliwo · myto", width: 84, group: "result", parts: ["Paliwo (€)", "Opłaty drogowe (€)"], align: "right", detail: true, hint: "Paliwo i opłaty drogowe (wiersz zlecenia: udział wg km zlecenia)" },
  { id: "Prom/tunel (€)", label: "Prom / tunel (€)", width: 80, group: "result", parts: ["Prom/tunel (€)"], align: "right", detail: true },
];
export const ACTIONS_W = 92;

export const displayText = (c: Cell): string => (c === null || c === undefined ? "" : String(c));
