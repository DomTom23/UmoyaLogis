import type { Check } from "../checks";
/** Typy Symulatora (odpowiedzi `/api/sim/*`). */
export type FieldWhen = { key: string; truthy?: boolean; equals?: string | number } | null;
export interface SimField {
  key: string; label: string; kind: "number" | "bool" | "choice" | "multi" | "rules" | "text" | "countries" | "fxstatus";
  min?: number; max?: number; step?: number; int?: boolean; unit?: string; help?: string; placeholder?: string; when: FieldWhen;
  options?: { value: string | number; label: string }[];
}
export interface SimGroup { id: string; title: string; shared: boolean; open: boolean; note?: string; fields: SimField[] }
/** Stawki myta i paliwa jednego kraju (``null`` = stawka ogólna). */
export interface CountryRate { cc: string; toll: number | null; fuel: number | null }
export type SettingValue = number | boolean | string | string[] | CountryRate[];
export type Rule = Record<string, string | number | boolean | null>;
export interface SimSettings {
  format: string; formats: string[]; values: Record<string, SettingValue>; rules: Rule[]; rule_columns: string[]; rule_directions: string[];
  groups: SimGroup[]; import: { opt_online: boolean; opt_drop: boolean; opt_history: boolean; origin_country: string; origin_postal: string };
}

export interface SimOrder {
  id: string; uid?: string; source: string; client: string; start_country: string; start_postal: string; start_city: string;
  end_country: string; end_postal: string; end_city: string; load_date: string | null; unload_date: string | null;
  weight_t: number; ldm: number; distance_km: number | null; price_eur: number | null; load_type: string; status: string;
  defaults_used: string; [k: string]: unknown;
  // po kwalifikacji
  price_used_eur?: number | null; price_kind?: "oferta" | "szacunek" | "brak"; price_note?: string; price_rule?: string; exclusion?: string;
  distance_est_km?: number | null; profit_single_eur?: number | null; geo_precise?: boolean;
  // ciężka oferta (więcej ton na 1 LDM niż norma z ustawień) jest tylko zaznaczana; LDM przeliczone z wagi ma w ``ldm_orig`` wartość z oferty
  heavy?: boolean; t_per_ldm?: number | null; ldm_orig?: number | null;
  oversize?: string; over_std?: string; extra_points?: string; needs?: string; bad_km?: string; tiny?: string;                                             // do sprawdzenia przez spedytora (patrz checks.tsx)
  // kontrola jakości danych: waga i LDM zamienione miejscami (poprawione) oraz rozładunek przed załadunkiem (data pomijana w oknach) - oferta zostaje, tylko zaznaczona
  swapped?: boolean; date_issue?: boolean; quality_note?: string;
  dup_also?: string;                       // ta sama oferta na drugiej giełdzie (wykluczone duplikaty: „Trans.eu T45”) - przy ofercie, która została
  // kwota i waluta z oferty (PLN/GBP/CHF) oraz cena EUR z chwili wczytania: po nich serwer przelicza ceny po zmianie kursu
  price_orig?: number | null; price_cur?: string | null; price_auto?: number | null;
}
export interface SourceReport { name: string; found: number; kept: number; empty: boolean }
export interface TextSource { name: string; text: string }
export interface Fx { pln: number; gbp: number; chf: number }
export interface ParseResult {
  orders: SimOrder[]; report: SourceReport[]; errors: string[]; recorded: { new: number; repeated: number } | null; empty: string; note?: string;
  sources: TextSource[]; reparsable: boolean; fx: Partial<Fx>;
}
export interface Unlocated { country: string; postal: string; city: string; src: "kraj" | "prefiks"; ids: string[] }
export interface Summary {
  total: number; used: number; excluded: number; estimated: number; reasons: { reason: string; count: number }[]; unlocated: Unlocated[]; geo_missing?: number;
  no_price?: { label: string; match: string; count: number }[];     // rozbicie „bez ceny” (match = początek powodu w ``exclusion``)
  archival?: number;                                                // > 0: większość ofert ma minioną datę załadunku - filtr dat nie działa
  est_rules?: { rule: string; count: number }[];     // ile ofert dostało cenę szacunkową wg której reguły
  repriced?: number; fx_legacy?: number;               // ceny przeliczone po zmianie kursu / oferty w walucie bez zapamiętanej kwoty (wczytane dawniej)
}
export interface Repriced { id: string; price_eur: number | null; price_auto: number | null; status: string; defaults_used: string }
export interface AnalyzeResult { analysis_id: string | null; orders: SimOrder[]; summary: Summary; repriced?: Repriced[]; new_uids?: Record<string, string> }

