import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { simApi } from "../api";
import { fmtInt } from "../format";
import type { PostalCheck } from "./types";

const LABEL: Record<PostalCheck["src"], string> = {
  baza: "z lokalnej bazy kodów pocztowych", online: "znaleziono online", cache: "z pamięci podręcznej",
  prefiks: "PRZYBLIŻONE z podobnych kodów", kraj: "NIE ZNALEZIONO - środek kraju",
};

/** Diagnostyka położenia kodu pocztowego: jak aplikacja odczytuje kod, które warianty zapisu sprawdza i skąd bierze współrzędne. */
export function PostalCheckPanel({ online }: { online: boolean }) {
  const [country, setCountry] = useState("PL"), [postal, setPostal] = useState(""), [city, setCity] = useState("");
  const [res, setRes] = useState<PostalCheck | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const status = useQuery({ queryKey: ["sim-postal-status", online], queryFn: () => simApi.postalStatus(online), staleTime: 60000 });
  const go = async () => {
    if (!postal.trim()) return;
    setBusy(true); setError("");
    try { setRes(await simApi.checkPostal(country.trim(), postal.trim(), city.trim(), online)); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); setRes(null); } finally { setBusy(false); }
  };
  const db = status.data?.db, rep = status.data?.cache_report;
  const good = res && (res.src === "baza" || res.src === "online" || res.src === "cache");
  return (
    <details className="card sim-fold postal-check">
      <summary>🔎 Sprawdź kod pocztowy (diagnostyka położenia)</summary>
      <div className="sim-fold-body">
        <p className="small muted">Wpisz kraj i kod - zobaczysz, jak aplikacja go odczytuje, które warianty zapisu sprawdza i skąd bierze położenie. Przydatne, gdy kod jest na pewno dobry, a oferta dostaje „środek kraju”.</p>
        {db && (db.total
          ? <div className="alert ok">Lokalna baza kodów pocztowych: {fmtInt(db.total)} kodów w {Object.keys(db.countries).length} krajach (zbudowana {db.built || "—"}). Ma pierwszeństwo przed usługami online i działa bez internetu.</div>
          : <div className="alert warn">Brak lokalnej bazy kodów pocztowych - położenie ustalają usługi online (wolniej i mniej pewnie). Zbuduj ją na serwerze: <code>.\deploy\update_postal_codes.ps1</code> (patrz DEPLOY.md).</div>)}
        {rep && (rep.dropped > 0 || rep.fixed > 0) && <div className="alert info">Przy wczytaniu pamięci podręcznej kodów usunięto {rep.dropped} i naprawiono {rep.fixed} wpisów z błędnymi współrzędnymi (poza granicami kraju).</div>}
        <form className="origin-row nopad" onSubmit={(e) => { e.preventDefault(); void go(); }}>
          <label className="field">Kraj<input value={country} maxLength={2} onChange={(e) => setCountry(e.target.value.toUpperCase())} aria-label="Kraj kodu do sprawdzenia" /></label>
          <label className="field">Kod pocztowy<input value={postal} onChange={(e) => setPostal(e.target.value)} placeholder="np. 62-800, 4611AA, NN11 4" aria-label="Kod pocztowy do sprawdzenia" /></label>
          <label className="field">Miejscowość (opcjonalnie)<input value={city} onChange={(e) => setCity(e.target.value)} aria-label="Miejscowość do sprawdzenia" /></label>
          <button className="btn" type="submit" disabled={busy || !postal.trim()}><Search size={15} /> Sprawdź</button>
        </form>
        {error && <div className="alert warn">{error}</div>}
        {res && (
          <div role="status" aria-label="Wynik diagnostyki kodu">
            <div className={`alert ${good ? "ok" : "warn"}`}>{res.country} {res.postal}: {res.lat.toFixed(4)}, {res.lon.toFixed(4)} - {LABEL[res.src]}.</div>
            <div className="small">Warianty kodu: {res.candidates.map((c) => <code key={c} className="code-chip">{c}</code>)}</div>
            <ul className="small trace">{res.steps.map((t, i) => <li key={i}>{t}</li>)}</ul>
            {(res.src === "prefiks" || res.src === "kraj") && <p className="small muted">Możesz podać współrzędne ręcznie po wczytaniu ofert (zakładka „Zlecenia”, „Kody bez dokładnej lokalizacji”) - zapamiętamy je na stałe.</p>}
          </div>
        )}
      </div>
    </details>
  );
}
