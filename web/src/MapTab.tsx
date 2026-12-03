import { useEffect, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import L from "leaflet";
import { CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { api } from "./api";
import type { RouteSheet } from "./types";


const COLORS = ["#2563eb", "#16a34a", "#d97706", "#9333ea", "#0891b2", "#dc2626"];

function Fit({ points }: { points: [number, number][] }) {
  const map = useMap();
  useEffect(() => {
    if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30], animate: false });
  }, [points.length, map]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

export function MapTab({ routes, fmt, onEdit }: { routes: RouteSheet[]; fmt: string; onEdit: (routeId: number) => void }) {
  const [editId, setEditId] = useState<number | null>(null);          // trasa wybrana do edycji przebiegu
  const results = useQueries({
    queries: routes.map((r) => ({ queryKey: ["map", r.variant_id, r.version, fmt], queryFn: () => api.map(r.variant_id, fmt), staleTime: 30000 })),
  });
  const pts: [number, number][] = [];
  results.forEach((q) => q.data?.legs.forEach((leg) => leg.forEach((p) => pts.push([p[0], p[1]]))));
  results.forEach((q) => q.data?.stops.forEach((s) => pts.push([s.lat, s.lon])));
  const loading = results.some((q) => q.isLoading);
  return (
    <div className="card map-card">
      <div className="map-bar small">
        <label>Zmiana przebiegu trasy (drogi):
          <select className="sel" value={editId ?? ""} onChange={(e) => setEditId(e.target.value ? Number(e.target.value) : null)}>
            <option value="">— wybierz trasę —</option>
            {routes.map((r) => <option key={r.route_id} value={r.route_id}>{r.code}</option>)}
          </select></label>
        <button className="btn-sm primary" disabled={editId === null} onClick={() => editId !== null && onEdit(editId)}>Edytuj drogi na mapie</button>
        <span className="muted">Przeciągnij fragment trasy na inną drogę - koszty przeliczą się od razu.</span>
      </div>
      {routes.length === 0 && <div className="empty">Brak tras do pokazania na mapie.</div>}
      {loading && <div className="small muted pad">Wyznaczanie tras…</div>}
      <MapContainer center={[50, 10]} zoom={5} className="map" scrollWheelZoom zoomAnimation={false} fadeAnimation={false} markerZoomAnimation={false}>
        <TileLayer attribution="&copy; OpenStreetMap" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
        {results.map((q, i) => {
          const r = routes[i], d = q.data;
          if (!d) return null;
          const color = COLORS[i % COLORS.length];
          return (
            <span key={r.route_id}>
              {d.legs.map((leg, j) => leg.length > 1 && (
                <span key={j}>
                  <Polyline positions={leg as [number, number][]} pathOptions={{ color, weight: 4, opacity: 0.85, dashArray: d.straight_legs?.includes(j) ? "6 8" : undefined }} />
                </span>
              ))}
              {d.stops.map((s, j) => (
                <CircleMarker key={j} center={[s.lat, s.lon]} radius={s.kind === "S" ? 8 : 6}
                              pathOptions={{ color: "#fff", weight: 2, fillColor: s.kind === "L" ? "#16a34a" : s.kind === "U" ? "#dc2626" : s.kind === "S" ? "#0f172a" : "#d97706", fillOpacity: 1 }}>
                  <Tooltip>{r.code} · {s.kind === "L" ? "załadunek" : s.kind === "U" ? "rozładunek" : s.kind === "S" ? "start" : "punkt"} {s.order_id !== "START" ? s.order_id : ""}<br />{s.country} {s.postal} {s.city}</Tooltip>
                </CircleMarker>
              ))}
            </span>
          );
        })}
        <Fit points={pts} />
      </MapContainer>
      {results.some((q) => (q.data?.straight_legs?.length ?? 0) > 0) && (
        <div className="alert warn">Linia przerywana = odcinek liczony jako linia prosta, bo serwer tras nie wyznaczył dla niego drogi.
          {results.map((q, i) => (q.data?.straight_legs?.length ? ` ${routes[i].code}: ${q.data.error || "brak szczegółów"}` : "")).join("")}</div>
      )}
      <div className="legend small">
        {routes.map((r, i) => <span key={r.route_id}><i style={{ background: COLORS[i % COLORS.length] }} />{r.code}</span>)}
        <span><i className="g" /> załadunek</span><span><i className="r" /> rozładunek</span>
      </div>
    </div>
  );
}
