import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { fmtMoney, plural } from "./format";
import type { DashboardData, DuePayment, Scope } from "./types";

const day = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "—");
const eur = (v: number) => `${fmtMoney(v)} €`;

/**
 * Ekran startowy Kalkulatora: co teraz jedzie, kto nam zalega (albo zaraz powinien zapłacić) i które auta są wolne. Dane z zapisanych planów (bez liczenia tras),
 * więc otwiera się od razu; kliknięcie wiersza otwiera trasę.
 */
export function Dashboard({ scope, onOpen, onVehicle, startHere, onStartHere }: {
  scope: Scope; onOpen: (vehicleId: number, routeId: number) => void; onVehicle: (vehicleId: number) => void; startHere: boolean; onStartHere: (v: boolean) => void;
}) {
  const q = useQuery({ queryKey: ["dashboard", scope], queryFn: () => api.dashboard(scope), refetchInterval: 30000 });
  const d: DashboardData | undefined = q.data;
  if (q.isError && !d) return <div className="card"><div className="empty">Nie udało się wczytać pulpitu: {(q.error as Error).message}</div></div>;
  if (!d) return <div className="card"><div className="empty">Wczytywanie…</div></div>;
  const p = d.payments;
  const free = d.vehicles.filter((v) => !v.busy);
  const dues = (rows: DuePayment[], late: boolean) => (
    <table className="mini dash-tbl" aria-label={late ? "Po terminie płatności" : "Płatności wkrótce"}>
      <thead><tr><th>Zleceniodawca</th><th>Zlecenie</th><th>Termin</th><th className="r">Kwota</th></tr></thead>
      <tbody>{rows.map((x) => (
        <tr key={`${x.route_id}-${x.order_id}`} tabIndex={0} onClick={() => onOpen(x.vehicle_id, x.route_id)} onKeyDown={(e) => { if (e.key === "Enter") onOpen(x.vehicle_id, x.route_id); }}>
          <td>{x.client || <span className="muted">bez nazwy</span>}</td>
          <td className="nowrap">{x.order_id}<div className="small muted">{x.code} · {x.vehicle}</div></td>
          <td className="nowrap">{day(x.due)}{x.days != null && <div className={`small ${late ? "neg" : "muted"}`}>{late ? `${x.days} ${plural(x.days, "dzień", "dni", "dni")} po terminie` : x.days === 0 ? "dziś" : `za ${-x.days} ${plural(-x.days, "dzień", "dni", "dni")}`}</div>}</td>
          <td className="r nowrap">{eur(x.amount)}</td>
        </tr>))}</tbody>
    </table>
  );
  return (
    <div className="dash" data-testid="dashboard">
      <div className="dash-kpis">
        <div className="mk"><span className="mk-l">W drodze</span><b className="mk-v">{d.active.length}</b><span className="mk-s">robocze: {d.drafts}</span></div>
        <div className={`mk ${p.overdue.length ? "bad" : ""}`}><span className="mk-l">Po terminie płatności</span><b className="mk-v">{eur(p.overdue_total)}</b><span className="mk-s">{p.overdue.length} {plural(p.overdue.length, "zlecenie", "zlecenia", "zleceń")}</span></div>
        <div className="mk"><span className="mk-l">Płatne w 7 dni</span><b className="mk-v">{eur(p.soon_total)}</b><span className="mk-s">nieopłacone razem: {eur(p.open_total)}</span></div>
        <div className="mk"><span className="mk-l">Wolne auta</span><b className="mk-v">{free.length} z {d.vehicles.length}</b><span className="mk-s">bez trasy w drodze</span></div>
      </div>

      <section className="card dash-card">
        <h3>Trasy w drodze</h3>
        {d.active.length === 0 ? <p className="muted">Żadne auto nie jest teraz w trasie. Trasę rozpoczynasz przyciskiem ▶ na liście.</p> : (
          <table className="mini dash-tbl" aria-label="Trasy w drodze">
            <thead><tr><th>Trasa</th><th>Auto / kierowca</th><th>Skąd → dokąd</th><th>Terminy</th><th className="r">Zlecenia</th><th className="r">Fracht</th></tr></thead>
            <tbody>{d.active.map((r) => (
              <tr key={r.route_id} tabIndex={0} onClick={() => onOpen(r.vehicle_id, r.route_id)} onKeyDown={(e) => { if (e.key === "Enter") onOpen(r.vehicle_id, r.route_id); }}>
                <td className="nowrap"><b>{r.code}</b></td>
                <td>{r.vehicle}<div className="small muted">{r.driver || "kierowca nie wybrany"}</div></td>
                <td>{r.from} → {r.to}</td>
                <td className="nowrap">{day(r.start)} – {day(r.end)}{r.late && <div className="small neg">po planowanym końcu</div>}</td>
                <td className="r">{r.n_orders}</td><td className="r nowrap">{eur(r.revenue)}</td>
              </tr>))}</tbody>
          </table>
        )}
      </section>

      <div className="dash-cols">
        <section className="card dash-card">
          <h3>Po terminie płatności</h3>
          {p.overdue.length ? dues(p.overdue, true) : <p className="muted">Nic nie zalega.</p>}
          {p.soon.length > 0 && <><h3>Do zapłaty w najbliższych 7 dniach</h3>{dues(p.soon, false)}</>}
          {p.no_term > 0 && <p className="small muted">{p.no_term} {plural(p.no_term, "nieopłacone zlecenie nie ma", "nieopłacone zlecenia nie mają", "nieopłaconych zleceń nie ma")} terminu płatności albo daty rozładunku - nie da się ich pilnować.</p>}
        </section>
        <section className="card dash-card">
          <h3>Auta</h3>
          <ul className="dash-cars" aria-label="Auta">
            {d.vehicles.map((v) => (
              <li key={v.id}>
                <button className="dash-car" onClick={() => onVehicle(v.id)}>
                  <span className={`badge ${v.busy ? "busy" : "free"}`}>{v.busy ? "w trasie" : "wolne"}</span>
                  <b>{v.name}</b>
                  <span className="small muted">
                    {v.last_place ? `ostatni rozładunek: ${v.last_place} (${day(v.last_date)})` : v.base ? `baza: ${v.base}` : "brak tras"}
                    {v.next_code ? ` · następna: ${v.next_code} od ${day(v.next_start)}` : ""}
                  </span>
                </button>
              </li>))}
          </ul>
        </section>
      </div>

      <label className="small dash-start"><input type="checkbox" checked={startHere} onChange={(e) => onStartHere(e.target.checked)} /> Pokazuj pulpit po otwarciu Kalkulatora</label>
    </div>
  );
}
