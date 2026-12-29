export type Cell = string | number | boolean | null;
export type Row = Record<string, Cell>;
export interface Child extends Row { order_id: string }
/** Zlecenie z ceną szacunkową (nie z oferty): opis wyliczenia i nazwa reguły. */
export interface EstimatedOrder { id: string; price: number; rule: string; note: string }

export interface VariantInfo { id: number; label: string; n_orders: number; active: boolean }
/** Status trasy: robocza (planowanie, wszystkie warianty), w trakcie (jeden wybrany wariant, edytowalny), zakończona (zamrożona, zmienia się tylko płatności). */
export type RouteStatus = "draft" | "active" | "done";
export const STATUS_NAMES: Record<RouteStatus, string> = { draft: "Robocze", active: "W trakcie", done: "Zakończone" };
export interface PaidSection { kind: string; name: string; cost_eur: number }

export interface RouteSheet {
  route_id: number; code: string; seq: number; active_variant_id: number | null; variants: VariantInfo[];
  status: RouteStatus; started_at: string | null; finished_at: string | null; finished_by: string;
  driver: string;                           // kierowca trasy (lista rozwijana w tabeli; pusty = nie wybrano)
  variants_hidden: number;                  // trasa w trakcie / zakończona pokazuje jeden wariant; tyle innych jest schowanych (wrócą po cofnięciu do roboczych)
  variant_id: number; label: string; version: number; updated_by: string; updated_at: string; note: string;
  unlocated?: { country: string; postal: string }[];       // kody, których nie znaleziono: punkty liczone ze środka kraju
  start_at: string | null; row: Row; children: Child[]; evaluated: boolean; why: string; problems: string[];
  route_info: { km: number; hours: number; provider: string; real: boolean; error: string; straight_legs: number[]; notes?: string[] } | null;
  cost: Record<string, number | null> | null;
  /** Kilometry, myto i paliwo trasy w poszczególnych krajach (stawki kraju albo ogólne), od kraju z największą liczbą km. */
  by_country?: { cc: string; km: number; toll: number; fuel: number }[];
  schedule: { feasible: boolean; max_late_h: number; wait_h: number; rest_h: number; start: string; end: string; total_h: number;
              late: { order_id: string; kind: string; late_h: number }[] } | null;
  crossings: { kind: string; name: string }[]; paid_sections: PaidSection[];
  orders: Record<string, string | number | null>[];
  end: { place: string; date: string | null }; limits: { max_ldm: number; max_weight_t: number };
  estimated_orders?: EstimatedOrder[];     // ceny szacunkowe wliczone we fracht trasy
  over_std?: string;                       // ładunek ponad zwykłą naczepę (w limicie pojazdu), pusty = mieści się
  assumptions?: { fuel_eur_l: number; cons_l_100km: number; toll_eur_km: number; day_cost_eur: number; speed_kmh: number; handling_h: number; channel_eur: number; tunnel_eur: number; windows: boolean; countries?: { cc: string; toll: number | null; fuel: number | null }[] };
  start?: { source: "own" | "prev" | "vehicle"; place: string } | null;
}

