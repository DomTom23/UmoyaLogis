import { useEffect, useMemo, useState } from "react";
import { Copy, ExternalLink, X } from "lucide-react";
import { buildUrl, copyText, loadWindow, orderLine, placeOf, placeText, recognizeText } from "./transeu";
import type { SimOrder } from "./types";

type Notify = (level: "ok" | "warn" | "err", text: string) => void;

/**
 * „Znajdź na Trans.eu”: kryteria zlecenia (załadunek, rozładunek, data) do skopiowania jednym kliknięciem i wklejenia w wyszukiwarkę giełdy,
 * wraz z cechami do rozpoznania właściwej oferty. Opcjonalnie przycisk otwierający wyszukiwanie (szablon adresu ustawia administrator).
 */
export function TranseuDialog({ orders, template, onClose, notify }: { orders: SimOrder[]; template: string; onClose: () => void; notify: Notify }) {
  const [broad, setBroad] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  const copy = async (text: string, what: string) => {
    const ok = await copyText(text);
    notify(ok ? "ok" : "err", ok ? `Skopiowano ${what}: ${text.length > 70 ? `${text.slice(0, 70)}…` : text}` : "Nie udało się skopiować - zaznacz tekst i skopiuj go ręcznie (Ctrl+C).");
  };
  const all = useMemo(() => orders.map((o) => orderLine(o, broad)).join("\n"), [orders, broad]);
  const open = (o: SimOrder) => { const u = buildUrl(template, o); if (u) window.open(u, "_blank", "noopener,noreferrer"); };
  const hasUrl = !!buildUrl(template, orders[0] ?? ({} as SimOrder));
  return (
    <div className="modal-shade" onClick={onClose}>
      <div className="modal wide transeu" role="dialog" aria-modal="true" aria-label="Znajdź na Trans.eu" onClick={(e) => e.stopPropagation()}>
        <header><h2>Znajdź na Trans.eu</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij" autoFocus><X size={16} /></button></header>
        <p className="small muted">Skopiowana oferta z Trans.eu nie ma numeru ani linku, więc szukasz jej po załadunku, rozładunku i dacie. Skopiuj kryteria, wklej je w wyszukiwarkę giełdy i
          rozpoznaj ofertę po wadze, LDM, dystansie i cenie.{!hasUrl && " Przycisk otwierający wyszukiwanie pojawi się, gdy administrator ustawi szablon adresu (Ustawienia → Techniczne)."}</p>
        <label className="sim-check"><input type="checkbox" checked={broad} onChange={(e) => setBroad(e.target.checked)} />
          <span>Szerzej: tylko początek kodu pocztowego (okolica zamiast jednego punktu)</span></label>
        <div className="transeu-list">
          {orders.map((o) => {
            const s = placeOf(o, "start"), e = placeOf(o, "end");
            const row = (label: string, text: string, what: string) => (
              <div className="tr-row"><span className="tr-label">{label}</span><code className="tr-val">{text || "—"}</code>
                <button className="btn-sm" disabled={!text} onClick={() => copy(text, what)} aria-label={`Kopiuj ${label.toLowerCase()} ${o.id}`}><Copy size={13} /> Kopiuj</button></div>
            );
            return (
              <section key={o.id} className="tr-card" aria-label={`Zlecenie ${o.id}`}>
                <div className="tr-head"><b>{o.id}</b><span className="muted">{o.client || "zleceniodawca nieznany"}</span>
                  {hasUrl && <button className="btn-sm primary" onClick={() => open(o)}><ExternalLink size={13} /> Otwórz na Trans.eu</button>}</div>
                {row("Załadunek", placeText(s, broad, true), "załadunek")}
                {row("Rozładunek", placeText(e, broad, true), "rozładunek")}
                {row("Data załadunku", loadWindow(o), "datę")}
                {row("Kody", `${placeText(s, broad)} → ${placeText(e, broad)}`, "kody")}
                <div className="tr-row"><span className="tr-label">Rozpoznasz po</span><span className="tr-val plain">{recognizeText(o)}</span>
                  <button className="btn-sm" onClick={() => copy(orderLine(o, broad), "opis zlecenia")} aria-label={`Kopiuj opis zlecenia ${o.id}`}><Copy size={13} /> Kopiuj opis</button></div>
              </section>
            );
          })}
        </div>
        <footer>
          {orders.length > 1 && <button className="btn" onClick={() => copy(all, `listę zleceń (${orders.length})`)}><Copy size={15} /> Kopiuj wszystkie ({orders.length})</button>}
          <button className="btn primary" onClick={onClose}>Gotowe</button>
        </footer>
      </div>
    </div>
  );
}
