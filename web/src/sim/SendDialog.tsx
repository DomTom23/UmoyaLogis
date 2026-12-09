import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import type { Scope } from "../types";
import type { SimVariant } from "./types";

/** Wysłanie wariantu do Kalkulatora: nowa trasa wybranego auta z zleceniami wariantu (zlecenia bierze z puli wyszukiwania). */
export function SendDialog({ variant, fmt, onClose, onDone }: {
  variant: SimVariant; fmt: string; onClose: () => void; onDone: (message: string) => void;
}) {
  const [scope, setScope] = useState<Scope>("group");
  const [vid, setVid] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const vehicles = useQuery({ queryKey: ["vehicles", scope, "sim"], queryFn: () => api.vehicles(scope) });
  useEffect(() => { if (vehicles.data?.length && (vid === null || !vehicles.data.some((v) => v.id === vid))) setVid(vehicles.data[0]!.id); }, [vehicles.data, vid]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const send = async () => {
    if (vid === null) return;
    setBusy(true); setError("");
    try {
      const pool = await api.pool(fmt);                       // pulę wyszukiwania mogła zmienić inna karta tego samego formatu
      const have = new Set(pool.orders.map((o) => o.id));
      const missing = variant.order_ids.filter((i) => !have.has(i));
      if (missing.length) throw new Error(`Zleceń ${missing.join(", ")} nie ma już w puli wyszukiwania (dane zmieniono w innej karcie). Przelicz wyniki i spróbuj ponownie.`);
      const created = await api.createRoute(vid, scope);
      // zachowujemy kolejność przystanków z wariantu (np. załadunek A, B, rozładunek B, A) - bez niej każde zlecenie jechałoby osobno
      const stops = variant.stops.filter((s) => s.kind === "L" || s.kind === "U").map((s) => ({ kind: s.kind, order_id: s.order_id }));
      await api.addOrders(created.variant_id, 1, variant.order_ids, [], fmt, scope, stops);
      const v = vehicles.data?.find((x) => x.id === vid);
      onDone(`Wysłano wariant ${variant.order_ids.join(" + ")} do Kalkulatora: nowa trasa auta ${v?.name ?? ""}.`);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); setBusy(false); }
  };

  return (
    <div className="modal-shade" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Wyślij wariant do Kalkulatora" onClick={(e) => e.stopPropagation()}>
        <header><h2>Wyślij do Kalkulatora</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij">✕</button></header>
        <p className="small muted">Wariant <b>{variant.order_ids.join(" + ")}</b> trafi jako nowa trasa wybranego auta - tam dopracujesz kolejność, daty i koszty.</p>
        <div className="seg" role="radiogroup" aria-label="Zakres pracy">
          <button role="radio" aria-checked={scope === "personal"} className={scope === "personal" ? "on" : ""} onClick={() => setScope("personal")}>Osobista</button>
          <button role="radio" aria-checked={scope === "group"} className={scope === "group" ? "on" : ""} onClick={() => setScope("group")}>Grupowa</button>
        </div>
        <label className="field">Auto
          <select autoFocus value={vid ?? ""} onChange={(e) => setVid(Number(e.target.value))} disabled={!vehicles.data?.length}>
            {(vehicles.data ?? []).map((v) => <option key={v.id} value={v.id}>{v.name} · tras: {v.n_routes}</option>)}
          </select></label>
        {vehicles.data && !vehicles.data.length && <div className="alert warn">Brak aut w tym zakresie - dodaj je w Kalkulatorze (przycisk „Pojazdy”).</div>}
        {error && <div className="alert warn">{error}</div>}
        <footer><button className="btn" onClick={onClose}>Anuluj</button>
          <button className="btn primary" disabled={busy || vid === null} onClick={send}>{busy ? "Wysyłanie…" : "Wyślij"}</button></footer>
      </div>
    </div>
  );
}
