import { useEffect } from "react";
import { useMap } from "react-leaflet";

/**
 * Kółko myszy przybliża mapę tylko z Ctrl (⌘ na Macu; szczypnięcie na gładziku też ma Ctrl). Bez klawisza zdarzenie nie dociera do mapy, więc strona przewija się normalnie
 * (dawniej mapa „kradła” przewijanie i nie dało się zjechać w dół strony nad nią), a na mapie na chwilę pojawia się podpowiedź.
 * Nasłuch jest na elemencie nadrzędnym w fazie przechwytywania - wyprzedza obsługę Leaflet niezależnie od kolejności rejestracji.
 */
/** Czułość przybliżania: mniejszy krok (0,25 poziomu zamiast pełnego poziomu na każde „kliknięcie” kółka) i dłuższy odcinek kółka na poziom; wspólne dla wszystkich map. */
export const ZOOM_OPTS = { zoomSnap: 0.25, zoomDelta: 0.5, wheelPxPerZoomLevel: 200, wheelDebounceTime: 60 } as const;

export function CtrlWheelZoom() {
  const map = useMap();
  useEffect(() => {
    const box = map.getContainer();
    const host = box.parentElement;
    if (!host) return;
    const hint = document.createElement("div");
    hint.className = "map-hint";
    hint.setAttribute("aria-hidden", "true");
    hint.textContent = "Aby przybliżać mapę, przytrzymaj Ctrl i przewijaj kółkiem myszy";
    box.appendChild(hint);
    let timer: number | undefined;
    const onWheel = (e: WheelEvent) => {
      if (!(e.target instanceof Node) || !box.contains(e.target)) return;
      if (e.ctrlKey || e.metaKey) return;                         // Leaflet przybliża (i blokuje przybliżanie całej strony)
      e.stopPropagation();                                         // bez preventDefault: strona przewija się dalej
      hint.classList.add("on");
      window.clearTimeout(timer);
      timer = window.setTimeout(() => hint.classList.remove("on"), 1400);
    };
    host.addEventListener("wheel", onWheel, { capture: true, passive: true });
    return () => { host.removeEventListener("wheel", onWheel, { capture: true }); window.clearTimeout(timer); hint.remove(); };
  }, [map]);
  useEffect(() => {                                                // mapa zmienia rozmiar razem z układem strony (zwinięte ustawienia, wyższy panel obok), a Leaflet sam tego nie widzi
    const box = map.getContainer();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => map.invalidateSize({ animate: false }));
    ro.observe(box);
    return () => ro.disconnect();
  }, [map]);
  return null;
}