export interface SimStop { kind: "S" | "L" | "U" | "W" | "R"; order_id: string; country: string; postal: string; city: string }
export interface SimVariant {
  rank: number; key: string; order_ids: string[]; clients: string[]; estimated_ids: string[];
  profit: number; profit_per_day: number; revenue: number; cost: number; km: number; empty_km: number; days: number;
  ldm: number; weight_t: number; eur_per_km: number; schedule: string; feasible: boolean; end: string; crossings: string;
  stops: SimStop[]; fuel?: number | null; tolls?: number | null; labor?: number | null;
  estimated?: { id: string; price: number; rule: string; note: string }[]; estimated_revenue?: number;      // ceny szacunkowe wliczone w przychód wariantu
  checks?: Check[];                                                                                         // co spedytor ma sprawdzić w wariancie
  profit_firm?: number | null;                                                                              // zysk bez przychodu z cen szacunkowych (null: wariant nie ma szacunków)
  manual?: boolean;                                                                                         // skład wariantu zmieniony ręcznie (✏️): zostaje w rankingu także poza top N i gdy jest stratny
}
export interface Ranking {
  variants: SimVariant[]; more?: SimVariant[]; estimated: boolean; truncated: boolean; all_loss: boolean;       // more: reszta sprawdzonych na drogach (tylko do podglądu „bez szacunków”)
  empty_run?: { cost: number; km: number; days: number } | null;                                              // trasa z powrotem: koszt pustego przejazdu (punkt odniesienia)
  n_hidden?: number; checked?: number; stats?: { evaluated?: number; candidates?: number; eligible?: number };
}
export interface SearchResult {
  ltl: Ranking; ftl: Ranking; origin_note: string; windows: boolean; n_ftl: number; n_ftl_all?: number; n_ftl_noprice?: number; ftl_allowed: boolean; point_notes: string[]; own_orders: SimOrder[]; forced: string[];
  fixed_applied?: string[]; max_orders?: number; max_ldm?: number; max_t?: number;
  end_note?: string; returns?: boolean;                           // miejsce powrotu (trasa powrotna): uwaga o lokalizacji i czy ranking liczy powrót
}
export interface SimMapData {
  stops: { kind: string; order_id: string; lat: number; lon: number; country: string; postal: string; city: string; step?: string }[];     // step = numer kroku (ten sam co w tabeli „krok po kroku”)
  legs: [number, number][][]; straight_legs: number[]; error: string; notes: string[];
  leg_info?: { from: string; from_kind: string; to: string; to_kind: string; km: number; h: number }[];          // dymek odcinka po najechaniu
}
/** Kursy walut z NBP: skąd są bieżące kursy i kiedy była ostatnia aktualizacja (``GET /api/sim/fx``). */
export interface FxState {
  auto: boolean; source: string; table: string; date: string; ok_at: string | null; next_at: string | null; error: string; from_nbp: boolean;
  rates: { pln: number; gbp: number; chf: number };
}
export interface Origin { country: string; postal: string }

