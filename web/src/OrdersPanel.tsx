import { useState } from "react";
import { Pencil, X } from "lucide-react";
import { displayText } from "./columns";
import { badNumbers, badNumbersText, formatDecimal, numberIn } from "./num";
import type { Child, RouteSheet } from "./types";

type Fields = Record<string, string>;
const FIELDS: [string, string, "text" | "date" | "number"][] = [
  ["client", "Zleceniodawca", "text"],
  ["start_country", "Załadunek: kraj", "text"], ["start_postal", "Załadunek: kod pocztowy", "text"], ["start_city", "Załadunek: miejscowość", "text"], ["load_date", "Data załadunku", "date"],
  ["end_country", "Rozładunek: kraj", "text"], ["end_postal", "Rozładunek: kod pocztowy", "text"], ["end_city", "Rozładunek: miejscowość", "text"], ["unload_date", "Data rozładunku", "date"],
  ["ldm", "LDM", "number"], ["weight_t", "Waga (t)", "number"], ["price_eur", "Fracht (€)", "number"], ["note", "Uwaga", "text"],
];

/** Dane zleceń wariantu: lista z edycją kodów pocztowych, dat, LDM, wagi i ceny (zmiana kodu ustala położenie od nowa). */
export function OrdersPanel({ route, onSave }: {
  route: RouteSheet; onSave: (orderId: string, fields: Record<string, unknown>) => void;
}) {
  const [edit, setEdit] = useState<{ order: Child; f: Fields } | null>(null);
  return (
    <div>
      <p className="small muted">Popraw dane zlecenia: kody pocztowe, daty, LDM, wagę, cenę. Po zmianie kraju lub kodu położenie ustalamy od nowa, a punkty
        pośrednie na mapie są czyszczone.</p>
      <div className="x-scroll"><table className="mini">
        <thead><tr><th>Zlecenie</th><th>Skąd → Dokąd</th><th>Daty</th><th>LDM / t</th><th>Fracht</th><th /></tr></thead>
        <tbody>
          {route.children.map((o) => (
            <tr key={o.order_id}>
              <td><b>{o.order_id}</b><div className="small muted">{displayText(o["Zleceniodawca"])}</div></td>
              <td className="small">{displayText(o["Skąd"])} → {displayText(o["Dokąd"])}</td>
              <td className="small">{displayText(o["Start/Załadunek"])} → {displayText(o["Koniec/Rozładunek"])}</td>
              <td className="small">{displayText(o["LDM"])} / {displayText(o["Waga (t)"])}</td>
              <td className={`small ${o.price_estimated ? "est-cell" : ""}`} title={o.price_estimated ? `Cena szacunkowa (nie z oferty). ${String(o.price_note || o.price_rule || "")} Zapisanie innej ceny zastępuje szacunek.` : undefined}>
                {o.price_estimated ? <><span className="est-price">~{displayText(o["Frachty (€)"])}</span><span className="badge est">szac.</span>
                  {!!o.price_rule && <div className="est-note">{String(o.price_rule)}</div>}</> : displayText(o["Frachty (€)"])}</td>
              <td><button className="btn-sm" onClick={() => setEdit({ order: o, f: {} })}><Pencil size={13} /> Edytuj</button></td>
            </tr>
          ))}
        </tbody>
      </table></div>
      {route.children.length === 0 && <p className="muted">Brak zleceń w wariancie.</p>}
      {edit && <OrderForm route={route} order={edit.order} onClose={() => setEdit(null)} onSave={(f) => { setEdit(null); onSave(edit.order.order_id, f); }} />}
    </div>
  );
}

function OrderForm({ route, order, onClose, onSave }: { route: RouteSheet; order: Child; onClose: () => void; onSave: (f: Record<string, unknown>) => void }) {
  const raw = route.orders.find((o) => o["id"] === order.order_id) ?? {};
  const NUMS = new Set(FIELDS.filter(([, , t]) => t === "number").map(([k]) => k));
  const init = (k: string): string => (raw[k] === null || raw[k] === undefined ? "" : NUMS.has(k) ? formatDecimal(Number(raw[k])) : String(raw[k]));
  const [f, setF] = useState<Fields>(() => Object.fromEntries(FIELDS.map(([k]) => [k, init(k)])));
  const range: Record<string, [number, number?]> = { ldm: [0, 100], weight_t: [0, 200], price_eur: [0] };
  const bad = badNumbers(Object.fromEntries(FIELDS.filter(([k]) => NUMS.has(k)).map(([k, label]) => [label, [f[k]!, ...(range[k] ?? [0])] as [string, number?, number?]])));
  const changed = Object.fromEntries(FIELDS.filter(([k]) => f[k] !== init(k)).map(([k, , t]) => [k, t === "number" ? numberIn(f[k]!, ...(range[k] ?? [0])) ?? null : (t === "date" ? (f[k] || null) : f[k])]));
  return (
    <div className="modal-shade" style={{ zIndex: 90 }} onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal">
        <header><h2>Zlecenie {order.order_id}</h2><button className="icon-btn" onClick={onClose}><X size={18} /></button></header>
        <div className="form-grid">
          {FIELDS.map(([k, label, t]) => (
            <label key={k} className="field">{label}
              <input type={t === "number" ? "text" : t} inputMode={t === "number" ? "decimal" : undefined} value={f[k]} maxLength={k.endsWith("country") ? 2 : undefined}
                     onChange={(e) => setF({ ...f, [k]: e.target.value })} />
            </label>
          ))}
        </div>
        {bad.length > 0 && <p className="small neg" role="alert">{badNumbersText(bad)}</p>}
        <footer>
          <button className="btn-sm" onClick={onClose}>Anuluj</button>
          <button className="btn primary" disabled={Object.keys(changed).length === 0 || bad.length > 0} onClick={() => onSave(changed)}>Zapisz zmiany</button>
        </footer>
      </div>
    </div>
  );
}
