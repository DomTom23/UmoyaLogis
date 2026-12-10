import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { ApiError, api } from "./api";
import { fmtInt, fmtMoney, plural } from "./format";
import type { RouteSheet } from "./types";

/**
 * Rozpoczęcie albo zakończenie trasy. Rozpoczęcie: wybór wariantu, który pojedzie (pozostałe się chowają). Zakończenie: potwierdzenie zamrożenia liczb
 * i zapisu do archiwum; gdy serwer nie wyznaczył trasy po drogach, pokazujemy powód i dajemy „Zakończ mimo to”.
 */
export function StatusDialog({ mode, route, fmt, onClose, onDone }: {
  mode: "start" | "finish"; route: RouteSheet; fmt: string; onClose: () => void; onDone: (message: string) => void;
}) {
  const [variantId, setVariantId] = useState(route.active_variant_id ?? route.variant_id);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [needsForce, setNeedsForce] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const start = mode === "start";
  const choose = route.status === "draft" && route.variants.length > 1;
  const chosen = route.variants.find((v) => v.id === variantId);
  const sheet = variantId === route.variant_id ? route : null;                // liczby znamy tylko dla wariantu pokazanego w wierszu trasy (wybranego)
  const hidden = route.variants.length - 1;

  const go = async (force: boolean) => {
    setBusy(true); setError("");
    try {
      await api.setStatus(route.route_id, start ? "active" : "done", { variantId: choose ? variantId : undefined, force, fmt });
      onDone(start ? `Trasa ${route.code} jest w trakcie (wariant „${chosen?.label ?? route.label}”).` : `Trasa ${route.code} zakończona - liczby zamrożone, dane zapisane w archiwum.`);
    } catch (e) {
      setBusy(false);
      if (e instanceof ApiError && e.data?.code === "routing") { setNeedsForce(true); setError(e.message); }
      else setError(e instanceof Error ? e.message : String(e));
    }
  };

  const cost = sheet?.cost;
  return (
    <div className="modal-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={start ? "Rozpocznij trasę" : "Zakończ trasę"}>
        <header><h2>{start ? "Rozpocznij trasę" : "Zakończ trasę"} {route.code}</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij"><X size={18} /></button></header>
        {choose ? (
          <fieldset className="radio-list">
            <legend className="small muted">{start ? "Który wariant jedzie?" : "Który wariant jest końcowy?"}</legend>
            {route.variants.map((v) => (
              <label key={v.id} className="radio-row">
                <input type="radio" name="variant" checked={variantId === v.id} onChange={() => setVariantId(v.id)} />
                <span><b>{v.label}</b>{v.active ? " ⭐" : ""} <span className="small muted">· {v.n_orders} {plural(v.n_orders, "zlecenie", "zlecenia", "zleceń")}</span></span>
              </label>
            ))}
          </fieldset>
        ) : <p>Wariant: <b>{route.label}</b> · {route.children.length} {plural(route.children.length, "zlecenie", "zlecenia", "zleceń")}</p>}
        {sheet && cost && (
          <div className="kpis">
            <div className="kpi"><span>Przychód</span><b>{fmtMoney(Number(cost.revenue ?? 0))} €</b></div>
            <div className="kpi"><span>Koszty</span><b>{fmtMoney(Number(cost.total ?? 0))} €</b></div>
            <div className="kpi"><span>Marża łącznie</span><b className={Number(cost.profit ?? 0) >= 0 ? "pos" : "neg"}>{fmtMoney(Number(cost.profit ?? 0))} €</b></div>
            <div className="kpi"><span>Kilometry</span><b>{fmtInt(sheet.route_info?.km ?? 0)} km</b></div>
          </div>
        )}
        {start ? (
          <p className="small muted">Trasa przejdzie do sekcji „W trakcie”: zostanie w niej tylko ten wariant, nadal edytowalny (np. doładunki).{" "}
            {hidden > 0 ? `Pozostałe warianty (${hidden}) schowają się - wrócą, gdy cofniesz trasę do roboczych.` : "Cofnięcie do roboczych jest zawsze możliwe."}</p>
        ) : (
          <p className="small muted">Liczby trasy (km, koszty, przychód, marża) zostaną <b>zamrożone</b> i zapisane w archiwum do analiz - późniejsza zmiana stawek ich nie ruszy.
            Po zakończeniu zmienisz już tylko płatności, dyspozytora i uwagi zleceń. Aby zmienić resztę, wznów trasę (wypadnie wtedy z archiwum do ponownego zakończenia).
            {hidden > 0 && ` Pozostałe warianty (${hidden}) zostaną schowane.`}</p>
        )}
        {error && <div className={`alert ${needsForce ? "warn" : "warn"}`}>{error}</div>}
        <footer>
          <button className="btn" onClick={onClose}>Anuluj</button>
          {needsForce
            ? <button className="btn primary" disabled={busy} onClick={() => go(true)}>{busy ? "Zapisywanie…" : "Zakończ mimo to"}</button>
            : <button className="btn primary" disabled={busy || (!start && route.children.length === 0)} onClick={() => go(false)}>{busy ? "Zapisywanie…" : start ? "Rozpocznij trasę" : "Zakończ trasę"}</button>}
        </footer>
      </div>
    </div>
  );
}
