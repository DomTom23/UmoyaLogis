import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { api } from "./api";
import { fmtDec1, fmtInt, plural } from "./format";
import type { RouteSheet } from "./types";

interface Metric {
  key: string; label: string; group: string; better: "high" | "low" | null; digits?: 0 | 1; unit: string;
  get: (v: RouteSheet) => number | null;
}
const n = (x: number | null | undefined) => (typeof x === "number" && Number.isFinite(x) ? x : null);
const calDays = (v: RouteSheet) => (v.schedule && v.schedule.total_h > 0 ? Math.ceil(v.schedule.total_h / 24 - 1e-9) : n(v.cost?.days));
const ratio = (a: number | null, b: number | null) => (a !== null && b !== null && b > 0 ? a / b : null);

const METRICS: Metric[] = [
  { key: "profit", label: "Zysk (marża łącznie)", group: "Wynik", better: "high", unit: "€", get: (v) => n(v.cost?.profit) },
  { key: "margin", label: "Marża od przychodu", group: "Wynik", better: "high", digits: 1, unit: "%", get: (v) => { const r = ratio(n(v.cost?.profit), n(v.cost?.revenue)); return r === null ? null : r * 100; } },
  { key: "profit_day", label: "Zysk na dzień trasy", group: "Wynik", better: "high", unit: "€", get: (v) => { const d = calDays(v); return d ? ratio(n(v.cost?.profit), d) ?? (n(v.cost?.profit) !== null ? 0 : null) : null; } },
  { key: "profit_km", label: "Zysk na km", group: "Wynik", better: "high", digits: 1, unit: "€/km", get: (v) => { const p = n(v.cost?.profit), k = n(v.route_info?.km); return p !== null && k ? p / k : null; } },
  { key: "revenue", label: "Przychód", group: "Wynik", better: "high", unit: "€", get: (v) => n(v.cost?.revenue) },
  { key: "total", label: "Koszty łącznie", group: "Koszty", better: "low", unit: "€", get: (v) => n(v.cost?.total) },
  { key: "fuel", label: "Paliwo", group: "Koszty", better: "low", unit: "€", get: (v) => n(v.cost?.fuel) },
  { key: "tolls", label: "Myto", group: "Koszty", better: "low", unit: "€", get: (v) => n(v.cost?.tolls) },
  { key: "labor", label: "Praca kierowcy", group: "Koszty", better: "low", unit: "€", get: (v) => n(v.cost?.labor) },
  { key: "fees", label: "Przeprawy i płatne odcinki", group: "Koszty", better: "low", unit: "€", get: (v) => n(v.cost?.fees) },
  { key: "idle", label: "Postój / czekanie", group: "Koszty", better: "low", unit: "€", get: (v) => n(v.cost?.idle_cost) },
  { key: "km", label: "Kilometry razem", group: "Trasa", better: "low", unit: "km", get: (v) => n(v.route_info?.km) },
  { key: "loaded", label: "Km z ładunkiem", group: "Trasa", better: null, unit: "km", get: (v) => n(v.cost?.loaded_km) },
  { key: "empty", label: "Km puste", group: "Trasa", better: "low", unit: "km", get: (v) => n(v.cost?.empty_km) },
  { key: "empty_pct", label: "Udział pustych km", group: "Trasa", better: "low", digits: 1, unit: "%", get: (v) => { const r = ratio(n(v.cost?.empty_km), n(v.route_info?.km)); return r === null ? null : r * 100; } },
  { key: "hours", label: "Godziny jazdy", group: "Trasa", better: "low", digits: 1, unit: "h", get: (v) => n(v.route_info?.hours) },
  { key: "days", label: "Dni kalendarzowe", group: "Trasa", better: "low", unit: "dni", get: calDays },
  { key: "orders", label: "Liczba zleceń", group: "Ładunek", better: null, unit: "", get: (v) => v.children.length },
  { key: "ldm", label: "Największe obciążenie (LDM)", group: "Ładunek", better: null, digits: 1, unit: "LDM", get: (v) => n(v.cost?.peak_ldm) },
  { key: "weight", label: "Największe obciążenie (t)", group: "Ładunek", better: null, digits: 1, unit: "t", get: (v) => n(v.cost?.peak_weight_t) },
  { key: "late", label: "Spóźnienie względem okien", group: "Terminy", better: "low", digits: 1, unit: "h", get: (v) => (v.schedule ? v.schedule.max_late_h : null) },
  { key: "wait", label: "Czekanie na okna", group: "Terminy", better: "low", digits: 0, unit: "h", get: (v) => (v.schedule ? v.schedule.wait_h : null) },
];

