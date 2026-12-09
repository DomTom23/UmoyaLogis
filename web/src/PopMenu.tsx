import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

/**
 * Menu podręczne przypięte do przycisku, rysowane w `document.body` (tabela z przewijaniem nie ucina go po prawej ani na dole).
 * Zamyka się klawiszem Esc, kliknięciem poza menu albo gdy przycisk wyjedzie poza ekran (także na ekranie dotykowym, gdzie nie ma „mouseleave”); przy przewijaniu podąża za przyciskiem.
 */
export function PopMenu({ anchor, onClose, children, label }: { anchor: HTMLElement; onClose: () => void; children: ReactNode; label: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  /** Ustawia menu pod przyciskiem (albo nad nim, gdy brakuje miejsca); zwraca false, gdy przycisk jest już poza ekranem. */
  const place = useCallback((): boolean => {
    const el = ref.current;
    if (!el) return true;
    const r = anchor.getBoundingClientRect();
    if (r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) return false;
    const w = el.offsetWidth, h = el.offsetHeight;
    let top = r.bottom + 4;
    if (top + h > window.innerHeight - 8) top = Math.max(8, r.top - h - 4);
    setPos({ top, left: Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8)) });
    return true;
  }, [anchor]);
  useLayoutEffect(() => { place(); }, [place, children]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); anchor.focus(); } };
    const onDown = (e: MouseEvent) => { const t = e.target as Node; if (!ref.current?.contains(t) && !anchor.contains(t)) onClose(); };
    // przewijanie (tabela, strona, pasek adresu w telefonie) nie zamyka menu - podąża ono za przyciskiem, a znika dopiero, gdy przycisk wyjedzie poza ekran
    const follow = (e: Event) => { if (!ref.current?.contains(e.target as Node) && !place()) onClose(); };
    const resize = () => { if (!place()) onClose(); };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onDown);
    window.addEventListener("scroll", follow, true);
    window.addEventListener("resize", resize);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("scroll", follow, true);
      window.removeEventListener("resize", resize);
    };
  }, [anchor, onClose, place]);
  return createPortal(
    <div ref={ref} className="popover floating" role="menu" aria-label={label} style={{ top: pos?.top ?? -9999, left: pos?.left ?? -9999 }}>{children}</div>,
    document.body);
}
