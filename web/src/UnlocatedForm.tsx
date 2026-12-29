import { useState } from "react";
import { simApi } from "./api";
import { numberIn } from "./num";

/** Ręczne współrzędne dla kodów, których nie znaleziono: po zapisie trasa liczy się od nowa (kod zostaje zapamiętany). */
export function UnlocatedForm({ codes, onSaved }: { codes: { country: string; postal: string }[]; onSaved: () => Promise<unknown> }) {
  const [f, setF] = useState<Record<string, { lat: string; lon: string }>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const key = (c: { country: string; postal: string }) => `${c.country} ${c.postal}`;
  const filled = codes.map((c) => ({ ...c, lat: numberIn(f[key(c)]?.lat ?? "", -90, 90), lon: numberIn(f[key(c)]?.lon ?? "", -180, 180) }))
    .filter((c): c is { country: string; postal: string; lat: number; lon: number } => typeof c.lat === "number" && typeof c.lon === "number");
  const set = (c: { country: string; postal: string }, k: "lat" | "lon", v: string) => setF((p) => ({ ...p, [key(c)]: { ...(p[key(c)] ?? { lat: "", lon: "" }), [k]: v } }));
  const save = async () => {
    setBusy(true); setErr("");
    try {
      const r = await simApi.manualCoords(filled);
      setErr(r.errors.join(" "));
      if (r.saved) await onSaved();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  return (
    <div className="unlocated" aria-label="Kody bez położenia">
      <p className="small muted">Wpisz współrzędne (np. z mapy): szerokość i długość geograficzna.</p>
      {codes.map((c) => (
        <div key={key(c)} className="unloc-row">
          <b>{key(c)}</b>
          <input inputMode="decimal" placeholder="szerokość, np. 52,23" aria-label={`Szerokość ${key(c)}`} value={f[key(c)]?.lat ?? ""} onChange={(e) => set(c, "lat", e.target.value)} />
          <input inputMode="decimal" placeholder="długość, np. 21,01" aria-label={`Długość ${key(c)}`} value={f[key(c)]?.lon ?? ""} onChange={(e) => set(c, "lon", e.target.value)} />
        </div>
      ))}
      {err && <p className="small neg" role="alert">{err}</p>}
      <button className="btn-sm primary" disabled={!filled.length || busy} onClick={() => void save()}>{busy ? "Zapisywanie…" : "Zapisz położenie"}</button>
    </div>
  );
}
