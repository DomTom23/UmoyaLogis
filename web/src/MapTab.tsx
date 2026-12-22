import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import L from "leaflet";
import { MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import { CtrlWheelZoom, ZOOM_OPTS } from "./CtrlWheelZoom";
import "leaflet/dist/leaflet.css";
import { api } from "./api";
import { fmtHM, fmtInt, fmtMoney, fmtWhen } from "./format";
import type { MapData, MapLeg, MapStop, RouteSheet } from "./types";
import { CHECKS } from "./checks";

const COLOR = "#2563eb", EMPTY = "#64748b", SEL = "#f59e0b";
const KIND: Record<string, string> = { L: "Załadunek", U: "Rozładunek", S: "Start pojazdu", W: "Punkt dodatkowy", R: "Powrót" };
const ARROW: Record<string, string> = { L: "▲", U: "▼", S: "🏁", W: "📍", R: "🏠" };
const place = (s: { country: string; postal: string; city: string }) => [s.country, s.postal, s.city].filter(Boolean).join(" ");
const esc = (t: string) => t.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c] as string));
const dec = (n: number, d = 1) => n.toFixed(d).replace(".", ",");

function Fit({ points, token }: { points: [number, number][]; token: string }) {
  const map = useMap();
  useEffect(() => {
    if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30], animate: false });
  }, [token, map]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

