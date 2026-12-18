import type { SimOrder } from "./types";

/**
 * Kryteria do ponownego znalezienia zlecenia na Trans.eu. Skopiowana karta oferty nie ma numeru ani linku, więc oferty szukamy po tym, co
 * widać w formularzu giełdy: kraj i kod pocztowy załadunku i rozładunku (oraz data), a rozpoznajemy po wadze, LDM, dystansie i cenie.
 */
export interface Place { country: string; postal: string; city: string }

/** Początek kodu do szerszego wyszukiwania (okolica zamiast jednego punktu): „77140” → „77”, „G1 1” → „G1”, „123 45” → „123”. */
export const broadPostal = (postal: string): string => {
  const p = postal.trim();
  if (!p) return "";
  if (/\s/.test(p)) return p.split(/\s+/)[0]!;
  const m = /^([A-Za-z]{1,2}\d{1,2})[A-Za-z\d]*$/.exec(p);          // kody brytyjskie bez spacji: obszar i okręg
  return m ? m[1]! : p.slice(0, 2);
};
export const placeOf = (o: SimOrder, side: "start" | "end"): Place => ({
  country: String(o[`${side}_country`] ?? ""), postal: String(o[`${side}_postal`] ?? ""), city: String(o[`${side}_city`] ?? ""),
});
export const placeText = (p: Place, broad = false, withCity = false): string =>
  `${p.country} ${broad ? broadPostal(p.postal) : p.postal}${withCity && !broad && p.city ? ` ${p.city}` : ""}`.trim();

const dm = (iso: unknown): string => { const s = String(iso ?? ""); return /^\d{4}-\d{2}-\d{2}/.test(s) ? `${s.slice(8, 10)}.${s.slice(5, 7)}` : ""; };
const hm = (iso: unknown): string => { const s = String(iso ?? ""); return /T\d{2}:\d{2}/.test(s) ? s.slice(11, 16) : ""; };
const n1 = (v: unknown): string => (typeof v === "number" && Number.isFinite(v) ? String(Math.round(v * 100) / 100).replace(".", ",") : "");

/** Data załadunku do wpisania w wyszukiwarkę, np. „30.10” albo „30.10, 08:00 – 15:00” (gdy oferta podaje godziny). */
export const loadWindow = (o: SimOrder): string => {
  const d = dm(o.load_date);
  const a = hm(o.load_from), b = hm(o.load_to);
  const hours = a && b && !(a === "00:00" && b === "23:59") ? `${a} – ${b}` : "";
  const to = dm(o.load_to);
  return [d && to && to !== d ? `${d} – ${to}` : d, hours].filter(Boolean).join(", ");
};

/** Cechy do rozpoznania właściwej oferty na liście wyników. */
export const recognizeText = (o: SimOrder): string => {
  const price = o.price_eur ?? o.price_used_eur;
  return [o.weight_t != null ? `${n1(o.weight_t)} t` : "", o.ldm != null ? `${n1(o.ldm)} LDM` : "", (o.distance_km ?? o.distance_est_km) ? `${Math.round(Number(o.distance_km ?? o.distance_est_km))} km` : "",
    price != null ? `${Math.round(Number(price))} EUR${o.price_kind === "szacunek" ? " (szac.)" : ""}` : "bez ceny", o.load_type || ""].filter(Boolean).join(" · ");
};

/** Jedna linia o zleceniu do wklejenia w notatki albo przesłania komuś: nr, trasa, data, cechy. */
export const orderLine = (o: SimOrder, broad = false): string =>
  [`${o.id}${o.client ? ` (${o.client})` : ""}`, `${placeText(placeOf(o, "start"), broad, true)} → ${placeText(placeOf(o, "end"), broad, true)}`,
    loadWindow(o) ? `zał. ${loadWindow(o)}` : "", recognizeText(o)].filter(Boolean).join(" · ");

/** Adres wyszukiwania z szablonu ustawionego przez administratora; puste, gdy szablon jest pusty albo nie jest adresem http(s). */
export function buildUrl(template: string, o: SimOrder): string {
  const t = template.trim();
  if (!/^https?:\/\/\S+$/.test(t)) return "";
  const s = placeOf(o, "start"), e = placeOf(o, "end");
  const iso = (v: unknown) => (/^\d{4}-\d{2}-\d{2}/.test(String(v ?? "")) ? String(v).slice(0, 10) : "");
  const vals: Record<string, string> = {
    from_country: s.country, from_postal: s.postal, from_city: s.city, to_country: e.country, to_postal: e.postal, to_city: e.city,
    date_from: iso(o.load_from) || iso(o.load_date), date_to: iso(o.load_to) || iso(o.load_date),
  };
  return t.replace(/\{(\w+)\}/g, (m, k: string) => (k in vals ? encodeURIComponent(vals[k]!) : m));
}

/**
 * Kopiowanie do schowka. Serwer biurowy działa po zwykłym http (adres IP w sieci), a tam ``navigator.clipboard`` jest niedostępne
 * (wymaga https albo localhost) - wtedy kopiujemy przez ukryte pole i ``execCommand``.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; }
  } catch { /* przechodzimy do wersji zapasowej */ }
  const ta = document.createElement("textarea");
  ta.value = text; ta.setAttribute("readonly", ""); ta.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0";
  document.body.appendChild(ta);
  ta.select();
  try { return document.execCommand("copy"); } catch { return false; } finally { document.body.removeChild(ta); }
}
