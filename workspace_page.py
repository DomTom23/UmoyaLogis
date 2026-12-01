"""Symulator Tras LTL - strona „Workspace”: auta, trasy, warianty i tabela tras. Osobna od Kalkulatora (patrz app.py).

Nie uruchamia wyszukiwania doładunków. Koszty i silnik tras bierze z wybranego formatu ustawień (zapisywanego
przez Kalkulator na bieżąco); zlecenia do dodawania - z ostatniego wyszukiwania w Kalkulatorze (jeśli było)."""
from __future__ import annotations

import time

import streamlit as st

from ltl import resources, runtime
from ltl.keepstate import remember
from ltl.route_edit import route_for_variant
from ltl.routing import RouteResult
from ltl.schedule import ScheduleParams
from ltl.settings import DEFAULT_FORMAT
from ltl.ui import hero, workspace_url
from ltl.workspace_ui import WsContext, render_vehicles_tab, render_workspace_tab

store = resources.store()

st.link_button("🧰 Nowy Workspace (React) →", workspace_url(), help="Nowa wersja tej strony - lista tras jak w arkuszu, na porcie 8502.")
hero("🧰 Workspace", "Auta, trasy i warianty z tabelą kosztów i marży - osobno od Kalkulatora, w którym szukasz doładunków.")

# ---------------------------------------------------------------- ustawienia kosztów (z formatu)
formats = [DEFAULT_FORMAT] + [n for n in store.list_formats() if n != DEFAULT_FORMAT]
if st.session_state.get("ws_fmt") not in formats:
    want = st.session_state.get("fmt_active") or st.query_params.get("f", DEFAULT_FORMAT)
    st.session_state["ws_fmt"] = want if want in formats else DEFAULT_FORMAT
vals = runtime.format_values(store.get_format(st.session_state["ws_fmt"]))
cost = runtime.cost_params(vals)
rcfg = runtime.route_config(vals, st.session_state.get("route_url_cur"))
with st.expander(f"⚙️ Koszty i trasy liczone wg formatu „{st.session_state['ws_fmt']}” — paliwo {cost.fuel_price_eur:g} EUR/l, "
                 f"{cost.fuel_l_per_100km:g} l/100 km, dzień pracy {cost.day_cost_eur:g} EUR"):
    st.selectbox("Format ustawień", formats, key="ws_fmt",
                 help="Wartości kosztów (paliwo, spalanie, myto, dzień pracy, prędkość, okna czasowe, parametry zestawu i "
                      "silnik tras) są takie same jak w Kalkulatorze dla tego formatu. Zmienisz je w panelu „Ustawienia” "
                      "w Kalkulatorze - zapisują się tam od razu.")
    st.caption(f"Myto {cost.toll_eur_per_km:g} EUR/km · prędkość {cost.avg_speed_kmh:g} km/h · okna czasowe: "
               f"{'tak' if vals['s_win'] else 'nie'} · silnik tras: {rcfg.provider}"
               + (f" ({rcfg.valhalla_url})" if rcfg.provider == "valhalla" else "") + ". Zmiany ustawień wprowadzisz w Kalkulatorze.")


# ---------------------------------------------------------------- obliczenia dla Workspace
def _geocode(country: str, postal: str) -> tuple:
    g = resources.geocoder(vals["opt_online"])
    g.prefetch([(country, postal)])
    lat, lon, _src = g.locate(country, postal)
    g.save()
    return float(lat), float(lon)


def _place(country: str, postal: str) -> str:
    """Nazwa miejscowości odczytana z kodu pocztowego (kolumny Skąd/Dokąd w tabeli tras)."""
    g = resources.geocoder(vals["opt_online"])
    name = g.place_name(country, postal)
    g.save()
    return name


def _sched(start_at) -> ScheduleParams:
    return runtime.schedule_params(vals, cost, start_at)


_ROUTES = resources.route_store()


def _route(v, vias) -> RouteResult:
    """Trasa planu: klucz pamięci podręcznej zawiera współrzędne wszystkich punktów (dane zleceń są edytowalne)."""
    sig = ("ws", tuple((x.kind, round(x.lat, 5), round(x.lon, 5)) for x in v.stops),
           tuple((x.leg, round(x.lat, 5), round(x.lon, 5)) for x in vias),
           rcfg.provider, rcfg.truck, rcfg.valhalla_url, rcfg.ors_key, rcfg.opts)
    hit = _ROUTES.get(sig)
    if hit and (hit[1].has_real or time.time() - hit[0] < 120):
        return hit[1]
    res = route_for_variant(v, vias, rcfg.truck, rcfg.provider, rcfg.ors_key, rcfg.valhalla_url, rcfg.speed_kmh, rcfg.opts)
    _ROUTES[sig] = (time.time(), res)
    return res


pool, est = st.session_state.get("ws_pool", (None, ()))
ctx = WsContext(store=store, geocode=_geocode, cost=cost, make_sched=_sched, get_route=_route, place=_place,
                pool=pool, est_ids=frozenset(est))

tab_routes, tab_vehicles = st.tabs(["🧰 Trasy i warianty", "🚛 Pojazdy"], key="ws_tabs")
with tab_routes:
    render_workspace_tab(ctx)
with tab_vehicles:
    render_vehicles_tab(ctx)

remember(st.session_state, "Workspace")
