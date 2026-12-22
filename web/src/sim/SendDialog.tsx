import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { plural } from "../format";
import type { Scope } from "../types";
import type { SimVariant } from "./types";

/** Wysłanie wariantu do Kalkulatora: nowa trasa wybranego auta albo nowy wariant istniejącej trasy roboczej (zlecenia bierze z puli wyszukiwania). */
export function SendDialog({ variant, fmt, startAt, onClose, onDone }: {
  variant: SimVariant; fmt: string; startAt: string | null; onClose: () => void; onDone: (message: string) => void;
}) {
  const origin = variant.stops.find((s) => s.kind === "S");                   // punkt początkowy wariantu (ustalony w Symulatorze)
  const originText = origin ? [origin.country, origin.postal, origin.city].filter(Boolean).join(" ") : "";
  const [keepStart, setKeepStart] = useState(true);
  const [scope, setScope] = useState<Scope>("group");
  const [vid, setVid] = useState<number | null>(null);
  const [target, setTarget] = useState<number | "new">("new");                   // „nowa trasa” albo id trasy roboczej, do której dochodzi wariant
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const vehicles = useQuery({ queryKey: ["vehicles", scope, "sim"], queryFn: () => api.vehicles(scope) });
  useEffect(() => { if (vehicles.data?.length && (vid === null || !vehicles.data.some((v) => v.id === vid))) setVid(vehicles.data[0]!.id); }, [vehicles.data, vid]);
  const drafts = useQuery({ queryKey: ["route-list", vid, scope, "draft"], queryFn: () => api.routeList(vid!, scope, "draft"), enabled: vid !== null });
  useEffect(() => { if (target !== "new" && drafts.data && !drafts.data.some((r) => r.route_id === target)) setTarget("new"); }, [drafts.data, target]);
  useEffect(() => { setTarget("new"); }, [vid, scope]);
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
      const dest = target === "new" ? await api.createRoute(vid, scope) : { route_id: target, variant_id: (await api.addVariant(target, null, scope)).variant_id };
      // zachowujemy kolejność przystanków z wariantu (np. załadunek A, B, rozładunek B, A) - bez niej każde zlecenie jechałoby osobno
      const stops = variant.stops.filter((s) => s.kind === "L" || s.kind === "U").map((s) => ({ kind: s.kind, order_id: s.order_id }));
      // ten sam punkt początkowy (i ręcznie podana data wyjazdu) co w wariancie - Kalkulator liczy trasę od tego miejsca, nie od końca poprzedniej trasy
      const start = origin && keepStart ? { country: origin.country, postal: origin.postal, city: origin.city } : null;
      await api.addOrders(dest.variant_id, 1, variant.order_ids, [], fmt, scope, stops, undefined, start, startAt);
      const v = vehicles.data?.find((x) => x.id === vid);
      const route = target === "new" ? null : drafts.data?.find((r) => r.route_id === target);
      onDone(`Wysłano wariant ${variant.order_ids.join(" + ")} do Kalkulatora: ${route ? `nowy wariant trasy ${route.code}` : "nowa trasa"} auta ${v?.name ?? ""}${start ? `, start: ${originText}` : ""}.`);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); setBusy(false); }
  };

  return (
    <div className="modal-shade" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Wyślij wariant do Kalkulatora" onClick={(e) => e.stopPropagation()}>
        <header><h2>Wyślij do Kalkulatora</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij">✕</button></header>
        <p className="small muted">Wariant <b>{variant.order_ids.join(" + ")}</b> trafi do Kalkulatora jako nowa trasa wybranego auta albo jako kolejny wariant trasy roboczej - tam dopracujesz kolejność, daty i koszty.</p>
        <div className="seg" role="radiogroup" aria-label="Zakres pracy">
          <button role="radio" aria-checked={scope === "personal"} className={scope === "personal" ? "on" : ""} onClick={() => setScope("personal")}>Osobista</button>
          <button role="radio" aria-checked={scope === "group"} className={scope === "group" ? "on" : ""} onClick={() => setScope("group")}>Grupowa</button>
        </div>
        <label className="field">Auto
          <select autoFocus value={vid ?? ""} onChange={(e) => setVid(Number(e.target.value))} disabled={!vehicles.data?.length}>
            {(vehicles.data ?? []).map((v) => <option key={v.id} value={v.id}>{v.name} · tras: {v.n_routes}</option>)}
          </select></label>
        <label className="field">Dodaj jako
          <select value={target} onChange={(e) => setTarget(e.target.value === "new" ? "new" : Number(e.target.value))} disabled={vid === null}>
            <option value="new">Nowa trasa</option>
            {(drafts.data ?? []).map((r) => <option key={r.route_id} value={r.route_id}>Nowy wariant w trasie {r.code} ({r.variants.length} {plural(r.variants.length, "wariant", "warianty", "wariantów")})</option>)}
          </select></label>
        {origin && (
          <label className="sim-check" title="Bez tego trasa startuje z końca poprzedniej trasy auta (a bez niej z bazy auta)">
            <input type="checkbox" checked={keepStart} onChange={(e) => setKeepStart(e.target.checked)} />
            Przenieś punkt początkowy z Symulatora: <b>{originText}</b>{startAt ? <> · wyjazd {startAt.replace("T", " ")}</> : <> · wyjazd automatyczny</>}
          </label>
        )}
        {vehicles.data && !vehicles.data.length && <div className="alert warn">Brak aut w tym zakresie - dodaj je w Kalkulatorze (przycisk „Pojazdy”).</div>}
        {error && <div className="alert warn">{error}</div>}
        <footer><button className="btn" onClick={onClose}>Anuluj</button>
          <button className="btn primary" disabled={busy || vid === null} onClick={send}>{busy ? "Wysyłanie…" : "Wyślij"}</button></footer>
      </div>
    </div>
  );
}
