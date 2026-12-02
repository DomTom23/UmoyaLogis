import { useEffect, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import L from "leaflet";
import { CircleMarker, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { api } from "./api";
import type { RouteSheet } from "./types";

export type ViaEvent = { action: "add_via" | "move_via" | "remove_via" | "reset"; leg?: number; id?: number; lat?: number; lon?: number };
const viaIcon = L.divIcon({ className: "via-dot", iconSize: [18, 18], iconAnchor: [9, 9] });

const COLORS = ["#2563eb", "#16a34a", "#d97706", "#9333ea", "#0891b2", "#dc2626"];

function Fit({ points }: { points: [number, number][] }) {
  const map = useMap();
  useEffect(() => {
    if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30], animate: false });
  }, [points.length, map]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

export function MapTab({ routes, fmt, onVia }: { routes: RouteSheet[]; fmt: string; onVia: (route: RouteSheet, ev: ViaEvent) => void }) {
  const [editId, setEditId] = useState<number | null>(null);          // trasa, której przebieg zmieniamy przeciąganiem punktów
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
        <label>Zmiana przebiegu trasy:
          <select className="sel" value={editId ?? ""} onChange={(e) => setEditId(e.target.value ? Number(e.target.value) : null)}>
            <option value="">— tylko podgląd —</option>
            {routes.map((r) => <option key={r.route_id} value={r.route_id}>{r.code}</option>)}
          </select></label>
        {editId !== null && <>
          <span className="muted">Kliknij linię trasy, aby dodać punkt pośredni; przeciągnij punkt, aby zmienić przebieg; kliknij go prawym przyciskiem, aby usunąć.</span>
          <button className="btn-sm" onClick={() => { const r = routes.find((x) => x.route_id === editId); if (r) onVia(r, { action: "reset" }); }}>Usuń punkty pośrednie</button>
        </>}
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
                  <Polyline positions={leg as [number, number][]} pathOptions={{ color, weight: editId === r.route_id ? 5 : 4, opacity: 0.85, dashArray: d.straight_legs?.includes(j) ? "6 8" : undefined }} />
                  {editId === r.route_id && (
                    <Polyline positions={leg as [number, number][]} pathOptions={{ color, weight: 16, opacity: 0.001 }}
                      eventHandlers={{ click: (e) => onVia(r, { action: "add_via", leg: j, lat: e.latlng.lat, lon: e.latlng.lng }) }} />
                  )}
                </span>
              ))}
              {editId === r.route_id && d.vias.map((v) => (
                <Marker key={`${v.id}-${v.lat}-${v.lon}`} position={[v.lat, v.lon]} icon={viaIcon} draggable
                  eventHandlers={{
                    dragend: (e) => { const ll = (e.target as L.Marker).getLatLng(); onVia(r, { action: "move_via", id: v.id, lat: ll.lat, lon: ll.lng }); },
                    contextmenu: () => onVia(r, { action: "remove_via", id: v.id }),
                  }} />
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
