import type { Cell } from "./types";

const nf = (min: number, max: number) => new Intl.NumberFormat("pl-PL", { minimumFractionDigits: min, maximumFractionDigits: max });
const money = nf(2, 2), int = nf(0, 0), dec1 = nf(1, 1);

export const fmtMoney = (v: Cell) => (typeof v === "number" ? money.format(v) : "");
export const fmtInt = (v: Cell) => (typeof v === "number" ? int.format(v) : "");
export const fmtDec1 = (v: Cell) => (typeof v === "number" ? dec1.format(v) : "");
export const initials = (name: string) =>
  name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join("") || "?";
export const splitPlace = (v: Cell): { cc: string; name: string } => {
  const s = String(v ?? "");
  const i = s.indexOf(" · ");
  return i > 0 ? { cc: s.slice(0, i), name: s.slice(i + 3) } : { cc: "", name: s };
};
// "05.12.2026" -> Date (do kalendarza)
export const parsePlDate = (s: Cell): Date | null => {
  const m = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(String(s ?? ""));
  return m ? new Date(Number(m[3]), Number(m[2]) - 1, Number(m[1])) : null;
};
/** Polska liczba mnoga: 1 wariant, 2-4 warianty, 5+ wariantów. */
export const plural = (n: number, one: string, few: string, many: string) =>
  n === 1 ? one : n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14) ? few : many;

/** Podpowiedź przy zaznaczonej (ciężkiej) ofercie: ile ton na 1 LDM i - gdy LDM przeliczono z wagi - jak. Oferta nie jest wykluczana, tylko zaznaczona. */
export const heavyTitle = (weight: number | null | undefined, ldm: number | null | undefined, ldmOrig?: number | null): string => {
  if (!weight || !ldm) return "Ciężki ładunek (ton na 1 LDM powyżej normy z ustawień). Oferta nie jest wykluczana - tylko zaznaczona.";
  const base = `Ciężki ładunek: ${(weight / ldm).toFixed(2).replace(".", ",")} t na 1 LDM (powyżej normy z ustawień „Ładunek i limity naczepy”). Oferta nie jest wykluczana - tylko zaznaczona.`;
  return ldmOrig != null && Math.abs(ldmOrig - ldm) > 1e-9
    ? `${base} LDM przeliczone z wagi: ${String(ldmOrig).replace(".", ",")} → ${String(ldm).replace(".", ",")} (${String(weight).replace(".", ",")} t ÷ 1,75 t/LDM).` : base;
};

/** Czas w godzinach jako „5 h 20 min” (krótsze niż godzina: „40 min”). */
export function fmtHM(h: number): string {
  const m = Math.round(h * 60);
  const hh = Math.floor(m / 60), mm = m % 60;
  return hh ? `${hh} h${mm ? ` ${mm} min` : ""}` : `${mm} min`;
}
const DAYS = ["nd", "pn", "wt", "śr", "cz", "pt", "sb"];
/** „pn 12.01 08:30” z daty ISO (bez strefy: czas lokalny trasy). */
export function fmtWhen(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, "0");
  return `${DAYS[d.getDay()]} ${p(d.getDate())}.${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** Podpowiedź przy ładunku ponadgabarytowym (``why`` = powód z opisu oferty, np. „szer. 2,9 m”). Zlecenie nie jest wykluczane, tylko oznaczone. */
export const oversizeTitle = (why: string) => `Ładunek ponadgabarytowy: ${why}. Sprawdź, czy wejdzie na naczepę i czy potrzebne są zezwolenia albo pilot - ich kosztu aplikacja nie liczy.`;
