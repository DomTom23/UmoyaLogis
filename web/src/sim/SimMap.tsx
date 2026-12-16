import { useEffect, useMemo, useState } from "react";
import L from "leaflet";
import { CircleMarker, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { DragVia, viaIcon, type ViaEvent } from "../viaDrag";
import type { Ghost, SimMapData, Via } from "./types";

function Fit({ points, token }: { points: [number, number][]; token: string }) {
  const map = useMap();
  useEffect(() => { if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30], animate: false }); }, [token, map]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

const KIND = { L: "załadunek", U: "rozładunek", S: "start", W: "punkt", R: "powrót" } as const;
const COLOR = { L: "#16a34a", U: "#dc2626", S: "#0f172a", W: "#d97706", R: "#7c3aed" } as const;

/**
 * Trasa jednego wariantu (linia przerywana = odcinek liczony jako linia prosta, bo serwer tras go nie wyznaczył). Z ``onVia`` mapa jest edytowalna jak w Streamlicie:
 * złap fragment niebieskiej linii i przeciągnij na inną drogę (punkt pośredni), punkt przesuniesz przeciągnięciem, a usuniesz dwuklikiem albo prawym przyciskiem myszy.
 */
export function SimMap({ data, ghosts = [], vias = [], onVia, busy = false, fitToken }: {
  data: SimMapData; ghosts?: Ghost[]; vias?: Via[]; onVia?: (ev: ViaEvent) => void; busy?: boolean; fitToken?: string;
}) {
  const [drag, setDrag] = useState<{ leg: number; lat: number; lon: number } | null>(null);
  const pts = useMemo<[number, number][]>(() => [...data.legs.flat().map((p) => [p[0], p[1]] as [number, number]), ...data.stops.map((s) => [s.lat, s.lon] as [number, number])],
                                           [data]);
  const edit = !!onVia;
  return (
    <>
      <div className="map-wrap">
        {busy && <div className="map-busy">Przeliczanie trasy…</div>}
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
            <span key={j}>
              <Polyline positions={leg} pathOptions={{ color: "#2563eb", weight: 4, opacity: 0.9, dashArray: data.straight_legs.includes(j) ? "6 8" : undefined }} />
              {edit && <Polyline positions={leg} pathOptions={{ color: "#2563eb", weight: 18, opacity: 0.001, className: "grab-line" }}
                                 eventHandlers={{ mousedown: (e) => { L.DomEvent.stopPropagation(e); setDrag({ leg: j, lat: e.latlng.lat, lon: e.latlng.lng }); } }} />}
            </span>
          ))}
          {vias.map((v) => (
            <Marker key={`${v.id}-${v.lat}-${v.lon}`} position={[v.lat, v.lon]} icon={viaIcon} draggable={edit} interactive={edit}
                    eventHandlers={edit ? {
                      dragend: (e) => { const ll = (e.target as L.Marker).getLatLng(); onVia!({ action: "move_via", id: v.id, lat: ll.lat, lon: ll.lng }); },
                      dblclick: () => onVia!({ action: "remove_via", id: v.id }),
                      contextmenu: () => onVia!({ action: "remove_via", id: v.id }),
                    } : undefined} />
          ))}
          {data.stops.map((s, j) => (
            <CircleMarker key={j} center={[s.lat, s.lon]} radius={s.kind === "S" ? 8 : 6}
                          pathOptions={{ color: "#fff", weight: 2, fillColor: COLOR[s.kind as keyof typeof COLOR] ?? "#64748b", fillOpacity: 1 }}>
              <Tooltip>{KIND[s.kind as keyof typeof KIND] ?? s.kind} {s.order_id !== "START" ? s.order_id : ""}<br />{s.country} {s.postal} {s.city}</Tooltip>
            </CircleMarker>
          ))}
          {edit && <DragVia drag={drag} onCancel={() => setDrag(null)} onDrop={(leg, lat, lon) => { setDrag(null); onVia!({ action: "add_via", leg, lat, lon }); }} />}
          <Fit points={pts} token={fitToken ?? String(pts.length > 0)} />
        </MapContainer>
      </div>
      {data.straight_legs.length > 0 && (
        <div className="alert warn">Odcinki {data.straight_legs.map((i) => i + 1).join(", ")} (linia przerywana) liczone linią prostą - serwer tras nie wyznaczył dla nich drogi{data.error ? ` (${data.error})` : ""}.
          {edit ? " Przeciągnij ich linię na drogę, by dodać punkt pośredni i podzielić odcinek, spróbuj „Przelicz trasę ponownie” albo użyj własnego serwera Valhalla." : ""}</div>
      )}
      {data.notes.map((n, i) => <div key={i} className="small muted">{n}</div>)}
    </>
  );
}
