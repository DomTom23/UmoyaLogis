import { useEffect } from "react";
import { X } from "lucide-react";

const KEYS: [string, string][] = [
  ["?", "Ta lista skrótów"], ["/", "Szukaj w trasach i zleceniach"], ["N", "Nowa trasa"], ["A", "Dodaj zlecenie"],
  ["0", "Pulpit (ekran startowy)"],
  ["1 … 5", "Lista · Zlecenia z wyszukiwania · Kalendarz · Mapa · Archiwum"], ["Ctrl + Z", "Cofnij ostatnią zmianę (dodanie, usunięcie, przeniesienie, kolejność)"],
  ["Esc", "Zamknij okno albo szufladę"],
];
const TIPS = [
  "Trasa przechodzi przez trzy statusy: robocza (plan z wariantami) → w trakcie (jedzie wybrany wariant, nadal edytowalny) → zakończona (liczby zamrożone, zapis w archiwum). Przyciski ▶ i ✓ są w wierszu trasy.",
  "W trasie roboczej rozwiń strzałkę: zobaczysz listę wariantów (kliknij nazwę, aby ją zmienić, ⭐ wybiera wariant) i przycisk „Porównaj warianty”.",
  "Przeciągnij uchwyt ⠿ zlecenia na inną trasę, żeby je przenieść; upuść na pasek „Nowa trasa”, żeby utworzyć trasę.",
  "Przeciągnij uchwyt ⠿ trasy na inną trasę, żeby zmienić kolejność tras (przy wyłączonym sortowaniu i filtrach).",
  "W „Zlecenia z wyszukiwania” przeciągnij wiersz (albo zaznaczone) na kartę trasy po prawej - zlecenia zostaną dodane.",
  "W szufladzie trasy zmieniasz kolejność punktów przeciągając wiersze; po każdej zmianie masz przycisk „Cofnij”.",
];

/** Skróty klawiszowe i wskazówki o przeciąganiu (otwierane znakiem ? albo ikoną pomocy). */
export function ShortcutsDialog({ onClose }: { onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [onClose]);
  return (
    <div className="modal-shade" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Skróty i wskazówki" onClick={(e) => e.stopPropagation()}>
        <header><h2>Skróty i wskazówki</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij" autoFocus><X size={16} /></button></header>
        <table className="mini keys"><tbody>{KEYS.map(([k, d]) => <tr key={k}><td><kbd>{k}</kbd></td><td>{d}</td></tr>)}</tbody></table>
        <h3 className="h4">Przeciąganie</h3>
        <ul className="tips">{TIPS.map((t) => <li key={t}>{t}</li>)}</ul>
        <p className="small muted">Koszty (paliwo, spalanie, myto, dzień pracy) i silnik tras bierzemy z formatu ustawień - zmienisz je w Symulatorze (panel „Ustawienia”).</p>
        <footer><button className="btn primary" onClick={onClose}>Gotowe</button></footer>
      </div>
    </div>
  );
}
