/**
 * Migawka ostatniej analizy zleceń i rankingu w pamięci karty (``sessionStorage``): po odświeżeniu strony tabele pokazują się od razu,
 * a serwer w tle potwierdza wynik (te same dane = wynik z jego pamięci, bez przeliczania). Migawka pasuje tylko do dokładnie tych
 * samych danych i ustawień (``sig``); przy jakiejkolwiek zmianie jest pomijana, więc nigdy nie pokazuje wyniku dla innych danych.
 */
const MAX_BYTES = 3_500_000;                                   // limit pamięci karty to ok. 5 MB; większej migawki nie zapisujemy
const parsed = new Map<string, unknown>();                      // odczyt i JSON.parse raz na odcisk (placeholderData jest wołane przy każdym rysowaniu)

const storeKey = (kind: "a" | "s", fmt: string) => `ltl_sim_snap_${kind}:${fmt}`;

/** Krótki odcisk tekstu (FNV-1a + długość) - wystarcza do porównania „te same dane”, bez bibliotek. */
export function hashOf(text: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) { h ^= text.charCodeAt(i); h = Math.imul(h, 0x01000193); }
  return `${(h >>> 0).toString(36)}.${text.length.toString(36)}`;
}

export function readSnap<T>(kind: "a" | "s", fmt: string, sig: string): T | undefined {
  const id = `${kind}|${fmt}|${sig}`;
  if (parsed.has(id)) return parsed.get(id) as T | undefined;
  let out: T | undefined;
  try {
    const raw = sessionStorage.getItem(storeKey(kind, fmt));
    if (raw) { const o = JSON.parse(raw) as { sig: string; data: T }; if (o.sig === sig) out = o.data; }
  } catch { /* brak dostępu do pamięci karty albo uszkodzony wpis: bez migawki */ }
  parsed.set(id, out);
  if (parsed.size > 20) parsed.delete(parsed.keys().next().value as string);
  return out;
}

export function writeSnap(kind: "a" | "s", fmt: string, sig: string, data: unknown): void {
  try {
    const raw = JSON.stringify({ sig, data });
    if (raw.length > MAX_BYTES) { sessionStorage.removeItem(storeKey(kind, fmt)); return; }
    sessionStorage.setItem(storeKey(kind, fmt), raw);
    parsed.set(`${kind}|${fmt}|${sig}`, data);
  } catch { /* brak miejsca albo zablokowany dostęp: migawka jest tylko przyspieszeniem */ }
}

/** Czyści migawki (np. po „Wyczyść wszystko” albo wczytaniu nowych ofert). */
export function dropSnaps(): void {
  parsed.clear();
  try { for (const k of Object.keys(sessionStorage)) if (k.startsWith("ltl_sim_snap_")) sessionStorage.removeItem(k); } catch { /* jw. */ }
}
