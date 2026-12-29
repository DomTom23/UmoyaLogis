import { useEffect, useRef, useState, type InputHTMLAttributes } from "react";

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange"> & {
  value: string;
  onCommit: (value: string) => void;
  /** przerwa w pisaniu (ms), po której zmiana trafia wyżej; Enter i opuszczenie pola przekazują ją od razu */
  delay?: number;
};

/** Pole tekstowe, które pokazuje wpisany tekst od razu, a filtr (przeliczenie i przerysowanie całej tabeli) uruchamia dopiero po krótkiej przerwie
 *  w pisaniu - przy dużej tabeli każdy znak kosztował kilkadziesiąt do ponad stu milisekund i pisanie „szarpało”. Zmiana wartości z zewnątrz
 *  (inny widok, „wyczyść filtry”) od razu trafia do pola. */
export function DebouncedInput({ value, onCommit, delay = 180, onBlur, onKeyDown, ...rest }: Props) {
  const [text, setText] = useState(value);
  const timer = useRef<number | undefined>(undefined);
  const last = useRef(value);                          // ostatnia wartość przekazana wyżej lub otrzymana z góry
  const commit = useRef(onCommit);
  commit.current = onCommit;

  useEffect(() => {                                    // zmiana z zewnątrz: porzuć niedokończone pisanie i pokaż nową wartość
    if (value !== last.current) { window.clearTimeout(timer.current); last.current = value; setText(value); }
  }, [value]);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const flush = (v: string) => {
    window.clearTimeout(timer.current);
    if (v !== last.current) { last.current = v; commit.current(v); }
  };
  return (
    <input {...rest} value={text}
           onChange={(e) => { const v = e.target.value; setText(v); window.clearTimeout(timer.current); timer.current = window.setTimeout(() => flush(v), delay); }}
           onBlur={(e) => { flush(e.target.value); onBlur?.(e); }}
           onKeyDown={(e) => { if (e.key === "Enter") flush((e.target as HTMLInputElement).value); onKeyDown?.(e); }} />
  );
}
