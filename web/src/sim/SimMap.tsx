import { useEffect } from "react";
import L from "leaflet";
import { CircleMarker, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import type { Ghost, SimMapData } from "./types";

function Fit({ points }: { points: [number, number][] }) {
  const map = useMap();
  useEffect(() => { if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30], animate: false }); }, [points.length, map]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

const KIND = { L: "załadunek", U: "rozładunek", S: "start", W: "punkt" } as const;
const COLOR = { L: "#16a34a", U: "#dc2626", S: "#0f172a", W: "#d97706" } as const;

/** Trasa jednego wariantu (linia przerywana = odcinek liczony jako linia prosta, bo serwer tras go nie wyznaczył). */
export function SimMap({ data, ghosts = [] }: { data: SimMapData; ghosts?: Ghost[] }) {
  const pts: [number, number][] = [...data.legs.flat().map((p) => [p[0], p[1]] as [number, number]), ...data.stops.map((s) => [s.lat, s.lon] as [number, number])];
  return (
    <>
      <MapContainer center={[50, 10]} zoom={5} className="map sim-map" scrollWheelZoom zoomAnimation={false} fadeAnimation={false} markerZoomAnimation={false}>
        <TileLayer attribution="&copy; OpenStreetMap" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
        {ghosts.map((g) => (
          <span key={`g${g.rank}`}>
            <Polyline positions={g.shape} pathOptions={{ color: "#fff", weight: 6, opacity: 0.8 }} />
            <Polyline positions={g.shape} pathOptions={{ color: "#94a3b8", weight: 3, opacity: 0.9 }} />
            <Marker position={g.at} icon={L.divIcon({ className: "ghost-label", html: `<span>#${g.rank}</span>`, iconSize: [30, 18], iconAnchor: [15, 9] })}>
              <Tooltip>Wariant #{g.rank}: {g.ids.join(" + ")}</Tooltip></Marker>
          </span>
        ))}
        {data.legs.map((leg, j) => leg.length > 1 && (
          <Polyline key={j} positions={leg} pathOptions={{ color: "#2563eb", weight: 4, opacity: 0.9, dashArray: data.straight_legs.includes(j) ? "6 8" : undefined }} />
        ))}
        {data.stops.map((s, j) => (
          <CircleMarker key={j} center={[s.lat, s.lon]} radius={s.kind === "S" ? 8 : 6}
                        pathOptions={{ color: "#fff", weight: 2, fillColor: COLOR[s.kind as keyof typeof COLOR] ?? "#64748b", fillOpacity: 1 }}>
            <Tooltip>{KIND[s.kind as keyof typeof KIND] ?? s.kind} {s.order_id !== "START" ? s.order_id : ""}<br />{s.country} {s.postal} {s.city}</Tooltip>
          </CircleMarker>
        ))}
        <Fit points={pts} />
      </MapContainer>
      {data.straight_legs.length > 0 && (
        <div className="alert warn">Linia przerywana = odcinek liczony jako linia prosta{data.error ? `: ${data.error}` : "."}</div>
      )}
      {data.notes.map((n, i) => <div key={i} className="small muted">{n}</div>)}
    </>
  );
}