const show = (m: Metric, x: number | null) => (x === null ? "—" : `${m.digits === 1 ? fmtDec1(x) : fmtInt(x)}${m.unit ? ` ${m.unit}` : ""}`);

/** Indeks najlepszego i najgorszego wariantu dla metryki (puste, gdy brak różnicy albo mniej niż dwie wartości). */
function ranking(m: Metric, vs: RouteSheet[]): { best: number | null; worst: number | null } {
  if (!m.better) return { best: null, worst: null };
  const vals = vs.map((v) => m.get(v));
  const ok = vals.map((x, i) => [x, i] as const).filter(([x]) => x !== null) as [number, number][];
  if (ok.length < 2) return { best: null, worst: null };
  const sorted = [...ok].sort((a, b) => (m.better === "high" ? b[0] - a[0] : a[0] - b[0]));
  const [bv, bi] = sorted[0], [wv, wi] = sorted[sorted.length - 1];
  return Math.abs(bv - wv) < 1e-9 ? { best: null, worst: null } : { best: bi, worst: wi };
}

const PROS_CONS = ["profit", "margin", "profit_day", "empty_pct", "days", "late"];

function assess(v: RouteSheet, i: number, vs: RouteSheet[]) {
  const pros: string[] = [], cons: string[] = [];
  if (v.children.length === 0) return { pros, cons: ["Wariant jest pusty (bez zleceń)."] };
  if (!v.evaluated || !v.cost) return { pros, cons: ["Nie da się go jeszcze policzyć (za mało punktów lub brak współrzędnych)."] };
  for (const key of PROS_CONS) {
    const m = METRICS.find((x) => x.key === key)!;
    const r = ranking(m, vs);
    const val = show(m, m.get(v));
    const adj = (up: boolean) => ({ profit: up ? "Najwyższy zysk" : "Najniższy zysk", margin: up ? "Najwyższa marża" : "Najniższa marża",
      profit_day: up ? "Najlepszy zysk na dzień" : "Najgorszy zysk na dzień", empty_pct: up ? "Najmniej pustych km" : "Najwięcej pustych km",
      days: up ? "Najkrócej w terenie" : "Najdłużej w terenie", late: up ? "Najmniejsze spóźnienia" : "Największe spóźnienia" }[key]!);
    if (r.best === i) pros.push(`${adj(true)}: ${val}`);
    if (r.worst === i) cons.push(`${adj(false)}: ${val}`);
  }
  const s = v.schedule;
  if (s && !s.feasible) cons.push(`Nie mieści się w oknach czasowych (spóźnienie do ${fmtDec1(s.max_late_h)} h).`);
  else if (s && s.feasible && vs.some((x) => x.schedule && !x.schedule.feasible)) pros.push("Mieści się we wszystkich oknach czasowych.");
  if ((v.cost.peak_ldm ?? 0) > v.limits.max_ldm || (v.cost.peak_weight_t ?? 0) > v.limits.max_weight_t) cons.push("Przekracza limit naczepy (LDM lub waga).");
  if (v.route_info && !v.route_info.real) cons.push("Trasa orientacyjna (linia prosta) - wyniki przybliżone.");
  else if (v.route_info && v.route_info.straight_legs.length) cons.push(`Odcinki ${v.route_info.straight_legs.map((x) => x + 1).join(", ")} liczone linią prostą - wyniki przybliżone.`);
  if (v.crossings.length) cons.push(`Przeprawy/tunele: ${v.crossings.map((x) => x.name).join("; ")}.`);
  v.problems.forEach((p) => cons.push(p));
  return { pros, cons };
}

