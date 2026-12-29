import { useEffect, useMemo, useState } from "react";
import L from "leaflet";
import { MapContainer, Marker, Pane, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import { CtrlWheelZoom, ZOOM_OPTS } from "../CtrlWheelZoom";
import "leaflet/dist/leaflet.css";
import { DragVia, viaIcon, type ViaEvent } from "../viaDrag";
import { fmtInt } from "../format";
import type { Ghost, SimMapData, Via } from "./types";

function Fit({ points, token }: { points: [number, number][]; token: string }) {
  const map = useMap();
  useEffect(() => { if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30], animate: false, maxZoom: 11 }); }, [token, map]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

const KIND = { L: "Załadunek", U: "Rozładunek", S: "Start pojazdu", W: "Punkt dodatkowy", R: "Powrót" } as const;
const ARROW = { L: "▲", U: "▼", S: "🏁", W: "📍", R: "🏠" } as const;
const place = (s: { country: string; postal: string; city: string }) => [s.country, s.postal, s.city].filter(Boolean).join(" ");
const esc = (t: string) => t.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c] as string));
const plDec = (n: number, d = 1) => n.toFixed(d).replace(".", ",");

type Pin = { lat: number; lon: number; cls: string; text: string; lines: string[] };

/**
 * Pinezki przystanków jak w Streamlicie: załadunki i rozładunki są numerowane po kolei (te same numery co w „Przebiegu krok po kroku”), start to „S”, punkt dodatkowy ma swój numer,
 * a przystanki w tym samym miejscu (np. dwa rozładunki w jednym kodzie) łączą się w jedną pinezkę „2,3”, żeby żaden punkt nie krył innego.
 */
function buildPins(stops: SimMapData["stops"]): Pin[] {
  const groups = new Map<string, { n: string; s: SimMapData["stops"][number] }[]>();
  let num = 0;
  for (const s of stops) {
    const key = `${s.lat.toFixed(3)}|${s.lon.toFixed(3)}`;
    if (s.kind !== "S" && s.kind !== "R") num += 1;
    const n = s.step ?? (s.kind === "S" ? "S" : s.kind === "R" ? "R" : String(num));          // numer z serwera = ten sam co „Krok” w tabeli (punkt dodatkowy też ma numer)
    groups.set(key, [...(groups.get(key) ?? []), { n, s }]);
  }
  return [...groups.values()].map((items) => {
    const kinds = new Set(items.map((x) => x.s.kind));
    const cls = kinds.has("S") ? "S" : kinds.has("W") ? "W" : kinds.has("R") ? "R" : kinds.size > 1 ? "M" : items[0]!.s.kind;
    return {
      lat: items[0]!.s.lat, lon: items[0]!.s.lon, cls, text: items.map((x) => x.n).join(","),
      lines: items.map((x) => `${ARROW[x.s.kind as keyof typeof ARROW] ?? ""} ${x.s.kind === "S" || x.s.kind === "R" ? KIND[x.s.kind] : `${x.n}. ${KIND[x.s.kind as keyof typeof KIND] ?? x.s.kind} ${x.s.order_id}`} · ${place(x.s)}`),
    };
  });
}

/**
 * Trasa jednego wariantu (linia przerywana = odcinek liczony jako linia prosta, bo serwer tras go nie wyznaczył). Najechanie na odcinek pokazuje skąd, dokąd, km i godziny jazdy.
 * Pozostałe warianty rankingu są szare i cieńsze, pod wybraną trasą, a najechanie na nie pokazuje skład, zysk, km i czas (kliknięcie wybiera wariant). Pinezki przystanków są zawsze na wierzchu.
 * Z ``onVia`` mapa jest edytowalna jak w Streamlicie: złap fragment niebieskiej linii i przeciągnij na inną drogę (punkt pośredni), punkt przesuniesz przeciągnięciem, a usuniesz dwuklikiem albo prawym przyciskiem myszy.
 */
