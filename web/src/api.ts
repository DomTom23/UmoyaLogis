import type { DashboardData, Account, ArchiveData, CompareData, Config, LdmRecalc, MapData, ParsedOffer, PoolOrder, RegistrationMode, RegistrationSettings, RouteBrief, RouteSheet, RouteStatus, SavedView, Scope, SessionInfo, StopsData, SuggestResult, TableView, Vehicle } from "./types";
import type { AnalyzeResult, FxState, Ghost, HistoryFilter, HistoryResult, ManualVariant, Origin, OwnedRow, ParseResult, PointRow, PostalCheck, Ranking, Rule, SavedRanking, SavedTable, SearchResult, SimMapData, SimOrder, SimSettings, TextSource, Via, VariantDetail, Workspace } from "./sim/types";

export class ApiError extends Error {
  constructor(public status: number, public data: any) {
    super(data?.message ?? (typeof data?.detail === "string" ? data.detail : undefined) ?? `Błąd ${status}`);
  }
  get conflict() { return this.status === 409 && (this.data?.code === "conflict" || this.data?.code === "gone"); }
}

let user = "";
export const setApiUser = (u: string) => { user = u.trim(); };

export async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (user) headers["X-User"] = encodeURIComponent(user);        // nagłówki HTTP: tylko ASCII
  const res = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const text = await res.text();
  const data = text ? JSON.parse(text) : {};
  if (!res.ok) throw new ApiError(res.status, data?.detail && typeof data.detail === "object" ? data.detail : data);
  return data as T;
}
export const q = (o: Record<string, string | undefined>) =>
  "?" + Object.entries(o).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(v!)}`).join("&");

export const api = {
  session: () => req<SessionInfo>("GET", "/api/session"),
  login: (username: string, password: string) => req<{ ok: boolean; user: Account }>("POST", "/api/login", { username, password }),
  setup: (b: { setup_password: string; username: string; display_name: string; password: string }) =>
    req<{ ok: boolean }>("POST", "/api/setup", b),
  logout: () => req("POST", "/api/logout"),
  changePassword: (old_password: string, new_password: string) => req("POST", "/api/me/password", { old_password, new_password }),
  register: (b: { username: string; display_name: string; password: string; code: string }) =>
    req<{ ok: boolean; pending: boolean; user: Account | null }>("POST", "/api/register", b),
  registrationSettings: () => req<RegistrationSettings>("GET", "/api/settings/registration"),
  setRegistration: (mode: RegistrationMode) => req<{ mode: string }>("PUT", "/api/settings/registration", { mode }),
  rejectUser: (id: number) => req<{ ok: boolean }>("DELETE", `/api/users/${id}/pending`),
  users: () => req<Account[]>("GET", "/api/users"),
  createUser: (b: { username: string; display_name: string; password: string; role: string; format_name?: string }) =>
    req<Account>("POST", "/api/users", b),
  patchUser: (id: number, b: Record<string, unknown>) => req<Account>("PATCH", `/api/users/${id}`, b),
  config: (fmt?: string) => req<Config>("GET", "/api/config" + q({ fmt })),
  vehicles: (scope: Scope) => req<Vehicle[]>("GET", "/api/vehicles" + q({ scope })),
  fleet: (vid: number, scope: Scope, fmt: string, selected: string) =>
    req<{ routes: RouteSheet[] }>("GET", `/api/vehicles/${vid}/fleet` + q({ scope, fmt, selected })),
  /** Zakończone trasy auta (zamrożone migawki z archiwum, najnowsza pierwsza). */
  done: (vid: number, scope: Scope, fmt: string) => req<{ routes: RouteSheet[] }>("GET", `/api/vehicles/${vid}/done` + q({ scope, fmt })),
  routeList: (vid: number, scope: Scope, status?: RouteStatus) => req<RouteBrief[]>("GET", `/api/vehicles/${vid}/routes` + q({ scope, status })),
  /** Zmiana statusu trasy: ``active`` = rozpocznij / wznów, ``done`` = zakończ (zamraża liczby, zapis do archiwum), ``draft`` = cofnij do roboczych. */
  setStatus: (rid: number, status: RouteStatus, o: { variantId?: number; force?: boolean; fmt?: string } = {}) =>
    req<{ status: RouteStatus; route_id: number; active_variant_id: number | null }>("POST", `/api/routes/${rid}/status`, { status, variant_id: o.variantId ?? null, force: !!o.force, format: o.fmt || null }),
  setRouteDriver: (rid: number, driver: string) => req<{ ok: boolean; driver: string; drivers: { id: number; name: string; active: boolean }[] }>("PUT", `/api/routes/${rid}/driver`, { driver }),
  drivers: () => req<{ drivers: { id: number; name: string; active: boolean }[] }>("GET", "/api/drivers"),
  addDriver: (name: string) => req<{ drivers: { id: number; name: string; active: boolean }[] }>("POST", "/api/drivers", { name }),
  removeDriver: (id: number) => req<{ drivers: { id: number; name: string; active: boolean }[] }>("DELETE", `/api/drivers/${id}`),
  renameVariant: (id: number, label: string) => req<{ label: string }>("PUT", `/api/variants/${id}/label`, { label }),
  archive: (f: { vehicleId?: number | null; from?: string; to?: string; orders?: boolean }, scope: Scope) =>
    req<ArchiveData>("GET", "/api/archive" + q({ scope, vehicle_id: f.vehicleId ? String(f.vehicleId) : undefined, date_from: f.from, date_to: f.to, orders: f.orders ? "true" : undefined })),
  /** Pobiera plik z archiwum (xlsx albo csv) z nagłówkiem tożsamości jak pozostałe zapytania. */
  archiveFile: async (kind: "xlsx" | "routes" | "orders", f: { vehicleId?: number | null; from?: string; to?: string }, scope: Scope): Promise<Blob> => {
    const headers: Record<string, string> = user ? { "X-User": encodeURIComponent(user) } : {};
    const path = kind === "xlsx" ? "/api/archive/export.xlsx" : "/api/archive/export.csv";
    const res = await fetch(path + q({ scope, kind: kind === "xlsx" ? undefined : kind, vehicle_id: f.vehicleId ? String(f.vehicleId) : undefined, date_from: f.from, date_to: f.to }), { headers });
    if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => ({})));
    return res.blob();
  },
  variant: (id: number, fmt: string) => req<RouteSheet>("GET", `/api/variants/${id}` + q({ fmt })),
  compare: (rid: number, fmt: string) => req<CompareData>("GET", `/api/routes/${rid}/compare` + q({ fmt })),
  map: (id: number, fmt: string) => req<MapData>("GET", `/api/variants/${id}/map` + q({ fmt })),
  stops: (id: number, fmt: string) => req<StopsData>("GET", `/api/variants/${id}/stops` + q({ fmt })),
  optimizeStops: (id: number, fmt: string) =>
    req<{ version: number; changed: boolean; order: number[] | null; saved_km: number; saved_eur: number; message: string }>("POST", `/api/variants/${id}/optimize`, { format: fmt }),
  setStops: (id: number, version: number, order: number[], remove: number[], notes: Record<string, string>, scope: Scope) =>
    req<{ version: number }>("PUT", `/api/variants/${id}/stops` + q({ scope }), { version, order, remove, notes }),
  dashboard: (scope: Scope) => req<DashboardData>("GET", "/api/dashboard" + q({ scope })),
  recalc: (id: number) => req<{ ok: boolean }>("POST", `/api/variants/${id}/recalc`),
  setStart: (id: number, version: number, b: { country?: string; postal?: string; city?: string; start_at?: string | null; base?: boolean }, fmt: string, scope: Scope) =>
    req<{ version: number }>("PUT", `/api/variants/${id}/start` + q({ scope }), { version, ...b, format: fmt }),
  addWaypoint: (id: number, version: number, w: { country: string; postal: string; city: string; note: string; position: number | null },
                fmt: string, scope: Scope) =>
    req<{ version: number }>("POST", `/api/variants/${id}/waypoints` + q({ scope }), { version, ...w, format: fmt }),
  via: (id: number, version: number, ev: { action: string; leg?: number; id?: number; lat?: number; lon?: number }, fmt: string, scope: Scope) =>
    req<{ version: number }>("POST", `/api/variants/${id}/vias` + q({ scope }), { version, ...ev, format: fmt }),
  orderData: (id: number, orderId: string, version: number, fields: Record<string, unknown>, fmt: string, scope: Scope) =>
    req<{ version: number; ldm_recalc?: LdmRecalc }>("PATCH", `/api/variants/${id}/orders/${encodeURIComponent(orderId)}/data` + q({ scope }), { version, fields, format: fmt }),
  /** Edycja zlecenia w tabeli „Zlecenia z wyszukiwania”: zapis w puli i we wczytanych ofertach Symulatora. ``expect`` = kraje i kody zlecenia sprzed zmiany. */
  editPoolOrder: (orderId: string, expect: Record<string, unknown>, fields: Record<string, unknown>, fmt: string) =>
    req<{ order: PoolOrder; lists: { pool: boolean; workspace: boolean }; ldm_recalc?: LdmRecalc }>("PATCH", `/api/pool/orders/${encodeURIComponent(orderId)}`, { expect, fields, format: fmt }),
  clearVariant: (id: number, version: number, scope: Scope) =>
    req<{ version: number }>("POST", `/api/variants/${id}/clear` + q({ scope }), { version }),
  copyVariant: (id: number, toScope: Scope, scope: Scope) =>
    req<{ route_id: number; variant_id: number }>("POST", `/api/variants/${id}/copy` + q({ scope }), { to_scope: toScope }),
  views: () => req<SavedView[]>("GET", "/api/views"),
  saveView: (name: string, data: TableView, isDefault: boolean) => req<{ name: string }>("PUT", `/api/views/${encodeURIComponent(name)}`, { data, is_default: isDefault }),
  defaultView: (name: string | null) => req("POST", "/api/views/default", { name }),
  deleteView: (name: string) => req("DELETE", `/api/views/${encodeURIComponent(name)}`),
  /** Pobiera Excel z trasami auta (z nagłówkiem tożsamości jak pozostałe zapytania) i zwraca plik do zapisania. */
  exportFleet: async (vid: number, scope: Scope, fmt: string, selected: string): Promise<Blob> => {
    const headers: Record<string, string> = user ? { "X-User": encodeURIComponent(user) } : {};
    const res = await fetch(`/api/vehicles/${vid}/export.xlsx` + q({ scope, fmt, selected }), { headers });
    if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => ({})));
    return res.blob();
  },
  pool: (fmt: string) => req<{ format: string; saved_at: string; orders: PoolOrder[] }>("GET", "/api/pool" + q({ fmt })),
  createRoute: (vid: number, scope: Scope) =>
    req<{ route_id: number; variant_id: number }>("POST", `/api/vehicles/${vid}/routes` + q({ scope })),
  deleteRoute: (rid: number) => req("DELETE", `/api/routes/${rid}`),
  moveRoute: (rid: number, delta: number) => req("POST", `/api/routes/${rid}/move`, { delta }),
  addVariant: (rid: number, copyFrom: number | null, scope: Scope, label = "") =>
    req<{ variant_id: number }>("POST", `/api/routes/${rid}/variants` + q({ scope }), { copy_from: copyFrom, label }),
  activate: (rid: number, variantId: number) => req("POST", `/api/routes/${rid}/activate`, { variant_id: variantId }),
  deleteVariant: (id: number) => req("DELETE", `/api/variants/${id}`),
  editOrders: (id: number, version: number, edits: Record<string, unknown>[], scope: Scope, fmt?: string) =>
    req<{ version: number }>("PATCH", `/api/variants/${id}/orders` + q({ scope }), { version, edits, format: fmt || null }),     // format: lista zleceń, na którą wrócą zmiany
  addOrders: (id: number, version: number, orderIds: string[], manual: Record<string, unknown>[], fmt: string, scope: Scope,
              stops?: { kind: string; order_id: string }[], insert?: { order_id: string; load_at: number; unload_at: number },
              start?: { country: string; postal: string; city: string } | null, startAt?: string | null) =>
    req<{ version: number; problems?: string[] }>("POST", `/api/variants/${id}/orders` + q({ scope }),
      { version, order_ids: orderIds, manual, format: fmt, stops: stops ?? [], insert: insert ?? null, start: start ?? null, start_at: start ? (startAt ?? null) : null }),
  parseOrderText: (text: string, fmt: string) =>
    req<{ orders: ParsedOffer[]; source: string }>("POST", "/api/orders/parse", { text, format: fmt || null }),
  suggest: (id: number, fmt: string, detour: number) => req<SuggestResult>("GET", `/api/variants/${id}/suggest` + q({ fmt, detour: String(detour) })),
  removeOrder: (id: number, orderId: string, version: number, scope: Scope) =>
    req<{ version: number; removed: Record<string, unknown> }>("DELETE", `/api/variants/${id}/orders/${encodeURIComponent(orderId)}` + q({ version: String(version), scope })),
  moveOrder: (fromVariant: number, toVariant: number, orderId: string, version: number, toVersion: number, scope: Scope, at?: { order: number; stop: number }) =>
    req<{ version: number; to_version: number; at: { order: number; stop: number } }>("POST", `/api/variants/${fromVariant}/orders/${encodeURIComponent(orderId)}/move` + q({ scope }),
      { to_variant: toVariant, version, to_version: toVersion, at }),
  reorderRoute: (rid: number, index: number) => req("POST", `/api/routes/${rid}/reorder`, { index }),
  paidSections: (id: number, version: number, sections: unknown[], scope: Scope) =>
    req<{ version: number }>("PUT", `/api/variants/${id}/paid-sections` + q({ scope }), { version, sections }),
  settings: (id: number, version: number, body: { label?: string; note?: string; start_at?: string | null }, scope: Scope) =>
    req<{ version: number }>("PUT", `/api/variants/${id}/settings` + q({ scope }), { version, ...body }),
  saveVehicle: (v: Partial<Vehicle> & { name: string }, id?: number) =>
    req<{ id: number }>(id ? "PUT" : "POST", id ? `/api/vehicles/${id}` : "/api/vehicles", v),
  retireVehicle: (id: number) => req("DELETE", `/api/vehicles/${id}`),
};

// ------------------------------------------------------------------ Symulator

/** Kalkulator -> Symulator: wariant trasy jako podstawa dalszej pracy (``continue``) albo trasa powrotna od jego końca (``return``). */
export interface ToSimResult { format: string; rev: string; hidden: string[]; n_base: number }
export const toSimulator = (variantId: number, b: { mode: "continue" | "return"; format?: string; return_to?: { country: string; postal: string } | null }) =>
  req<ToSimResult>("POST", `/api/variants/${variantId}/to-simulator`, b);

export const simApi = {
  settings: (fmt?: string) => req<SimSettings>("GET", "/api/sim/settings" + q({ fmt })),
  fx: () => req<FxState>("GET", "/api/sim/fx"),
  fxRefresh: () => req<FxState>("POST", "/api/sim/fx/refresh"),
  saveSettings: (fmt: string | undefined, values: Record<string, unknown>, rules?: Rule[]) =>
    req<SimSettings>("PUT", "/api/sim/settings", { format: fmt, values, rules }),
  createFormat: (name: string, from?: string) => req<SimSettings>("POST", "/api/sim/formats", { name, from_format: from }),
  deleteFormat: (name: string) => req("DELETE", `/api/sim/formats/${encodeURIComponent(name)}`),
  example: () => req<{ text: string }>("GET", "/api/sim/example"),
  parse: (b: { format?: string; text: string; files: { name: string; data: string }[]; drop_no_price: boolean; keep_history: boolean; current?: SimOrder[]; sources?: TextSource[] }) =>
    req<ParseResult>("POST", "/api/sim/parse", b),
  analyze: (fmt: string | undefined, orders: SimOrder[], online: boolean, removed: string[], progressId?: string, fresh = false, prefer: string[] = []) =>
    req<AnalyzeResult>("POST", "/api/sim/analyze", { format: fmt, orders, online, removed, progress_id: progressId, fresh, prefer }),
  /** Postęp długich obliczeń pod identyfikatorem nadanym przez przeglądarkę: ``geo`` = ustalanie położenia kodów, ``routes`` = trasy po drogach dla wariantów. */
  progress: (pid: string) => req<{ phase?: "geo" | "routes"; done?: number; total?: number }>("GET", `/api/sim/progress/${encodeURIComponent(pid)}`),
  search: (fmt: string | undefined, analysisId: string, origin: Origin | null, startAt: string | null, banned: string[], points: PointRow[],
           owned: OwnedRow[] = [], fixed: string[] = [], manual: ManualVariant[] = [], end: Origin | null = null, progressId?: string) =>
    req<SearchResult>("POST", "/api/sim/search", { format: fmt, analysis_id: analysisId, origin, start_at: startAt, banned, points, owned, fixed, manual, end, progress_id: progressId }),
  /** Szczegóły wariantu (trasa z punktami pośrednimi, koszty, krok po kroku); ``event`` = zmiana punktów pośrednich z mapy, ``recalc`` = trasa od nowa. */
  detail: (aid: string, kind: string, key: string, vias: Via[], event?: { action: string; leg?: number; id?: number; lat?: number; lon?: number }, recalc = false) =>
    req<VariantDetail>("POST", `/api/sim/analysis/${aid}/detail`, { kind, key, vias, event: event ?? null, recalc }),
  /** Zmiana składu wariantu w miejscu (lista nowych zleceń); odpowiedź ma ``error``, gdy nie da się ułożyć trasy. */
  editVariant: (aid: string, kind: string, key: string, ids: string[]) =>
    req<{ ranking?: Ranking; key?: string; ids?: string[]; error?: string }>("POST", `/api/sim/analysis/${aid}/variant`, { kind, key, ids }),
  /** Ręczna kolejność przystanków wariantu (przeciąganie w „Przebiegu krok po kroku”); odpowiedź ma ``error``, gdy kolejność jest niemożliwa (rozładunek przed załadunkiem, przepełniona naczepa). */
  reorderVariant: (aid: string, kind: string, key: string, stops: { kind: string; order_id: string }[]) =>
    req<{ ranking?: Ranking; key?: string; ids?: string[]; stops?: { kind: string; order_id: string }[]; error?: string }>("POST", `/api/sim/analysis/${aid}/variant/order`, { kind, key, stops }),
  checkPostal: (country: string, postal: string, city: string, online: boolean) => req<PostalCheck>("POST", "/api/sim/geo/check", { country, postal, city, online }),
  postalStatus: (online: boolean) => req<{ db: PostalCheck["db"]; cache_report: PostalCheck["cache_report"] }>("GET", "/api/sim/geo/status" + q({ online: String(online) })),
  rankings: () => req<{ rankings: SavedRanking[] }>("GET", "/api/sim/rankings"),
  saveRanking: (b: { analysis_id: string; kind: string; keys: string[]; name: string; overwrite: boolean; firm: boolean }) =>
    req<{ name: string; rankings: SavedRanking[] }>("POST", "/api/sim/rankings", b),
  loadRanking: (name: string) => req<{ columns: string[]; rows: Record<string, string | number | null>[] }>("GET", `/api/sim/rankings/${encodeURIComponent(name)}`),
  deleteRanking: (name: string) => req<{ deleted: boolean; rankings: SavedRanking[] }>("DELETE", `/api/sim/rankings/${encodeURIComponent(name)}`),
  ghosts: (aid: string, kind: string, key: string) => req<{ ghosts: Ghost[] }>("GET", `/api/sim/analysis/${aid}/ghosts` + q({ kind, key })),
  workspace: (fmt?: string) => req<Partial<Workspace>>("GET", "/api/sim/workspace" + q({ fmt })),
  saveWorkspace: (fmt: string | undefined, data: Workspace) => req<{ rev: string }>("PUT", "/api/sim/workspace", { format: fmt, data }),
  /** Zapis przy zamykaniu karty: ``keepalive`` pozwala żądaniu dokończyć się po wyjściu ze strony. */
  saveWorkspaceOnExit: (fmt: string | undefined, data: Workspace) => {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (user) headers["X-User"] = encodeURIComponent(user);
    void fetch("/api/sim/workspace", { method: "PUT", headers, keepalive: true, body: JSON.stringify({ format: fmt, data }) }).catch(() => undefined);
  },
  clearWorkspace: (fmt?: string) => req("DELETE", "/api/sim/workspace" + q({ fmt })),
  tables: () => req<{ tables: SavedTable[] }>("GET", "/api/sim/tables"),
  saveTable: (name: string, orders: SimOrder[], overwrite: boolean) => req<{ name: string; tables: SavedTable[] }>("POST", "/api/sim/tables", { name, orders, overwrite }),
  loadTable: (name: string) => req<{ orders: SimOrder[] }>("GET", `/api/sim/tables/${encodeURIComponent(name)}`),
  deleteTable: (name: string) => req<{ deleted: boolean; tables: SavedTable[] }>("DELETE", `/api/sim/tables/${encodeURIComponent(name)}`),
  historyCount: () => req<{ total: number }>("GET", "/api/sim/history/count"),
  history: (f: Partial<HistoryFilter>) => req<HistoryResult>("POST", "/api/sim/history", f),
  /** Jedna baza zleceń: poprawka zlecenia po stałym identyfikatorze trafia do historii, zapisanych tabel, pul, stanów roboczych i planów tras (zakończone są zamrożone). */
  editOrderDb: (uid: string, fields: Record<string, string | number | null>, origin: "sim" | "history", format?: string) =>
    req<{ updated: { history: number; saved: number; pool: number; workspaces: number; plans: number }; total: number }>("PATCH", `/api/orders/${encodeURIComponent(uid)}`, { fields, origin, format }),
  orderChanges: (uid: string) => req<{ changes: { ts: string; by: string; origin: string; field: string; old: string | null; new: string | null }[] }>("GET", `/api/orders/${encodeURIComponent(uid)}/changes`),
  updateHistory: (changes: { id: number; realized_price_eur: number | null; outcome: string; note: string }[]) => req<{ updated: number }>("PATCH", "/api/sim/history", { changes }),
  manualCoords: (codes: { country: string; postal: string; lat: number; lon: number }[]) => req<{ saved: number; errors: string[] }>("POST", "/api/sim/geo/manual", { codes }),
  variantMap: (aid: string, kind: string, key: string) => req<SimMapData>("GET", `/api/sim/analysis/${aid}/map` + q({ kind, key })),
};
