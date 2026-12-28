/** Co spedytor ma sprawdzić przy ładunku: ponadgabaryt, więcej niż na zwykłą naczepę, możliwe dodatkowe punkty,
 *  wymagania z opisu (najazdy, HDS, wymiana palet, cło…) i dystans, który nie zgadza się z kodami.
 *  Zlecenia zostają w obliczeniach - to tylko informacja. */
export type CheckCode = "oversize" | "over_std" | "extra_points" | "needs" | "bad_km" | "tiny";
export interface Check { id?: string; code: CheckCode; why: string }                 // id puste = dotyczy całego wariantu
export interface Checked { oversize?: unknown; over_std?: unknown; extra_points?: unknown; needs?: unknown; bad_km?: unknown; tiny?: unknown }

export const CHECKS: Record<CheckCode, { badge: string; name: string; advice: string }> = {
  oversize: { badge: "gabaryt", name: "Ładunek ponadgabarytowy", advice: "Sprawdź, czy wejdzie na naczepę i czy potrzebne są zezwolenia albo pilot - ich kosztu aplikacja nie liczy." },
  over_std: { badge: "duży ładunek", name: "Więcej niż na zwykłą naczepę", advice: "Policzone do limitu zestawu - potwierdź, że mamy auto, które to zabierze." },
  extra_points: { badge: "punkty?", name: "Możliwe dodatkowe punkty", advice: "Zapytaj zleceniodawcę o dodatkowe załadunki i rozładunki - trasa i koszty ich nie liczą." },
  needs: { badge: "wymagania", name: "Dodatkowe wymagania", advice: "Zapytaj zleceniodawcę i sprawdź, czy nasze auto i kierowca je spełniają." },
  tiny: { badge: "waga/LDM?", name: "Waga albo LDM bliskie zera", advice: "Nadawca pewnie nie podał prawdziwych wartości - zapytaj o ładunek, bo w wariancie nie zajmuje miejsca." },
  bad_km: { badge: "km?", name: "Dystans z oferty się nie zgadza", advice: "Sprawdź kody pocztowe w ofercie - do kosztów zlecenia przyjęto dystans z położenia kodów." },
};

/** Nazwa w środku zdania: mała tylko pierwsza litera („LDM” zostaje wielkimi). */
export const checkName = (code: CheckCode) => CHECKS[code].name.charAt(0).toLowerCase() + CHECKS[code].name.slice(1);
export const checkTitle = (c: Check) => `${CHECKS[c.code].name}: ${c.why}. ${CHECKS[c.code].advice}`;

export const checksOf = (o: object | null | undefined): Check[] =>
  (Object.keys(CHECKS) as CheckCode[]).filter((code) => (o as Checked | undefined)?.[code]).map((code) => ({ code, why: String((o as Checked)[code]) }));

/** Małe odznaki ⚠ (w komórce z numerem zlecenia albo przy wariancie; ``withId`` dopisuje numer zlecenia). */
export function CheckBadges({ items, withId }: { items: Check[] | undefined; withId?: boolean }) {
  return <>{(items ?? []).map((c) => <span key={`${c.code}-${c.id ?? ""}`} className={`badge flag ${c.code}`} title={checkTitle(c)}>⚠ {CHECKS[c.code].badge}{withId && c.id ? ` ${c.id}` : ""}</span>)}</>;
}

/** Pełne opisy pod numerem zlecenia w listach zleceń. */
export function CheckNotes({ o }: { o: Checked }) {
  return <>{checksOf(o).map((c) => <div key={c.code} className={`check-note ${c.code}`} title={checkTitle(c)}>⚠ {CHECKS[c.code].badge}: {c.why}</div>)}</>;
}