/** Poziome słupki jednej metryki dla wszystkich wariantów (długość = wartość; ujemne zaznaczone na czerwono). */
function Bars({ title, metric, vs, color }: { title: string; metric: Metric; vs: RouteSheet[]; color?: string }) {
  const vals = vs.map((v) => metric.get(v));
  const max = Math.max(1e-9, ...vals.map((x) => Math.abs(x ?? 0)));
  return (
    <div className="chart">
      <h4>{title}</h4>
      {vs.map((v, i) => {
        const x = vals[i];
        return (
          <div key={v.variant_id} className="bar-row">
            <span className="bar-label" title={v.label}>{v.label}</span>
            <span className="bar-track">{x !== null && <i className="bar" style={{ width: `${Math.max(1.5, (Math.abs(x) / max) * 100)}%`, background: x < 0 ? "var(--bad)" : color ?? "var(--blue)" }} />}</span>
            <span className="bar-val">{show(metric, x)}</span>
          </div>
        );
      })}
    </div>
  );
}

/** Dwa słupki obok siebie: pełne i puste kilometry (jeden wspólny pasek na wariant). */
function KmChart({ vs }: { vs: RouteSheet[] }) {
  const tot = vs.map((v) => n(v.route_info?.km) ?? 0);
  const max = Math.max(1e-9, ...tot);
  return (
    <div className="chart">
      <h4>Kilometry: z ładunkiem i puste</h4>
      {vs.map((v, i) => {
        const l = n(v.cost?.loaded_km) ?? 0, e = n(v.cost?.empty_km) ?? 0;
        return (
          <div key={v.variant_id} className="bar-row">
            <span className="bar-label" title={v.label}>{v.label}</span>
            <span className="bar-track">
              <i className="bar" style={{ width: `${(l / max) * 100}%`, background: "var(--blue)" }} title={`z ładunkiem: ${fmtInt(l)} km`} />
              <i className="bar" style={{ width: `${(e / max) * 100}%`, background: "#cbd5e1" }} title={`puste: ${fmtInt(e)} km`} />
            </span>
            <span className="bar-val">{fmtInt(tot[i])} km</span>
          </div>
        );
      })}
      <div className="small muted chart-legend"><i style={{ background: "var(--blue)" }} /> z ładunkiem <i style={{ background: "#cbd5e1" }} /> puste</div>
    </div>
  );
}

