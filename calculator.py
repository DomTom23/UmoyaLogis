"""Symulator Tras LTL - strona „Symulator” (wyszukiwanie doładunków). Uruchamia ją app.py (streamlit run app.py)."""
from __future__ import annotations

import dataclasses
import hashlib
import html
import json
import os
import time
import uuid
from datetime import date, datetime, time as dtime
from collections import Counter

import pandas as pd
import streamlit as st

from ltl.costs import CostParams, profit, weekly_rest_days
from ltl.duplicates import DupParams
from ltl.pipeline import analyze_orders, classify_orders, geo_duplicates
from ltl.eligibility import ALL_BODIES, DEFAULT_BODIES, FTL_MIN_LDM, FleetProfile, check_eligibility, is_ftl
from ltl.geo import ROAD_FACTOR, Geocoder
from ltl.cargo import MIN_T_PER_LDM, CargoRules, heavy_text
from ltl.ingest import UnreadableFile, append_orders, clean_edited, parse_sources_report, read_source
from ltl.mapview import ghost_routes, route_map
from ltl.optimizer import OptimizerParams, Stop, TimeCtx, find_best_combinations
from ltl.ownpoints import OWNED_ORDER_COLS, POINT_COLS, build_extra_points, build_owned_orders, editor_frame as _editor_frame, editor_records as _editor_records
from ltl.variant_edit import build_variant
from ltl.ordertable import code_match, filter_orders, merge_edits, parse_codes
from ltl.runtime import short_rule as _short_rule
from ltl.runtime import work_rules as _work_rules
from ltl.pricing import DEFAULT_RULES, RULE_COLUMNS, DIRECTION_LABELS, ShortRule, apply_price_rules, frame_to_rules, rules_to_frame, split_reasons
from ltl.ranking import Ranked, rank_by_real_routes, ranked_to_frame, variant_key
from ltl.schedule import ScheduleParams, from_h, order_windows
from ltl.route_edit import apply_edit, evaluate_route, route_for_variant
from ltl.routing import VALHALLA_URL, LRUCache, RouteOptions, RouteResult, TruckProfile
from ltl.sample import SAMPLE_TEXT
from ltl.settings import (COUNTRY_KEY, DEFAULT_FORMAT, DUP_LEVELS, DUP_PRESETS, FORMAT_KEYS, GLOBAL_KEYS, NCHECK_OPTIONS, PROVIDERS, RULES_KEY,
                          global_snapshot, load_global, sanitize, snapshot)
from ltl.ui import STAGES, STAGE_KEY, account_bar, cards, empty_state, go_to, hero, kpis, next_button, step, workspace_url
from ltl.variant_detail import order_table, route_chain_html, stop_table
from ltl.resources import geocoder as _geocoder, route_store as _route_store, store as _store
from ltl.storage import OUTCOMES, InvalidName, NameExists
from ltl.send_ui import send_variant_ui



