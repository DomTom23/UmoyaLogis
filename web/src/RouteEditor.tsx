import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { RefreshCw, Trash2, X } from "lucide-react";
import L from "leaflet";
import { MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import { CtrlWheelZoom, ZOOM_OPTS } from "./CtrlWheelZoom";
import "leaflet/dist/leaflet.css";
import { api } from "./api";
import { fmtDec1, fmtHM, fmtInt } from "./format";
import type { RouteSheet } from "./types";
import { DragVia, viaIcon, type ViaEvent } from "./viaDrag";

export type { ViaEvent };

function Fit({ points, token }: { points: [number, number][]; token: string }) {
  const map = useMap();
  useEffect(() => {
    if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30], animate: false });
  }, [token, map]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

const KIND = (k: string) => (k === "L" ? "załadunek" : k === "U" ? "rozładunek" : k === "S" ? "start" : "punkt dodatkowy");

/** Edytor przebiegu trasy (jak w Symulatorze): przeciągnij fragment niebieskiej linii na inną drogę, a trasa i koszty przeliczą się same. */
export function RouteEditor({ route, fmt, onVia, onRecalc, onClose }: {
  route: RouteSheet; fmt: string; onVia: (ev: ViaEvent) => Promise<unknown>; onRecalc: () => Promise<unknown>; onClose: () => void;
}) {
  const q = useQuery({ queryKey: ["map", route.variant_id, route.version, fmt], queryFn: () => api.map(route.variant_id, fmt),
    placeholderData: (prev) => prev, staleTime: 30000 });
  const d = q.data;
  const [drag, setDrag] = useState<{ leg: number; lat: number; lon: number } | null>(null);
  const [busy, setBusy] = useState("");
  const base = useRef<{ km: number; cost: number | null; profit: number | null } | null>(null);
  const info = route.route_info, c = route.cost;
  if (base.current === null && info) base.current = { km: info.km, cost: c?.total ?? null, profit: c?.profit ?? null };
  const pts = useMemo(() => {
    const out: [number, number][] = [];
    d?.legs.forEach((leg) => leg.forEach((p) => out.push([p[0], p[1]])));
    d?.stops.forEach((s) => out.push([s.lat, s.lon]));
    return out;
  }, [d?.legs.length, d?.stops.length]);   // eslint-disable-line react-hooks/exhaustive-deps

  const run = async (label: string, fn: () => Promise<unknown>) => {
    setBusy(label);
    try { await fn(); } finally { setBusy(""); }
  };
  const nVias = d?.vias.length ?? 0;
  const straight = d?.straight_legs?.length ?? 0;
  const dKm = info && base.current ? info.km - base.current.km : 0;
  const dProfit = c?.profit != null && base.current?.profit != null ? c.profit - base.current.profit : 0;

  return (
    <div className="modal-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal xwide route-editor">
        <header><h2>Przebieg trasy · {route.code} <span className="small muted">wariant „{route.label}”</span></h2>
          <button className="icon-btn" onClick={onClose}><X size={18} /></button></header>
        <p className="small muted">Złap fragment <b>niebieskiej linii</b> i przeciągnij go na drogę, którą ma jechać ciężarówka - powstanie punkt pośredni, a trasa i koszty przeliczą się
          od razu. Punkt przesuniesz przeciągnięciem, a usuniesz dwuklikiem lub prawym przyciskiem myszy. Esc przerywa przeciąganie.</p>
        {straight > 0 && <div className="alert warn">Odcinki {d!.straight_legs!.map((i) => i + 1).join(", ")} liczone linią prostą (przerywana){d?.error ? `: ${d.error}` : ""}.
              Serwer tras nie wyznaczył dla nich drogi. Spróbuj „Przelicz trasę ponownie” (często to chwilowa awaria serwera) albo przeciągnij linię na drogę.</div>}
        {!!d?.notes?.length && <div className="alert info">Trasę wyznaczono po uproszczeniu zapytania ({d.notes.join("; ")}) - punkt leżał poza drogą dla ciężarówek.
          Sprawdź przebieg na mapie; w razie potrzeby przeciągnij linię na właściwą drogę.</div>}
        <div className="editor-grid">
          <div className="map-wrap">
            {(busy || q.isFetching) && <div className="map-busy">{busy || "Przeliczanie trasy…"}</div>}
            <MapContainer center={[50, 10]} zoom={5} className="map editor-map" scrollWheelZoom {...ZOOM_OPTS} zoomAnimation={false} fadeAnimation={false} markerZoomAnimation={false}>
          <CtrlWheelZoom />
              <TileLayer attribution="&copy; OpenStreetMap" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
              {d?.legs.map((leg, j) => leg.length > 1 && (
                <span key={j}>
                  <Polyline positions={leg as [number, number][]} pathOptions={{ color: "#1b6ee6", weight: 5, opacity: 0.85, dashArray: d.straight_legs?.includes(j) ? "6 8" : undefined }} />
                  <Polyline positions={leg as [number, number][]} pathOptions={{ color: "#1b6ee6", weight: 18, opacity: 0.001, className: "grab-line" }}
                    eventHandlers={{ mousedown: (e) => { L.DomEvent.stopPropagation(e); setDrag({ leg: j, lat: e.latlng.lat, lon: e.latlng.lng }); } }} />
                </span>
              ))}
              {d?.vias.map((v) => (
                <Marker key={`${v.id}-${v.lat}-${v.lon}`} position={[v.lat, v.lon]} icon={viaIcon} draggable
                  eventHandlers={{
                    dragend: (e) => { const ll = (e.target as L.Marker).getLatLng(); run("Przeliczanie trasy…", () => onVia({ action: "move_via", id: v.id, lat: ll.lat, lon: ll.lng })); },
                    dblclick: () => run("Przeliczanie trasy…", () => onVia({ action: "remove_via", id: v.id })),
                    contextmenu: () => run("Przeliczanie trasy…", () => onVia({ action: "remove_via", id: v.id })),
                  }} />
              ))}
              {d?.stops.map((s, j) => (
                <Marker key={`s${j}`} position={[s.lat, s.lon]} zIndexOffset={500} interactive
                        icon={L.divIcon({ className: "", iconSize: undefined, iconAnchor: [13, 13], html: `<div class="pin ${s.kind}">${s.step ?? j + 1}</div>` })}>
                  <Tooltip>{s.step ?? j + 1}. {KIND(s.kind)} {s.order_id !== "START" ? s.order_id : ""}<br />{s.country} {s.postal} {s.city}</Tooltip>
                </Marker>
              ))}
              <DragVia drag={drag} onCancel={() => setDrag(null)}
                onDrop={(leg, lat, lon) => { setDrag(null); run("Przeliczanie trasy…", () => onVia({ action: "add_via", leg, lat, lon })); }} />
              <Fit points={pts} token={`${route.variant_id}-${pts.length > 0}`} />
            </MapContainer>
          </div>
          <aside className="editor-side">
            <div className="kpis">
              <div className="kpi"><span>Długość</span><b>{info ? `${fmtInt(info.km)} km` : "—"}</b>
                <em>{info ? `${fmtDec1(info.hours)} h jazdy` : ""}{Math.abs(dKm) >= 1 ? ` · ${dKm > 0 ? "+" : ""}${fmtInt(dKm)} km po zmianach` : ""}</em></div>
              <div className="kpi"><span>Marża łącznie</span><b className={(c?.profit ?? 0) >= 0 ? "pos" : "neg"}>{c?.profit != null ? `${fmtInt(c.profit)} €` : "—"}</b>
                <em>koszty {c?.total != null ? `${fmtInt(c.total)} €` : "—"}{Math.abs(dProfit) >= 1 ? ` · ${dProfit > 0 ? "+" : ""}${fmtInt(dProfit)} € po zmianach` : ""}</em></div>
            </div>
            {(d?.leg_info?.length ?? 0) > 0 && (
              <table className="ms-tbl" aria-label="Odcinki trasy w edytorze">
                <thead><tr><th>Odcinek</th><th className="r">km</th><th className="r">Czas</th></tr></thead>
                <tbody>{d!.leg_info!.map((l) => (
                  <tr key={l.leg}><td><span className="seg"><b>{l.from_step}</b>→<b>{l.to_step}</b></span></td>
                    <td className="r">{fmtInt(Math.round(l.km))}</td><td className="r">{fmtHM(l.h)}</td></tr>
                ))}</tbody>
              </table>
            )}
            {route.crossings.length > 0 && <p className="small">Na trasie: {route.crossings.map((x) => x.name).join("; ")}.</p>}
            <h4>Punkty pośrednie ({nVias})</h4>
            {nVias === 0 && <p className="small muted">Brak - trasa jedzie najkrótszą drogą wybraną przez serwer tras.</p>}
            <ul className="via-list">
              {d?.vias.map((v, i) => (
                <li key={v.id}>
                  <span><b>{i + 1}.</b> odcinek {v.leg + 1} · {v.lat.toFixed(3)}, {v.lon.toFixed(3)}</span>
                  <button className="icon-btn sm" title="Usuń punkt pośredni" onClick={() => run("Przeliczanie trasy…", () => onVia({ action: "remove_via", id: v.id }))}><Trash2 size={13} /></button>
                </li>
              ))}
            </ul>
            <div className="row-actions" style={{ justifyContent: "flex-start", flexWrap: "wrap" }}>
              <button className="btn-sm" disabled={nVias === 0 || !!busy} onClick={() => run("Przeliczanie trasy…", () => onVia({ action: "reset" }))}>Usuń wszystkie punkty pośrednie</button>
              <button className="btn-sm" disabled={!!busy} onClick={() => run("Przeliczanie trasy po drogach…", onRecalc)}><RefreshCw size={12} /> Przelicz trasę ponownie</button>
            </div>
            <p className="small muted">Zmiany zapisują się od razu w wariancie. Zmiana kolejności punktów albo punktu startowego czyści punkty pośrednie, których to dotyczy.</p>
          </aside>
        </div>
      </div>
    </div>
  );
}
