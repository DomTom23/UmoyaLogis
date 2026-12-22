import { useEffect, useState } from "react";

/**
 * Jedno miejsce na wpisywanie liczb. Nie używamy `<input type="number">`: przy angielskim języku przeglądarki gubi przecinek („1500,50” zapisywało się jako 150050),
 * a pole przeliczające wartość po każdym znaku gubiło separator („2,5” stawało się 25).
 */

/**
 * Tekst -> liczba. `null` = puste pole, `undefined` = nie da się jednoznacznie odczytać (pole pokazuje błąd i nic nie zapisuje).
 * `small` = w tym polu nie ma wartości tysięcznych (np. cena paliwa 1.450, LDM), więc kropka z trzema cyframi to zwykły ułamek.
 */
export function parseDecimal(text: string, small = false): number | null | undefined {
  let s = String(text ?? "").replace(/[\s\u00a0\u202f']/g, "");
  if (s === "") return null;
  const comma = s.lastIndexOf(","), dot = s.lastIndexOf(".");
  if (comma >= 0 && dot >= 0) {                                   // „1.500,50” i „1,500.50”: ostatni separator to dziesiętny, drugi oddziela tysiące
    const thousands = comma > dot ? "." : ",";
    s = s.split(thousands).join("");
  } else if (!small && /^-?[1-9]\d{0,2}\.\d{3}$/.test(s)) {
    return undefined;                                             // „1.500”: tysiąc pięćset czy półtora? - prosimy o „1500” albo „1,5”
  }
  s = s.replace(",", ".");
  if (!/^-?(\d+(\.\d*)?|\.\d+)$/.test(s)) return undefined;
  const n = Number(s);
  return Number.isFinite(n) ? n : undefined;
}

/** Liczba -> tekst w polu (przecinek dziesiętny, bez separatora tysięcy). */
export const formatDecimal = (v: number | null | undefined) => (v === null || v === undefined || !Number.isFinite(v) ? "" : String(v).replace(".", ","));

export const NUM_HINT = "Wpisz liczbę, np. 1500 albo 2,5";

/** Wartość z tekstu pola w podanym zakresie; `undefined` = błędna. */
export function numberIn(text: string, min?: number, max?: number): number | null | undefined {
  const n = parseDecimal(text, max !== undefined && max < 1000);
  if (typeof n === "number" && ((min !== undefined && n < min) || (max !== undefined && n > max))) return undefined;
  return n;
}

type Props = Omit<React.InputHTMLAttributes<HTMLInputElement>, "value" | "onChange" | "type" | "min" | "max"> & {
  value: number | null | undefined;
  onValue: (v: number | null) => void;
  min?: number;
  max?: number;
  /** "change" = przekazuj każdą poprawną wartość od razu (formularze), "blur" = dopiero po wyjściu z pola albo Enter (komórki tabel). */
  commit?: "change" | "blur";
};

/** Które z pól formularza (nazwa -> [tekst, najmniejsza, największa]) mają wartość nie do odczytania - formularz nie zapisuje nic, dopóki ich nie poprawisz. */
export function badNumbers(fields: Record<string, [string, number?, number?]>): string[] {
  return Object.entries(fields).filter(([, [text, min, max]]) => numberIn(text, min, max) === undefined).map(([name]) => name);
}
export const badNumbersText = (names: string[]) => (names.length ? `Popraw: ${names.join(", ")}. ${NUM_HINT}.` : "");

/** Pole liczbowe: trzyma to, co wpisujesz, dopóki nie wyjdziesz z pola; błędna wartość zostaje widoczna (czerwona ramka) i nie jest zapisywana. */
export function NumInput({ value, onValue, min, max, commit = "change", className, title, onBlur, onKeyDown, ...rest }: Props) {
  const [text, setText] = useState<string | null>(null);
  useEffect(() => {                                               // wartość zmieniła się z zewnątrz (inny wiersz, cofnięcie): pokaż ją zamiast wpisanego tekstu
    setText((t) => (t !== null && numberIn(t, min, max) !== (value ?? null) ? null : t));
  }, [value]);
  const shown = text ?? formatDecimal(value);
  const bad = text !== null && numberIn(text, min, max) === undefined;
  const range = min !== undefined && max !== undefined ? ` (od ${formatDecimal(min)} do ${formatDecimal(max)})` : min !== undefined ? ` (co najmniej ${formatDecimal(min)})` : "";
  return (
    <input {...rest} type="text" inputMode="decimal" value={shown} aria-invalid={bad || undefined}
           className={`${className ?? ""}${bad ? " invalid" : ""}`.trim() || undefined} title={bad ? `${NUM_HINT}${range}` : title}
           onChange={(e) => {
             setText(e.target.value);
             const n = numberIn(e.target.value, min, max);
             if (commit === "change" && n !== undefined) onValue(n);
           }}
           onBlur={(e) => {
             if (text !== null) {
               const n = numberIn(text, min, max);
               if (n !== undefined) {
                 if (commit === "blur" && n !== (value ?? null)) onValue(n);
                 setText(null);
               }
             }
             onBlur?.(e);
           }}
           onKeyDown={(e) => {
             if (e.key === "Enter" && commit === "blur") (e.target as HTMLInputElement).blur();
             if (e.key === "Escape" && text !== null) setText(null);
             onKeyDown?.(e);
           }} />
  );
}