export function SimMap({ data, ghosts = [], vias = [], onVia, onGhost, busy = false, fitToken }: {
  data: SimMapData; ghosts?: Ghost[]; vias?: Via[]; onVia?: (ev: ViaEvent) => void; onGhost?: (rank: number) => void; busy?: boolean; fitToken?: string;
}) {
  const [drag, setDrag] = useState<{ leg: number; lat: number; lon: number } | null>(null);
  const [hoverLeg, setHoverLeg] = useState<number | null>(null);
  const [hoverGhost, setHoverGhost] = useState<number | null>(null);
  const pts = useMemo<[number, number][]>(() => [...data.legs.flat().map((p) => [p[0], p[1]] as [number, number]), ...data.stops.map((s) => [s.lat, s.lon] as [number, number])],
                                           [data]);
  const pins = useMemo(() => buildPins(data.stops), [data.stops]);
  // podpisy wariantów w tym samym miejscu ustawiamy jeden pod drugim, żeby się nie nakładały
  const labelSlot = useMemo(() => {
    const used = new Map<string, number>(), out = new Map<number, number>();
    for (const g of ghosts) { const k = `${g.at[0].toFixed(1)}|${g.at[1].toFixed(1)}`; const n = used.get(k) ?? 0; used.set(k, n + 1); out.set(g.rank, n); }
    return out;
  }, [ghosts]);
  const edit = !!onVia;
  const legTip = (j: number) => {
    const i = data.leg_info?.[j];
    const straight = data.straight_legs.includes(j);
    return i ? `<b>Odcinek ${j + 1}</b>: ${ARROW[i.from_kind as keyof typeof ARROW] ?? ""} ${esc(i.from)} → ${ARROW[i.to_kind as keyof typeof ARROW] ?? ""} ${esc(i.to)}<br/>${fmtInt(i.km)} km · ${plDec(i.h)} h${straight ? "<br/><i>linia prosta (brak drogi z serwera)</i>" : ""}` : `<b>Odcinek ${j + 1}</b>${straight ? "<br/><i>linia prosta (brak drogi z serwera)</i>" : ""}`;
  };
  return (
    <>
      <div className="map-wrap">
        {busy && <div className="map-busy">Przeliczanie trasy…</div>}
        <div className="map-legend" aria-label="Legenda mapy">
          <div><span className="lg-pin L" />▲ załadunek <span className="lg-pin U" />▼ rozładunek</div>
          <div><span className="lg-pin S" />🏁 start <span className="lg-pin W" />📍 punkt dodatkowy</div>
          <div><span className="lg-via" />punkt pośredni <span className="lg-bar" />trasa <span className="lg-bar dash" />linia prosta</div>
          {ghosts.length > 0 && <div><span className="lg-bar ghost" />pozostałe warianty (#)</div>}
        </div>
        <MapContainer center={[50, 10]} zoom={5} className="map sim-map" scrollWheelZoom {...ZOOM_OPTS} zoomAnimation={false} fadeAnimation={false} markerZoomAnimation={false}>
          <CtrlWheelZoom />
          <TileLayer attribution="&copy; OpenStreetMap" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
          {/* pozostałe warianty pod wybraną trasą: najpierw wszystkie obrysy, potem wszystkie linie - jedna linia nie zakrywa drugiej */}
          <Pane name="ghost-halo" style={{ zIndex: 380 }}>
            {ghosts.map((g) => <Polyline key={`h${g.rank}`} positions={g.shape} interactive={false} pathOptions={{ color: "#e2e8f0", weight: hoverGhost === g.rank ? 12 : 8, opacity: 0.7 }} />)}
          </Pane>
          <Pane name="ghost-line" style={{ zIndex: 390 }}>
            {ghosts.map((g) => (
              <Polyline key={`g${g.rank}`} positions={g.shape} pathOptions={{ color: hoverGhost === g.rank ? "#475569" : "#94a3b8", weight: hoverGhost === g.rank ? 5 : 2.5, opacity: 0.95 }}
                        eventHandlers={{ mouseover: () => setHoverGhost(g.rank), mouseout: () => setHoverGhost(null), click: () => onGhost?.(g.rank) }}>
                <Tooltip sticky>
                  <b>Wariant #{g.rank}</b>: {g.ids.join(" + ")}
                  {g.profit != null && <><br />zysk {fmtInt(g.profit)} EUR · {fmtInt(g.km ?? null)} km · {plDec(g.days ?? 0)} dnia</>}
                  {onGhost && <><br /><i>kliknij, aby wybrać ten wariant</i></>}
                </Tooltip>
              </Polyline>
            ))}
          </Pane>
          {data.legs.map((leg, j) => leg.length > 1 && (
            <span key={j}>
              <Polyline positions={leg} interactive={!edit} pathOptions={{ color: data.straight_legs.includes(j) ? "#e08a00" : "#2563eb", weight: hoverLeg === j ? 8 : 5, opacity: hoverLeg === j ? 1 : 0.9, dashArray: data.straight_legs.includes(j) ? "8 8" : undefined }}
                        eventHandlers={{ mouseover: () => setHoverLeg(j), mouseout: () => setHoverLeg(null) }}>
                {!edit && <Tooltip sticky><span dangerouslySetInnerHTML={{ __html: legTip(j) }} /></Tooltip>}
              </Polyline>
              {edit && (
                <Polyline positions={leg} pathOptions={{ color: "#2563eb", weight: 18, opacity: 0.001, className: "grab-line" }}
                          eventHandlers={{ mouseover: () => setHoverLeg(j), mouseout: () => setHoverLeg(null), mousedown: (e) => { L.DomEvent.stopPropagation(e); setDrag({ leg: j, lat: e.latlng.lat, lon: e.latlng.lng }); } }}>
                  <Tooltip sticky><span dangerouslySetInnerHTML={{ __html: legTip(j) }} /></Tooltip>
                </Polyline>
              )}
            </span>
          ))}
          {ghosts.map((g) => (
            <Marker key={`t${g.rank}`} position={g.at} zIndexOffset={300} interactive={false}
                    icon={L.divIcon({ className: "ghost-label", html: `<span>#${g.rank}</span>`, iconSize: [30, 18], iconAnchor: [15, 9 - (labelSlot.get(g.rank) ?? 0) * 20] })} />
          ))}
          {vias.map((v) => (
            <Marker key={`${v.id}-${v.lat}-${v.lon}`} position={[v.lat, v.lon]} icon={viaIcon} draggable={edit} interactive={edit} zIndexOffset={400}
                    eventHandlers={edit ? {
                      dragend: (e) => { const ll = (e.target as L.Marker).getLatLng(); onVia!({ action: "move_via", id: v.id, lat: ll.lat, lon: ll.lng }); },
                      dblclick: () => onVia!({ action: "remove_via", id: v.id }),
                      contextmenu: () => onVia!({ action: "remove_via", id: v.id }),
                    } : undefined}>
              {edit && <Tooltip>Punkt pośredni (przeciągnij = przesuń, dwuklik = usuń)</Tooltip>}
            </Marker>
          ))}
          {pins.map((p, j) => (
            <Marker key={`p${j}`} position={[p.lat, p.lon]} zIndexOffset={500}
                    icon={L.divIcon({ className: "", iconSize: undefined, iconAnchor: [13, 13], html: `<div class="pin ${p.cls}">${esc(p.text)}</div>` })}>
              <Tooltip><span dangerouslySetInnerHTML={{ __html: p.lines.map(esc).join("<br/>") }} /></Tooltip>
            </Marker>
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
