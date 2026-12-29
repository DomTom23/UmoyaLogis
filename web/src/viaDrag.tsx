import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import { Marker, useMap } from "react-leaflet";

export type ViaEvent = { action: "add_via" | "move_via" | "remove_via" | "reset"; leg?: number; id?: number; lat?: number; lon?: number };
export const viaIcon = L.divIcon({ className: "via-dot", iconSize: [18, 18], iconAnchor: [9, 9] });
const ghostIcon = L.divIcon({ className: "via-dot ghost", iconSize: [18, 18], iconAnchor: [9, 9] });

/** Przeciąganie fragmentu linii: po wciśnięciu myszy na trasie pokazujemy „ducha" punktu, a puszczenie dodaje punkt pośredni. */
export function DragVia({ drag, onDrop, onCancel }: { drag: { leg: number; lat: number; lon: number } | null; onDrop: (leg: number, lat: number, lon: number) => void; onCancel: () => void }) {
  const map = useMap();
  const [pos, setPos] = useState<[number, number] | null>(null);
  const ref = useRef(drag);
  ref.current = drag;
  useEffect(() => {
    if (!drag) { setPos(null); return; }
    setPos([drag.lat, drag.lon]);
    map.dragging.disable();
    const move = (e: L.LeafletMouseEvent) => setPos([e.latlng.lat, e.latlng.lng]);
    const up = (e: L.LeafletMouseEvent) => { const d = ref.current; if (d) onDrop(d.leg, e.latlng.lat, e.latlng.lng); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onCancel(); };
    map.on("mousemove", move);
    map.on("mouseup", up);
    document.addEventListener("keydown", esc);
    return () => { map.off("mousemove", move); map.off("mouseup", up); document.removeEventListener("keydown", esc); map.dragging.enable(); };
  }, [drag?.leg, !!drag, map]);   // eslint-disable-line react-hooks/exhaustive-deps
  return pos ? <Marker position={pos} icon={ghostIcon} interactive={false} /> : null;
}