export interface Vehicle {
  id: number; name: string; note: string; body: string; max_ldm: number; max_weight_t: number;
  start_country: string; start_postal: string; start_city: string; n_routes: number; n_done: number; n_orders: number;
}
export interface Account {
  id: number; username: string; display_name: string; format_name: string; role: "admin" | "user"; active: boolean;
  created_at: string; last_login: string | null; pending?: boolean;
}
export type RegistrationMode = "approval" | "code" | "closed";
export interface SessionInfo {
  mode: "open" | "setup" | "login"; authenticated: boolean; user: Account | null;
  registration?: RegistrationMode; pending_count?: number;
}
export interface RegistrationSettings { mode: RegistrationMode; code_set: boolean; pending_count: number }
export interface Config {
  formats: string[]; format: string; user: Account | null; pay_statuses: string[]; pay_terms: number[]; paid_kinds: string[]; drivers: string[];
  settings: { fuel_price_eur: number; fuel_l_per_100km: number; day_cost_eur: number; toll_eur_per_km: number;
              avg_speed_kmh: number; provider: string };
}
/** Podpowiedź „Znajdź doładunek”: zlecenie z puli z zyskiem po dołożeniu i pozycjami wstawienia (przed punktem o danym indeksie). */
export interface Suggestion {
  id: string; client: string; price: number; start: string; end: string; ldm: number | null; weight_t: number | null; load_date?: string | null; unload_date?: string | null;
  price_estimated: boolean; price_note: string; price_rule: string; oversize?: string; over_std?: string; extra_points?: string; needs?: string; bad_km?: string; tiny?: string; add_km: number; delta_profit: number; profit_after: number; feasible: boolean;
  worsens_windows: boolean; late_h: number; late_delta_h: number; load_at: number; unload_at: number;
}
export interface SuggestResult {
  version: number; current: { profit: number; km: number; revenue: number } | null; candidates: Suggestion[]; considered: number; pool: number; message: string;
}
/** LDM przeliczone z wagi (1 LDM = 1,75 t), gdy waga nie zgadzała się z LDM: co było i co jest. */
export interface LdmRecalc { from: number | null; to: number; weight_t: number; t_per_ldm: number }
export interface PoolOrder {
  id: string; client?: string; start_country: string; start_postal: string; start_city?: string; end_country: string;
  end_postal: string; end_city?: string; load_date?: string; unload_date?: string; ldm: number; weight_t: number;
  price_eur: number; price_used_eur?: number; distance_km?: number | null; distance_est_km?: number | null; profit_single_eur?: number | null;
  price_kind?: "oferta" | "szacunek" | "brak"; price_note?: string; price_rule?: string;     // szacunek: opis wyliczenia i reguła
  oversize?: string; over_std?: string; extra_points?: string; needs?: string; bad_km?: string; tiny?: string;                                 // do sprawdzenia przez spedytora (patrz checks.tsx)
  heavy?: boolean; t_per_ldm?: number | null;                                                  // ciężka oferta (więcej ton na 1 LDM niż norma): tylko zaznaczona
  swapped?: boolean; date_issue?: boolean; quality_note?: string;                              // zamieniona waga i LDM (poprawione) / rozładunek przed załadunkiem: tylko zaznaczone
}
export interface MapStop {
  kind: string; order_id: string; lat: number; lon: number; country: string; postal: string; city: string;
  step?: string; client?: string; ldm_after?: number; t_after?: number; arrive?: string | null; depart?: string | null;
  wait_h?: number; rest_h?: number; late_h?: number;
}
/** Odcinek trasy między dwoma kolejnymi przystankami: długość, czas jazdy, narastająco od startu i czy auto jedzie z ładunkiem. */
export interface MapLeg {
  leg: number; from_step: string; to_step: string; from: string; to: string; km: number; h: number; cum_km: number; cum_h: number;
  loaded: boolean; straight: boolean; ldm: number; t: number; note: string;
}
export interface MapTotals {
  km: number; h: number; loaded_km: number; empty_km: number; peak_ldm: number; peak_t: number; max_ldm: number; max_t: number;
  start: string; end: string; wait_h: number; rest_h: number; over_std?: string;
}
export interface MapData {
  stops: MapStop[];
  legs: [number, number][][]; vias: { id: number; leg: number; lat: number; lon: number }[]; straight_legs?: number[]; error?: string; notes?: string[]; why: string;
  leg_info?: MapLeg[]; totals?: MapTotals; crossings?: { kind: string; name: string }[];
}
export interface DuePayment {
  route_id: number; vehicle_id: number; vehicle: string; code: string; order_id: string; client: string; amount: number; due: string | null; days: number | null; route_status: string;
}
/** Dane ekranu startowego (``GET /api/dashboard``). */
export interface DashboardData {
  today: string; drafts: number;
  active: { route_id: number; vehicle_id: number; vehicle: string; code: string; driver: string; from: string; to: string; start: string | null; end: string | null; n_orders: number; revenue: number; late: boolean }[];
  vehicles: { id: number; name: string; busy: boolean; last_place: string; last_date: string | null; next_code: string; next_start: string | null; base: string }[];
  payments: { overdue: DuePayment[]; soon: DuePayment[]; overdue_total: number; soon_total: number; open_total: number; no_term: number };
}
export type Scope = "group" | "personal";
export interface TableView {
  visibility: Record<string, boolean>; filters: { id: string; value: unknown }[]; sorting: { id: string; desc: boolean }[]; pageSize: number;
}
export interface SavedView { name: string; data: TableView; is_default: boolean }
export interface StopRow {
  index: number; kind: "L" | "U" | "W"; order_id: string; place: string; note: string; client: string; date: string | null;
  info: Record<string, string | number | null>;
}
export interface StartInfo {
  custom: boolean; source: "own" | "prev" | "vehicle"; base: boolean; start_at: string | null; auto_depart: string | null; country: string; postal: string; city: string; place: string;
  vehicle: string; prev_end: { country: string; postal: string; city: string } | null;
}
export interface StopsData { stops: StopRow[]; problems: string[]; evaluated: boolean; why: string; start: StartInfo }
export interface CompareData { route_id: number; code: string; active_variant_id: number | null; variants: RouteSheet[] }

