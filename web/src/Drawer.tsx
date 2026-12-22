import { UnlocatedForm } from "./UnlocatedForm";
import { useEffect, useState } from "react";
import { GitCompare, X } from "lucide-react";
import { OrdersPanel } from "./OrdersPanel";
import { PaidEditor } from "./PaidEditor";
import { StopsPanel, type StopActions } from "./StopsPanel";
import { fmtDec1, fmtInt, fmtMoney } from "./format";
import { STATUS_NAMES, type Config, type PaidSection, type RouteSheet, type Scope } from "./types";
import { CHECKS } from "./checks";

export interface DrawerActions extends StopActions {
  onSavePaid: (sections: PaidSection[]) => void;
  onSaveSettings: (b: { label: string; note: string; start_at: string | null }) => void;
  onOrderData: (orderId: string, fields: Record<string, unknown>) => void;
  onClear: () => void;
  onCopy: (toScope: Scope) => void;
  onLocated: () => Promise<unknown>;          // wpisano współrzędne nieznanego kodu: policz trasę od nowa
}

const eur = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${fmtMoney(v)} €`);
type Tab = "summary" | "stops" | "orders" | "settings";
const TABS: [Tab, string][] = [["summary", "Podsumowanie"], ["stops", "Przebieg trasy"], ["orders", "Dane zleceń"], ["settings", "Ustawienia"]];

export function RouteDrawer({ route, config, fmt, scope, canPersonal, actions, onClose, onCompare, onEditRoute }: {
  route: RouteSheet; config: Config; fmt: string; scope: Scope; canPersonal: boolean; actions: DrawerActions; onClose: () => void; onCompare: () => void; onEditRoute: () => void;
}) {
  const [tab, setTab] = useState<Tab>("summary");
  const [label, setLabel] = useState(route.label);
  const [note, setNote] = useState(route.note);
  useEffect(() => { setLabel(route.label); setNote(route.note); }, [route.variant_id, route.version]);
  const c = route.cost, s = route.schedule, info = route.route_info;
  const margin = c?.profit ?? null;
  const other: Scope = scope === "group" ? "personal" : "group";
  const frozen = route.status === "done";                                  // zakończona trasa: liczby i dane zamrożone (zmieniają się tylko płatności - w tabeli)
  const dateOnly = (iso: string | null | undefined) => (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
  const FrozenNote = () => <div className="alert info">Trasa jest zakończona: liczby, przebieg i dane zleceń są zamrożone (zapisane w archiwum). Płatności i dyspozytora zmienisz w tabeli tras;
    aby zmienić resztę, wznów trasę („Więcej” → „Wznów trasę”).</div>;
  return (
    <div className="drawer-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <aside className="drawer">
        <header>
          <div>
            <div className="small muted">Trasa</div>
            <h2>{route.code}</h2>
            <div className="small muted"><span className={`status-pill st-${route.status}`}>{STATUS_NAMES[route.status]}</span>{" "}
              Wariant „{route.label}” · wersja {route.version} · zmiana: {route.updated_by || "—"}, {route.updated_at.replace("T", " ").slice(0, 16)}
              {frozen && route.finished_at ? ` · zakończona ${dateOnly(route.finished_at)}${route.finished_by ? ` (${route.finished_by})` : ""}` : ""}
              {route.status === "active" && route.started_at ? ` · w trakcie od ${dateOnly(route.started_at)}` : ""}</div>
          </div>
          <div className="row-actions" style={{ alignItems: "center" }}>
            {route.status === "draft" && route.variants.length > 1 && <button className="btn-sm" onClick={onCompare} title="Zalety i wady wariantów tej trasy: tabela i wykresy"><GitCompare size={13} /> Porównanie wariantów</button>}
            <button className="icon-btn" onClick={onClose}><X size={18} /></button>
          </div>
        </header>
        <div className="drawer-tabs">
          {TABS.map(([k, l]) => <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>)}
        </div>

        {tab === "summary" && (
          <>
            {route.problems.map((p, i) => <div key={i} className="alert warn">{p}</div>)}
            {route.over_std && <div className="alert warn check-alert">⚠ <b>{CHECKS.over_std.name}:</b> na naczepie maks. {route.over_std}. {CHECKS.over_std.advice}</div>}
            {!frozen && !!route.unlocated?.length && <UnlocatedForm codes={route.unlocated} onSaved={actions.onLocated} />}
            {!route.evaluated && <div className="alert info">Trasy nie da się jeszcze policzyć (za mało punktów albo brak współrzędnych) - w tabeli są tylko dane ze zleceń.</div>}
            {c && (
              <div className="kpis">
                <div className="kpi"><span>Marża łącznie</span><b className={margin !== null && margin >= 0 ? "pos" : "neg"}>{eur(margin)}</b></div>
                <div className="kpi"><span>Przychód</span><b>{eur(c.revenue)}</b></div>
                <div className="kpi"><span>Koszty</span><b>{eur(c.total)}</b><em>paliwo {fmtInt(c.fuel ?? 0)} · myto {fmtInt(c.tolls ?? 0)} · praca {fmtInt(c.labor ?? 0)}{c.fees ? ` · przeprawy ${fmtInt(c.fees)}` : ""}</em></div>
                <div className="kpi"><span>Km pełne / puste</span><b>{fmtInt(c.loaded_km ?? 0)} / {fmtInt(c.empty_km ?? 0)}</b><em>razem {fmtInt((c.loaded_km ?? 0) + (c.empty_km ?? 0))} km</em></div>
                <div className="kpi"><span>Naczepa</span>
                  <b className={(c.peak_ldm ?? 0) <= route.limits.max_ldm && (c.peak_weight_t ?? 0) <= route.limits.max_weight_t ? "pos" : "neg"}>
                    {fmtDec1(c.peak_ldm ?? 0)} / {route.limits.max_ldm} LDM</b>
                  <em>{fmtDec1(c.peak_weight_t ?? 0)} / {route.limits.max_weight_t} t</em></div>
                {s && <div className="kpi"><span>Terminy</span><b className={s.feasible ? "pos" : "neg"}>{s.feasible ? "w oknach" : `+${s.max_late_h.toFixed(1)} h`}</b>
                  <em>{(s.total_h / 24).toFixed(1)} dnia · czekanie {s.wait_h.toFixed(0)} h</em></div>}
              </div>
            )}
            {c && (c.shared_day_credit ?? 0) > 0 && (
              <p className="small shared-day" role="note">Wspólna dniówka kierowcy: poprzednia trasa tego auta kończy się dnia, w którym ta się zaczyna, więc dniówka jest naliczona raz -
                praca kierowcy tej trasy jest pomniejszona o {eur(c.shared_day_credit)}{route.driver ? ` (kierowca: ${route.driver})` : ""}.</p>
            )}
            {c && c.orders_total != null && route.children.length > 0 && (
              <p className="small muted">Koszty zleceń w tabeli to udział kosztów trasy wg km zlecenia (tak samo liczona jest marża zlecenia): razem {eur(c.orders_total)} z {eur(c.total)}
                {(c.total ?? 0) - c.orders_total >= 1 ? ` - reszta (${eur((c.total ?? 0) - c.orders_total)}) to puste km i dojazd, widoczne w wierszu trasy.` : "."}</p>
            )}
            {info && (
              <p className="small">
                {info.real ? `Trasa po drogach dla ciężarówek (${info.provider}): ${fmtInt(info.km)} km, ${info.hours.toFixed(1)} h jazdy.`
                  : `Brak routingu po drogach (${info.error || "serwer niedostępny"}) - trasa orientacyjna (linia prosta).`}
                {info.real && info.straight_legs.length > 0 && ` Odcinki ${info.straight_legs.map((i) => i + 1).join(", ")} liczone linią prostą (serwer tras nie wyznaczył drogi${info.error ? `: ${info.error}` : ""}).`}
              </p>
            )}
            {!!route.by_country?.length && (
              <>
                <h3>Koszty wg kraju</h3>
                <table className="mini country-costs">
                  <thead><tr><th>Kraj</th><th className="r">Km</th><th className="r">Myto (€)</th><th className="r">Paliwo (€)</th></tr></thead>
                  <tbody>{route.by_country.map((r) => (
                    <tr key={r.cc}><td>{r.cc === "??" ? "poza mapą" : r.cc}{route.assumptions?.countries?.some((x) => x.cc === r.cc && (x.toll !== null || x.fuel !== null)) && <span className="small muted" title="Kraj ma własną stawkę w ustawieniach"> ●</span>}</td>
                      <td className="r">{fmtInt(r.km)}</td><td className="r">{fmtMoney(r.toll)}</td><td className="r">{fmtMoney(r.fuel)}</td></tr>))}</tbody>
                </table>
                <p className="small muted">Stawki krajów zmienisz w „Koszty…” (● = własna stawka kraju, bez znaku - stawka ogólna). Kilometry w krajach wynikają z przebiegu trasy po drogach.</p>
              </>
            )}
            {route.start && <p className="small muted">Start trasy: {route.start.source === "own" ? "własny punkt" : route.start.source === "prev" ? "koniec poprzedniej trasy auta" : "baza auta"} ({route.start.place || "—"}). Zmienisz go w zakładce „Przebieg trasy”.</p>}
            {route.assumptions && c && (
              <p className="small muted">Koszty liczone ze stawek: paliwo {route.assumptions.fuel_eur_l.toLocaleString("pl-PL")} €/l · spalanie {route.assumptions.cons_l_100km.toLocaleString("pl-PL")} l/100 km · myto {route.assumptions.toll_eur_km.toLocaleString("pl-PL")} €/km
                · dzień pracy {route.assumptions.day_cost_eur.toLocaleString("pl-PL")} € · {route.assumptions.speed_kmh.toLocaleString("pl-PL")} km/h · postój {route.assumptions.handling_h.toLocaleString("pl-PL")} h na punkt
                · prom/tunel {route.assumptions.channel_eur.toLocaleString("pl-PL")} / {route.assumptions.tunnel_eur.toLocaleString("pl-PL")} € · okna czasowe {route.assumptions.windows ? "włączone" : "wyłączone"}.
                Stawki zmienisz przyciskiem „Koszty…” u góry strony (są wspólne z Symulatorem) - wszystkie trasy przeliczą się same.</p>
            )}
            {!!info?.notes?.length && <div className="alert info">Trasę wyznaczono po uproszczeniu zapytania do serwera tras ({info.notes.join("; ")}).</div>}
            {s && s.late.length > 0 && <div className="alert warn">Plan nie mieści się w oknach czasowych: {s.late.map((l) => `${l.order_id} ${l.kind === "L" ? "załadunek" : "rozładunek"} (+${l.late_h.toFixed(1)} h)`).join("; ")}.</div>}
            {route.crossings.length > 0 && <p className="small">Wykryte na trasie: {route.crossings.map((x) => x.name).join("; ")}.</p>}
            <h3>Płatne odcinki trasy (prom / pociąg / tunel / inne)</h3>
            {frozen ? (
              route.paid_sections.length
                ? <ul className="small">{route.paid_sections.map((x, i) => <li key={i}>{x.kind}: {x.name || "—"} · {eur(x.cost_eur)}</li>)}</ul>
                : <p className="small muted">Brak płatnych odcinków.</p>
            ) : (
              <>
                <p className="small muted">Koszt zwiększa kolumnę Prom/tunel i koszty trasy. Przeprawy wykryte automatycznie są wliczone osobno.</p>
                <PaidEditor sections={route.paid_sections} kinds={config.paid_kinds} onSave={actions.onSavePaid} />
              </>
            )}
          </>
        )}

        {tab === "stops" && frozen && <FrozenNote />}
        {tab === "stops" && !frozen && (
          <>
            <div className="edit-roads">
              <div><b>Drogi, którymi jedziemy</b><div className="small muted">Przeciągnij fragment trasy na mapie na inną drogę - trasa i koszty przeliczą się od razu.</div></div>
              <button className="btn-sm primary" disabled={!route.evaluated} onClick={onEditRoute}>Edytuj drogi na mapie</button>
            </div>
            <StopsPanel route={route} fmt={fmt} actions={actions} />
          </>
        )}
        {tab === "orders" && frozen && <FrozenNote />}
        {tab === "orders" && !frozen && <OrdersPanel route={route} onSave={actions.onOrderData} />}

        {tab === "settings" && (
          <>
            {frozen ? <FrozenNote /> : (
              <>
                <label className="field">Nazwa wariantu<input value={label} maxLength={60} onChange={(e) => setLabel(e.target.value)} /></label>
                <p className="small muted">Punkt startowy i datę wyjazdu ustawisz w zakładce „Przebieg trasy”.</p>
                <label className="field">Notatka<textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} /></label>
                <div className="row-actions"><button className="btn-sm primary" onClick={() => actions.onSaveSettings({ label, note, start_at: route.start_at })}>Zapisz ustawienia</button></div>
              </>
            )}

            <h3>Kopiowanie</h3>
            <p className="small muted">Kopia tego wariantu jako nowa trasa tego samego auta w {other === "group" ? "pracy grupowej (widocznej dla wszystkich)" : "pracy osobistej (widocznej tylko dla Ciebie)"}.</p>
            <div className="row-actions" style={{ justifyContent: "flex-start" }}>
              <button className="btn-sm" disabled={other === "personal" && !canPersonal} onClick={() => actions.onCopy(other)}
                      title={other === "personal" && !canPersonal ? "Najpierw wpisz swoje imię w pasku u góry - praca osobista jest przypisana do Ciebie." : undefined}>
                Kopiuj do {other === "group" ? "pracy grupowej" : "pracy osobistej"}</button>
              {other === "personal" && !canPersonal && <span className="small muted">Wpisz swoje imię w pasku u góry, aby korzystać z pracy osobistej.</span>}
            </div>

            {!frozen && (
              <>
                <h3>Wyczyść wariant</h3>
                <p className="small muted">Usuwa wszystkie zlecenia i punkty tego wariantu (trasa i inne warianty zostają).</p>
                <div className="row-actions" style={{ justifyContent: "flex-start" }}>
                  <button className="btn-sm danger" onClick={() => confirm(`Usunąć wszystkie zlecenia i punkty wariantu „${route.label}”?`) && actions.onClear()}>Wyczyść wariant</button>
                </div>
              </>
            )}
          </>
        )}
      </aside>
    </div>
  );
}
