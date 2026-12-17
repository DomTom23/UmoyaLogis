import { useState } from "react";

/** Komórka liczbowa do poprawienia: zmiana zatwierdza się po wyjściu z pola i uruchamia nową kwalifikację. */
export function NumCell({ value, onCommit, label }: { value: number | null | undefined; onCommit: (v: number | null) => void; label: string }) {
  const [text, setText] = useState<string | null>(null);
  const shown = text ?? (value === null || value === undefined ? "" : String(value));
  const commit = () => {
    if (text === null) return;
    const n = text.trim() === "" ? null : Number(text.replace(",", "."));
    setText(null);
    if (n === null || Number.isFinite(n)) { if (n !== (value ?? null)) onCommit(n); }
  };
  return <input className="cell-num" inputMode="decimal" value={shown} aria-label={label}
                onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />;
}

/** Komórka tekstowa (zleceniodawca): zmiana zatwierdza się po wyjściu z pola. */
export function TextCell({ value, onCommit, label }: { value: string; onCommit: (v: string) => void; label: string }) {
  const [text, setText] = useState<string | null>(null);
  const commit = () => { if (text !== null && text !== value) onCommit(text.trim()); setText(null); };
  return <input className="cell-text" value={text ?? value} aria-label={label} title={value || undefined} placeholder="—" onChange={(e) => setText(e.target.value)} onBlur={commit}
                onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />;
}

/** Lista wielokrotnego wyboru (jak „Zleceniodawca” w tabeli zleceń): rozwijana, z polami wyboru i „Wyczyść wybór”. */
export function MultiPick({ label, options, selected, onChange, all = "Wszyscy" }: { label: string; options: string[]; selected: string[]; onChange: (v: string[]) => void; all?: string }) {
  return (
    <label>{label}
      <details className="multi"><summary>{selected.length ? `${selected.length} wybranych` : all}</summary>
        <div className="multi-list">{options.map((c) => (
          <label key={c} className="sim-check"><input type="checkbox" checked={selected.includes(c)} onChange={(e) => onChange(e.target.checked ? [...selected, c] : selected.filter((x) => x !== c))} /><span>{c}</span></label>))}
          {selected.length > 0 && <button className="link-btn" onClick={() => onChange([])}>Wyczyść wybór</button>}</div></details></label>
  );
}

const stamp = (v: unknown) => (v ? String(v).slice(0, 16) : "");              // ISO -> wartość pola datetime-local (rrrr-mm-ddThh:mm)

/** Okno godzinowe z oferty (od – do): dwa pola daty i godziny; zmiana zatwierdza się po wyjściu z pola i dotyczy obu końców naraz. */
export function WindowCell({ from, to, label, onCommit }: { from: unknown; to: unknown; label: string; onCommit: (from: string | null, to: string | null) => void }) {
  const [a, setA] = useState<string | null>(null), [b, setB] = useState<string | null>(null);
  const commit = () => {
    if (a === null && b === null) return;
    const na = a ?? stamp(from), nb = b ?? stamp(to);
    setA(null); setB(null);
    if (na !== stamp(from) || nb !== stamp(to)) onCommit(na || null, nb || null);
  };
  return (
    <span className="window-cell">
      <input type="datetime-local" value={a ?? stamp(from)} aria-label={`${label} od`} onChange={(e) => setA(e.target.value)} onBlur={commit} />
      <input type="datetime-local" value={b ?? stamp(to)} aria-label={`${label} do`} onChange={(e) => setB(e.target.value)} onBlur={commit} />
    </span>
  );
}