/** Przychód, koszty i zysk każdego wariantu obok siebie (trzy słupki na wariant). */
function MoneyChart({ vs }: { vs: RouteSheet[] }) {
  const rows = vs.map((v) => [n(v.cost?.revenue) ?? 0, n(v.cost?.total) ?? 0, n(v.cost?.profit) ?? 0] as const);
  const max = Math.max(1e-9, ...rows.flat().map(Math.abs));
  const names = ["Przychód", "Koszty", "Zysk"], colors = ["var(--blue)", "var(--warn)", "var(--ok)"];
  return (
    <div className="chart wide">
      <h4>Przychód, koszty i zysk</h4>
      {vs.map((v, i) => (
        <div key={v.variant_id} className="bar-group">
          <span className="bar-label" title={v.label}>{v.label}</span>
          <div>
            {rows[i].map((x, j) => (
              <div key={j} className="bar-row slim">
                <span className="bar-track"><i className="bar" style={{ width: `${Math.max(x === 0 ? 0 : 1.5, (Math.abs(x) / max) * 100)}%`, background: j === 2 && x < 0 ? "var(--bad)" : colors[j] }} /></span>
                <span className="bar-val">{names[j]} {fmtInt(x)} €</span>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

export function CompareDialog({ routeId, code, fmt, onClose, onSelect }: {
  routeId: number; code: string; fmt: string; onClose: () => void; onSelect: (variantId: number) => void;
}) {
  const q = useQuery({ queryKey: ["compare", routeId, fmt], queryFn: () => api.compare(routeId, fmt), refetchInterval: 8000 });
  const vs = q.data?.variants ?? [];
  const groups = useMemo(() => [...new Set(METRICS.map((m) => m.group))], []);
  const active = q.data?.active_variant_id;
  const evaluated = vs.filter((v) => v.evaluated && v.cost);
  return (
    <div className="modal-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal xwide">
        <header><h2>Porównanie wariantów · {q.data?.code ?? code}</h2><button className="icon-btn" onClick={onClose}><X size={18} /></button></header>
        {q.isLoading && <div className="empty">Liczenie wariantów…</div>}
        {q.isError && <div className="alert warn">Nie udało się wczytać porównania: {(q.error as Error).message}</div>}
        {vs.length === 1 && <div className="alert info">Ta trasa ma tylko jeden wariant. Dodaj kolejny („Nowy wariant (kopia wybranego)” w wierszu „Warianty trasy”), zmień w nim zlecenia lub kolejność punktów i wróć tutaj.</div>}
        {vs.length > 0 && (
          <>
            <div className="cmp-cards" style={{ gridTemplateColumns: `repeat(${Math.min(vs.length, 3)}, minmax(0, 1fr))` }}>
              {vs.map((v, i) => {
                const a = assess(v, i, vs);
                return (
                  <div key={v.variant_id} className={`cmp-card ${v.variant_id === active ? "active" : ""}`}>
                    <div className="cmp-title"><b>{v.label}</b>{v.variant_id === active && <span title="Wariant aktywny"> ⭐</span>}
                      <span className="small muted"> · {v.children.length} {plural(v.children.length, "zlecenie", "zlecenia", "zleceń")}</span></div>
                    {a.pros.map((t, k) => <div key={`p${k}`} className="pro">✔ {t}</div>)}
                    {a.cons.map((t, k) => <div key={`c${k}`} className="con">✖ {t}</div>)}
                    {!a.pros.length && !a.cons.length && <div className="small muted">Bez wyróżników względem pozostałych.</div>}
                  </div>
                );
              })}
            </div>

            <div className="cmp-scroll">
              <table className="cmp-table">
                <thead><tr><th />
                  {vs.map((v) => (
                    <th key={v.variant_id}>{v.label}{v.variant_id === active && " ⭐"}
                      <div><button className="btn-sm" disabled={v.variant_id === active} onClick={() => { onSelect(v.variant_id); onClose(); }}
                                   title={v.variant_id === active ? "Ten wariant jest już wybrany dla trasy" : "Wybierz ten wariant (⭐): to on liczy się w trasie i pojedzie po jej rozpoczęciu"}>Wybierz wariant</button></div></th>
                  ))}</tr></thead>
                <tbody>
                  {groups.map((g) => (
                    <FragmentRows key={g} group={g} vs={vs} />
                  ))}
                </tbody>
              </table>
            </div>
            <p className="small muted">Zielone tło = najlepszy wariant w wierszu, czerwony tekst = najsłabszy (gdy wartości się różnią).
              Koszty liczone z formatu ustawień „{fmt}”; trasy po drogach dla ciężarówek, jeśli serwer tras je wyznaczył.</p>

            {evaluated.length > 0 && (
              <div className="charts">
                <MoneyChart vs={evaluated} />
                <Bars title="Zysk na dzień trasy (€)" metric={METRICS.find((m) => m.key === "profit_day")!} vs={evaluated} color="var(--ok)" />
                <Bars title="Zysk na km (€/km)" metric={METRICS.find((m) => m.key === "profit_km")!} vs={evaluated} color="var(--ok)" />
                <KmChart vs={evaluated} />
                <Bars title="Dni kalendarzowe" metric={METRICS.find((m) => m.key === "days")!} vs={evaluated} color="#6366f1" />
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function FragmentRows({ group, vs }: { group: string; vs: RouteSheet[] }) {
  return (
    <>
      <tr className="cmp-group"><td colSpan={vs.length + 1}>{group}</td></tr>
      {METRICS.filter((m) => m.group === group).map((m) => {
        const r = ranking(m, vs);
        return (
          <tr key={m.key}>
            <td>{m.label}</td>
            {vs.map((v, i) => (
              <td key={v.variant_id} className={`num ${r.best === i ? "best" : ""} ${r.worst === i ? "worst" : ""}`}>{show(m, m.get(v))}</td>
            ))}
          </tr>
        );
      })}
    </>
  );
}