/** Przesuwa mapę na wybrany odcinek albo przystanek z panelu obok (zmiana ``token`` = nowy wybór). */
function Focus({ points, token }: { points: [number, number][]; token: string }) {
  const map = useMap();
  useEffect(() => {
    if (!points.length || !token) return;
    if (points.length === 1) map.setView(points[0]!, Math.max(map.getZoom(), 9), { animate: false });
    else map.fitBounds(L.latLngBounds(points), { padding: [60, 60], animate: false, maxZoom: 11 });
  }, [token, map]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

type Pin = { lat: number; lon: number; cls: string; text: string; lines: string[]; idx: number[] };

/** Pinezki jak w Symulatorze: numer kroku (S, 1, 2, 3…), przystanki w tym samym miejscu łączą się w jedną pinezkę „2,3”. */
function buildPins(stops: MapStop[]): Pin[] {
  const groups = new Map<string, { i: number; s: MapStop }[]>();
  stops.forEach((s, i) => {
    const key = `${s.lat.toFixed(3)}|${s.lon.toFixed(3)}`;
    groups.set(key, [...(groups.get(key) ?? []), { i, s }]);
  });
  return [...groups.values()].map((items) => {
    const kinds = new Set(items.map((x) => x.s.kind));
    const cls = kinds.has("S") ? "S" : kinds.has("W") ? "W" : kinds.has("R") ? "R" : kinds.size > 1 ? "M" : items[0]!.s.kind;
    return {
      lat: items[0]!.s.lat, lon: items[0]!.s.lon, cls, text: items.map((x) => x.s.step ?? "").join(","), idx: items.map((x) => x.i),
      lines: items.map(({ s }) => `${ARROW[s.kind] ?? ""} ${s.step ? `${s.step}. ` : ""}${KIND[s.kind] ?? s.kind}${s.order_id && s.kind !== "S" && s.kind !== "R" ? ` ${s.order_id}` : ""} · ${place(s)}`),
    };
  });
}

const stepName = (s: string) => (s === "S" ? "Start" : s === "R" ? "Powrót" : `Krok ${s}`);

function Kpi({ label, value, sub, cls }: { label: string; value: string; sub?: string; cls?: string }) {
  return <div className={`mk ${cls ?? ""}`}><span className="mk-l">{label}</span><b className="mk-v">{value}</b>{sub && <span className="mk-s">{sub}</span>}</div>;
}

/**
 * Mapa pokazuje **jedną** trasę (wybraną z listy; domyślnie ostatnio otwartą w tabeli): linie kilku tras nachodziły na siebie i nic nie było widać.
 * Obok mapy jest panel: wskaźniki trasy (km, czas, koszty, zysk, zapełnienie naczepy), lista odcinków z długością i czasem, lista numerowanych przystanków
 * z godzinami i ładunkiem na naczepie oraz ostrzeżenia. Kliknięcie odcinka albo przystanku (na mapie lub w panelu) zaznacza go w obu miejscach.
 */
export function MapTab({ routes, fmt, selectedId, onSelect, onEdit }: {
  routes: RouteSheet[]; fmt: string; selectedId: number | null; onSelect: (routeId: number) => void; onEdit: (routeId: number) => void;
}) {
  const r = routes.find((x) => x.route_id === selectedId) ?? routes[0];
  const q = useQuery({ queryKey: ["map", r?.variant_id, r?.version, fmt], queryFn: () => api.map(r!.variant_id, fmt), staleTime: 30000, enabled: !!r });
  const d: MapData | undefined = q.data;
  const [sel, setSel] = useState<{ type: "leg" | "stop"; i: number } | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => { setSel(null); setHover(null); }, [r?.route_id, r?.version]);
  const pts = useMemo(() => {
    const out: [number, number][] = [];
    d?.legs.forEach((leg) => leg.forEach((p) => out.push([p[0], p[1]])));
    d?.stops.forEach((st) => out.push([st.lat, st.lon]));
    return out;
  }, [d]);
  const pins = useMemo(() => buildPins(d?.stops ?? []), [d]);
  const focus = useMemo<[number, number][]>(() => {
    if (!d || !sel) return [];
    if (sel.type === "stop") { const s = d.stops[sel.i]; return s ? [[s.lat, s.lon]] : []; }
    return (d.legs[sel.i] ?? []).map((p) => [p[0], p[1]] as [number, number]);
  }, [d, sel]);
  const info = d?.leg_info ?? [];
  const tot = d?.totals;
  const c = r?.cost;
  const margin = c && c.revenue ? ((c.profit ?? 0) / c.revenue) * 100 : null;
  const legTitle = (l: MapLeg) => `${stepName(l.from_step)} → ${stepName(l.to_step)}: ${l.from} → ${l.to} · ${dec(l.km)} km · ${fmtHM(l.h)}`;
  const warnings: string[] = [];
  if (r?.problems?.length) warnings.push(...r.problems);
  if (tot?.over_std) warnings.push(`${CHECKS.over_std.name}: na naczepie maks. ${tot.over_std}. ${CHECKS.over_std.advice}`);
  if (r?.schedule && !r.schedule.feasible) warnings.push(`Harmonogram nie mieści się w oknach czasowych (największe spóźnienie ${dec(r.schedule.max_late_h)} h).`);
  return (
    <div className="card map-card">
      <div className="map-bar small">
        <label>Trasa na mapie:
          <select className="sel" value={r?.route_id ?? ""} onChange={(e) => onSelect(Number(e.target.value))} aria-label="Trasa na mapie" disabled={!routes.length}>
            {routes.map((x) => <option key={x.route_id} value={x.route_id}>{x.code}{x.label ? ` · ${x.label}` : ""}</option>)}
          </select></label>
        <button className="btn-sm primary" disabled={!r} onClick={() => r && onEdit(r.route_id)}>Edytuj drogi na mapie</button>
        <span className="muted">Mapa pokazuje tylko wybraną trasę. Przeciągnij fragment trasy na inną drogę - koszty przeliczą się od razu.</span>
      </div>
      {routes.length === 0 && <div className="empty">Brak tras do pokazania na mapie.</div>}
      {q.isLoading && <div className="small muted pad">Wyznaczanie trasy…</div>}
      <div className="map-layout">
        <div className="map-col">
          <MapContainer center={[50, 10]} zoom={5} className="map" scrollWheelZoom {...ZOOM_OPTS} zoomAnimation={false} fadeAnimation={false} markerZoomAnimation={false}>
            <CtrlWheelZoom />
            <TileLayer attribution="&copy; OpenStreetMap" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
            {r && d && (
              <span key={r.route_id}>
                {d.legs.map((leg, j) => leg.length > 1 && (
                  <Polyline key={`o${j}`} positions={leg as [number, number][]} pathOptions={{ color: "#fff", weight: 8, opacity: 0.9 }} interactive={false} />
                ))}
                {d.legs.map((leg, j) => leg.length > 1 && (
                  <Polyline key={j} positions={leg as [number, number][]}
                            pathOptions={{ color: sel?.type === "leg" && sel.i === j ? SEL : hover === j ? "#1d4ed8" : (info[j] && !info[j]!.loaded ? EMPTY : COLOR),
                                           weight: sel?.type === "leg" && sel.i === j ? 7 : hover === j ? 6 : 4, opacity: 0.95, dashArray: d.straight_legs?.includes(j) ? "6 8" : undefined }}
                            eventHandlers={{ click: () => setSel({ type: "leg", i: j }), mouseover: () => setHover(j), mouseout: () => setHover((h) => (h === j ? null : h)) }}>
                    {info[j] && <Tooltip sticky>{legTitle(info[j]!)}{info[j]!.loaded ? ` · na naczepie ${dec(info[j]!.ldm)} LDM / ${dec(info[j]!.t)} t` : " · bez ładunku"}</Tooltip>}
                  </Polyline>
                ))}
                {pins.map((p, j) => (
                  <Marker key={j} position={[p.lat, p.lon]} zIndexOffset={500}
                          icon={L.divIcon({ className: "", iconSize: undefined, iconAnchor: [13, 13],
                                            html: `<div class="pin ${p.cls}${sel?.type === "stop" && p.idx.includes(sel.i) ? " sel" : ""}">${esc(p.text)}</div>` })}
                          eventHandlers={{ click: () => setSel({ type: "stop", i: p.idx[0]! }) }}>
                    <Tooltip>{p.lines.map((l, k) => <div key={k}>{l}</div>)}</Tooltip>
                  </Marker>
                ))}
              </span>
            )}
            <Fit points={pts} token={`${r?.route_id}-${pts.length}`} />
            <Focus points={focus} token={sel ? `${sel.type}-${sel.i}-${r?.route_id}` : ""} />
          </MapContainer>
          {(d?.straight_legs?.length ?? 0) > 0 && (
            <div className="alert warn">Linia przerywana = odcinek liczony jako linia prosta, bo serwer tras nie wyznaczył dla niego drogi: {d?.error || "brak szczegółów"}.</div>
          )}
          <div className="legend small">
            {r && <span><i style={{ background: COLOR }} />{r.code} - z ładunkiem</span>}
            <span><i style={{ background: EMPTY }} />jazda bez ładunku</span>
            <span><i style={{ background: SEL }} />zaznaczony odcinek</span>
            <span><span className="lg-pin S" />start</span><span><span className="lg-pin L" />załadunek</span><span><span className="lg-pin U" />rozładunek</span>
            <span className="muted">Numer na pinezce = „Krok” w tabeli (kliknij pinezkę albo odcinek, aby go zaznaczyć w panelu).</span>
          </div>
        </div>
        <aside className="map-side" aria-label="Szczegóły trasy">
          {!r && <div className="empty">Wybierz trasę.</div>}
          {r && (
            <>
              <div className="ms-head"><b>{r.code}</b>{r.label && <span className="muted"> · {r.label}</span>}
                <span className="muted small"> {r.row["Skąd"] ?? ""}{r.row["Dokąd"] ? ` → ${r.row["Dokąd"]}` : ""}</span></div>
              {tot ? (
                <div className="mk-grid" data-testid="map-kpi">
                  <Kpi label="Długość trasy" value={`${fmtInt(Math.round(tot.km))} km`} sub={`z ładunkiem ${fmtInt(Math.round(tot.loaded_km))} · pusto ${fmtInt(Math.round(tot.empty_km))}`} />
                  <Kpi label="Czas jazdy" value={fmtHM(tot.h)} sub={c?.days != null ? `${dec(Number(c.days), 1)} dnia pracy` : undefined} />
                  <Kpi label="Wyjazd → powrót" value={`${fmtWhen(tot.start)}`} sub={`koniec ${fmtWhen(tot.end)}`} />
                  <Kpi label="Zapełnienie naczepy" value={`${dec(tot.peak_ldm)} / ${dec(tot.max_ldm)} LDM`} sub={`${dec(tot.peak_t)} / ${dec(tot.max_t)} t`}
                       cls={tot.peak_ldm > tot.max_ldm || tot.peak_t > tot.max_t ? "bad" : ""} />
                  <Kpi label="Przychód" value={c?.revenue != null ? `${fmtMoney(c.revenue)} €` : "—"} sub={c?.total != null ? `koszty ${fmtMoney(c.total)} €` : undefined} />
                  <Kpi label="Zysk" value={c?.profit != null ? `${fmtMoney(c.profit)} €` : "—"} sub={margin != null ? `marża ${dec(margin)}%` : undefined}
                       cls={c?.profit != null ? (c.profit < 0 ? "bad" : "good") : ""} />
                </div>
              ) : <div className="small muted pad">{q.isLoading ? "Liczenie trasy…" : "Brak danych o trasie."}</div>}
              {warnings.length > 0 && <div className="alert warn" role="alert">{warnings.map((w, i) => <div key={i}>⚠ {w}</div>)}</div>}
              {(d?.crossings?.length ?? 0) > 0 && (
                <div className="ms-cross small"><b>Przeprawy i płatne odcinki:</b> {d!.crossings!.map((x) => x.name).join(", ")}</div>
              )}
              {tot && (tot.wait_h > 0 || tot.rest_h > 0) && (
                <div className="ms-cross small muted">W harmonogramie: postoje {fmtHM(tot.wait_h)}, odpoczynki {fmtHM(tot.rest_h)}.</div>
              )}
              {info.length > 0 && (
                <section className="ms-sec">
                  <h4>Odcinki trasy <span className="muted">({info.length})</span></h4>
                  <table className="ms-tbl" aria-label="Odcinki trasy">
                    <thead><tr><th>Odcinek</th><th className="r">km</th><th className="r">Czas</th><th className="r">Razem</th></tr></thead>
                    <tbody>
                      {info.map((l) => (
                        <tr key={l.leg} className={`${sel?.type === "leg" && sel.i === l.leg ? "sel" : ""} ${l.loaded ? "" : "empty"}`}
                            onClick={() => setSel({ type: "leg", i: l.leg })} onMouseEnter={() => setHover(l.leg)} onMouseLeave={() => setHover(null)}>
                          <td><span className="seg"><b>{l.from_step}</b>→<b>{l.to_step}</b></span>
                            <div className="small muted clip" title={`${l.from} → ${l.to}`}>{l.from} → {l.to}</div>
                            {!l.loaded && <span className="chip">bez ładunku</span>}{l.straight && <span className="chip warn">linia prosta</span>}</td>
                          <td className="r">{fmtInt(Math.round(l.km))}</td><td className="r">{fmtHM(l.h)}</td>
                          <td className="r small muted">{fmtInt(Math.round(l.cum_km))} km<br />{fmtHM(l.cum_h)}</td>
                        </tr>
                      ))}
                    </tbody>
                    {tot && <tfoot><tr><td>Razem</td><td className="r">{fmtInt(Math.round(tot.km))}</td><td className="r">{fmtHM(tot.h)}</td><td /></tr></tfoot>}
                  </table>
                </section>
              )}
              {(d?.stops.length ?? 0) > 0 && (
                <section className="ms-sec">
                  <h4>Przystanki <span className="muted">({d!.stops.length})</span></h4>
                  <ol className="ms-stops" aria-label="Przystanki trasy">
                    {d!.stops.map((s, i) => (
                      <li key={i} className={sel?.type === "stop" && sel.i === i ? "sel" : ""} onClick={() => setSel({ type: "stop", i })}>
                        <span className={`pin ${s.kind}`}>{s.step}</span>
                        <div>
                          <div><b>{ARROW[s.kind]} {KIND[s.kind] ?? s.kind}</b>{s.order_id && s.kind !== "S" && s.kind !== "R" ? ` ${s.order_id}` : ""}{s.client ? <span className="muted"> · {s.client}</span> : null}</div>
                          <div className="small">{place(s)}</div>
                          <div className="small muted">
                            {s.arrive ? `przyjazd ${fmtWhen(s.arrive)}` : ""}{s.depart && s.depart !== s.arrive ? ` · wyjazd ${fmtWhen(s.depart)}` : ""}
                            {s.kind !== "S" ? `${s.arrive ? " · " : ""}na naczepie ${dec(s.ldm_after ?? 0)} LDM / ${dec(s.t_after ?? 0)} t` : ""}
                          </div>
                          {(s.late_h ?? 0) > 0 && <div className="small neg">⚠ spóźnienie {fmtHM(s.late_h!)}</div>}
                          {(s.wait_h ?? 0) >= 0.05 && <div className="small muted">czekanie {fmtHM(s.wait_h!)}</div>}
                          {(s.rest_h ?? 0) > 0 && <div className="small muted">odpoczynek w drodze {fmtHM(s.rest_h!)}</div>}
                        </div>
                      </li>
                    ))}
                  </ol>
                </section>
              )}
            </>
          )}
        </aside>
      </div>
    </div>
  );
}
