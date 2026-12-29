/**
 * Status zlecenia wybierany z listy przy zleceniu (tabela zleceń i edycja wariantu); zmiana działa od razu:
 * - **Fix (w realizacji)** = zlecenie jest obowiązkowe w każdym wariancie (ranking liczy się od nowa), nie da się go usunąć z wariantu, a przy duplikacie zostaje właśnie ono;
 * - **Sprawdzone** = oferta potwierdzona: przy duplikacie (ta sama oferta na Timocom i Trans.eu) zostaje właśnie ono, w rankingu widać, ile zleceń wariantu jest sprawdzonych,
 *   a podgląd „Tylko sprawdzone” pokazuje warianty złożone wyłącznie ze sprawdzonych i zafixowanych zleceń.
 */
export type OrderStatus = "" | "checked" | "fix";

export const STATUS_LABEL: Record<OrderStatus, string> = { "": "— brak", checked: "✓ Sprawdzone", fix: "📌 Fix (w realizacji)" };
export const STATUS_HELP =
  "Fix (w realizacji): zlecenie jedzie w każdym wariancie i wygrywa duplikat. Sprawdzone: oferta potwierdzona - wygrywa duplikat i jest liczona w rankingu. Zmiana działa od razu.";

export const statusOf = (id: string, fixed: string[], checked: string[]): OrderStatus => (fixed.includes(id) ? "fix" : checked.includes(id) ? "checked" : "");

export function StatusSelect({ id, value, onChange, locked }: { id: string; value: OrderStatus; onChange: (id: string, s: OrderStatus) => void; locked?: boolean }) {
  return (
    <select className={`status-select ${value || "none"}`} value={locked ? "fix" : value} disabled={locked} aria-label={`Status ${id}`}
            title={locked ? "Własne i posiadane zlecenia są obowiązkowe zawsze." : STATUS_HELP} onChange={(e) => onChange(id, e.target.value as OrderStatus)}>
      {(Object.keys(STATUS_LABEL) as OrderStatus[]).map((k) => <option key={k || "none"} value={k}>{STATUS_LABEL[k]}</option>)}
    </select>
  );
}