/** Punkt dodatkowy (obowiązkowy) z opcjonalnym własnym ładunkiem i zrzutem. */
export interface PointRow {
  country: string; postal: string; desc: string; ldm: number | null; weight: number | null; price: number | null; date: string;
  drop_country: string; drop_postal: string; drop_desc: string;
}
/** Zlecenie posiadane (już mamy): obowiązkowe w każdym wariancie; puste LDM i waga = cała naczepa. */
export interface OwnedRow {
  client: string; country: string; postal: string; city: string; drop_country: string; drop_postal: string; drop_city: string;
  ldm: number | null; weight: number | null; price: number | null; date: string; unload_date: string;
}
/** Ręcznie zmieniony wariant: bierze udział w rankingu po „Ponów obliczenia”. */
export interface ManualVariant { kind: "ltl" | "ftl"; ids: string[]; stops?: { kind: string; order_id: string }[] }          // stops = ręcznie ułożona kolejność przystanków (przeciąganie w „Przebiegu krok po kroku”)
/** Punkt pośredni trasy wariantu (przeciągnięcie linii na mapie). */
export interface Via { id: number; leg: number; lat: number; lon: number }
/** Stan roboczy zapisywany na serwerze (per format): przeżywa odświeżenie, nową kartę i inne urządzenie. */
export interface Workspace {
  base: SimOrder[]; removed: string[]; banned: string[]; sources: TextSource[]; reparsable: boolean; fx: Fx | null;
  points: PointRow[]; startManual: boolean; startAt: string; rev?: string;
  owned: OwnedRow[];                       // zlecenia posiadane
  fixed: string[];                         // przypięte zlecenia (zaznaczone 📌)
  fixedApplied: string[];                  // przypięte zlecenia użyte w ostatnim wyszukiwaniu (status „Fix” wchodzi od razu; po „Ponów obliczenia” także stare zaznaczenia)
  checked?: string[];                      // zlecenia ze statusem „Sprawdzone” (wygrywają przy duplikacie, ranking pokazuje, ile ich jest w wariancie)
  manual: ManualVariant[];                 // ręcznie zmienione warianty
  vias: Record<string, Via[]>;             // punkty pośrednie wybranego wariantu: klucz = rodzaj + klucz wariantu
  returnTo: Origin | null;                 // miejsce powrotu po ostatnim rozładunku (trasa powrotna); null = bez powrotu
  fromCalculator?: FromCalculator | null;  // praca na podstawie wariantu przekazanego z Kalkulatora
}
/** Skąd wzięła się bieżąca praca w Symulatorze: wariant trasy przekazany z Kalkulatora (``continue`` = dalej na jego podstawie, ``return`` = trasa powrotna). */
export interface FromCalculator {
  mode: "continue" | "return"; route: string; variant: string; vehicle: string; orders: string[]; origin: Origin | null; return_to: Origin | null; start_at: string | null;
}
export interface Crossing { kind: string; name: string; leg: number; icon: string; label: string }
export interface DetailKpis {
  profit: number; revenue: number; total: number; loaded_km: number; empty_km: number; total_km: number; days: number; drive_h: number;
  fuel: number; tolls: number; labor: number; fees: number; idle_cost: number; idle_days: number; route_days: number; peak_ldm: number; peak_weight_t: number;
  day_cost: number; handling_h: number; profit_per_day: number; eur_per_km: number;
}
/** Szczegóły wybranego wariantu: trasa (z punktami pośrednimi), koszty, harmonogram, przeprawy i tabele. */
export interface VariantDetail {
  key: string; kind: "ltl" | "ftl"; vias: Via[]; map: SimMapData;
  route: { has_real: boolean; provider: string; km: number; hours: number; straight_legs: number[]; error: string; notes: string[]; factor: number };
  kpis: DetailKpis;
  schedule: { feasible: boolean; max_late_h: number; total_h: number; start: string; end: string; wait_h: number; rest_h: number; auto_start: boolean; windows: boolean };
  late: string[]; crossings: Crossing[]; fees: { channel: number; alpine: number };
  estimated_in: string[]; estimated_revenue: number;
  steps: Record<string, string | number | null>[]; steps_meta?: { kind: SimStop["kind"]; order_id: string }[]; orders_table: Record<string, string | number | null>[]; flags: Record<string, string[]>; mandatory: string[];
  checks?: Check[];
}
export interface SavedRanking { name: string; n_rows: number; created_at: string; updated_at: string; note: string }
export interface PostalCheck {
  country: string; postal: string; lat: number; lon: number; src: "baza" | "online" | "cache" | "prefiks" | "kraj"; candidates: string[]; steps: string[];
  db: { total: number; countries: Record<string, number>; built: string }; cache_report: { dropped: number; fixed: number };
}
export interface SavedTable { name: string; n_rows: number; created_at: string; updated_at: string; note: string }
export interface Ghost { rank: number; ids: string[]; shape: [number, number][]; at: [number, number]; max_dev_km: number; profit?: number; revenue?: number; km?: number; days?: number }
export interface HistoryRow {
  id: number; uid: string; edited_at?: string | null; first_seen_at: string; last_seen_at: string; seen_count: number; client: string; start_country: string; start_postal: string;
  start_city: string; end_country: string; end_postal: string; end_city: string; load_date: string | null; unload_date: string | null; weight_t: number | null; ldm: number | null;
  distance_km: number | null; price_eur: number | null; realized_price_eur: number | null; outcome: string; note: string;
  source?: string; load_type?: string; vehicles?: string; body?: string; extras?: string; description?: string; load_from?: string | null; load_to?: string | null; unload_from?: string | null; unload_to?: string | null;
}
export interface HistoryResult {
  token: string; total: number; rows: HistoryRow[]; outcomes: string[]; clients: string[]; from_countries: string[]; to_countries: string[];
  stats: { count: number; median: number | null; per_ldm: number | null; per_km: number | null };
}
export interface HistoryFilter {
  clients: string[]; text: string; from_countries: string[]; to_countries: string[]; date_from: string | null; date_to: string | null;
  outcome: string; from_codes: string; to_codes: string; limit: number;
}
