/** Typy Symulatora (odpowiedzi `/api/sim/*`). */
export type FieldWhen = { key: string; truthy?: boolean; equals?: string | number } | null;
export interface SimField {
  key: string; label: string; kind: "number" | "bool" | "choice" | "multi" | "rules";
  min?: number; max?: number; step?: number; int?: boolean; unit?: string; help?: string; when: FieldWhen;
  options?: { value: string | number; label: string }[];
}
export interface SimGroup { id: string; title: string; shared: boolean; open: boolean; note?: string; fields: SimField[] }
export type SettingValue = number | boolean | string | string[];
export type Rule = Record<string, string | number | boolean | null>;
export interface SimSettings {
  format: string; formats: string[]; values: Record<string, SettingValue>; rules: Rule[]; rule_columns: string[]; rule_directions: string[];
  groups: SimGroup[]; import: { opt_online: boolean; opt_drop: boolean; opt_history: boolean; origin_country: string; origin_postal: string };
}

export interface SimOrder {
  id: string; source: string; client: string; start_country: string; start_postal: string; start_city: string;
  end_country: string; end_postal: string; end_city: string; load_date: string | null; unload_date: string | null;
  weight_t: number; ldm: number; distance_km: number | null; price_eur: number | null; load_type: string; status: string;
  defaults_used: string; [k: string]: unknown;
  // po kwalifikacji
  price_used_eur?: number | null; price_kind?: "oferta" | "szacunek" | "brak"; price_note?: string; exclusion?: string;
  distance_est_km?: number | null; profit_single_eur?: number | null; geo_precise?: boolean;
}
export interface SourceReport { name: string; found: number; kept: number; empty: boolean }
export interface ParseResult { orders: SimOrder[]; report: SourceReport[]; errors: string[]; recorded: { new: number; repeated: number } | null; empty: string; note?: string }
export interface Summary {
  total: number; used: number; excluded: number; estimated: number; reasons: { reason: string; count: number }[]; unlocated: string[]; geo_missing?: number;
}
export interface AnalyzeResult { analysis_id: string | null; orders: SimOrder[]; summary: Summary }

export interface SimStop { kind: "S" | "L" | "U" | "W"; order_id: string; country: string; postal: string; city: string }
export interface SimVariant {
  rank: number; key: string; order_ids: string[]; clients: string[]; estimated_ids: string[];
  profit: number; profit_per_day: number; revenue: number; cost: number; km: number; empty_km: number; days: number;
  ldm: number; weight_t: number; eur_per_km: number; schedule: string; feasible: boolean; end: string; crossings: string;
  stops: SimStop[]; fuel?: number | null; tolls?: number | null; labor?: number | null;
}
export interface Ranking { variants: SimVariant[]; estimated: boolean; truncated: boolean }
export interface SearchResult { ltl: Ranking; ftl: Ranking; origin_note: string; windows: boolean; n_ftl: number; ftl_allowed: boolean }
export interface SimMapData {
  stops: { kind: string; order_id: string; lat: number; lon: number; country: string; postal: string; city: string }[];
  legs: [number, number][][]; straight_legs: number[]; error: string; notes: string[];
}
export interface Origin { country: string; postal: string }
