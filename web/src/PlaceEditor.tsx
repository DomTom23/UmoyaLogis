import { useCallback, useState, type ReactNode } from "react";
import { PopMenu } from "./PopMenu";

export interface PlaceValue { country: string; postal: string; city: string }

/**
 * Edycja miejsca (kraj, kod pocztowy, miejscowość) po kliknięciu w jego oznaczenie: małe okienko przy komórce, zapis klawiszem Enter albo przyciskiem.
 * Zmiana kodu ustala położenie od nowa po stronie serwera, a trasa i koszty przeliczają się same. Dzieci = to, co widać w komórce (np. plakietka miejsca).
 */
export function PlaceEditor({ value, label, onSave, children }: { value: PlaceValue; label: string; onSave: (p: PlaceValue) => void; children: ReactNode }) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [f, setF] = useState<PlaceValue>(value);
  const close = useCallback(() => setAnchor(null), []);
  const open = (el: HTMLElement) => { setF(value); setAnchor(el); };
  const valid = f.country.trim().length === 2 && f.postal.trim() !== "";
  const save = () => {
    if (!valid) return;
    const next = { country: f.country.trim().toUpperCase(), postal: f.postal.trim(), city: f.city.trim() };
    if (next.country !== value.country || next.postal !== value.postal || next.city !== value.city) onSave(next);
    close();
  };
  return (
    <>
      <span className="editable place-edit" role="button" tabIndex={0} title="Kliknij, aby zmienić kraj, kod pocztowy lub miejscowość" aria-label={`Zmień: ${label}`}
            onClick={(e) => open(e.currentTarget)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(e.currentTarget); } }}>{children}</span>
      {anchor && (
        <PopMenu anchor={anchor} onClose={close} label={`Zmień ${label}`}>
          <form className="place-form" onSubmit={(e) => { e.preventDefault(); save(); }}>
            <b className="small">{label}</b>
            <div className="place-grid">
              <label>Kraj<input autoFocus maxLength={2} value={f.country} onChange={(e) => setF({ ...f, country: e.target.value })} aria-label="Kraj (dwie litery)" /></label>
              <label>Kod pocztowy<input value={f.postal} onChange={(e) => setF({ ...f, postal: e.target.value })} aria-label="Kod pocztowy" /></label>
              <label>Miejscowość<input value={f.city} onChange={(e) => setF({ ...f, city: e.target.value })} aria-label="Miejscowość" /></label>
            </div>
            <div className="row-actions" style={{ justifyContent: "flex-start" }}>
              <button type="submit" className="btn-sm primary" disabled={!valid}>Zapisz</button>
              <button type="button" className="btn-sm" onClick={close}>Anuluj</button>
            </div>
            <p className="small muted">Po zmianie kodu położenie ustala się od nowa, a trasa i koszty przeliczają się same.</p>
          </form>
        </PopMenu>
      )}
    </>
  );
}
