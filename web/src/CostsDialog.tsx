import { useEffect } from "react";
import { useIsFetching, useQueryClient } from "@tanstack/react-query";
import { SlidersHorizontal, X } from "lucide-react";
import { Field } from "./sim/SettingsPanel";
import { useSimSettings } from "./sim/useSimSettings";
import type { SettingValue, SimField } from "./sim/types";

const COST_KEYS = ["s_fuel", "s_cons", "s_toll", "s_countries", "s_day", "s_chan", "s_tun"];
const TIME_KEYS = ["s_speed", "s_hand", "s_wph", "s_wrest", "s_win", "s_open", "s_close", "s_tol", "s_drest", "s_idle"];
const AFFECTED = ["fleet", "vehicles", "map", "compare", "stops", "suggest"];                 // widoki zależne od kosztów i czasu

/**
 * „Koszty…”: te same ustawienia kosztów i czasu, co w Symulatorze, bez przełączania modułu. Zapisują się same (po krótkiej przerwie w pisaniu),
 * a po zapisie wszystkie trasy, mapa, porównania i podpowiedzi przeliczają się od nowa.
 */
export function CostsDialog({ fmt, onClose }: { fmt: string; onClose: () => void }) {
  const qc = useQueryClient();
  const sim = useSimSettings(fmt, true);
  const refreshing = useIsFetching({ predicate: (q) => AFFECTED.includes(q.queryKey[0] as string) }) > 0;
  useEffect(() => {
    if (sim.rev > 0) qc.invalidateQueries({ predicate: (q) => AFFECTED.includes(q.queryKey[0] as string) });
  }, [sim.rev, qc]);
  const settings = sim.settings;
  const fields = new Map<string, SimField>((settings?.groups ?? []).flatMap((g) => g.fields.map((f) => [f.key, f] as [string, SimField])));
  const values = (settings?.values ?? {}) as Record<string, SettingValue>;
  const render = (keys: string[]) => keys.map((k) => fields.get(k)).filter((f): f is SimField => !!f)
    .map((f) => <Field key={f.key} f={f} values={values} onChange={(key, v) => sim.change({ [key]: v })} />);
  const status = sim.error ? <span className="neg">{sim.error}</span> : sim.saving ? "Zapisywanie…" : refreshing ? "Przeliczanie tras…" : sim.rev > 0 ? "Zapisano - trasy przeliczone" : "Zapisują się same";
  return (
    <div className="modal-shade" onClick={onClose}>
      <div className="modal costs-dialog" role="dialog" aria-modal="true" aria-label="Koszty i czas" onClick={(e) => e.stopPropagation()}>
        <header><h2><SlidersHorizontal size={18} /> Koszty i czas</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij"><X size={18} /></button></header>
        <p className="small muted" role="status">{status}</p>
        {!settings ? <div className="empty">Wczytywanie ustawień…</div> : (
          <>
            <section className="sim-group open"><div className="sim-group-body">
              <h3>Koszty <span className="badge shared" title="Wspólne dla wszystkich kont i formatów">wspólne</span></h3>
              <p className="small muted note">Jedne dla całej firmy: zmiana działa u wszystkich kont, w Kalkulatorze i w Symulatorze.</p>
              {render(COST_KEYS)}
            </div></section>
            <section className="sim-group open"><div className="sim-group-body">
              <h3>Czas pracy i terminy</h3>
              <p className="small muted note">Osobiste ustawienia formatu „{settings.format}”.</p>
              {render(TIME_KEYS)}
            </div></section>
          </>
        )}
        <footer><button className="btn primary" onClick={onClose}>Gotowe</button></footer>
      </div>
    </div>
  );
}
