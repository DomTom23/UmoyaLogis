import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import L from "leaflet";
import { CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import { CtrlWheelZoom } from "./CtrlWheelZoom";
import "leaflet/dist/leaflet.css";
import { api } from "./api";
import type { RouteSheet } from "./types";


const COLOR = "#2563eb";

function Fit({ points, token }: { points: [number, number][]; token: string }) {
  const map = useMap();
  useEffect(() => {
    if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30], animate: false });
  }, [token, map]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

/** Mapa pokazuje **jedną** trasę (wybraną z listy; domyślnie ostatnio otwartą w tabeli): linie kilku tras nachodziły na siebie i nic nie było widać. */
export function MapTab({ routes, fmt, selectedId, onSelect, onEdit }: {
  routes: RouteSheet[]; fmt: string; selectedId: number | null; onSelect: (routeId: number) => void; onEdit: (routeId: number) => void;
}) {
  const r = routes.find((x) => x.route_id === selectedId) ?? routes[0];
  const q = useQuery({ queryKey: ["map", r?.variant_id, r?.version, fmt], queryFn: () => api.map(r!.variant_id, fmt), staleTime: 30000, enabled: !!r });
  const d = q.data;
  const pts: [number, number][] = [];
  d?.legs.forEach((leg) => leg.forEach((p) => pts.push([p[0], p[1]])));
  d?.stops.forEach((st) => pts.push([st.lat, st.lon]));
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
      <MapContainer center={[50, 10]} zoom={5} className="map" scrollWheelZoom zoomAnimation={false} fadeAnimation={false} markerZoomAnimation={false}>
          <CtrlWheelZoom />
        <TileLayer attribution="&copy; OpenStreetMap" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
        {r && d && (
          <span key={r.route_id}>
            {d.legs.map((leg, j) => leg.length > 1 && (
              <Polyline key={j} positions={leg as [number, number][]} pathOptions={{ color: COLOR, weight: 4, opacity: 0.85, dashArray: d.straight_legs?.includes(j) ? "6 8" : undefined }} />
            ))}
            {d.stops.map((st, j) => (
              <CircleMarker key={j} center={[st.lat, st.lon]} radius={st.kind === "S" ? 8 : 6}
                            pathOptions={{ color: "#fff", weight: 2, fillColor: st.kind === "L" ? "#16a34a" : st.kind === "U" ? "#dc2626" : st.kind === "S" ? "#0f172a" : "#d97706", fillOpacity: 1 }}>
                <Tooltip>{r.code} · {st.kind === "L" ? "załadunek" : st.kind === "U" ? "rozładunek" : st.kind === "S" ? "start" : "punkt"} {st.order_id !== "START" ? st.order_id : ""}<br />{st.country} {st.postal} {st.city}</Tooltip>
              </CircleMarker>
            ))}
          </span>
        )}
        <Fit points={pts} token={`${r?.route_id}-${pts.length}`} />
      </MapContainer>
      {(d?.straight_legs?.length ?? 0) > 0 && (
        <div className="alert warn">Linia przerywana = odcinek liczony jako linia prosta, bo serwer tras nie wyznaczył dla niego drogi: {d?.error || "brak szczegółów"}.</div>
      )}
      <div className="legend small">
        {r && <span><i style={{ background: COLOR }} />{r.code}</span>}
        <span><i className="g" /> załadunek</span><span><i className="r" /> rozładunek</span>
      </div>
    </div>
  );
}