/** Oferta rozpoznana z tekstu skopiowanego z giełdy (``POST /api/orders/parse``). ``defaults`` = co parser uzupełnił sam, ``missing`` = co użytkownik powinien dopisać. */
export interface ParsedOffer {
  source: string; client: string; start_country: string; start_postal: string; start_city: string;
  end_country: string; end_postal: string; end_city: string; load_date: string | null; unload_date: string | null;
  load_from: string | null; load_to: string | null; unload_from: string | null; unload_to: string | null;
  weight_t: number | null; ldm: number | null; distance_km: number | null; price_eur: number | null;
  price_orig: number | null; price_cur: string | null; load_type: string; description: string; pay_term_days: number | null;
  status: string; defaults: string[]; missing: string[];
}

/** Lekka lista tras auta (bez liczenia) - np. do wyboru trasy w oknie „Wyślij do Kalkulatora”. */
export interface RouteBrief { route_id: number; code: string; status: RouteStatus; active_variant_id: number | null; variants: VariantInfo[] }

/** Rekord archiwum zakończonych tras (płaskie kolumny do analiz; ``GET /api/archive``). */
export interface ArchiveRoute {
  route_id: number; code: string; vehicle: string; vehicle_id: number; variant_label: string; n_variants: number; format_name: string;
  started_at: string | null; finished_at: string; finished_by: string; start_date: string | null; end_date: string | null; from_place: string | null; to_place: string | null;
  n_orders: number; n_cancelled: number; days: number | null; km: number | null; loaded_km: number | null; empty_km: number | null; drive_h: number | null;
  freight_eur: number | null; extra_eur: number | null; revenue_eur: number | null; cost_eur: number | null; fuel_eur: number | null; tolls_eur: number | null;
  labor_eur: number | null; fees_eur: number | null; idle_eur: number | null; profit_eur: number | null; margin_pct: number | null; profit_per_km: number | null;
  profit_per_day: number | null; peak_ldm: number | null; peak_weight_t: number | null; routing_ok: number; evaluated: number; in_windows: number | null;
}
export interface ArchiveOrder {
  route_id: number; route_code: string; vehicle: string; pos: number; order_code: string; order_id: string; client: string; dispatcher: string;
  from_country: string; from_postal: string; from_city: string; to_country: string; to_postal: string; to_city: string; load_date: string | null; unload_date: string | null;
  ldm: number | null; weight_t: number | null; km: number | null; price_eur: number | null; extra_eur: number | null; total_eur: number | null; cancelled: number; estimated: number;
  cost_eur: number | null; margin_eur: number | null; margin_per_km: number | null; rate_per_km: number | null; pay_status: string; pay_term_days: number | null; pay_due: string | null; note: string;
}
export interface ArchiveTotals { routes: number; orders: number; km: number; days: number; revenue_eur: number; cost_eur: number; profit_eur: number; margin_pct: number | null; profit_per_km: number | null }
export interface ArchiveData { routes: ArchiveRoute[]; totals: ArchiveTotals; orders?: ArchiveOrder[] }