def _safe_csv(df: pd.DataFrame) -> bytes:
    """CSV do Excela: tekst zaczynający się od = + - @ dostaje apostrof (inaczej Excel wykonałby go jak formułę - dane z ofert są niezaufane)."""
    safe = df.copy()
    for c in safe.columns:
        if safe[c].dtype == object:
            safe[c] = [("'" + v) if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r")) else v for v in safe[c]]
    return safe.to_csv(index=False, sep=";").encode("utf-8-sig")


def plural(n: int) -> str:
    return "zlecenie" if n == 1 else "zlecenia" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "zleceń"


def eur(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ") + " EUR"


# ------------------------------------------------------------ zasoby / cache
@st.cache_data(show_spinner="Rozpoznawanie zleceń…", max_entries=8)
def _parse(named: tuple, drop_no_price: bool, pln_per_eur: float, gbp_eur: float, chf_eur: float, cargo: CargoRules = CargoRules()):
    # format każdego źródła wykrywany automatycznie; zwraca (tabela, raport źródeł)
    return parse_sources_report(list(named), drop_without_price=drop_no_price, pln_per_eur=pln_per_eur,
                                gbp_eur=gbp_eur, chf_eur=chf_eur, t_per_ldm=cargo.t_per_ldm or 1.75,
                                max_ldm=cargo.max_ldm, max_weight_t=cargo.max_weight_t)


@st.cache_data(show_spinner="Szukanie najlepszych doładunków…", max_entries=10)
def _search(orders: pd.DataFrame, cost: CostParams, opt: OptimizerParams, origin: Stop | None = None,
            waypoints: tuple = (), forced_ids: tuple = (), time_ctx: TimeCtx | None = None):
    return find_best_combinations(orders, cost, opt, origin, waypoints, forced_ids, time_ctx)


@st.cache_data(show_spinner=False, max_entries=24)
def _history_query(token: tuple, limit: int, **filters) -> pd.DataFrame:
    """Odczyt historii ofert z bazy; ponowny odczyt dopiero po zmianie bazy (token) albo filtrów."""
    return _store().query_history(limit=limit, **filters)


@st.cache_data(show_spinner=False, max_entries=4)
def _history_count(token: tuple) -> int:
    return _store().history_count()


@st.cache_data(show_spinner=False, max_entries=4)
def _history_clients(token: tuple) -> list:
    return _store().history_clients()


@st.cache_data(show_spinner=False, max_entries=6)
def _classify(orders: pd.DataFrame, price_rules, use_est: bool, fleet: FleetProfile, dup_params: DupParams,
              short: ShortRule | None = None, min_offer_eur: float = 0.0) -> pd.DataFrame:
    return classify_orders(orders, price_rules, use_est, fleet, dup_params, short, min_offer_eur)


@st.cache_data(show_spinner=False, max_entries=6)
def _geo_dups(located: pd.DataFrame, prio: pd.Series, dup_params: DupParams) -> dict:
    return geo_duplicates(located, prio, dup_params)


def _num_pl(x: float) -> str:
    """Liczba bez zbędnych zer i z przecinkiem dziesiętnym: 1.5 -> „1,5”."""
    return f"{x:g}".replace(".", ",")


def _styled(frame: pd.DataFrame, fn, **kwargs):
    """Tabela z kolorami (pandas Styler wymaga pakietu jinja2). Bez niego pokazujemy zwykłą tabelę - kolory są dodatkiem, a nie warunkiem działania strony."""
    try:
        return frame.style.apply(fn, axis=None, **kwargs)
    except (AttributeError, ImportError):
        return frame


def _profit_styles(df: pd.DataFrame) -> pd.DataFrame:
    """Ranking wariantów: kolumna zysku ma własny kolor (niebieskawe tło dla zera), **dodatni zysk jest zielony**, ujemny czerwony (zysk, zysk bez szacunków i zysk na dzień osobno)."""
    css = pd.DataFrame("", index=df.index, columns=df.columns)

    def cell(x, bg: str) -> str:
        if pd.notna(x) and x < 0:
            return "font-weight: 600; color: #dc2626; background-color: #fdecec;"
        if pd.notna(x) and x > 0:
            return "font-weight: 600; color: #15803d; background-color: #e3f5e7;"
        return f"font-weight: 600; background-color: {bg};"
    for col in ("Zysk (EUR)", "Zysk bez szac. (EUR)"):
        if col in df.columns:
            css[col] = [cell(x, "#e4ebff") for x in df[col]]
    if "Zysk/dzień (EUR)" in df.columns:
        css["Zysk/dzień (EUR)"] = ["color: #dc2626;" if pd.notna(x) and x < 0 else "color: #15803d;" if pd.notna(x) and x > 0 else "" for x in df["Zysk/dzień (EUR)"]]
    return css


def _heavy_styles(df: pd.DataFrame, heavy_ids: set, swapped_ids: frozenset = frozenset(), date_ids: frozenset = frozenset()) -> pd.DataFrame:
    """Tabela zleceń wariantu na jasnoczerwonym tle (oferta nie jest wykluczana): waga, LDM i t/LDM ciężkich ofert (więcej ton na 1 LDM niż norma z ustawień)
    albo ofert z zamienioną wagą i LDM (``swapped_ids``) oraz numer zlecenia z datą rozładunku przed załadunkiem (``date_ids``)."""
    css = pd.DataFrame("", index=df.index, columns=df.columns)
    for col in ("LDM", "Waga (t)", "t/LDM"):
        if col in df.columns:
            css[col] = ["background-color: #fdecec;" if z in heavy_ids or z in swapped_ids else "" for z in df["Zlecenie"]]
    if "Zlecenie" in df.columns:
        css["Zlecenie"] = ["background-color: #fdecec;" if z in date_ids else "" for z in df["Zlecenie"]]
    return css


_variant_key = variant_key
ROUTE_STORE = _route_store()   # pobrane w głównym wątku - używane też z wątków rankingu


def get_route(v, vias) -> RouteResult:
    """Trasa po drogach; udane wyniki pamiętane, niepowodzenia tylko przez 2 minuty (potem ponowna próba)."""
    sig = (_variant_key(v), tuple((x.leg, round(x.lat, 5), round(x.lon, 5)) for x in vias),
           provider, truck, valhalla_url, ors_key, route_opts)
    hit = ROUTE_STORE.get(sig)
    if hit and (hit[1].has_real or time.time() - hit[0] < 120):
        return hit[1]
    res = route_for_variant(v, vias, truck, provider, ors_key, valhalla_url, speed, route_opts)
    ROUTE_STORE[sig] = (time.time(), res)
    return res


# ------------------------------------------------- formaty ustawień (np. „Andrzej”, „Ania”) i ustawienia wspólne
def _rules_initial_frame() -> pd.DataFrame:
    recs = st.session_state.get("s_rules_init")
    cols = list(rules_to_frame(DEFAULT_RULES).columns)
    return pd.DataFrame(recs, columns=cols) if recs else rules_to_frame(DEFAULT_RULES)


def _sig(data: dict) -> str:
    return json.dumps(data, sort_keys=True, default=str)


def _apply_format(name: str) -> None:
    """Wczytuje ustawienia formatu do kontrolek (musi działać przed ich narysowaniem: na starcie sesji albo w callbacku)."""
    data = sanitize(_store().get_format(name), DEFAULT_BODIES, ALL_BODIES)
    for k in FORMAT_KEYS:
        st.session_state[k] = data[k]
    st.session_state["fmt_snapshot"] = None                                         # punkt odniesienia dla autozapisu


def _country_rates() -> tuple[dict, dict]:
    """Stawki myta i paliwa wg kraju z ustawień wspólnych (tabelę edytuje się w React: Symulator / Kalkulator)."""
    from ltl.runtime import country_rates
    return country_rates(st.session_state.get("s_countries_cur"))


def _apply_global() -> None:
    """Wczytuje ustawienia wspólne (koszty, kursy walut, reguły cen) - te same dla wszystkich kont i formatów."""
    data = load_global(_store())
    for k in GLOBAL_KEYS:
        st.session_state[k] = data[k]
    st.session_state["s_rules_init"] = data.get(RULES_KEY)
    st.session_state["s_rules_cur"] = data.get(RULES_KEY)
    st.session_state["s_countries_cur"] = data.get(COUNTRY_KEY)                     # stawki wg kraju (edycja w React) - Streamlit je używa i przepisuje przy autozapisie
    st.session_state["glob_nonce"] = st.session_state.get("glob_nonce", 0) + 1        # edytor reguł pokazuje wczytane dane
    st.session_state["glob_snapshot"] = None
    st.session_state["glob_rev"] = _store().global_settings_rev()


def _on_format_change() -> None:
    _apply_format(st.session_state["fmt_active"])
    st.query_params["f"] = st.session_state["fmt_active"]


def _create_format() -> None:
    name = " ".join(str(st.session_state.get("fmt_new_name", "")).split())
    if not name:
        st.session_state["fmt_msg"] = ("warning", "Podaj nazwę nowego formatu.")
        return
    if name == DEFAULT_FORMAT or name in _store().list_formats():
        st.session_state["fmt_msg"] = ("warning", f"Format „{name}” już istnieje - wybierz go z listy.")
        return
    _store().save_format(name, snapshot(st.session_state))
    st.session_state["fmt_active"] = name
    st.session_state["fmt_snapshot"] = None
    st.session_state["fmt_new_name"] = ""
    st.query_params["f"] = name
    st.session_state["fmt_msg"] = ("success", f"Utworzono format „{name}” z bieżących ustawień.")


def _delete_format() -> None:
    name = st.session_state["fmt_active"]
    if name != DEFAULT_FORMAT:
        _store().delete_format(name)
        st.session_state["fmt_active"] = DEFAULT_FORMAT
        st.query_params["f"] = DEFAULT_FORMAT
        _apply_format(DEFAULT_FORMAT)
        st.session_state["fmt_msg"] = ("success", f"Usunięto format „{name}”.")
    st.session_state["fmt_confirm_delete"] = False


def _autosave_settings() -> None:
    """Każda zmiana ustawienia zapisuje się: ustawienia osobiste w aktywnym formacie, koszty / kursy / reguły cen jako wspólne."""
    cur = snapshot(st.session_state)
    base = st.session_state.get("fmt_snapshot")
    if base is None:
        st.session_state["fmt_snapshot"] = cur
    elif _sig(cur) != _sig(base):
        _store().save_format(st.session_state["fmt_active"], cur)
        st.session_state["fmt_snapshot"] = cur
    gcur = global_snapshot(st.session_state, st.session_state.get("s_rules_cur"))
    gbase = st.session_state.get("glob_snapshot")
    if gbase is None:
        st.session_state["glob_snapshot"] = gcur
    elif _sig(gcur) != _sig(gbase):
        st.session_state["glob_rev"] = _store().save_global_settings(gcur)
        st.session_state["glob_snapshot"] = gcur


_format_names = [DEFAULT_FORMAT] + [n for n in _store().list_formats() if n != DEFAULT_FORMAT]
if "fmt_active" not in st.session_state:                  # nowa sesja: format z adresu strony (?f=...) albo domyślny
    _acct = st.session_state.get("account")
    _want = st.query_params.get("f", _acct["format_name"] if _acct else DEFAULT_FORMAT)    # konto: jego własny format ustawień
    st.session_state["fmt_active"] = _want if _want in _format_names else DEFAULT_FORMAT
    _apply_format(st.session_state["fmt_active"])
elif st.session_state["fmt_active"] not in _format_names:   # format usunięty w innej sesji
    st.session_state["fmt_active"] = DEFAULT_FORMAT
    _apply_format(DEFAULT_FORMAT)
if st.session_state.get("glob_rev") != _store().global_settings_rev() or "glob_rev" not in st.session_state:
    _apply_global()                                          # nowa sesja albo ktoś zmienił koszty / kursy / reguły cen w innej sesji

_acct_now = st.session_state.get("account")
SHOW_TECH = (not _acct_now) or _acct_now.get("role") == "admin"      # sekcja techniczna (silnik tras): tylko administrator / tryb otwarty

# ---------------------------------------------------------------- ustawienia
with st.sidebar:
    st.title("⚙️ Ustawienia")
    st.selectbox("Format ustawień", _format_names, key="fmt_active", on_change=_on_format_change,
                 help="Każdy użytkownik może mieć własny format (np. „Andrzej”, „Ania”): ustawienia poniżej (poza sekcją "
                      "„Koszty i ceny”, wspólną dla wszystkich) zapisują się w nim same przy każdej zmianie i wracają po "
                      "ponownym wejściu. Wybór formatu zapamiętuje adres strony (?f=...) - zapisz stronę w zakładkach przeglądarki.")
    with st.expander("➕ Nowy / usuń format"):
        st.text_input("Nazwa nowego formatu", key="fmt_new_name", placeholder="np. Ania")
        st.button("Utwórz z bieżących ustawień", on_click=_create_format, width="stretch", key="fmt_create")
        if st.session_state["fmt_active"] != DEFAULT_FORMAT:
            st.checkbox("Potwierdzam usunięcie wybranego formatu", key="fmt_confirm_delete")
            st.button("🗑️ Usuń wybrany format", on_click=_delete_format, width="stretch",
                      disabled=not st.session_state.get("fmt_confirm_delete"), key="fmt_delete")
    if "fmt_msg" in st.session_state:
        level, msg = st.session_state.pop("fmt_msg")
        getattr(st, level)(msg)
    st.caption("Zmiany działają od razu i zapisują się same.")

    # 1. koszty i ceny: WSPÓLNE dla wszystkich kont i formatów (dotyczą firmy, nie osoby)
    with st.expander("💶 Koszty i ceny (wspólne dla wszystkich)", expanded=True):
        st.caption("Te ustawienia są jedne dla całej firmy: zmiana działa u wszystkich kont, we wszystkich formatach i w Kalkulatorze.")
        fuel_price = st.number_input("Cena paliwa (EUR/l)", 0.5, 4.0, step=0.01, key="s_fuel")
        consumption = st.number_input("Spalanie (l/100 km)", 10.0, 60.0, step=0.5, key="s_cons")
        toll = st.number_input("Średnie myto (EUR/km)", 0.0, 1.0, step=0.01, key="s_toll")
        day_cost = st.number_input("Koszt dnia pracy (EUR)", 0.0, 1000.0, step=10.0, key="s_day",
                                   help="Auto + kierowca za jeden dzień pracy.")
        channel_fee = st.number_input("Przeprawa przez La Manche (EUR)", 0.0, 2000.0, step=10.0, key="s_chan",
                                      help="Eurotunel lub prom, za jedną przeprawę. Wpisz własną stawkę - "
                                           "0 oznacza, że opłata nie jest doliczana (trasa i tak jest oznaczona).")
        tunnel_fee = st.number_input("Płatny tunel alpejski (EUR)", 0.0, 1000.0, step=10.0, key="s_tun",
                                     help="Za jeden tunel (Mont Blanc, Fréjus, Tauern…). 0 = nie doliczaj.")
        st.markdown("**Kursy walut** (ceny w ofertach przeliczane na EUR)")
        k1, k2, k3 = st.columns(3)
        fx_auto = bool(st.session_state.get("s_fxauto", True))                  # kursy pobiera NBP (nowy Symulator: „Kursy walut z NBP”); wyłączysz tam
        pln_per_eur = k1.number_input("PLN za 1 EUR", 3.0, 6.0, step=0.05, key="s_pln", disabled=fx_auto, format="%.4f")
        gbp_eur = k2.number_input("EUR za 1 GBP", 0.5, 2.0, step=0.01, key="s_gbp", disabled=fx_auto, format="%.4f")
        chf_eur = k3.number_input("EUR za 1 CHF", 0.5, 2.0, step=0.01, key="s_chf", disabled=fx_auto, format="%.4f")
        st.caption("Kursy aktualizuje co 12 godzin NBP (wyłączysz to w nowym Symulatorze: Koszty i ceny → „Kursy walut z NBP”). " if fx_auto else
                   "Zmiana kursu wczytuje oferty od nowa (poprawki ręczne w tabeli zostają tylko do czasu zmiany kursu).")
        st.markdown("**Ceny szacunkowe** (oferty bez ceny)")
        use_est = st.checkbox("Używaj cen szacunkowych", key="s_est",
                              help="Włącznik jest osobisty (w Twoim formacie); reguły poniżej są wspólne. Oferta bez ceny dostaje "
                                   "cenę = stawka × LDM wg reguły dla kraju załadunku lub rozładunku i trafia do wariantów "
                                   "tylko, gdy ta cena osiąga minimum.")
        est_ratio = st.number_input("Maks. przychód z szacunku / koszt zlecenia", 0.0, 10.0, step=0.1, key="s_estratio",
                                    help="Cena szacunkowa jest używana tylko, gdy nie przekracza tylu razy kosztów samego zlecenia: paliwo + dni pracy + "
                                         "opłaty drogowe za jego dystans (bez przepraw: promu, Eurotunelu i płatnych tuneli). 2,0 = koszt musi stanowić "
                                         "co najmniej 50% przychodu; droższy szacunek jest odrzucany jak brak ceny. Nie dotyczy cen z ofert. 0 = bez limitu.")
        min_offer = st.number_input("Oferty tańsze niż … wyceniaj szacunkiem (EUR)", 0.0, 5000.0, step=10.0, key="s_minprice",
                                    help="Oferta z ceną poniżej tej kwoty jest traktowana jak oferta bez ceny (taka cena bywa tylko symboliczna): dostaje cenę "
                                         "szacunkową wg reguł poniżej, a cena z oferty zostaje w kolumnie „Cena oferty”. Gdy reguły nie dadzą szacunku (FTL, brak "
                                         "pasującej reguły, szacunek odrzucony limitem kosztów), szacunek nie jest wyższy od ceny z oferty albo ceny szacunkowe są wyłączone, zostaje cena z oferty. 0 = wyłączone.")
        st.markdown("**Krótkie trasy** (osobne szacowanie)")
        st.checkbox("Osobne szacowanie krótkich tras", key="s_sh_on",
                    help="Ładunek LTL bez ceny na trasie do podanej odległości dostaje stałą cenę zależną od LDM zamiast stawki za LDM wg kraju. "
                         "Dalsze trasy są szacowane regułami krajów jak dotąd. Dystans bierzemy z oferty, a gdy go nie ma - szacujemy z położenia kodów.")
        sh1, sh2, sh3 = st.columns(3)
        sh1.number_input("Do (km)", 0.0, 1000.0, step=10.0, key="s_sh_km", help="Włącznie.")
        sh2.number_input("Od LDM", 0.0, 13.6, step=0.1, key="s_sh_from", help="Mniejsze ładunki nie są szacowane tą regułą.")
        sh3.number_input("Do LDM", 0.1, 13.6, step=0.1, key="s_sh_to", help="Włącznie; większe to FTL (bez cen szacunkowych).")
        sh4, sh5, sh6 = st.columns(3)
        sh4.number_input("Cena (EUR) do progu", 0.0, 5000.0, step=10.0, key="s_sh_p1", help="Od dolnej granicy LDM do progu.")
        sh5.number_input("Próg od LDM", 0.1, 13.6, step=0.1, key="s_sh_split", help="Od tylu LDM obowiązuje wyższa cena (domyślnie 4).")
        sh6.number_input("Cena (EUR) od progu", 0.0, 5000.0, step=10.0, key="s_sh_p2", help="Od progu do górnej granicy LDM.")
        short = _short_rule(st.session_state)
        st.caption(f"Domyślnie: do 300 km 1-3,9 LDM = 300 EUR, 4-11,9 LDM = 500 EUR. Powyżej limitu - reguły krajów (poniżej).")
        st.caption("Stawka EUR/LDM i minimalny przychód dla kraju załadunku („z kraju”) lub rozładunku "
                   "(„do kraju”) albo któregokolwiek z nich („z lub do kraju”); w polu Kraj można podać kilka kodów po przecinku. "
                   "Gdy pasuje kilka reguł, obowiązuje najwyższa stawka. Oferty krajowe (kabotaż) są pomijane.")
        rules_df = st.data_editor(
            _rules_initial_frame(), key=f"rules_editor_{st.session_state.get('glob_nonce', 0)}", num_rows="dynamic",
            hide_index=True, width="stretch",
            column_config={
                "Aktywna": st.column_config.CheckboxColumn("Akt.", width="small"),
                "Kierunek": st.column_config.SelectboxColumn("Kierunek", options=list(DIRECTION_LABELS.values())),
                "Kraj": st.column_config.TextColumn("Kraj", max_chars=60, width="medium", help="Kod kraju (np. CH) albo kilka kodów po przecinku (np. BE,NL,LU,DE,IT,AT,CZ,SK,FR)."),
                "EUR/LDM": st.column_config.NumberColumn("EUR/LDM", min_value=0.0, format="%.0f"),
                "Min. przychód (EUR)": st.column_config.NumberColumn("Min. (EUR)", min_value=0.0, format="%.0f"),
                "Wyjątki (zał.>rozł.)": st.column_config.TextColumn(
                    "Wyjątki", max_chars=80, width="medium",
                    help="Trasy, których ta reguła nie dotyczy: kraj załadunku > kraj rozładunku, po przecinku (np. GB>FR,CH>FR); * = każdy kraj (GB>*). "
                         "Dla takiej trasy obowiązują pozostałe reguły."),
            })
        price_rules = frame_to_rules(rules_df)
        for _r in price_rules:                                   # długie listy krajów nie mieszczą się w komórce panelu bocznego
            if len(_r.countries) > 3:
                st.caption(f"**{_r.label}**: {', '.join(_r.countries)}" +
                           (f" (z wyjątkiem tras {', '.join(a + '→' + b for a, b in sorted(_r.excluded_pairs))})" if _r.exceptions else ""))
        st.session_state["s_rules_cur"] = rules_df.to_dict("records")       # bieżące reguły (do zapisu jako wspólne)

    # 1b. ładunek i limity naczepy: też WSPÓLNE (działają w Symulatorze i w Kalkulatorze)
    with st.expander("📦 Ładunek i limity naczepy (wspólne dla wszystkich)"):
        st.caption("Te same zasady działają w Symulatorze i w Kalkulatorze.")
        t_per_ldm = st.number_input("Przelicznik: ton na 1 LDM", 0.0, 5.0, step=0.05, key="s_tpl",
                                    help="1 LDM = tyle ton (domyślnie 1,75). Gdy waga oferty nie zgadza się z LDM, czyli na 1 LDM przypada więcej ton, LDM = tony ÷ przelicznik "
                                         "(np. 10 t przy 3 LDM = 5,71 LDM). Gdy LDM z oferty jest większy, niż wynika z wagi (ładunek lekki), zostaje bez zmian. "
                                         "Rozbieżność do 2% uznajemy za zgodną. Brakujące LDM albo wagę uzupełnia ten sam przelicznik. 0 = bez przeliczania LDM.")
        heavy_warn = st.number_input("Zaznacz ciężkie oferty od (t/LDM)", 0.0, 5.0, step=0.05, key="s_tplwarn",
                                     help="Oferta z większą liczbą ton na 1 LDM jest zaznaczona na czerwono (waga i LDM). Oferta NIE jest wykluczana - to tylko ostrzeżenie. "
                                          "Dotyczy ofert częściowych (LTL): pełna naczepa (FTL) ma z natury ok. 1,76 t/LDM i nie jest zaznaczana. 0 = bez zaznaczania.")
        cap_ldm = st.number_input("Limit zestawu: LDM", 1.0, 30.0, step=0.1, key="s_maxldm",
                                  help="Tyle metrów ładownych może być na naczepie w każdym punkcie trasy (domyślnie 15,6: np. dwa pakunki po 7 LDM). "
                                       "Pojedyncza oferta większa niż limit ma status „Za duże dla naczepy”.")
        cap_t = st.number_input("Limit zestawu: waga (t)", 1.0, 60.0, step=0.5, key="s_maxt",
                                help="Tyle ton może być na naczepie w każdym punkcie trasy (domyślnie 26).")
        fix_swap = st.checkbox("Popraw zamienioną wagę i LDM", key="s_swapfix",
                               help="Gdy LDM z oferty przekracza limit zestawu, a waga mieści się w limicie LDM (typowo Timocom: „24 LDM / 13,6 t” zamiast „13,6 LDM / 24 t”), "
                                    "obie wartości są zamieniane miejscami, a oferta oznaczona na czerwono z ostrzeżeniem. Wyłączone = taka oferta zostaje „Za duża dla naczepy”.")
        cargo = CargoRules(t_per_ldm=t_per_ldm if t_per_ldm >= MIN_T_PER_LDM else 0.0, warn_t_per_ldm=heavy_warn, max_ldm=cap_ldm, max_weight_t=cap_t,
                           fix_swapped=fix_swap)

    # 2. zestaw i oferty (co z giełdy w ogóle bierzemy)
    with st.expander("🚚 Zestaw i oferty"):
        st.caption("Oferty niespełniające warunków nie trafiają do wariantów (powód widać w tabeli).")
        fleet = FleetProfile(
            semi_trailer_only=st.checkbox("Tylko oferty dopuszczające naczepę", key="s_semi",
                                          help="Oferty tylko dla busa lub „solo” (bez „z naczepą”) odpadają."),
            accepted_bodies=tuple(st.multiselect("Nadwozia naszego zestawu", list(ALL_BODIES), key="s_bodies",
                                                 help="Oferta musi dopuszczać któreś z nich (brak informacji = pasuje).")),
            adr=st.checkbox("Mamy uprawnienia ADR", key="s_adr"),
            tail_lift=st.checkbox("Mamy windę załadowczą", key="s_lift"),
            exclude_cabotage=st.checkbox("Wyklucz kabotaż (odbiór i dowóz w tym samym kraju)", key="s_cab",
                                         help="Oferty, w których załadunek i rozładunek są w jednym kraju "
                                              "(np. DE → DE), nie trafiają do wariantów."),
            allow_ftl=st.checkbox("Łącz też oferty FTL", key="s_ftl",
                                  help=f"FTL to oferta typu FTL albo powyżej {FTL_MIN_LDM:g} LDM (cały pojazd dla jednego "
                                       "zleceniodawcy). Wyłączone: takie oferty odpadają także z zakładki „Warianty FTL”."),
        )

    # 3. czas pracy i terminy (prędkość i obsługa wpływają na harmonogram i liczbę dni)
    with st.expander("🕒 Czas i terminy"):
        speed = st.number_input("Średnia prędkość (km/h)", 40.0, 90.0, step=1.0, key="s_speed",
                                help="Służy do szacowania czasu przejazdu i liczby dni pracy (limit 9 h jazdy dziennie).")
        handling_h = st.number_input("Czas na załadunek / rozładunek (h)", 0.0, 8.0, step=0.5, key="s_hand",
                                     help="Liczony dla każdego załadunku i każdego rozładunku; wlicza się do czasu "
                                          "pracy i liczby dni (koszt dnia pracy).")
        waypoint_h = st.number_input("Postój w punkcie dodatkowym (h)", 0.0, 24.0, step=0.5, key="s_wph",
                                     help="Czas pracy doliczany za każdy obowiązkowy punkt dodatkowy na trasie.")
        weekly_rest = st.number_input("Odpoczynek tygodniowy (h)", 0.0, 96.0, step=1.0, key="s_wrest",
                                      help="Po 56 h jazdy w tygodniu. Liczy się do kosztów (w pełnych dobach: 45 h = 2 doby) "
                                           "i do harmonogramu - to jedno ustawienie dla obu.")
        use_windows = st.checkbox("Uwzględniaj okna czasowe ofert", key="s_win",
                                  help="Wariant musi mieścić się w oknach załadunku i rozładunku z ofert (przy zadanej "
                                       "prędkości, dniu pracy 9 h i odpoczynkach). Kolejność punktów jest dobierana tak, "
                                       "żeby zdążyć. Po wyłączeniu harmonogram jest tylko pokazywany, a dni liczone prosto "
                                       "(9 h pracy na dzień + odpoczynek tygodniowy).")
        w1, w2 = st.columns(2)
        open_h = w1.number_input("Przeładunki od (godz.)", 0, 23, step=1, key="s_open", disabled=not use_windows,
                                 help="Gdy oferta podaje tylko datę, przyjmujemy, że przeładunek jest możliwy w tych godzinach.")
        close_h = w2.number_input("do (godz.)", 1, 24, step=1, key="s_close", disabled=not use_windows)
        if use_windows and open_h >= close_h:
            st.warning("Godziny przeładunków: „od” musi być wcześniej niż „do” - inaczej okna z samą datą mają zerową długość.")
        tol_h = st.number_input("Tolerancja spóźnienia (h)", 0.0, 24.0, step=0.5, key="s_tol", disabled=not use_windows,
                                help="O tyle godzin wolno się spóźnić na koniec okna (kierowca dzwoni do klienta).")
        daily_rest = st.number_input("Odpoczynek dobowy (h)", 0.0, 24.0, step=0.5, key="s_drest", disabled=not use_windows)
        charge_idle = st.checkbox("Doliczaj dni czekania do kosztów", key="s_idle", disabled=not use_windows,
                                  help="Gdy pojazd czeka na otwarcie okna (np. noc i dzień), dni kalendarzowe ponad dni pracy "
                                       "wchodzą do kosztów (koszt dnia pracy). Bez tego czekanie jest „za darmo”.")
        st.caption("Czas pracy kierowcy liczymy wg rozporządzenia 561/2006 (jazda 9/10 h, przerwa 45 min po 4,5 h, doba 13 h, 56 h jazdy w tygodniu); jego ustawienia "
                   "(wydłużenia, czas pracy w dobie, skrócone odpoczynki) zmienia się w nowym Symulatorze. Pola oznaczone jako wyszarzone "
                   "działają tylko przy włączonych oknach czasowych.")

    # 4. szukanie doładunków
    with st.expander("🔎 Szukanie doładunków", expanded=True):
        max_detour = st.slider("Maks. odchylenie trasy (km)", 0, 1000, step=10, key="s_detour",
                               help="O ile km trasa połączonych zleceń może być dłuższa od najdłuższego z nich.")
        date_gap = st.number_input("Maks. różnica dat załadunku (dni)", 0, 14, key="s_gap",
                                   help="Wstępny filtr, który przyspiesza szukanie: zlecenia z datami załadunku dalszymi od siebie "
                                        "nie są łączone. Okna czasowe (jeśli włączone) sprawdzają wykonalność dodatkowo. "
                                        "0 = bez limitu.")
        max_orders = st.slider("Maks. zleceń w wariancie", 2, 12, key="s_maxord",
                               help="Górny limit liczby zleceń na jednej naczepie (poza limitami LDM i wagi zestawu z sekcji „Ładunek i limity naczepy”).")
        top_n = st.slider("Ile wariantów pokazać", 3, 20, key="s_topn")
        n_check = st.radio("Dokładność szukania", NCHECK_OPTIONS, key="s_ncheck", horizontal=True,
                           format_func={10: "Szybko", 20: "Standard", 40: "Dokładnie"}.get,
                           help="Ile najlepszych wariantów (wg szacunku) sprawdzamy na rzeczywistych drogach przed ułożeniem "
                                "rankingu: 10 / 20 / 40. Więcej = dokładniej, ale dłużej (publiczny serwer tras).")

    # 5. duplikaty: jeden poziom zamiast pięciu pokręteł (własne wartości pod spodem)
    with st.expander("🧬 Duplikaty ofert"):
        dup_on = st.checkbox("Wykrywaj duplikaty", key="s_dup",
                             help="To samo zlecenie wystawione kilka razy (np. przez różnych spedytorów, z inną "
                                  "nazwą miejscowości) nie wchodzi do wariantów wielokrotnie. Zostaje oferta "
                                  "pasująca do zestawu i z najwyższą ceną; reszta ma w tabeli powód „duplikat”.")
        dup_level = st.radio("Poziom wykrywania", DUP_LEVELS, key="s_dlevel", horizontal=True, disabled=not dup_on,
                             help="Łagodny: tylko kody pocztowe i bliskie punkty (najmniej usuwa). Standard: dodatkowo ta sama "
                                  "miejscowość, okna dat i grupy duplikatów. Mocny: większe promienie (usuwa najwięcej, kosztem "
                                  "rzadszych połączeń zleceń z tej samej okolicy). Własny: ustaw wartości poniżej.")
        if dup_level in DUP_PRESETS:
            for _k, _v in DUP_PRESETS[dup_level].items():
                st.session_state[_k] = _v
        _free = dup_level == "Własny" and dup_on
        d_pre = st.number_input("Podobny kod: wspólne początkowe znaki", 2, 5, step=1, key="s_dpre", disabled=not _free,
                                help="Gdy jeden koniec trasy (odbiór lub zrzut) ma identyczny kod, drugi może mieć podobny: ten sam "
                                     "kraj i tyle samo pierwszych znaków kodu (np. 3 = 20095 i 20099). Więcej = ostrzej.")
        d_geo = st.number_input("Ten sam punkt na mapie: promień (km)", 0.0, 50.0, step=0.5, key="s_dgeo2", disabled=not _free,
                                help="Oferty, których załadunek i rozładunek wypadają w tych samych punktach na mapie (w tym "
                                     "promieniu - nawet przy różnych kodach i nazwach miejscowości) są duplikatem (waga i LDM "
                                     "nie mają znaczenia). 0 = wyłącz.")
        d_var = st.number_input("Zapora w wariancie: promień (km)", 0.0, 100.0, step=1.0, key="s_dvar", disabled=not _free,
                                help="Dwa zlecenia, których załadunki i rozładunki leżą w tym promieniu (przy zgodnych "
                                     "datach), nigdy nie trafią do jednego wariantu. 0 = wyłącz.")
        d_agg = st.checkbox("Ostre wykrywanie: miejscowość, okna dat, grupy", key="s_dagg", disabled=not _free,
                            help="Ta sama nazwa miejscowości to to samo miejsce, daty to okna załadunku, a duplikaty łączą się w grupy.")
        _var_eff = max(d_var, d_geo) if d_var > 0 else 0.0
        if d_var > 0 and d_var < d_geo and dup_on:
            st.warning(f"Zapora w wariancie ({d_var:g} km) jest mniejsza niż promień punktu na mapie ({d_geo:g} km) - "
                       f"stosuję {_var_eff:g} km.")
        dup_params = DupParams(enabled=dup_on, prefix_len=int(d_pre), geo_radius_km=d_geo, city_match=d_agg,
                               date_windows=d_agg, chain=d_agg, var_radius_km=_var_eff,
                               twin_km=float(st.session_state.get("s_dtwin", 0.0)))
        st.caption("Duplikat: ten sam kod odbioru i zrzutu albo ta sama miejscowość, albo jeden koniec identyczny, a drugi z "
                   "podobnym kodem, albo załadunek i rozładunek w tych samych punktach na mapie. Waga i LDM nie mają znaczenia. "
                   "Z każdej grupy duplikatów zostaje najlepsza oferta.")

    # 6. wymiary zestawu i trasy po drogach
    with st.expander("🛣️ Wymiary zestawu i trasy"):
        avoid_ch = st.checkbox("Omijaj Szwajcarię", key="s_avoidch",
                               help="Trasa nie przejedzie przez Szwajcarię; jeśli serwer jej nie wyłącza, "
                                    "aplikacja szuka objazdu (przez Francję / Włochy / Austrię / Niemcy).")
        truck = TruckProfile(
            gross_weight_t=st.number_input("DMC zestawu (t)", 3.5, 60.0, step=0.5, key="s_gvw"),
            axle_load_t=st.number_input("Nacisk osi (t)", 3.0, 13.0, step=0.5, key="s_axle"),
            height_m=st.number_input("Wysokość (m)", 2.0, 4.5, step=0.05, key="s_h"),
            width_m=st.number_input("Szerokość (m)", 2.0, 2.6, step=0.05, key="s_w"),
            length_m=st.number_input("Długość (m)", 6.0, 18.75, step=0.05, key="s_len"),
            hazmat=st.checkbox("ADR / materiały niebezpieczne", key="s_hz",
                               help="Trasuje wszystkie trasy jak dla ładunku ADR (omija drogi i tunele zakazane dla ADR)."),
        )

    # 7. techniczne: silnik tras (administrator albo tryb bez kont)
    provider_label = st.session_state.get("s_provider", PROVIDERS[0])
    valhalla_url, ors_key = os.environ.get("VALHALLA_URL", VALHALLA_URL), ""
    if SHOW_TECH:
        with st.expander("🔧 Techniczne (administrator)"):
            provider_label = st.selectbox("Silnik tras", PROVIDERS, key="s_provider")
            if provider_label[0] == "V":
                valhalla_url = st.text_input("Adres serwera Valhalla", valhalla_url,
                                             help="Publiczny serwer ma limit 1500 km na zapytanie; własny nie.")
            elif provider_label[0] == "O":
                ors_key = st.text_input("Klucz API OpenRouteService", os.environ.get("ORS_API_KEY", ""), type="password")
    provider = {"V": "valhalla", "O": "ors"}.get(str(provider_label)[:1], "none")
    if provider != "valhalla":
        valhalla_url = VALHALLA_URL
    st.session_state["route_url_cur"] = valhalla_url      # Kalkulator (osobna strona) liczy trasy tym samym serwerem

_autosave_settings()

cost = CostParams(day_cost_eur=day_cost, avg_speed_kmh=speed, fuel_l_per_100km=consumption,
                  fuel_price_eur=fuel_price, toll_eur_per_km=toll,
                  channel_crossing_eur=channel_fee, alpine_tunnel_eur=tunnel_fee, handling_h_per_stop=handling_h,
                  waypoint_stop_h=waypoint_h, weekly_rest_days=weekly_rest_days(weekly_rest),
                  toll_by_country=_country_rates()[0], fuel_by_country=_country_rates()[1], rules=_work_rules(st.session_state))
route_opts = RouteOptions(avoid_switzerland=avoid_ch)
opt = OptimizerParams(max_detour_km=max_detour, max_ldm=cargo.max_ldm, max_weight_t=cargo.max_weight_t,
                      top_n=max(n_check, top_n),   # kandydaci do sprawdzenia na drogach
                      hard_cap_orders=max_orders, max_load_date_gap_days=int(date_gap) or None,
                      dup_radius_km=dup_params.var_radius_km if dup_params.enabled else 0.0)

# ------------------------------------------------------------------ nagłówek
HERO_TITLE = "🚛 Symulator tras LTL"
HERO_SUB = ("Wklej oferty z giełdy, a aplikacja znajdzie najbardziej opłacalne doładunki: zestaw do "
            f"{cargo.max_ldm:g} LDM / {cargo.max_weight_t:g} t, terminy i trasy po drogach.").replace(".", ",")
hero_slot = st.empty()          # nagłówek ze wskaźnikami; dopisujemy je na końcu skryptu, gdy znane są wyniki
with hero_slot:
    hero(HERO_TITLE, HERO_SUB)

account_bar(("🧰 Otwórz Kalkulator", workspace_url()))

# ------------------------------------------------------------ stan roboczy przeżywa odświeżenie strony (F5)
# Streamlit zaczyna po F5 nową sesję, więc wszystko, co wpisano, znikało. Teraz adres strony dostaje własny znacznik (?w=...), a stan roboczy (zlecenia z poprawkami,
# usunięcia, punkty dodatkowe i posiadane, przypięte zlecenia, ręcznie zmienione warianty, punkty pośrednie trasy) zapisujemy w bazie pod tym znacznikiem:
# F5 i powrót do zakładki z tym adresem odtwarzają stan, a nowa karta bez znacznika zaczyna od czystego widoku (stan nie miesza się między osobami).
WS_PREFIX = "st:"
WP_COLS, OWNED_COLS = POINT_COLS, OWNED_ORDER_COLS


def _ws_token() -> str:
    """Znacznik tego stanu roboczego w adresie strony (``?w=``); nowy adres bez znacznika dostaje świeży."""
    tok = str(st.query_params.get("w", "") or "")
    if not (tok.isalnum() and 6 <= len(tok) <= 32):
        tok = uuid.uuid4().hex[:12]
        st.query_params["w"] = tok
    return tok


def _stable_hash(text: str) -> int:
    """Stabilny skrót tekstu (wbudowany ``hash`` zmienia się przy każdym uruchomieniu procesu, a zapisanych punktów pośrednich nie wolno gubić po restarcie)."""
    return int(hashlib.md5(text.encode("utf-8", "replace")).hexdigest()[:12], 16)


def _ws_payload() -> dict | None:
    """Stan roboczy do zapisu (None, gdy nie ma wczytanych zleceń)."""
    cur, an = st.session_state.get("current_orders"), st.session_state.get("analysis")
    if an is None or cur is None or len(cur) == 0:
        return None
    from ltl.sim_service import frame_to_rows
    rem = st.session_state.get("removed") or {}
    same = rem.get("aid") == an.get("id")
    vias = [{"h": k[0], "k": k[1], "v": [[x.leg, x.lat, x.lon] for x in val]} for k, val in (st.session_state.get("vias") or {}).items() if val]
    return {"v": 1, "base": frame_to_rows(cur), "loaded_name": st.session_state.get("loaded_name"),
            "removed": {"orders": list(rem.get("orders", [])) if same else [], "variants": list(rem.get("variants", [])) if same else []},
            "wp": _editor_records(st.session_state.get("wp_out")), "owned": _editor_records(st.session_state.get("owned_out")),
            "fixed": sorted(st.session_state.get("fixed_pending", ())), "fixed_applied": sorted(st.session_state.get("fixed_applied", ())),
            "manual": list(st.session_state.get("manual_variants", [])), "vias": vias,
            "start": {"manual": bool(st.session_state.get("start_manual")), "date": str(st.session_state.get("start_date") or ""),
                      "time": str(st.session_state.get("start_time") or "")},
            "stage": st.session_state.get(STAGE_KEY)}


def _ws_save() -> None:
    """Zapisuje stan roboczy w bazie, gdy zmienił się od ostatniego zapisu (tani podpis); brak zleceń kasuje zapis."""
    tok = st.session_state.get("ws_token")
    if not tok:
        return
    try:
        data = _ws_payload()
        if data is None:
            if st.session_state.get("ws_sig"):
                _store().delete_sim_workspace(WS_PREFIX + tok)
                st.session_state["ws_sig"] = None
            return
        sig = hashlib.sha1(json.dumps(data, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        if st.session_state.get("ws_sig") != sig:
            _store().save_sim_workspace(WS_PREFIX + tok, {**data, "saved_at": datetime.now().isoformat(timespec="seconds")})
            st.session_state["ws_sig"] = sig
    except Exception:                                         # zapis stanu nie może psuć pracy w Symulatorze
        pass


def _ws_restore() -> None:
    """Nowa sesja z adresem ``?w=znacznik``: odtwarza zlecenia z poprawkami i resztę stanu roboczego (raz na sesję)."""
    if st.session_state.get("ws_restored"):
        return
    st.session_state["ws_restored"] = True
    tok = st.session_state["ws_token"] = _ws_token()
    try:
        _store().prune_sim_workspaces(WS_PREFIX)                 # stare stany (innych kart i dni) nie rosną w nieskończoność
    except Exception:
        pass
    if st.session_state.get("analysis"):
        return
    try:
        data = _store().get_sim_workspace(WS_PREFIX + tok)
        if not data or not data.get("base"):
            return
        from ltl.sim_service import rows_to_frame
        df = clean_edited(rows_to_frame(data["base"]), cargo.max_ldm, cargo.max_weight_t)
        if df.empty:
            return
        st.session_state.analysis = {"id": 1, "df": df, "texts": (), "drop": False, "online": bool(st.session_state.get("opt_online", True)),
                                     "record": False, "errors": [],
                                     "note": "Przywrócono dane po odświeżeniu strony: zlecenia z poprawkami, usunięcia, punkty, przypięte zlecenia i ręcznie zmienione warianty."}
        st.session_state.current_orders = df.copy()
        if data.get("loaded_name"):
            st.session_state.loaded_name = st.session_state.save_name = data["loaded_name"]
        rem = data.get("removed") or {}
        st.session_state.removed = {"aid": 1, "orders": list(rem.get("orders", [])), "variants": list(rem.get("variants", []))}
        st.session_state["wp_base"] = _editor_frame(WP_COLS, data.get("wp"))
        st.session_state["owned_base"] = _editor_frame(OWNED_COLS, data.get("owned"))
        st.session_state["fixed_pending"] = set(data.get("fixed", []))
        st.session_state["fixed_applied"] = frozenset(data.get("fixed_applied", []))
        st.session_state["manual_variants"] = [m for m in data.get("manual", []) if isinstance(m, dict) and m.get("ids")]
        from ltl.route_edit import Via
        st.session_state["vias"] = {(int(v["h"]), str(v["k"])): [Via(id=i + 1, leg=int(x[0]), lat=float(x[1]), lon=float(x[2])) for i, x in enumerate(v["v"])]
                                    for v in data.get("vias", [])}
        if data.get("stage") in STAGES:                      # po F5 wracamy na tę samą zakładkę
            st.session_state[STAGE_KEY] = data["stage"]
        st.toast("Przywrócono dane po odświeżeniu strony.", icon="♻️")
        s = data.get("start") or {}
        if s.get("manual"):
            try:
                st.session_state["start_manual"] = True
                st.session_state["start_date"] = date.fromisoformat(s["date"][:10])
                st.session_state["start_time"] = dtime.fromisoformat(s["time"][:8])
            except (TypeError, ValueError, KeyError):
                st.session_state.pop("start_manual", None)
        st.session_state["ws_sig"] = hashlib.sha1(json.dumps({k: v for k, v in data.items() if k not in ("rev", "saved_at")}, sort_keys=True, default=str)
                                                  .encode("utf-8")).hexdigest()
    except Exception:
        st.session_state.pop("analysis", None)               # uszkodzony zapis: zaczynamy od czystego widoku


_ws_restore()
st.session_state.setdefault("fixed_pending", set())                 # przypięte (obowiązkowe) zlecenia: zaznaczone w tabeli zleceń wariantu
st.session_state.setdefault("fixed_applied", frozenset())           # przypięte zlecenia uwzględnione w ostatnim wyszukiwaniu (zmiana wchodzi po „Ponów obliczenia”)
st.session_state.setdefault("manual_variants", [])                  # ręcznie zmienione warianty: {"kind", "ids"} - zostają w rankingu po ponowieniu obliczeń
st.session_state.setdefault("wp_base", _editor_frame(WP_COLS))
st.session_state.setdefault("owned_base", _editor_frame(OWNED_COLS))

# etapy pracy: zakładki (wszystkie są zawsze „narysowane”, więc wpisane dane nie giną przy przełączaniu)
tab_data, tab_orders, tab_start, tab_variants, tab_ftl = st.tabs(STAGES, key=STAGE_KEY, on_change="rerun")


# ------------------------------------------------------------ krok 1: dane
st.session_state.setdefault("uploader_n", 0)
st.session_state.setdefault("raw_text", "")
if st.session_state.pop("clear_input_next", False):      # po dopisaniu ofert pole i lista plików są czyszczone
    st.session_state.raw_text = ""
    st.session_state.uploader_n += 1


def _load_example() -> None:
    st.session_state.raw_text = SAMPLE_TEXT


def _clear_all() -> None:
    for k in ("analysis", "raw_text", "vias", "ranked", "ranked_ftl", "seen_nonce", "loaded_name", "save_name", "current_orders", "removed",
              "fixed_pending", "fixed_applied", "manual_variants", "wp_out", "owned_out", "vo_base"):
        st.session_state.pop(k, None)
    st.session_state["wp_base"], st.session_state["owned_base"] = _editor_frame(WP_COLS), _editor_frame(OWNED_COLS)
    st.session_state["editors_nonce"] = st.session_state.get("editors_nonce", 0) + 1         # edytory punktów zaczynają od pustych tabel
    st.session_state.uploader_n += 1


def _after_search() -> None:
    """Po „Szukaj” przechodzimy od razu do sprawdzania zleceń (o ile coś wklejono lub dodano)."""
    has_text = bool(str(st.session_state.get("raw_text", "")).strip())
    has_files = bool(st.session_state.get(f"files_{st.session_state.uploader_n}"))
    if has_text or has_files:
        go_to(1)


with tab_data:
    step(1, "Dane z giełdy", "Wklej tekst z Timocom lub Trans.eu i/lub dodaj pliki. Format jest rozpoznawany automatycznie.")
    with st.form("input_form", border=False):
        left, right = st.columns([3, 2])
        raw_text = left.text_area("Wklejone oferty", key="raw_text", height=190,
                                  placeholder="Wklej tutaj skopiowane oferty (Ctrl+V)…")
        files = right.file_uploader("Pliki (txt, csv, tsv, xlsx)", type=["txt", "csv", "tsv", "xlsx", "xls"],
                                    accept_multiple_files=True, key=f"files_{st.session_state.uploader_n}",
                                    help="Wklejony tekst i pliki są łączone; każde źródło może mieć inny format.")
        o1, o2 = st.columns(2)
        online = o1.checkbox("Ustal położenie kodów pocztowych przez internet", key="opt_online",
                             help="zippopotam.us i Nominatim. Bez tego używane są środki krajów (mało dokładne).")
        drop_no_price = o2.checkbox("Pomiń oferty bez ceny", key="opt_drop")
        keep_history = st.checkbox("Zapisz oferty w historii", key="opt_history",
                                   help="Każdy import trafia do historii ofert (bez duplikatów); w historii można "
                                        "szukać po zleceniodawcy i wpisywać ceny zrealizowane.")
        sb1, sb2 = st.columns([3, 2])
        submitted_new = sb1.form_submit_button("🔍 Szukaj doładunków", type="primary", width="stretch",
                                               on_click=_after_search,
                                               help="Zastępuje dotychczas wczytane zlecenia tymi z pola i plików.")
        submitted_add = sb2.form_submit_button("➕ Dopisz do wczytanych i szukaj ponownie", width="stretch",
                                               on_click=_after_search,
                                               help="Zostawia zlecenia, które już są (z Twoimi poprawkami), dodaje do nich "
                                                    "nowe oferty z pola i plików i szuka najlepszych wariantów od nowa "
                                                    "dla wszystkich razem. Powtórzenia są pomijane.")
        submitted = submitted_new or submitted_add
    b1, b2, _ = st.columns([1.7, 1.2, 3])
    b1.button("📋 Wczytaj przykład", on_click=_load_example, width="stretch")
    b2.button("🗑️ Wyczyść", on_click=_clear_all, width="stretch")
    with st.expander("🔎 Sprawdź kod pocztowy (diagnostyka położenia)"):
        st.caption("Wpisz kraj i kod - zobaczysz, jak aplikacja go odczytuje, które warianty zapisu sprawdza i skąd bierze "
                   "położenie. Przydatne, gdy kod jest na pewno dobry, a oferta dostaje „środek kraju”.")
        _pdb = _geocoder(st.session_state.get("opt_online", True)).db.stats()
        if _pdb["total"]:
            st.success(f"Lokalna baza kodów pocztowych: {_pdb['total']:,} kodów w {len(_pdb['countries'])} krajach "
                       f"(zbudowana {_pdb['built']}). Ma pierwszeństwo przed usługami online i działa bez internetu.".replace(",", " "))
        else:
            st.warning("Brak lokalnej bazy kodów pocztowych - położenie ustalają usługi online (wolniej i mniej pewnie). "
                       "Zbuduj ją na serwerze: `.\\deploy\\update_postal_codes.ps1` (patrz DEPLOY.md).")
        _rep = _geocoder(st.session_state.get("opt_online", True)).cache_report
        if _rep["dropped"] or _rep["fixed"]:
            st.info(f"Przy wczytaniu pamięci podręcznej kodów usunięto {_rep['dropped']} i naprawiono {_rep['fixed']} wpisów "
                    "z błędnymi współrzędnymi (poza granicami kraju).")
        with st.form("code_check_form", border=False):
            k1, k2, k3, k4 = st.columns([1, 2, 2, 1.3])
            chk_c = k1.text_input("Kraj", "PL", max_chars=2, key="chk_country")
            chk_p = k2.text_input("Kod pocztowy", key="chk_postal", placeholder="np. 62-800, 4611AA, NN11 4")
            chk_t = k3.text_input("Miejscowość (opcjonalnie)", key="chk_city")
            k4.write("")
            chk_go = k4.form_submit_button("🔎 Sprawdź", width="stretch")
        if chk_go and chk_p.strip():
            from ltl.geo import postal_candidates
            g = _geocoder(st.session_state.get("opt_online", True))
            steps: list[str] = []
            lat, lon, src = g.locate(chk_c.strip().upper(), chk_p.strip(), chk_t.strip(), trace=steps)
            label = {"baza": "z lokalnej bazy kodów pocztowych", "online": "znaleziono online", "cache": "z pamięci podręcznej",
                     "prefiks": "PRZYBLIŻONE z podobnych kodów",
                     "kraj": "NIE ZNALEZIONO - środek kraju"}[src]
            (st.success if src in ("baza", "online", "cache") else st.warning)(f"{chk_c.upper()} {chk_p}: {lat:.4f}, {lon:.4f} - {label}.")
            st.write("Warianty kodu: " + ", ".join(f"`{x}`" for x in postal_candidates(chk_c.strip().upper(), chk_p.strip())))
            for step_txt in steps:
                st.write("• " + step_txt)
            if src in ("prefiks", "kraj"):
                st.caption("Możesz podać współrzędne ręcznie po wczytaniu ofert (zakładka „Zlecenia”, „Kody bez dokładnej "
                           "lokalizacji”) - zapamiętamy je na stałe.")

def _load_saved(name: str) -> None:
    try:
        df = _store().load_orders(name)
    except KeyError:
        st.toast(f"Nie znaleziono tabeli „{name}”.", icon="⚠️")
        return
    prev = st.session_state.get("analysis", {}).get("id", 0)
    st.session_state.analysis = {"id": prev + 1, "df": df, "texts": (), "drop": False,
                                 "online": st.session_state.get("opt_online", True)}
    st.session_state.pop("ranked", None)
    st.session_state.loaded_name = st.session_state.save_name = name
    go_to(1)
    st.toast(f"Wczytano tabelę „{name}” ({len(df)} zleceń).", icon="📂")


def _delete_saved(name: str) -> None:
    if _store().delete("orders", name):
        st.toast(f"Usunięto tabelę „{name}”.", icon="🗑️")


with tab_data:
    with st.expander(f"📂 Zapisane tabele zleceń ({len(_store().list_tables('orders'))})"):
        saved = _store().list_tables("orders")
        if saved.empty:
            st.caption("Nic jeszcze nie zapisano. Po wczytaniu danych użyj „Zapisz tabelę” w kroku 2.")
        else:
            info = {r.name: f"{r.name} · {r.n_rows} zleceń · {r.updated_at.replace('T', ' ')}" for r in saved.itertuples()}
            choice = st.selectbox("Wybierz zapisaną tabelę", list(info), format_func=info.get, key="saved_choice")
            c_load, c_del, c_ok = st.columns([1, 1, 2])
            c_load.button("📂 Wczytaj", on_click=_load_saved, args=(choice,), width="stretch", key="btn_load_saved")
            confirm = c_ok.checkbox("Potwierdzam usunięcie", key="confirm_delete")
            c_del.button("🗑️ Usuń", on_click=_delete_saved, args=(choice,), width="stretch", disabled=not confirm,
                         key="btn_del_saved")

input_problems: list[tuple] = []      # (poziom, komunikat) - pokazujemy też w zakładce Zlecenia, bo tam przeskakuje widok
with tab_data:
    if submitted:
        st.session_state.pop("loaded_name", None)
        named, read_errors = [("Wklejony tekst", raw_text)], []
        for f in files:
            try:
                named.append((f.name, read_source(f.name, f.getvalue())))
            except UnreadableFile as e:
                read_errors.append(f"Plik „{f.name}”: {e}.")
        if any((len(t) if isinstance(t, pd.DataFrame) else t.strip()) for _, t in named):
            prev = st.session_state.get("analysis", {}).get("id", 0)
            current = st.session_state.get("current_orders")
            if submitted_add and current is not None and not current.empty:
                # dopisanie: nowe oferty łączymy z bieżącą tabelą (razem z poprawkami), wyszukiwanie liczy się od nowa
                new_df, new_report = _parse(tuple(named), drop_no_price, pln_per_eur, gbp_eur, chf_eur, cargo)
                combined, stat = append_orders(current, new_df)
                note = (f"Dopisano {stat['added']} nowych zleceń do {len(current)} wcześniejszych"
                        + (f" (pominięto {stat['duplicates']} powtórzeń)" if stat["duplicates"] else "")
                        + f". Razem {len(combined)}; najlepsze warianty wyliczono od nowa dla wszystkich.")
                st.session_state.analysis = {"id": prev + 1, "df": combined, "texts": (), "drop": drop_no_price,
                                             "online": online, "record": keep_history, "errors": read_errors,
                                             "note": note}
                st.session_state.clear_input_next = True
                st.session_state.pop("ranked", None)
                st.rerun()
            st.session_state.analysis = {"id": prev + 1, "texts": tuple(named), "drop": drop_no_price, "online": online,
                                         "record": keep_history, "errors": read_errors}
            st.session_state.pop("ranked", None)
        else:
            input_problems += [("error", msg) for msg in read_errors]
            input_problems.append(("warning", "Wklej oferty albo dodaj plik, a potem kliknij „Szukaj doładunków”." if not files else
                                   "Z dodanych plików nie udało się odczytać żadnych danych."))
            for level, msg in input_problems:
                getattr(st, level)(msg)

analysis = st.session_state.get("analysis")
parsed = None
if analysis:
    if "df" in analysis:
        parsed, src_report = analysis["df"], []
    else:
        parsed, src_report = _parse(analysis["texts"], analysis["drop"], pln_per_eur, gbp_eur, chf_eur, cargo)
    if analysis.get("record") and not analysis.get("recorded") and not parsed.empty:
        analysis["recorded"] = True       # raz na import
        rec = _store().record_offers(parsed)
        st.toast(f"Historia ofert: {rec['new']} nowych, {rec['repeated']} już znanych.", icon="📜")


def source_notes(report: list, errors: list) -> None:
    """Co wczytano z którego źródła (wklejony tekst, każdy plik): błędy, puste pliki, powtórzenia."""
    for msg in errors:
        st.error(msg)
    used = [r for r in report if not r["empty"]]
    for r in used:
        if r["found"] == 0:
            st.warning(f"„{r['name']}”: nie rozpoznano żadnych ofert. Potrzebne są kraj i kod pocztowy załadunku "
                       "oraz rozładunku każdej oferty (np. „DE 20095 Hamburg”); w arkuszu pomagają nagłówki kolumn "
                       "(Kraj zał., Kod zał., Kraj rozł., Kod rozł., Data, Waga, LDM, Cena).")
    ok = [r for r in used if r["found"]]
    if len(report) > 1 and ok and (len(ok) > 1 or any(r["name"] != "Wklejony tekst" for r in ok)):
        parts = []
        for r in ok:
            dup = r["found"] - r["kept"]
            parts.append(f"**{r['name']}**: {r['found']}" + (f" (w tym {dup} powtórzeń z innych źródeł pominięto)" if dup else ""))
        st.caption("Wczytano ofert - " + " · ".join(parts))


def render_history() -> None:
    store = _store()
    token = store.version_token()
    n_all = _history_count(token)
    with st.expander(f"📜 Historia ofert ({n_all})"):
        if n_all == 0:
            st.caption("Historia jest pusta. Oferty zapisują się automatycznie przy każdym wyszukiwaniu "
                       "(opcja „Zapisz oferty w historii” w kroku 1).")
            return
        all_h = _history_query(token, 50000)
        c1, c2, c3 = st.columns(3)
        h_clients = c1.multiselect("Zleceniodawca", _history_clients(token), key="h_clients", placeholder="Wszyscy")
        h_text = c2.text_input("Szukaj (zleceniodawca, miasto, kod)", key="h_text")
        h_outcome = c3.selectbox("Wynik", ["(wszystkie)"] + OUTCOMES[1:], key="h_outcome")
        d1, d2, d3, d4 = st.columns(4)
        h_from = d1.multiselect("Kraj załadunku", sorted(all_h.start_country.dropna().unique()), key="h_from", placeholder="Dowolny")
        h_to = d2.multiselect("Kraj rozładunku", sorted(all_h.end_country.dropna().unique()), key="h_to", placeholder="Dowolny")
        h_d1 = d3.date_input("Od (data zobaczenia)", value=None, key="h_d1", format="DD.MM.YYYY")
        h_d2 = d4.date_input("Do", value=None, key="h_d2", format="DD.MM.YYYY")
        e1, e2 = st.columns(2)
        h_fc = e1.text_input("Kod załadunku (początek)", key="h_fc", placeholder="np. DE 20, FR 77",
                             help="Wyszukiwanie po kodzie pocztowym (z krajem lub bez); kilka kodów rozdziel przecinkiem.")
        h_tc = e2.text_input("Kod rozładunku (początek)", key="h_tc", placeholder="np. PL 00, GB M")
        flt = dict(clients=h_clients, text=h_text, from_countries=h_from, to_countries=h_to, date_from=h_d1,
                   date_to=h_d2, outcome="" if h_outcome == "(wszystkie)" else h_outcome)
        h = filter_orders(_history_query(token, 3000, **flt), from_codes=h_fc, to_codes=h_tc)
        priced = h[h.price_eur.notna()]
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Oferty", len(h))
        m2.metric("Mediana ceny", eur(priced.price_eur.median()) if len(priced) else "—")
        per_ldm = (priced.price_eur / priced.ldm.where(priced.ldm > 0)).dropna()
        per_km = (priced.price_eur / priced.distance_km.where(priced.distance_km > 0)).dropna()
        m3.metric("Śr. EUR / LDM", f"{per_ldm.mean():.0f}" if len(per_ldm) else "—")
        m4.metric("Śr. EUR / km", f"{per_km.mean():.2f}" if len(per_km) else "—")
        st.caption("Kolumny „Cena zrealizowana”, „Wynik” i „Notatka” można edytować - przydadzą się do analizy cen.")
        fsig = hash(tuple(map(str, [*flt.values(), h_fc, h_tc])))
        edited_h = st.data_editor(
            h, key=f"hist_editor_{fsig}", hide_index=True, width="stretch", num_rows="fixed",
            disabled=[c for c in h.columns if c not in ("realized_price_eur", "outcome", "note")],
            column_order=["first_seen_at", "client", "start_country", "start_postal", "start_city", "end_country",
                          "end_postal", "end_city", "load_date", "weight_t", "ldm", "distance_km", "price_eur",
                          "realized_price_eur", "outcome", "note", "seen_count", "last_seen_at"],
            column_config={
                "first_seen_at": st.column_config.TextColumn("Zobaczono", width="medium"),
                "last_seen_at": st.column_config.TextColumn("Ostatnio", width="medium"),
                "seen_count": st.column_config.NumberColumn("Razy", width="small"),
                "client": st.column_config.TextColumn("Zleceniodawca"),
                "start_country": st.column_config.TextColumn("Kraj zał.", width=95),
                "start_postal": st.column_config.TextColumn("Kod zał.", width=100),
                "start_city": st.column_config.TextColumn("Miasto zał."),
                "end_country": st.column_config.TextColumn("Kraj rozł.", width=100),
                "end_postal": st.column_config.TextColumn("Kod rozł.", width=105),
                "end_city": st.column_config.TextColumn("Miasto rozł."),
                "load_date": st.column_config.DateColumn("Data zał.", format="DD.MM.YYYY", width=115),
                "weight_t": st.column_config.NumberColumn("Waga (t)", format="%.2f"),
                "ldm": st.column_config.NumberColumn("LDM", format="%.2f"),
                "distance_km": st.column_config.NumberColumn("Dystans (km)", format="%.0f"),
                "price_eur": st.column_config.NumberColumn("Cena oferty (EUR)", format="%.0f"),
                "realized_price_eur": st.column_config.NumberColumn("Cena zrealizowana (EUR)", min_value=0.0,
                                                                     format="%.0f"),
                "outcome": st.column_config.SelectboxColumn("Wynik", options=OUTCOMES),
                "note": st.column_config.TextColumn("Notatka"),
            })
        s1, s2, _ = st.columns([1, 1, 3])
        if s1.button("💾 Zapisz zmiany", key="h_save", width="stretch"):
            keys = ["id", "realized_price_eur", "outcome", "note"]
            old, new = h[keys].set_index("id"), edited_h[keys].set_index("id")
            diff = (old.fillna("") != new.fillna("")).any(axis=1)
            n_changed = _store().update_history(edited_h.loc[diff.reindex(edited_h["id"]).values, keys])
            st.toast(f"Zapisano zmiany w historii ({n_changed}).", icon="💾")
        s2.download_button("⬇️ Pobierz CSV", lambda: _safe_csv(h),     # tworzone dopiero po kliknięciu
                           file_name="historia_ofert.csv", mime="text/csv", width="stretch")


with tab_data:
    render_history()

def _no_data_tabs(reason: str, tabs: tuple = ()) -> None:
    for t in (tabs or (tab_orders, tab_start, tab_variants, tab_ftl)):
        with t:
            if t is tab_orders:
                for level, msg in input_problems:
                    getattr(st, level)(msg)
            empty_state("📥", reason)


# ------------------------------------------------------------ współpraca z Kalkulatorem (osobna aplikacja)
# ------------------------------------------------ usuwanie zleceń i wariantów z wyszukiwania (do końca danej analizy)
def _removed_state(aid) -> dict:
    """Co użytkownik usunął z wyszukiwania w bieżącej analizie: numery zleceń i warianty (zestaw zleceń). Nowa analiza = czysta lista."""
    r = st.session_state.get("removed")
    if not r or r["aid"] != aid:
        r = st.session_state["removed"] = {"aid": aid, "orders": [], "variants": []}
    return r


def _variant_set(order_ids) -> str:
    """Klucz wariantu do usuwania: zestaw zleceń (kolejność punktów wybiera optymalizator, więc nie jest częścią klucza)."""
    return "+".join(sorted(order_ids))


def _remove_cb(aid, order_ids=(), variant_sets=()) -> None:
    r = _removed_state(aid)
    r["orders"] = sorted(set(r["orders"]) | set(order_ids))
    r["variants"] = sorted(set(r["variants"]) | set(variant_sets))
    mine = st.session_state.get("manual_variants")
    if mine:                                                  # usunięty wariant albo zlecenie znika też z ręcznie zmienionych wariantów
        st.session_state["manual_variants"] = [m for m in mine if _variant_set(m["ids"]) not in set(variant_sets) and not (set(m["ids"]) & set(order_ids))]


def _recompute_cb() -> None:
    """„Ponów obliczenia”: przypięte zlecenia stają się obowiązkowe w wyszukiwaniu, a ranking jest liczony od nowa (razem z ręcznie zmienionymi wariantami)."""
    st.session_state["fixed_applied"] = frozenset(st.session_state.get("fixed_pending", ()))
    st.session_state.pop("ranked", None)
    st.session_state.pop("ranked_ftl", None)


def _restore_cb(aid, order_ids=None, variant_sets=None) -> None:
    """Przywraca wskazane zlecenia/warianty; bez argumentów - wszystko."""
    r = _removed_state(aid)
    if order_ids is None and variant_sets is None:
        r["orders"], r["variants"] = [], []
        return
    r["orders"] = [i for i in r["orders"] if i not in set(order_ids or ())]
    r["variants"] = [x for x in r["variants"] if x not in set(variant_sets or ())]


def _stop_early() -> None:
    """Zatrzymuje skrypt (brak danych albo wyników); stan roboczy zapisujemy przed zatrzymaniem."""
    _ws_save()
    st.stop()


def _save_pool(df: pd.DataFrame) -> None:
    """Zlecenia z bieżącego wyszukiwania zapisujemy w bazie (pod nazwą formatu konta) - Kalkulator dodaje z nich zlecenia do tras.
    Zapis tylko po zmianie zestawu zleceń lub cen."""
    sig = (st.session_state.get("fmt_active"), tuple(df["id"]), tuple(df["price_eur"].round(2)))
    if st.session_state.get("ws_pool_sig") != sig:
        _store().save_pool(st.session_state.get("fmt_active", DEFAULT_FORMAT), df)
        st.session_state["ws_pool_sig"] = sig


def _unlocated_codes(bad: pd.DataFrame, geocoder: Geocoder) -> None:
    """Które kody pocztowe nie zostały ustalone dokładnie: lista, ponowna próba i ręczne podanie współrzędnych."""
    found: dict[tuple, dict] = {}
    for side in ("start", "end"):
        for r in bad.itertuples():
            src = getattr(r, f"{side}_geo")
            if src in ("kraj", "prefiks"):
                d = found.setdefault((getattr(r, f"{side}_country"), getattr(r, f"{side}_postal")),
                                     {"src": src, "ids": [], "city": getattr(r, f"{side}_city") or ""})
                d["ids"].append(r.id)
    n_center = sum(1 for d in found.values() if d["src"] == "kraj")
    def pl(n: int, one: str, few: str, many: str) -> str:
        return one if n == 1 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many

    st.warning(f"{len(found)} {pl(len(found), 'kod pocztowy', 'kody pocztowe', 'kodów pocztowych')} nie udało się ustalić "
               f"dokładnie (dotyczy {len(bad)} {pl(len(bad), 'oferty', 'ofert', 'ofert')}): {n_center} dostało środek kraju, "
               "reszta przybliżenie z podobnych kodów. Odległości i trasy tych ofert są przybliżone. Poniżej zobaczysz, "
               "które to kody - możesz ponowić próbę albo podać współrzędne ręcznie.")
    with st.expander(f"📍 Kody bez dokładnej lokalizacji ({len(found)})", expanded=len(found) <= 12):
        tbl = pd.DataFrame([{"Kraj": c, "Kod": p, "Miejscowość": d["city"], "Zlecenia": ", ".join(dict.fromkeys(d["ids"])),
                             "Użyto": "środek kraju" if d["src"] == "kraj" else "przybliżone z podobnych kodów"}
                            for (c, p), d in found.items()])
        st.dataframe(tbl, hide_index=True, width="stretch")
        c1, c2 = st.columns([1, 3])
        if c1.button("🔁 Spróbuj ustalić ponownie", key="geo_retry",
                     help="Zdejmuje wstrzymanie usług (po chwilowych błędach sieci) i pyta o te kody od nowa."):
            geocoder.reset_failures()
            st.rerun()
        c2.caption("Jeśli kod jest na pewno poprawny, a usługi go nie znają, wpisz współrzędne (np. z mapy Google: "
                   "prawy klik na miejscu → pierwsza linia z liczbami). Zapamiętujemy je na stałe.")
        man = st.data_editor(
            pd.DataFrame({"Kraj": [c for c, _ in found], "Kod": [p for _, p in found],
                          "Szerokość": [None] * len(found), "Długość": [None] * len(found)}),
            key="geo_manual", hide_index=True, width="stretch", num_rows="fixed", disabled=["Kraj", "Kod"],
            column_config={"Szerokość": st.column_config.NumberColumn("Szerokość (lat)", min_value=-90.0, max_value=90.0, format="%.5f"),
                           "Długość": st.column_config.NumberColumn("Długość (lon)", min_value=-180.0, max_value=180.0, format="%.5f")})
        if st.button("💾 Zapisz podane współrzędne", key="geo_manual_save"):
            n, bad = 0, 0
            for r in man.itertuples():
                if pd.notna(r.Szerokość) and pd.notna(r.Długość):
                    try:
                        geocoder.set_manual(r.Kraj, r.Kod, r.Szerokość, r.Długość)
                        n += 1
                    except ValueError as e:
                        st.error(f"{r.Kraj} {r.Kod}: {e}")
                        bad += 1
            if n and not bad:
                st.rerun()
            st.info("Wpisz szerokość i długość w tabeli, aby zapisać współrzędne.")


if not analysis:
    with tab_data:
        with st.expander("ℹ️ Jak to działa", expanded=True):
            st.markdown(
                "1. **Wklej oferty** z giełdy (lub kliknij *Wczytaj przykład*) i naciśnij **Szukaj doładunków**.\n"
                "2. **Sprawdź zlecenia** - popraw błędy, uzupełnij brakujące ceny.\n"
                "3. **Podaj start pojazdu** (kod pocztowy) i ewentualne **punkty dodatkowe** - lub pomiń.\n"
                "4. **Wybierz wariant** z listy najlepszych doładunków (zakładka „Warianty i trasa”): jego trasa jest na mapie "
                "niebieska, pozostałe szare. Dopracuj ją, przeciągając fragment linii - koszty przeliczą się same.")
    _no_data_tabs("Najpierw wczytaj oferty w zakładce „Dane”.")
    _stop_early()

if parsed.empty:
    for t in (tab_data, tab_orders):
        with t:
            source_notes(src_report, analysis.get("errors", []))
            st.error("Nie rozpoznano żadnych zleceń. W danych muszą być kody w formacie „kraj kod” "
                     "(np. FR 77140, GB G1 1) dla miejsca załadunku i rozładunku każdej oferty.")
    _no_data_tabs("Nie rozpoznano żadnych zleceń - sprawdź dane w zakładce „Dane”.")
    _stop_early()

# --------------------------------------------------------- krok 2: zlecenia
with tab_orders:
    step(2, "Sprawdź zlecenia",
         f"{'Wczytano zapisaną tabelę „' + st.session_state['loaded_name'] + '”: ' if st.session_state.get('loaded_name') else 'Rozpoznano '}"
         f"{len(parsed)} ofert (źródło: {', '.join(sorted(set(parsed['source'])) or ['—'])}). "
         "Kliknij komórkę, aby poprawić wartość; wiersze można dodawać i usuwać. Zmiany od razu wchodzą do wyników.")
    source_notes(src_report, analysis.get("errors", []))
    if analysis.get("note"):
        st.success(analysis["note"])
    if st.session_state.get("work_for") != analysis["id"]:       # nowa analiza: nowy zbiór roboczy
        st.session_state.work = parsed.reset_index(drop=True)
        st.session_state.work_for = analysis["id"]
        st.session_state.pop("fsig", None)
        st.session_state.pop("last_view", None)
    work = st.session_state.work

    aid = analysis["id"]
    show_details = st.toggle("Pokaż szczegóły ofert (pojazdy, nadwozie, dodatki, opis)", key=f"details_{aid}")
    f1, f2, f3 = st.columns([2, 2, 1])
    c1, c2 = st.columns(2)
    flt_from = c1.text_input("Kod załadunku (początek)", key=f"flt_from_{aid}", placeholder="np. DE 20, FR 77, PL",
                             help="Szukanie po kodzie pocztowym - wygodne, gdy z giełdy nie kopiuje się nazwa "
                                  "zleceniodawcy. Kilka kodów rozdziel przecinkiem; wystarczy początek kodu, "
                                  "z krajem (DE 20) lub bez (20095).")
    flt_to = c2.text_input("Kod rozładunku (początek)", key=f"flt_to_{aid}", placeholder="np. PL 00, GB M",
                           help="Jak obok, ale dla miejsca rozładunku.")
    sel_clients = f1.multiselect("Filtr: zleceniodawca", sorted(set(work["client"].dropna()) - {""}),
                                 key=f"flt_clients_{aid}", placeholder="Wszyscy", help="Pokazuje tylko zlecenia wybranych zleceniodawców.")
    q = f2.text_input("Szukaj (zleceniodawca, miasto, kod, nr)", key=f"flt_q_{aid}")
    only_np = f3.checkbox("Tylko bez ceny", key=f"flt_np_{aid}")
    fsig = (tuple(sel_clients), q, only_np, flt_from, flt_to)
    if st.session_state.get("fsig") != fsig:          # zmiana filtra: zatwierdź poprawki z poprzedniego widoku
        last = st.session_state.get("last_view")
        if last is not None:
            work = merge_edits(work, last["ids"], last["edited"])
            st.session_state.work = work
        st.session_state.fsig = fsig
    view = filter_orders(work, sel_clients, q, only_np, flt_from, flt_to)
    if len(view) < len(work):
        st.caption(f"Widok: {len(view)} z {len(work)} zleceń. Filtry zmieniają tylko widok tabeli - "
                   "do szukania doładunków trafiają wszystkie zlecenia.")
    edited = st.data_editor(
        view, key=f"orders_{aid}_{abs(hash(fsig))}", num_rows="dynamic", width="stretch", hide_index=True,
        disabled=["id", "source", "status", "defaults_used"],
        column_order=["id", "source", "client", "start_country", "start_postal", "start_city", "end_country",
                      "end_postal", "end_city", "load_date", "unload_date", "weight_t", "ldm", "distance_km",
                      "price_eur", "load_type", "status", "defaults_used",
                      *(["load_from", "load_to", "unload_from", "unload_to", "vehicles", "body", "extras", "description"]
                        if show_details else [])],
        column_config={
            "id": st.column_config.TextColumn("Nr", width=70),
            "source": st.column_config.TextColumn("Źródło", width="small"),
            "client": st.column_config.TextColumn("Zleceniodawca", width="medium"),
            "start_country": st.column_config.TextColumn("Kraj zał.", width=95),
            "start_postal": st.column_config.TextColumn("Kod zał.", width=100),
            "start_city": st.column_config.TextColumn("Miasto zał."),
            "end_country": st.column_config.TextColumn("Kraj rozł.", width=100),
            "end_postal": st.column_config.TextColumn("Kod rozł.", width=105),
            "end_city": st.column_config.TextColumn("Miasto rozł."),
            "load_date": st.column_config.DateColumn("Data zał.", format="DD.MM.YYYY"),
            "unload_date": st.column_config.DateColumn("Data rozł.", format="DD.MM.YYYY", width=120),
            "load_from": st.column_config.DatetimeColumn("Okno zał. od", format="DD.MM HH:mm",
                                                         help="Początek okna załadunku (00:00 = tylko data)."),
            "load_to": st.column_config.DatetimeColumn("Okno zał. do", format="DD.MM HH:mm",
                                                       help="Koniec okna załadunku (23:59 = tylko data)."),
            "unload_from": st.column_config.DatetimeColumn("Okno rozł. od", format="DD.MM HH:mm"),
            "unload_to": st.column_config.DatetimeColumn("Okno rozł. do", format="DD.MM HH:mm"),
            "weight_t": st.column_config.NumberColumn("Waga (t)", min_value=0.0, max_value=40.0, format="%.2f", width=90),
            "ldm": st.column_config.NumberColumn("LDM", min_value=0.0, max_value=cargo.max_ldm, format="%.2f", width=80),
            "distance_km": st.column_config.NumberColumn("Dystans (km)", min_value=0.0, format="%.0f"),
            "price_eur": st.column_config.NumberColumn("Cena (EUR)", min_value=0.0, format="%.0f", width=105),
            "load_type": st.column_config.TextColumn("Typ", width="small", help="FTL = cały pojazd, LTL = ładunek częściowy."),
            "vehicles": st.column_config.TextColumn("Pojazdy"),
            "body": st.column_config.TextColumn("Nadwozie"),
            "extras": st.column_config.TextColumn("Dodatki"),
            "description": st.column_config.TextColumn("Opis oferty"),
            "status": st.column_config.TextColumn("Status", width="small"),
            "defaults_used": st.column_config.TextColumn(
                "Uwagi", help="Uzupełnione wartości domyślne, przeliczenia walut i ostrzeżenia o danych."),
        },
    )
    st.session_state.last_view = {"ids": view["id"].tolist(), "edited": edited}
    orders = clean_edited(merge_edits(work, view["id"].tolist(), edited), cargo.max_ldm, cargo.max_weight_t)
    if not orders.empty:
        st.session_state.current_orders = orders.copy()       # baza do „Dopisz do wczytanych” (z ręcznymi poprawkami)
    if orders.empty:
        st.warning("Brak poprawnych wierszy - potrzebne są kraj i kod pocztowy załadunku oraz rozładunku.")
        _no_data_tabs("Brak poprawnych zleceń - uzupełnij tabelę w zakładce „Zlecenia”.", (tab_start, tab_variants, tab_ftl))
        _stop_early()

    with st.form("save_orders_form", border=False):
        f1, f2, f3 = st.columns([3, 2, 1.4])
        save_name = f1.text_input("Nazwa tabeli", key="save_name", placeholder="np. Tydzień 42 - Francja → UK",
                                  help="Zapisuje tabelę z Twoimi poprawkami; można ją później wczytać w kroku 1.")
        overwrite = f2.checkbox("Nadpisz, jeśli nazwa już istnieje", key="save_overwrite")
        save_clicked = f3.form_submit_button("💾 Zapisz tabelę", width="stretch")
    if st.session_state.get("save_flash"):
        st.success(st.session_state.pop("save_flash"))
    if save_clicked:
        try:
            saved_as = _store().save_orders(save_name, orders, overwrite=overwrite)
            st.session_state.loaded_name = saved_as
            # lista „Zapisane tabele” leży wyżej na stronie i była już narysowana: odświeżamy, żeby nowa tabela
            # była od razu widoczna (inaczej wyglądało to tak, jakby zapis się nie udał)
            st.session_state.save_flash = f"Zapisano tabelę „{saved_as}” ({len(orders)} zleceń)."
            st.rerun()
        except NameExists:
            st.warning(f"Tabela „{save_name.strip()}” już istnieje - zaznacz „Nadpisz” albo wybierz inną nazwę.")
        except InvalidName as e:
            st.warning(str(e))
    # usunięte ręcznie zlecenia znikają z wyszukiwania (przed oceną duplikatów: bliźniacza oferta może wtedy wejść na ich miejsce)
    removed = _removed_state(analysis["id"])
    if removed["orders"]:
        orders = orders[~orders["id"].isin(removed["orders"])].reset_index(drop=True)
        if orders.empty:
            st.warning("Usunięto wszystkie zlecenia z wyszukiwania.")
            st.button("♻️ Przywróć usunięte zlecenia", key="restore_all_empty", on_click=_restore_cb, args=(analysis["id"],))
            _no_data_tabs("Wszystkie zlecenia usunięto z wyszukiwania - przywróć je w zakładce „Zlecenia”.", (tab_start, tab_variants))
            _stop_early()
    # ceny (z oferty / szacunkowe), kwalifikacja ofert dla zestawu, duplikaty, położenie (tylko dla ofert, które wejdą do wyszukiwania), limit
    # szacunku i zysk pojedynczych zleceń - jedna funkcja wspólna z nowym Symulatorem (React); kosztowne kroki (kwalifikacja i duplikaty
    # po położeniu) są pamiętane, dopóki dane i ustawienia się nie zmienią
    geocoder = _geocoder(analysis["online"])
    geo_bar: list = []

    def _geo_progress(done: int, total: int) -> None:
        if not geo_bar:
            geo_bar.append(st.progress(0.0, text="Ustalanie położenia kodów pocztowych…"))
        geo_bar[0].progress(min(done / max(total, 1), 1.0), text=f"Kody pocztowe: {done}/{total}")

    orders, use, geo_stats = analyze_orders(orders, price_rules, use_est, fleet, dup_params, cost, est_ratio, geocoder,
                                            progress=_geo_progress, classify=_classify, geo_dups=_geo_dups, short=short,
                                            cargo=cargo, min_offer_eur=min_offer)
    for bar in geo_bar:
        bar.empty()

    n_use = int(use.sum())
    cards([("Wczytane oferty", f"{len(orders)}", None, "", "Ile ofert jest w tabeli."),
           ("Weszło do wyszukiwania", f"{n_use}", f"{n_use / max(len(orders), 1):.0%} ofert", "accent",
            "Oferty pasujące do zestawu, z ceną (z oferty albo szacunkową)."),
           ("Wykluczone", f"{len(orders) - n_use}", None, "", "Oferty, które nie wejdą do wariantów (powody poniżej).")])
    if n_use < len(orders):
        reasons = Counter(r.split(":")[0] if r.startswith("bez ceny") else "duplikat" if r.startswith("duplikat") else r
                          for why in orders.loc[~use, "exclusion"] for r in split_reasons(why))
        st.caption("Wykluczone (oferta może mieć kilka powodów): " +
                   "; ".join(f"{r} - {n}" for r, n in reasons.most_common()) +
                   ". Warunki zmienisz w panelu bocznym („Dopasowanie ofert do zestawu”, „Ceny szacunkowe”).")
    est_rows = orders[orders["price_kind"] == "szacunek"]
    if len(est_rows):
        by_rule = est_rows["price_rule"].value_counts()
        st.warning(f"💡 **{len(est_rows)} ofert ma cenę szacunkową** (nie z oferty): " + "; ".join(f"{r or '—'} - {n}" for r, n in by_rule.items())
                   + ". Dokładny opis wyliczenia każdej ceny jest w tabeli „Szczegóły” (kolumna „Uzasadnienie ceny”); reguły zmienisz w panelu bocznym („Ceny szacunkowe”).")
    heavy_rows = orders[orders["heavy"]] if "heavy" in orders.columns else orders.iloc[0:0]
    if len(heavy_rows):
        n_recalc = int(heavy_rows["ldm_orig"].notna().sum())
        _n = len(heavy_rows)
        _verb = "zlecenie ma" if _n == 1 else "zlecenia mają" if 2 <= _n % 10 <= 4 and not 12 <= _n % 100 <= 14 else "zleceń ma"
        st.info(f"⚖️ **{_n} {_verb} dużo ton na 1 LDM** (więcej niż {_num_pl(cargo.warn_t_per_ldm)} t/LDM): "
                + ", ".join(heavy_rows["id"].astype(str).head(15)) + ("…" if len(heavy_rows) > 15 else "")
                + ". Takie oferty **nie są wykluczane**, tylko oznaczone (jasna czerwień przy wadze i LDM w tabeli zleceń wariantu)."
                + (f" W {n_recalc} z nich waga nie zgadzała się z LDM, więc LDM przeliczono (1 LDM = {_num_pl(cargo.t_per_ldm)} t: LDM = tony ÷ {_num_pl(cargo.t_per_ldm)}); "
                   "wartość z oferty jest w tabeli „Szczegóły” (kolumna „LDM z oferty”)." if n_recalc else ""))
    _bad_dates = orders[orders["date_issue"]] if "date_issue" in orders.columns else orders.iloc[0:0]
    if len(_bad_dates):
        st.warning(f"📅 **{len(_bad_dates)} ofert ma datę rozładunku przed datą załadunku** (najpewniej błąd danych z giełdy): "
                   + ", ".join(_bad_dates["id"].astype(str).head(15)) + ("…" if len(_bad_dates) > 15 else "")
                   + ". Oferty **nie są wykluczane** - wchodzą do wyszukiwania (numer zlecenia na jasnoczerwonym tle w tabeli zleceń wariantu), a data rozładunku jest pomijana "
                   "przy sprawdzaniu okien czasowych. Sprawdź daty w ofercie.")
    _swapped = orders[orders["swapped"]] if "swapped" in orders.columns else orders.iloc[0:0]
    if len(_swapped):
        st.warning(f"🔁 **{len(_swapped)} ofert miało zamienioną wagę i LDM** (LDM ponad limit zestawu, a waga mieści się w limicie LDM, np. „24 LDM / 13,6 t”): "
                   + ", ".join(_swapped["id"].astype(str).head(15)) + ("…" if len(_swapped) > 15 else "")
                   + ". Wartości zamieniono miejscami i zaznaczono na jasnoczerwono (waga i LDM w tabeli zleceń wariantu). Wyłączysz to w panelu bocznym („Ładunek i limity naczepy”).")
    if n_use and not orders.loc[use, "geo_precise"].all():
        _unlocated_codes(orders[use & ~orders["geo_precise"]], geocoder)
    with st.expander("Szczegóły: kwalifikacja ofert, ceny szacunkowe, dystans i zysk pojedynczych zleceń"):
        st.dataframe(
            orders[["id", "client", "start_postal", "end_postal", "weight_t", "ldm", "ldm_orig", "t_per_ldm", "price_eur", "price_used_eur", "price_kind",
                    "price_rule", "price_note", "exclusion", "dup_also", "distance_km", "distance_est_km", "profit_single_eur"]],
            width="stretch", hide_index=True,
            column_config={"id": "Nr", "client": "Zleceniodawca", "start_postal": "Kod zał.", "end_postal": "Kod rozł.",
                           "weight_t": st.column_config.NumberColumn("Waga (t)", format="%.2f"),
                           "ldm": st.column_config.NumberColumn("LDM", format="%.2f", help="LDM po przeliczeniu wg wagi (1 LDM = 1,75 t), gdy waga nie zgadzała się z LDM."),
                           "ldm_orig": st.column_config.NumberColumn("LDM z oferty", format="%.2f", help="Wartość z oferty - tylko gdy LDM przeliczono wg wagi."),
                           "t_per_ldm": st.column_config.NumberColumn("t/LDM", format="%.2f"),
                           "price_eur": st.column_config.NumberColumn("Cena oferty (EUR)", format="%.0f"),
                           "price_used_eur": st.column_config.NumberColumn("Cena użyta (EUR)", format="%.0f"),
                           "price_kind": "Cena z", "price_rule": "Reguła szacunku", "price_note": "Uzasadnienie ceny",
                           "exclusion": "Powód wykluczenia", "dup_also": st.column_config.TextColumn("Też na (duplikaty)", help="Oferta została, a te oferty (ze źródłem) zostały wykluczone jako jej duplikaty - to samo zlecenie na drugiej giełdzie."),
                           "distance_km": "Dystans z oferty (km)",
                           "distance_est_km": "Dystans szac. (km)",
                           "profit_single_eur": st.column_config.NumberColumn("Zysk samodzielnie (EUR)", format="%.0f")})

with tab_orders:
    st.write("")
    next_button("Dalej: start i punkty dodatkowe →", 2, "next_2")

orders_opt = orders[use].assign(price_eur=orders.loc[use, "price_used_eur"])    # cena z oferty lub szacunkowa
_save_pool(orders_opt)
client_map = dict(zip(orders["id"], orders["client"].fillna("")))
est_ids = set(orders.loc[orders["price_kind"] == "szacunek", "id"])
price_map = dict(zip(orders["id"], orders["price_used_eur"]))
# ---------------------------------------------------- start pojazdu
with tab_start:
    step(3, "Start pojazdu i punkty dodatkowe", "Wszystkie warianty liczone są od miejsca startu: dojazd na pierwszy "
         "załadunek to puste kilometry w kosztach i zysku. Zostaw kod pusty, aby liczyć od pierwszego załadunku. "
         "Ten krok jest opcjonalny.")
    o1, o2, o3 = st.columns([1, 2, 4])
    o_country = o1.text_input("Kraj", key="origin_country", max_chars=2,
                              help="Dwuliterowy kod kraju, np. PL, DE, FR.").strip().upper()
    o_postal = o2.text_input("Kod pocztowy startu", key="origin_postal", placeholder="np. 62-800",
                             help="Kod pocztowy miejsca, w którym pojazd jest wolny.").strip()
    origin = None
    if o_postal:
        if len(o_country) != 2:
            o3.warning("Podaj dwuliterowy kod kraju (np. PL).")
        else:
            geocoder.prefetch([(o_country, o_postal)])
            o_lat, o_lon, o_src = geocoder.locate(o_country, o_postal)
            geocoder.save()
            origin = Stop(order_id="START", kind="S", country=o_country, postal=o_postal, city="",
                          lat=float(o_lat), lon=float(o_lon))
            if o_src in ("kraj", "prefiks"):
                o3.warning(f"Nie udało się dokładnie zlokalizować kodu {o_country} {o_postal} - użyto "
                           f"{'środka kraju' if o_src == 'kraj' else 'przybliżenia z podobnych kodów'}, więc dojazd jest "
                           "przybliżony. Sprawdź kod lub połączenie z internetem (zakładka „Dane”: „Sprawdź kod pocztowy”).")
            else:
                o3.success(f"Start: {o_country} {o_postal} ({o_lat:.2f}, {o_lon:.2f}).")
    s1, s2, s3 = st.columns([3, 2, 2])
    start_manual = s1.checkbox("Podaj datę i godzinę wyjazdu pojazdu", key="start_manual",
                               help="Bez tego pojazd rusza „automatycznie”: dokładnie tak, żeby zdążyć na początek okna "
                                    "pierwszego załadunku. Z datą wyjazdu pojazd czeka, jeśli przyjedzie za wcześnie, "
                                    "a warianty niemieszczące się w oknach odpadają.")
    start_at = None
    if start_manual:
        sd = s2.date_input("Data wyjazdu", value=date.today(), key="start_date", format="DD.MM.YYYY")
        stm = s3.time_input("Godzina", value=dtime(8, 0), key="start_time", step=900)
        start_at = datetime.combine(sd, stm)
    st.markdown("**Punkty dodatkowe (obowiązkowe)** - miejsca, które trasa musi zahaczyć po drodze (np. magazyn, "
                "warsztat). Każdy trafia w najtańsze miejsce trasy: po starcie, przed ostatnim rozładunkiem. "
                "Opcjonalnie możesz podać **własny ładunek** zbierany w tym punkcie (LDM i/lub waga) oraz **miejsce "
                "zrzutu** - taki ładunek jedzie w każdym wariancie razem ze zleceniami z giełdy (mieści się w limicie "
                f"{cargo.max_ldm:g} LDM / {cargo.max_weight_t:g} t), a cena jest opcjonalna (puste = 0 EUR).".replace(".", ","))
    wp_df = st.data_editor(
        st.session_state["wp_base"],            # pusta tabela albo odtworzona po odświeżeniu strony (stała w trakcie sesji: edytor liczy zmiany względem niej)
        key=f"waypoints_editor_{st.session_state.get('editors_nonce', 0)}", num_rows="dynamic", hide_index=True, width="stretch",
        column_config={
            "Kraj": st.column_config.TextColumn("Kraj", max_chars=2, width=70, default="PL",
                                                help="Dwuliterowy kod kraju, np. PL."),
            "Kod pocztowy": st.column_config.TextColumn("Kod", width=110),
            "Opis": st.column_config.TextColumn("Opis (opcjonalnie)", width=160),
            "Ładunek LDM": st.column_config.NumberColumn("LDM", min_value=0.0, max_value=cargo.max_ldm, format="%.1f",
                                                         width=105, help="Pusty = punkt bez ładunku."),
            "Ładunek (t)": st.column_config.NumberColumn("Tony", min_value=0.0, max_value=cargo.max_weight_t, format="%.1f",
                                                         width=95, help="Pusty = wyliczone z LDM."),
            "Cena (EUR)": st.column_config.NumberColumn("Cena EUR", min_value=0.0, format="%.0f", width=105,
                                                        help="Przychód za ten ładunek; puste = 0 (własny towar)."),
            "Data odbioru": st.column_config.DateColumn("Data odbioru", format="DD.MM.YYYY", width=130,
                                                        help="Opcjonalnie. Zlecenia z giełdy w wariancie muszą mieć "
                                                             "załadunek w limicie dni od tej daty (ustawienie "
                                                             "„Maks. różnica dat załadunku”)."),
            "Zrzut: kraj": st.column_config.TextColumn("Zrzut kraj", max_chars=2, width=105,
                                                       help="Puste = ten sam kraj co punkt."),
            "Zrzut: kod": st.column_config.TextColumn("Zrzut kod", width=95,
                                                      help="Wymagany, gdy punkt ma ładunek."),
            "Zrzut: opis": st.column_config.TextColumn("Zrzut opis", width=160)})
    st.session_state["wp_out"] = wp_df
    waypoints, own_orders, wp_notes = build_extra_points(
        ({"country": r["Kraj"], "postal": r["Kod pocztowy"], "desc": r["Opis"], "ldm": r["Ładunek LDM"],
          "weight": r["Ładunek (t)"], "price": r["Cena (EUR)"], "date": r["Data odbioru"],
          "drop_country": r["Zrzut: kraj"], "drop_postal": r["Zrzut: kod"], "drop_desc": r["Zrzut: opis"]}
         for r in wp_df.to_dict("records")),
        lambda c, p: (geocoder.prefetch([(c, p)]), geocoder.locate(c, p))[1], cargo)
    geocoder.save()
    for note in wp_notes:
        st.warning(note)
    st.markdown("**Punkty posiadane** - zlecenia, które **już mamy** (przyjęte albo umówione): wpisz je tutaj, a jadą w **każdym wariancie** jako obowiązkowe, "
                "a kolejne zlecenia z giełdy są dobierane wokół nich (limit naczepy liczy się razem z nimi). Wymagane są kody załadunku i rozładunku; "
                f"puste LDM i waga = cała naczepa ({cargo.max_ldm:g} LDM / {cargo.max_weight_t:g} t limitu zestawu), puste ceny = 0 EUR.".replace(".", ","))
    owned_df = st.data_editor(
        st.session_state["owned_base"], key=f"owned_editor_{st.session_state.get('editors_nonce', 0)}", num_rows="dynamic", hide_index=True, width="stretch",
        column_config={
            "Zleceniodawca": st.column_config.TextColumn("Zleceniodawca", width=150),
            "Kraj zał.": st.column_config.TextColumn("Kraj zał.", max_chars=2, width=80, default="PL", help="Dwuliterowy kod kraju, np. PL."),
            "Kod zał.": st.column_config.TextColumn("Kod zał.", width=95),
            "Miejscowość zał.": st.column_config.TextColumn("Miejscowość zał.", width=140),
            "Kraj rozł.": st.column_config.TextColumn("Kraj rozł.", max_chars=2, width=85, help="Puste = ten sam kraj co załadunek."),
            "Kod rozł.": st.column_config.TextColumn("Kod rozł.", width=95),
            "Miejscowość rozł.": st.column_config.TextColumn("Miejscowość rozł.", width=140),
            "LDM": st.column_config.NumberColumn("LDM", min_value=0.0, max_value=cargo.max_ldm, format="%.1f", width=75),
            "Waga (t)": st.column_config.NumberColumn("Waga (t)", min_value=0.0, max_value=cargo.max_weight_t, format="%.1f", width=85),
            "Cena (EUR)": st.column_config.NumberColumn("Cena EUR", min_value=0.0, format="%.0f", width=90, help="Fracht tego zlecenia; puste = 0."),
            "Data zał.": st.column_config.DateColumn("Data zał.", format="DD.MM.YYYY", width=115,
                                                     help="Opcjonalnie. Zlecenia z giełdy w wariancie muszą mieć załadunek w limicie dni od niej."),
            "Data rozł.": st.column_config.DateColumn("Data rozł.", format="DD.MM.YYYY", width=115)})
    st.session_state["owned_out"] = owned_df
    owned_orders, owned_notes = build_owned_orders(
        ({"client": r["Zleceniodawca"], "country": r["Kraj zał."], "postal": r["Kod zał."], "city": r["Miejscowość zał."], "drop_country": r["Kraj rozł."],
          "drop_postal": r["Kod rozł."], "drop_city": r["Miejscowość rozł."], "ldm": r["LDM"], "weight": r["Waga (t)"], "price": r["Cena (EUR)"],
          "date": r["Data zał."], "unload_date": r["Data rozł."]} for r in owned_df.to_dict("records")),
        lambda c, p: (geocoder.prefetch([(c, p)]), geocoder.locate(c, p))[1], cargo)
    geocoder.save()
    for note in owned_notes:
        st.warning(note)
    if len(owned_orders):
        own_orders = pd.concat([own_orders, owned_orders], ignore_index=True) if len(own_orders) else owned_orders
    if len(waypoints) or len(own_orders):
        st.caption("Punkty dodatkowe: " + ", ".join(
            [f"📍 {w.order_id} {w.country} {w.postal} {w.city}".strip() for w in waypoints]
            + [f"📍 {o.id} {o.start_country} {o.start_postal} ({o.ldm:g} LDM"
               f"{', odbiór ' + o.load_date.strftime('%d.%m.%Y') if o.load_date else ''}) → zrzut {o.end_country} {o.end_postal}"
               + (" · posiadane" if str(o.id).startswith("O") else "") for o in own_orders.itertuples()]))
waypoints = tuple(waypoints)
if len(own_orders):                      # własne ładunki: obowiązkowe zlecenia w każdym wariancie
    orders_opt = pd.concat([orders_opt, own_orders.reindex(columns=orders_opt.columns)], ignore_index=True)
    client_map = {**client_map, **dict(zip(own_orders["id"], own_orders["client"]))}
with tab_start:
    st.write("")
    next_button("Dalej: najlepsze warianty →", 3, "next_3")
forced_ids = tuple(own_orders["id"]) if len(own_orders) else ()
origin_sig = None if origin is None else (origin.country, origin.postal, round(origin.lat, 4), round(origin.lon, 4))
sched_params = ScheduleParams(
    enabled=use_windows, speed_kmh=cost.avg_speed_kmh, max_work_h_day=cost.max_drive_h_day,
    max_drive_h_week=cost.max_drive_h_week, daily_rest_h=daily_rest, weekly_rest_h=weekly_rest,
    handling_h=cost.handling_h_per_stop, waypoint_h=cost.waypoint_stop_h, open_h=float(open_h), close_h=float(close_h),
    tolerance_h=tol_h, charge_idle_days=charge_idle, start_at=start_at, rules=cost.rules)
time_ctx = TimeCtx(sched_params, order_windows(orders_opt, sched_params))
# usunięte warianty: szukamy o tyle więcej kandydatów, ile usunięto, żeby lista znów miała komplet (na miejsce usuniętych wchodzą kolejne)
banned = frozenset(removed["variants"])
# FTL (typ z oferty albo > 11,9 LDM) ma osobny ranking: własne ładunki z punktów dodatkowych nigdy nie są dzielone na FTL/LTL
ftl_flag = is_ftl(orders_opt) & ~orders_opt["id"].isin(forced_ids)
ftl_ids = set(orders_opt.loc[ftl_flag, "id"])
# przypięte zlecenia (z ostatniego „Ponów obliczenia”) są obowiązkowe jak własne ładunki - w wyszukiwaniu LTL tylko te, które są w tej tabeli (FTL ma osobną)
fixed_applied = tuple(sorted(i for i in st.session_state.get("fixed_applied", ()) if i in set(orders_opt["id"]) and i not in forced_ids))
ltl_ids_set = set(orders_opt.loc[~ftl_flag, "id"])
candidates, stats = _search(orders_opt[~ftl_flag], cost, dataclasses.replace(opt, top_n=opt.top_n + len(banned)) if banned else opt,
                            origin, waypoints, forced_ids + tuple(i for i in fixed_applied if i in ltl_ids_set), time_ctx)
candidates = [c for c in candidates if _variant_set(c.order_ids) not in banned][:opt.top_n]
ftl_stats = {"truncated": False}
ftl_candidates: list = []
if ftl_ids:                          # warianty z co najmniej jednym FTL (resztę naczepy mogą zająć najwyżej drobne zlecenia)
    ftl_candidates, ftl_stats = _search(orders_opt, cost, dataclasses.replace(opt, top_n=opt.top_n * 4 + len(banned), allow_single=True),
                                        origin, waypoints, forced_ids + fixed_applied, time_ctx)
    ftl_candidates = [c for c in ftl_candidates if ftl_ids & set(c.order_ids) and _variant_set(c.order_ids) not in banned][:opt.top_n]



def render_ranking(tab, kind: str, candidates: list, stats: dict, title: str, hint: str, stage: int):
    """Jedna zakładka z rankingiem wariantów (ranking + mapa + opis wybranego wariantu). ``kind``: "ltl" albo "ftl" - osobne klucze
    widgetów i osobny zapamiętany ranking. Zwraca (ranking, najlepszy wynik) albo None, gdy nie ma wariantów."""
    ranked_key = "ranked" if kind == "ltl" else f"ranked_{kind}"
    with tab:
        step(stage, title, hint)
        if removed["orders"] or removed["variants"]:
            with st.expander(f"♻️ Usunięte z wyszukiwania: {len(removed['orders'])} zleceń, {len(removed['variants'])} wariantów"):
                if removed["orders"]:
                    st.write("**Zlecenia:** " + ", ".join(removed["orders"]))
                    back_o = st.multiselect("Przywróć zlecenia", removed["orders"], key=f"restore_orders_pick_{kind}")
                    st.button("♻️ Przywróć zaznaczone zlecenia", key=f"restore_orders_btn_{kind}", disabled=not back_o,
                              on_click=_restore_cb, args=(analysis["id"], back_o, ()))
                if removed["variants"]:
                    st.write("**Warianty (zestawy zleceń):** " + "; ".join(removed["variants"]))
                    back_v = st.multiselect("Przywróć warianty", removed["variants"], key=f"restore_variants_pick_{kind}")
                    st.button("♻️ Przywróć zaznaczone warianty", key=f"restore_variants_btn_{kind}", disabled=not back_v,
                              on_click=_restore_cb, args=(analysis["id"], (), back_v))
                st.button("♻️ Przywróć wszystko", key=f"restore_all_btn_{kind}", on_click=_restore_cb, args=(analysis["id"],),
                          help="Wraca do pełnej listy zleceń i wariantów; ranking przeliczy się od nowa.")
        _pend, _appl = set(st.session_state["fixed_pending"]) & set(orders_opt["id"]), set(fixed_applied)
        rc1, rc2 = st.columns([1.3, 4])
        rc1.button("🔄 Ponów obliczenia", key=f"recompute_{kind}", on_click=_recompute_cb, width="stretch",
                   help="Liczy ranking od nowa: zafixowane zlecenia (📌 w tabeli „Zlecenia w wariancie”) stają się obowiązkowe w każdym wariancie, a ręcznie zmienione "
                        "warianty (✏️) są oceniane razem z pozostałymi i wchodzą na właściwe miejsce w rankingu.")
        if _pend != _appl:
            rc2.warning("📌 Zmieniono zafixowane zlecenia - kliknij **Ponów obliczenia**, żeby ranking uwzględnił je jako obowiązkowe (do czasu odznaczenia).")
        elif _appl:
            rc2.caption(f"📌 Obowiązkowe (zafixowane) zlecenia w każdym wariancie: {', '.join(sorted(_appl))}. Odznacz zafixowanie (📌) w tabeli „Zlecenia w wariancie” i ponów obliczenia, "
                        "żeby je zwolnić.")
        elif any(m["kind"] == kind for m in st.session_state["manual_variants"]):
            rc2.caption("✏️ Ręcznie zmienione warianty zostają w rankingu; „Ponów obliczenia” przeliczy cały ranking od nowa z ich udziałem.")
        if stats["truncated"]:
            st.info("Przy tylu ofertach sprawdzono najlepsze kombinacje, a nie wszystkie możliwe (limit czasu obliczeń). "
                    "Wyniki są wiarygodne, ale żeby nie przeoczyć nic ciekawego, zawęź dane (np. filtr, mniejsze odchylenie "
                    "trasy) albo zwiększ „Maks. odchylenie” w ustawieniach.")
        if not candidates:
            st.info("Nie znaleziono doładunków spełniających warunki. Potrzeba co najmniej 2 ofert z ceną, "
                    "a ich trasy muszą mieścić się w limicie odchylenia - spróbuj go zwiększyć w ustawieniach."
                    + (" Okna czasowe są włączone: warianty muszą mieścić się w terminach z ofert, więc sprawdź datę "
                       "wyjazdu (oferty z datami w przeszłości się nie zmieszczą), tolerancję spóźnienia albo wyłącz "
                       "„Uwzględniaj okna czasowe ofert” w ustawieniach." if sched_params.enabled else "")
                    + (" Masz własny ładunek w punkcie dodatkowym: jest w każdym wariancie, więc sprawdź jego datę "
                       "odbioru (zlecenia z giełdy muszą mieć załadunek w limicie dni od niej), miejsce zrzutu i LDM."
                       if forced_ids else "")
                    + (" Zafixowane zlecenia są obowiązkowe w każdym wariancie - jeśli któreś się nie mieści z resztą albo nie ma pasujących zleceń, odznacz zafixowanie "
                       "(📌 w tabeli „Zlecenia w wariancie”) i kliknij „Ponów obliczenia”." if fixed_applied else ""))
            return None

        # ranking po trasach rzeczywistych: liczony od razu, pamiętany do zmiany danych lub ustawień
        sig = (analysis["id"], hash(orders.drop(columns=["start_geo", "end_geo"]).to_csv()), cost, opt, provider,
               valhalla_url, ors_key, truck, route_opts, top_n, origin_sig,
               tuple((w.country, w.postal, round(w.lat, 4), round(w.lon, 4)) for w in waypoints),
               hash(own_orders.to_csv()) if len(own_orders) else 0, sched_params, tuple(removed["variants"]), fixed_applied)
        cache = st.session_state.get(ranked_key)
        if not cache or cache["sig"] != sig:
            bar = st.progress(0.0, text="Wyznaczanie tras po drogach dla najlepszych wariantów…")
            cands_run = list(candidates)
            for m in st.session_state["manual_variants"]:        # ręcznie zmienione warianty biorą udział w rankingu na równi z pozostałymi
                mkey = _variant_set(m["ids"])
                if m["kind"] != kind or mkey in banned or any(_variant_set(c.order_ids) == mkey for c in cands_run):
                    continue
                mv, _why = build_variant(orders_opt, m["ids"], cost, opt, origin, waypoints, forced_ids, time_ctx)
                if mv is not None:
                    cands_run.append(mv)
            ranked = rank_by_real_routes(
                cands_run, cost, lambda x: get_route(x, []), len(cands_run), workers=4,            # wszystkie sprawdzone na drogach (do tabeli idzie pierwsze top_n, reszta tylko do podglądu „bez szacunków”)
                progress=lambda done, total: bar.progress(done / total, text=f"Trasy po drogach: {done}/{total}"),
                sched=time_ctx)
            bar.empty()
            estimated = ranked is None
            if estimated:  # routing niedostępny: ranking szacunkowy (linie proste)
                ranked = [Ranked(x, (r := route_for_variant(x, [], truck, "none", "", valhalla_url, speed, route_opts)),
                                 evaluate_route(x, r, cost, time_ctx)) for x in cands_run]
            cache = st.session_state[ranked_key] = {"sig": sig, "ranked": ranked, "estimated": estimated}
        ranked_all, estimated = cache["ranked"], cache["estimated"]
        manual_keys = {_variant_set(m["ids"]) for m in st.session_state["manual_variants"] if m["kind"] == kind}
        is_manual = lambda r: _variant_set(r.variant.order_ids) in manual_keys
        profitable = [r for r in ranked_all if r.ev["profit"] > 0 or is_manual(r)]        # ręcznie zmieniony wariant zostaje widoczny także, gdy jest stratny
        n_hidden = len(ranked_all[:top_n]) - sum(r.ev["profit"] > 0 or is_manual(r) for r in ranked_all[:top_n])
        pool = profitable or ranked_all          # stratnych wariantów nie pokazujemy (chyba że innych nie ma); pool = wszystkie sprawdzone na drogach
        ranked = pool[:top_n] + [r for r in pool[top_n:] if is_manual(r)]
        if not profitable:
            st.warning("Wszystkie znalezione warianty są stratne (zysk ≤ 0) - pokazuję je, ale warto zmienić "
                       "limity wyszukiwania albo uzupełnić ceny.")
        if estimated:
            st.warning("Silnik tras jest niedostępny - ranking jest szacunkowy (linia prosta × "
                       f"{ROAD_FACTOR}). Sprawdź ustawienia „Trasy po drogach” w panelu bocznym.")

        best = ranked[0]
        bv, bev = best.variant, best.ev
        if sched_params.enabled and not bev["schedule"].feasible:
            st.warning("⏰ Żaden z wariantów nie mieści się w oknach czasowych ofert - pokazuję najlepsze z ostrzeżeniem w "
                       "kolumnie „Harmonogram”. Zmień datę wyjazdu, zwiększ tolerancję spóźnienia albo wyłącz „Uwzględniaj "
                       "okna czasowe ofert” w ustawieniach („Terminy i czas pracy”).")
        st.markdown(f"<div class='best'><div class='big'>🏆 Najlepszy wariant: {len(bv.order_ids)} {plural(len(bv.order_ids))} "
                    f"({html.escape(' + '.join(map(str, bv.loading_order())))}) · zysk {eur(bev['profit'])} · {bev['days']:.1f} dnia · "
                    f"{eur(bev['profit'] / max(bev['days'], 1))}/dzień</div><div class='sub'>naczepa {bv.peak_ldm:.1f}/{cargo.max_ldm:g} LDM, "
                    f"{bv.peak_weight_t:.1f}/{cargo.max_weight_t:g} t{'' if estimated else ' · trasa po drogach dla ciężarówek'}. "
                    "Kliknij wiersz w tabeli, aby wybrać inny wariant.</div></div>",
                    unsafe_allow_html=True)

        # podgląd rankingu (tylko widok - nie zmienia obliczeń): ranking jest liczony z cenami szacunkowymi, więc warianty na samych cenach z ofert
        # potrafią być niżej; tu można je zobaczyć spośród wszystkich sprawdzonych na drogach
        _price = dict(zip(orders_opt["id"], orders_opt["price_eur"]))
        _firm = lambda r: r.ev["profit"] - sum(float(_price.get(i) or 0.0) for i in r.variant.order_ids if i in est_ids)
        _views = ["Zysk z szacunkami", "Zysk bez szacunków", "Tylko ceny z ofert"]
        pview = st.radio("Podgląd rankingu", _views, horizontal=True, key=f"vt_view_{kind}",
                         help="Tylko widok tabeli - ranking i obliczenia się nie zmieniają. „Zysk bez szacunków” układa wszystkie sprawdzone na drogach warianty wg zysku po "
                              "odjęciu przychodu z cen szacunkowych; „Tylko ceny z ofert” pokazuje warianty bez żadnej ceny szacunkowej. Liczbę sprawdzonych wariantów "
                              "zmienia „Dokładność” w ustawieniach.")
        if pview == _views[1]:
            ranked = sorted(pool, key=lambda r: -_firm(r))
        elif pview == _views[2]:
            ranked = [r for r in pool if r.ev["profit"] > 0 and not any(i in est_ids for i in r.variant.order_ids)]
            if not ranked:
                st.info("Wśród sprawdzonych wariantów nie ma takiego, który ma przychód wyłącznie z cen z ofert - pokazuję zwykły ranking.")
                ranked = pool[:top_n]
        if pview != _views[0]:
            st.caption(f"Podgląd: {len(ranked)} z {len(pool)} wariantów sprawdzonych na drogach. Ranking i obliczenia się nie zmieniają.")
        vclients = sorted({c for r in ranked for i in r.variant.order_ids if (c := client_map.get(i))})
        vf1, vf2, vf3 = st.columns([2, 2, 2])
        sel_vc = vf1.multiselect("Filtr: zleceniodawca w wariancie", vclients, key=f"vf_clients_{kind}", placeholder="Wszyscy",
                                 help="Pokazuje warianty, w których jest zlecenie wybranego zleceniodawcy.")
        vq = vf2.text_input("Szukaj w wariantach", key=f"vf_q_{kind}", placeholder="zleceniodawca, nr, miasto",
                           help="Szuka po zleceniodawcy, numerze zlecenia i miejscowościach w wariancie.").strip().lower()
        vcodes_txt = vf3.text_input("Kod pocztowy w wariancie", key=f"vf_codes_{kind}", placeholder="np. DE 20, FR 77",
                                    help="Warianty, w których któryś załadunek lub rozładunek zaczyna się od podanego "
                                         "kodu (z krajem lub bez). Kilka kodów rozdziel przecinkiem.")
        vcodes = parse_codes(vcodes_txt)

        def _variant_text(r) -> str:
            ids = r.variant.order_ids
            return " ".join([*ids, *(client_map.get(i, "") for i in ids),
                             *(f"{s.city} {s.postal} {s.country}" for s in r.variant.stops)]).lower()

        shown = [r for r in ranked
                 if (not sel_vc or any(client_map.get(i) in sel_vc for i in r.variant.order_ids))
                 and (not vq or vq in _variant_text(r))
                 and (not vcodes or any(code_match(x.country, x.postal, vcodes) for x in r.variant.stops if x.kind in ("L", "U")))]
        if not shown:
            st.info("Żaden wariant nie pasuje do filtra - pokazuję wszystkie.")
            shown = ranked
        elif len(shown) < len(ranked):
            st.caption(f"Widok: {len(shown)} z {len(ranked)} wariantów.")

        frame = ranked_to_frame(shown, client_map, est_ids)
        frame["Zlecenia"] = [("✏️ " if is_manual(r) else "") + z for r, z in zip(shown, frame["Zlecenia"])]           # ✏️ = wariant zmieniony ręcznie
        if pview != _views[0]:                   # w podglądzie widać też zysk po odjęciu cen szacunkowych
            frame.insert(frame.columns.get_loc("Zysk (EUR)") + 1, "Zysk bez szac. (EUR)", [round(_firm(r)) for r in shown])
        # krótsze nagłówki (jednostka w znaku): 13 kolumn musi się zmieścić bez ucinania w zwykłym oknie przeglądarki
        short = {"Zysk (EUR)": "Zysk €", "Zysk bez szac. (EUR)": "Bez szac. €", "Zysk/dzień (EUR)": "Zysk/dzień €", "Przychód (EUR)": "Przychód €", "Koszty (EUR)": "Koszty €",
                 "Dystans (km)": "Dystans km", "Cena/km (EUR)": "€/km", "Czas (dni)": "Dni"}
        money = {c: st.column_config.NumberColumn(short.get(c, c), format="%d") for c in frame.columns if "EUR" in c or "km" in c.lower()}
        # kolumny bez informacji (np. Trans.eu nie podaje zleceniodawcy) nie zajmują miejsca w tabeli
        blank = [c for c in ("Zleceniodawcy", "Ceny szac.") if (frame[c] == "—").all()]
        all_cols = st.toggle("Pokaż wszystkie kolumny tabeli", key=f"vt_all_{kind}",
                             help="Domyślnie tabela pokazuje najważniejsze kolumny: zlecenia, zysk, koszty, dystans, cena/km, czas i trasę.")
        core = ["#", "Zlecenia", "Zysk (EUR)", "Zysk bez szac. (EUR)", "Zysk/dzień (EUR)", "Przychód (EUR)", "Koszty (EUR)", "Dystans (km)",
                "Cena/km (EUR)", "Czas (dni)", "Harmonogram", "Zakończenie", "Zapełnienie (LDM)", "Trasa"]
        if (frame["Przeprawy i tunele"] != "—").any():
            core.append("Przeprawy i tunele")
        shown_cols = [c for c in frame.columns if c not in blank] if all_cols else [c for c in core if c in frame.columns]
        event = st.dataframe(_styled(frame[shown_cols], _profit_styles), width="stretch", hide_index=True, on_select="rerun", selection_mode="single-row",
                             key=f"variants_table_{abs(hash((tuple(sel_vc), vq, vcodes_txt, tuple(removed['orders']), tuple(removed['variants']))))}_{kind}", column_config={
                                 "#": st.column_config.NumberColumn("#", width="small"),
                                 "Liczba": st.column_config.NumberColumn("Liczba", width="small",
                                                                         help="Ile zleceń jedzie na naczepie."),
                                 "Zapełnienie (LDM)": st.column_config.NumberColumn("LDM", format="%.1f",
                                                                                    help="Maks. zajęte metry ładowne."),
                                 "Ładunek (t)": st.column_config.NumberColumn("Ładunek (t)", format="%.1f",
                                                                              help="Maks. masa ładunku na naczepie."),
                                 "Trasa": st.column_config.TextColumn(width="large"),
                                 "Zleceniodawcy": st.column_config.TextColumn(width="medium"),
                                 "Ceny szac.": st.column_config.TextColumn(
                                     help="Zlecenia, których cena jest szacunkowa (oferta bez ceny)."),
                                 "Przeprawy i tunele": st.column_config.TextColumn(width="large"),
                                 **money,
                                 "Czas (dni)": st.column_config.NumberColumn("Dni", format="%.1f", help="Czas trasy w dniach."),
                                 "Cena/km (EUR)": st.column_config.NumberColumn(
                                     "€/km", format="%.2f",
                                     help="Przychód ze wszystkich zleceń podzielony przez cały przejechany dystans "
                                          "(z pustymi kilometrami).")})
        st.caption(f"Sprawdzono {stats['evaluated']} kombinacji z {stats['candidates']} ofert"
                   f"{' (z ' + str(stats['eligible']) + ' kwalifikujących się - zbadano ' + str(stats['candidates']) + ' o najlepszej cenie za km)' if stats['eligible'] > stats['candidates'] else ''}; "
                   f"na drogach policzono {len(candidates)} najlepszych"
                   f"{', ukryto ' + str(n_hidden) + ' stratnych' if n_hidden and profitable else ''}. 🟢▲ załadunek, 🔴▼ rozładunek. W wariancie maks. {max_orders} zleceń, "
                   f"a zestaw nie może przekroczyć {cargo.max_ldm:g} LDM / {cargo.max_weight_t:g} t w żadnym punkcie trasy.".replace(".", ","))

        with st.expander("💾 Zapisz ranking pod nazwą / zobacz zapisane rankingi"):
            with st.form(f"save_ranking_form_{kind}", border=False):
                r1, r2, r3 = st.columns([3, 2, 1])
                rk_name = r1.text_input("Nazwa rankingu", key=f"rk_name_{kind}", placeholder="np. Ranking tydzień 42",
                                        help="Zapisuje widoczną powyżej tabelę wariantów (wartości z chwili zapisu).")
                rk_over = r2.checkbox("Nadpisz, jeśli nazwa już istnieje", key=f"rk_over_{kind}")
                rk_click = r3.form_submit_button("💾 Zapisz ranking", width="stretch")
            if rk_click:
                try:
                    st.success(f"Zapisano ranking „{_store().save_ranking(rk_name, frame, overwrite=rk_over)}”.")
                except NameExists:
                    st.warning(f"Ranking „{rk_name.strip()}” już istnieje - zaznacz „Nadpisz” albo zmień nazwę.")
                except InvalidName as e:
                    st.warning(str(e))
            saved_rk = _store().list_tables("ranking")
            if saved_rk.empty:
                st.caption("Brak zapisanych rankingów.")
            else:
                rk_info = {r.name: f"{r.name} · {r.n_rows} wariantów · {r.updated_at.replace('T', ' ')}"
                           for r in saved_rk.itertuples()}
                rk_pick = st.selectbox("Zapisane rankingi", list(rk_info), format_func=rk_info.get, key=f"rk_pick_{kind}")
                st.dataframe(_store().load_ranking(rk_pick), width="stretch", hide_index=True)
                if st.button("🗑️ Usuń ten ranking", key=f"rk_delete_{kind}"):
                    _store().delete("ranking", rk_pick)
                    st.rerun()

        selected = min(event.selection.rows[0] if event.selection.rows else 0, len(shown) - 1)    # numer wiersza w tabeli (od 0)
        v = shown[selected].variant
        vkey = _variant_key(v)
        st.session_state.setdefault("vias", {})
        st.session_state.setdefault("seen_nonce", set())
        # punkty pośrednie należą do konkretnych danych: te same numery zleceń po nowym imporcie to inne trasy
        via_key = (_stable_hash(orders_opt[["id", "start_lat", "start_lon", "end_lat", "end_lon"]].to_csv()), vkey)        # stabilny skrót: punkty pośrednie przeżywają restart
        vias = st.session_state.vias.get(via_key, [])

        step(f"Wybrany wariant #{selected + 1}", f"Trasa i koszty: {' + '.join(v.loading_order())}",
             "Przeciągnij fragment niebieskiej linii, aby zmienić przebieg trasy. Punkt pośredni przesuniesz "
             "przeciągnięciem, a usuniesz dwuklikiem. Szare linie z numerami to pozostałe warianty z tabeli.")
        v_clients = ", ".join(dict.fromkeys(c for i in v.loading_order() if (c := client_map.get(i))))
        if v_clients:
            st.caption(f"Zleceniodawcy: {v_clients}")
        own_ids = set(forced_ids)
        removable = [i for i in v.loading_order() if i not in own_ids]
        with st.expander("🗑️ Usuń zlecenia lub ten wariant z wyszukiwania"):
            st.caption("Usunięcie przelicza wszystkie warianty od nowa na zmniejszonej liście zleceń (na miejsce usuniętych wchodzą kolejne). "
                       "Możesz to cofnąć w sekcji „Usunięte z wyszukiwania” nad tabelą.")
            vkey_ui = abs(hash(vkey)) % 10 ** 8
            pick = st.multiselect("Zlecenia do usunięcia", removable, key=f"rm_pick_{vkey_ui}_{kind}",
                                  format_func=lambda i: f"{i} · {client_map.get(i) or '—'}",
                                  help="Zlecenia znikną ze wszystkich wariantów (np. oferta już nieaktualna).")
            c1, c2, c3 = st.columns(3)
            c1.button(f"🗑️ Usuń zaznaczone zlecenia ({len(pick)})", key=f"rm_orders_{vkey_ui}_{kind}", disabled=not pick,
                      on_click=_remove_cb, args=(analysis["id"], pick), width="stretch")
            c2.button("🗑️ Usuń tylko ten wariant", key=f"rm_variant_{vkey_ui}_{kind}", on_click=_remove_cb,
                      args=(analysis["id"], (), (_variant_set(v.order_ids),)), width="stretch",
                      help="Ukrywa tę kombinację zleceń; same zlecenia zostają dostępne w innych wariantach.")
            c3.button("🗑️ Usuń wariant razem ze zleceniami", key=f"rm_variant_orders_{vkey_ui}_{kind}", disabled=not removable,
                      on_click=_remove_cb, args=(analysis["id"], removable), width="stretch",
                      help="Usuwa wszystkie zlecenia tego wariantu - znikną też z innych wariantów, które ich używają.")
        with st.spinner("Wyznaczanie trasy po drogach…"):
            route = get_route(v, vias)
        ev = evaluate_route(v, route, cost, time_ctx)
        sch = ev["schedule"]

        st.markdown("<div class='chain'>" + route_chain_html(v) + "</div>", unsafe_allow_html=True)
        ghosts = ghost_routes([(f"#{i + 1}", " + ".join(r.variant.loading_order()), r.route) for i, r in enumerate(shown) if i != selected])
        event_map = route_map(v, route, vias, map_id=vkey, fit_id=vkey, height=620, key=f"map_{vkey}_{kind}", ghosts=ghosts)
        if len(shown) > 1:
            st.caption(f"Szare linie z numerami: {len(ghosts)} z {len(shown) - 1} pozostałych wariantów z tabeli"
                       + ("" if len(ghosts) == len(shown) - 1 else " (reszta nie ma trasy do narysowania)")
                       + ". Warianty jadące prawie tą samą drogą co wybrany widać jako szary obrys po bokach niebieskiej linii.")
        if event_map and event_map.get("map_id") == vkey and event_map["nonce"] not in st.session_state.seen_nonce:
            st.session_state.seen_nonce.add(event_map["nonce"])
            st.session_state.vias[via_key] = apply_edit(vias, event_map, route)
            st.rerun()
        if vias:
            st.caption(f"Punkty pośrednie: {len(vias)}. Koszty zostały przeliczone dla zmienionej trasy.")
        # komunikaty pod mapą: ich pojawienie się nie może przesuwać mapy w trakcie edycji
        if not route.has_real:
            why = f" ({route.error})" if route.error else ""
            st.warning(f"Brak routingu po drogach{why}. Trasa i koszty są orientacyjne (linia prosta × {ROAD_FACTOR}).")
        elif route.straight_legs:
            legs_txt = ", ".join(str(i + 1) for i in route.straight_legs)
            st.warning(f"Odcinki {legs_txt} (pomarańczowe, przerywane) liczone linią prostą - serwer nie wyznaczył "
                       f"drogi ({route.error}). Przeciągnij ich linię na drogę, by dodać punkt pośredni i podzielić "
                       "odcinek, albo użyj własnego serwera Valhalla.")
        else:
            st.success(f"Trasa po drogach dla ciężarówek ({route.provider}): {route.km:,.0f} km, "
                       f"{route.hours:.1f} h jazdy.")

        kpis([
            # na czerwono tylko wartości ujemne: zysk na plusie zostaje niebieski
            ("Zysk", eur(ev["profit"]), None, "accent neg" if ev["profit"] < 0 else "accent", "Przychód minus koszty operacyjne."),
            ("Przychód", eur(ev["revenue"]), None, "", "Suma cen wszystkich zleceń w wariancie."),
            ("Koszty", eur(ev["total"]), None, "", "Paliwo + myto + praca (dni × koszt dnia) + opłaty za przeprawy."),
            ("Km pełne / puste", f"{ev['loaded_km']:,.0f} / {ev['empty_km']:,.0f}".replace(",", " "),
             f"razem {ev['loaded_km'] + ev['empty_km']:,.0f} km".replace(",", " "), "",
             "Pełne: z ładunkiem. Puste: między rozładunkiem a kolejnym załadunkiem. Pod spodem suma kilometrów trasy."),
            ("Cena / km", f"{ev['revenue'] / ev['total_km']:.2f} EUR" if ev["total_km"] else "—", None, "",
             "Przychód podzielony przez cały przejechany dystans (z pustymi kilometrami)."),
            ("Czas", f"{ev['days']:.1f} dnia", f"jazda {ev['drive_h']:.1f} h", "",
             "Dni pracy wg zasad czasu pracy kierowcy (jazda 9/10 h, przerwy, doba 13 h) i odpoczynek tygodniowy."),
            ("Terminy", "✓ w oknach" if sch.feasible else f"⚠ +{sch.max_late_h:.1f} h",
             f"{sch.total_h / 24:.1f} dnia od wyjazdu", "pos" if sch.feasible else "neg",
             "Harmonogram z oknami czasowymi ofert, limitami jazdy i odpoczynkami. Czas od wyjazdu do końca ostatniego rozładunku."),
        ])
        st.caption(f"Harmonogram: wyjazd {from_h(sch.start_h):%d.%m %H:%M} → koniec {from_h(sch.end_h):%d.%m %H:%M}"
                   f" (czekanie na okna {sch.wait_h:.0f} h, odpoczynki {sch.rest_h:.0f} h)."
                   + ("" if sched_params.start_at else " Wyjazd automatyczny: pojazd rusza tak, żeby zdążyć na początek pierwszego okna."))
        st.caption(f"Koszty: paliwo {eur(ev['fuel'])} + myto {eur(ev['tolls'])} + praca {eur(ev['labor'])}"
                   f"{' + przeprawy ' + eur(ev['fees']) if ev['fees'] else ''}"
                   f"{' + czekanie ' + eur(ev['idle_cost']) + ' (' + format(ev['idle_days'], 'g') + ' dni ponad dni pracy)' if ev['idle_cost'] else ''} "
                   f"({ev['days']:.1f} dnia × {day_cost:,.0f} EUR; {handling_h:g} h na każdy załadunek i rozładunek). Naczepa: maks. {v.peak_ldm:.1f} LDM, "
                   f"{v.peak_weight_t:.1f} t.")

        with st.expander("🧰 Wyślij ten wariant do Kalkulatora (trasa auta do dalszej edycji)"):
            send_variant_ui(_store(), v, orders_opt, key=str(abs(hash((vkey, kind))) % 10 ** 8), start_at=sched_params.start_at)
        if route.notes:
            st.info("Trasę wyznaczono po uproszczeniu zapytania (" + "; ".join(route.notes) + ") - sprawdź przebieg na mapie.")
        if not sch.feasible:
            late = [f"{x.order_id} {'załadunek' if x.kind == 'L' else 'rozładunek'} (+{x.late_h:.1f} h)"
                    for x in sch.stops if x.late_h > 1e-9]
            st.warning("⏰ Ten wariant nie mieści się w oknach czasowych: " + "; ".join(late) + ". Zmień datę wyjazdu, "
                       "tolerancję spóźnienia albo wybierz inny wariant.")

        # przeprawy, płatne tunele, Szwajcaria
        crossings = ev["crossings"]
        for c in crossings:
            if c.kind in ("channel_tunnel", "channel_ferry"):
                fee = f" Doliczono {eur(channel_fee)}." if channel_fee else " Opłata nie jest wliczona (ustaw ją w panelu bocznym)."
                st.info(f"{c.icon} **Trasa przebiega przez kanał La Manche: {c.name}.**{fee}")
            elif c.kind == "ferry":
                st.info(f"{c.icon} **Trasa zawiera przeprawę promową:** {c.name}. Koszt przeprawy nie jest wliczony.")
            elif c.kind == "alpine_tunnel":
                fee = f" Doliczono {eur(tunnel_fee)}." if tunnel_fee else " Opłata nie jest wliczona (ustaw ją w panelu bocznym)."
                st.warning(f"{c.icon} **Płatny tunel w Alpach: {c.name}.**{fee}")
            elif c.kind == "switzerland":
                st.error(f"{c.icon} **Trasa przebiega przez Szwajcarię** - nie udało się jej ominąć na odcinku "
                         f"{c.leg + 1}. Przeciągnij linię na obejście (np. przez Francję lub Austrię).")
        if not crossings and route.has_real:
            st.caption("Na trasie nie wykryto przepraw promowych ani płatnych tuneli alpejskich "
                       "(wykrywanie na podstawie przebiegu trasy, przybliżone).")

        est_in = [i for i in v.loading_order() if i in est_ids]
        if est_in:
            _firm = ev["profit"] - sum(price_map[i] for i in est_in)
            st.warning(f"Przychód zawiera ceny szacunkowe: {', '.join(est_in)} "
                       f"({eur(sum(price_map[i] for i in est_in))} z {eur(ev['revenue'])}). Zysk bez cen szacunkowych: {eur(_firm)}{' 🔴' if _firm < 0 else ''}. "
                       "Zweryfikuj je przed ofertą.")

        sub_steps, sub_orders = st.tabs(["Przebieg krok po kroku", "Zlecenia w wariancie"])
        with sub_steps:
            stops_df = stop_table(v, route, orders_opt, sch)
            if (stops_df["Zleceniodawca"] == "—").all():
                stops_df = stops_df.drop(columns="Zleceniodawca")
            st.dataframe(stops_df, width="stretch", hide_index=True, column_config={
                "Krok": st.column_config.TextColumn("Krok", width=55, help="S = start pojazdu; kolejne punkty trasy mają numery 1, 2, 3…"),
                "Operacja": st.column_config.TextColumn("Operacja", width=120),
                "Zlecenie": st.column_config.TextColumn("Zlecenie", width=80),
                "Miejsce": st.column_config.TextColumn("Miejsce", width=150),
                "Data": st.column_config.TextColumn("Data", width=60),
                "Przyjazd": st.column_config.TextColumn("Przyjazd", width=100),
                "Okno": st.column_config.TextColumn("Okno", width=150, help="Okno załadunku/rozładunku z oferty."),
                "Status": st.column_config.TextColumn("Status", width=210),
                "Odpoczynek w drodze": st.column_config.TextColumn("Odpoczynek", width=95, help="Odpoczynki w drodze do tego punktu."),
                "Koniec obsługi": st.column_config.TextColumn("Koniec obsługi", width=105),
                "Ładunek": st.column_config.TextColumn("Ładunek", width=135,
                                                       help="Ile ładunku zlecenia jest brane lub zostawiane w tym punkcie."),
                "Na naczepie po": st.column_config.TextColumn(
                    "Na naczepie po", width=135, help=f"Zajęte miejsce i masa po tej operacji (limit {cargo.max_ldm:g} LDM / {cargo.max_weight_t:g} t).".replace(".", ",")),
                "Do następnego": st.column_config.TextColumn("Do następnego", width=130,
                                                             help="Odcinek po drogach do kolejnego punktu."),
                "Od startu (km)": st.column_config.NumberColumn("Od startu (km)", format="%d", width=90)})

            # ---- edycja zleceń wariantu: 📌 = zlecenie obowiązkowe (do odznaczenia), „Usuń” / „Dodaj” zmieniają skład wariantu na stałe (ranking liczy „Ponów obliczenia”)
            st.markdown("**Zlecenia w wariancie - edycja**")
            st.caption("📌 **Zafixowane** zlecenie jest obowiązkowe w każdym wariancie, dopóki go nie odznaczysz (zmianę wprowadza „Ponów obliczenia” nad rankingiem). "
                       "**Usuń** i **Dodaj** zmieniają skład tego wariantu: trasa, koszty i zysk liczą się od razu, a ranking nie jest przestawiany, dopóki nie klikniesz "
                       "„Ponów obliczenia”. Wariant zmieniony ręcznie ma ✏️ i zostaje w rankingu.")
            _mandatory = set(forced_ids)
            _base_key = (vkey, st.session_state.get("vo_nonce", 0), kind)
            _vb = st.session_state.get("vo_base")
            if not _vb or _vb[0] != _base_key:               # tabela edytora jest stała, dopóki wariant się nie zmieni (edytor liczy zmiany względem niej)
                _src = order_table(v, orders_opt, est_ids)[["Zlecenie", "Zleceniodawca", "Kody do wyszukania", "LDM", "Waga (t)", "Cena (EUR)"]].copy()
                _src.insert(0, "📌", [i in st.session_state["fixed_pending"] or i in _mandatory for i in _src["Zlecenie"]])
                _src.insert(1, "Usuń", False)
                _vb = st.session_state["vo_base"] = (_base_key, _src)
            _edited = st.data_editor(
                _vb[1], key=f"vo_{vkey_ui}_{kind}_{_base_key[1]}", hide_index=True, width="stretch", num_rows="fixed",
                disabled=[c for c in _vb[1].columns if c not in ("📌", "Usuń")],
                column_config={"📌": st.column_config.CheckboxColumn("📌 Zafixowane", width=105, help="Zafixowane = obowiązkowe w każdym wariancie, do odznaczenia. "
                                                                                           "Własne i posiadane zlecenia są obowiązkowe zawsze."),
                               "Usuń": st.column_config.CheckboxColumn("Usuń", width=55, help="Zaznacz i kliknij „Zapisz zmiany w wariancie”."),
                               "Zlecenie": st.column_config.TextColumn("Zlecenie", width=70),
                               "Zleceniodawca": st.column_config.TextColumn("Zleceniodawca", width=140),
                               "Kody do wyszukania": st.column_config.TextColumn("Kody", width=160),
                               "LDM": st.column_config.NumberColumn("LDM", format="%.1f", width=55),
                               "Waga (t)": st.column_config.NumberColumn("Waga (t)", format="%.1f", width=70),
                               "Cena (EUR)": st.column_config.NumberColumn("Cena (EUR)", format="%d", width=85)})
            _here = [str(i) for i in _edited["Zlecenie"]]
            st.session_state["fixed_pending"] = (set(st.session_state["fixed_pending"]) - set(_here)) | {i for i, f in zip(_here, _edited["📌"]) if f and i not in _mandatory}
            _to_remove = [i for i, f in zip(_here, _edited["Usuń"]) if f]
            _fixed_now = set(st.session_state["fixed_pending"])
            _others = [i for i in orders_opt["id"] if i not in set(v.order_ids)]
            _others = [i for i in _others if i in _fixed_now] + [i for i in _others if i not in _fixed_now]          # najpierw zafixowane (do wdrożenia), potem reszta
            _by_id = orders_opt.set_index("id")
            _add = st.multiselect("➕ Dodaj zlecenia z wyszukiwania do tego wariantu (zafixowane 📌 są na początku listy)", _others, key=f"vo_add_{vkey_ui}_{kind}_{_base_key[1]}",
                                  format_func=lambda i: f"{'📌 zafixowane · ' if i in _fixed_now else ''}{i} · {client_map.get(i) or '—'} · {_by_id.at[i, 'start_country']} {_by_id.at[i, 'start_postal']} → "
                                                        f"{_by_id.at[i, 'end_country']} {_by_id.at[i, 'end_postal']} · {_by_id.at[i, 'price_eur']:.0f} EUR")
            if st.button("💾 Zapisz zmiany w wariancie", key=f"vo_apply_{vkey_ui}_{kind}_{_base_key[1]}", disabled=not (_to_remove or _add),
                         help="Układa trasę dla nowego składu (limit naczepy i okna czasowe obowiązują), przelicza koszty i zapisuje zmianę na stałe."):
                if set(_to_remove) & _mandatory:
                    st.error("Własnych i posiadanych zleceń nie można usunąć z wariantu - są obowiązkowe (usuń je w zakładce „Start i punkty dodatkowe”).")
                elif set(_to_remove) & set(st.session_state["fixed_pending"]):
                    st.error("Zafixowane zlecenie jest obowiązkowe: najpierw odznacz zafixowanie (📌), potem je usuń.")
                else:
                    _new_ids = [i for i in v.loading_order() if i not in _to_remove] + [i for i in _add if i not in v.order_ids]
                    _nv, _why = build_variant(orders_opt, _new_ids, cost, opt, origin, waypoints, forced_ids, time_ctx)
                    if _nv is None:
                        st.error(_why)
                    else:
                        _nr = get_route(_nv, [])
                        _new_r = Ranked(_nv, _nr, evaluate_route(_nv, _nr, cost, time_ctx))
                        _old_key, _new_key = _variant_set(v.order_ids), _variant_set(_nv.order_ids)
                        _lst = []
                        for r in cache["ranked"]:               # wariant zmieniony w miejscu (bez przestawiania rankingu); ewentualny duplikat nowego zestawu znika
                            rk = _variant_set(r.variant.order_ids)
                            if rk == _old_key:
                                _lst.append(_new_r)
                            elif rk != _new_key:
                                _lst.append(r)
                        cache["ranked"] = _lst
                        st.session_state["manual_variants"] = [m for m in st.session_state["manual_variants"]
                                                               if m["kind"] != kind or _variant_set(m["ids"]) not in (_old_key, _new_key)] + [{"kind": kind, "ids": list(_nv.order_ids)}]
                        st.session_state["vo_nonce"] = st.session_state.get("vo_nonce", 0) + 1
                        st.session_state.pop("vo_base", None)
                        st.rerun()

        with sub_orders:
            st.caption("Kolumna „Kody do wyszukania” pozwala znaleźć ofertę na giełdzie bez nazwy zleceniodawcy "
                       "(pomagają też LDM, waga i cena).")
            ord_df = order_table(v, orders_opt, est_ids)
            if (ord_df["Zleceniodawca"] == "—").all():
                ord_df = ord_df.drop(columns="Zleceniodawca")
            _heavy_ids = set(orders.loc[orders["heavy"], "id"]) if "heavy" in orders.columns else set()
            _swap_ids = frozenset(orders.loc[orders["swapped"], "id"]) if "swapped" in orders.columns else frozenset()
            _date_ids = frozenset(orders.loc[orders["date_issue"], "id"]) if "date_issue" in orders.columns else frozenset()
            st.dataframe(_styled(ord_df, _heavy_styles, heavy_ids=_heavy_ids, swapped_ids=_swap_ids, date_ids=_date_ids), width="stretch", hide_index=True, column_config={
                "Zlecenie": st.column_config.TextColumn("Zlecenie", width=70),
                "Zleceniodawca": st.column_config.TextColumn("Zleceniodawca", width=120),
                "Kody do wyszukania": st.column_config.TextColumn("Kody do wyszukania", width=150),
                "🟢▲ Załadunek": st.column_config.TextColumn("🟢▲ Załadunek", width=200),
                "🔴▼ Rozładunek": st.column_config.TextColumn("🔴▼ Rozładunek", width=200),
                "LDM": st.column_config.NumberColumn("LDM", format="%.1f", width=50),
                "Waga (t)": st.column_config.NumberColumn("Waga (t)", format="%.1f", width=65),
                "Cena (EUR)": st.column_config.NumberColumn("Cena (EUR)", format="%d", width=85),
                "Km": st.column_config.NumberColumn("Km", format="%d", width=60,
                                                    help="Własny dystans zlecenia (z oferty albo szacowany: linia prosta × 1,3) - nie długość trasy wariantu."),
                "EUR/km": st.column_config.NumberColumn("EUR/km", format="%.2f", width=65,
                                                         help="Cena zlecenia / jego własny dystans (z oferty lub szacowany)."),
                "EUR/LDM": st.column_config.NumberColumn("EUR/LDM", format="%.0f", width=75,
                                                         help="Cena zlecenia / jego LDM (każde zlecenie osobno)."),
                "t/LDM": st.column_config.NumberColumn("t/LDM", format="%.2f", width=60,
                                                       help="Waga zlecenia (t) / jego LDM: ile ton przypada na metr ładowny. Jasna czerwień = więcej niż norma z ustawień "
                                                            "(„Ładunek i limity naczepy”); taka oferta nie jest wykluczana, tylko oznaczona."),
                "Cena z": st.column_config.TextColumn("Cena z", width=70),
                "Też na": st.column_config.TextColumn("Też na", width=130,
                                                      help="Ta sama oferta na drugiej giełdzie (wykluczona jako duplikat, np. Trans.eu przy ofercie z Timocom).")})

    return ranked, bev

# ------------------------------------------------------- krok 4 i 5: ranking wariantów LTL oraz osobny ranking wariantów z FTL
res_ltl = render_ranking(tab_variants, "ltl", candidates, stats, "Najlepsze doładunki i trasa",
                         "Kombinacje zleceń na jednej naczepie, od najbardziej zyskownej - liczone po rzeczywistych trasach. "
                         "Kliknij wiersz: jego trasa pojawi się poniżej na mapie, a pozostałe warianty zostaną szare.", 4)
if ftl_candidates:
    res_ftl = render_ranking(tab_ftl, "ftl", ftl_candidates, ftl_stats, "Warianty z FTL",
                             "Ranking wariantów, w których jest zlecenie FTL (typ FTL z oferty albo więcej niż "
                             f"{FTL_MIN_LDM:g} LDM). Ceny szacunkowe nie dotyczą FTL - liczą się tylko oferty z ceną. "
                             "Kliknij wiersz, aby zobaczyć trasę.", 5)
else:
    res_ftl = None
    with tab_ftl:
        step(5, "Warianty z FTL", "Ranking wariantów, w których jest zlecenie FTL (typ FTL z oferty albo więcej niż "
                                  f"{FTL_MIN_LDM:g} LDM). Ceny szacunkowe nie dotyczą FTL.")
        n_ftl_all = int((orders["load_type"] == "FTL").sum()) if "load_type" in orders.columns else 0
        n_ftl_noprice = int(((orders["load_type"] == "FTL") & (orders["price_kind"] == "brak")).sum()) if n_ftl_all else 0
        if not fleet.allow_ftl:
            st.info("Wyszukiwanie FTL jest wyłączone: oferty FTL są pomijane w wyszukiwaniu i w rankingach. Włączysz je w ustawieniach "
                    "(„Dopasowanie ofert do zestawu” → „Łącz też oferty FTL”).")
        elif not n_ftl_all:
            st.info(f"Wśród ofert nie ma FTL (typ FTL albo więcej niż {FTL_MIN_LDM:g} LDM).")
        else:
            st.info(f"Znaleziono {n_ftl_all} ofert FTL, ale żaden wariant z FTL nie spełnia warunków."
                    + (f" {n_ftl_noprice} z nich nie ma ceny - ceny szacunkowe nie dotyczą FTL, więc takie oferty są pomijane." if n_ftl_noprice else "")
                    + " Sprawdź też limit odchylenia, daty załadunku i okna czasowe w ustawieniach.")
_best = res_ltl or res_ftl
if _best is not None:
    with hero_slot:
        hero(HERO_TITLE, HERO_SUB, [f"{len(orders)} ofert", f"{n_use} w wyszukiwaniu",
                                    f"najlepszy wariant: {eur(_best[1]['profit'])}",
                                    f"{(len(res_ltl[0]) if res_ltl else 0) + (len(res_ftl[0]) if res_ftl else 0)} wariantów"])


_save_pool(orders_opt)                       # po dołączeniu własnych ładunków
_ws_save()                                   # stan roboczy (zlecenia z poprawkami, punkty, przypięcia, ręczne warianty) przeżywa odświeżenie strony
