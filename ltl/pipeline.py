"""Etapy przetwarzania tabeli zleceń, które nie zależą od interfejsu - dzięki temu można je buforować (patrz app.py).

Każde przeładowanie strony (kliknięcie, zmiana zakładki) przechodzi cały skrypt; bez buforowania te same ceny,
kwalifikacja i duplikaty byłyby liczone od nowa mimo niezmienionych danych.
"""
from __future__ import annotations

import re

import pandas as pd

from .cargo import CargoRules, apply_cargo_rules
from .duplicates import DupParams, find_duplicates, find_geo_duplicates
from .eligibility import FleetProfile, check_eligibility, is_ftl
from .costs import profit
from .geo import ROAD_FACTOR, add_coordinates, haversine_km
from .pricing import ShortRule, apply_price_rules, apply_short_rule_by_distance, limit_estimates_by_cost, short_rule_candidates
from .quality import flag_date_issues


def mark_duplicates(orders: pd.DataFrame, dup_of: dict) -> pd.DataFrame:
    """Dopisuje powód „duplikat Tn” do kolumny exclusion wierszy wskazanych w `dup_of`."""
    if dup_of:
        orders = orders.copy()
        orders["exclusion"] = [(f"{e}, " if e else "") + f"duplikat {dup_of[i]}" if i in dup_of else e
                               for i, e in zip(orders.index, orders["exclusion"])]
    return orders


_DUP_ID_RE = re.compile(r"duplikat ([^\s,]+)")


def add_dup_sources(orders: pd.DataFrame) -> pd.DataFrame:
    """Kolumna ``dup_also``: przy ofercie, która ZOSTAŁA, wypisuje oferty wykluczone jako jej duplikaty razem ze źródłem (np. „Trans.eu T45”) - widać, że ta sama
    oferta jest też na drugiej giełdzie (np. wygrywa Timocom, a Trans.eu jest duplikatem). Pusta, gdy oferta nie ma duplikatów. Niczego nie wyklucza."""
    src = dict(zip(orders["id"], orders["source"])) if "source" in orders.columns else {}
    also: dict[str, list[str]] = {}
    for oid, why in zip(orders["id"], orders["exclusion"]):
        for m in _DUP_ID_RE.finditer(str(why or "")):
            also.setdefault(m.group(1), []).append(f"{src.get(oid, '')} {oid}".strip())
    out = orders.copy()
    out["dup_also"] = [", ".join(dict.fromkeys(also.get(i, []))) for i in out["id"]]
    return out


def dup_priority(orders: pd.DataFrame) -> pd.Series:
    """Która z zduplikowanych ofert zostaje (im wyżej, tym lepsza): oferta niewykluczona > wykluczona; wśród nich **oferta z ceną z giełdy
    wygrywa z ceną szacunkową** (szacunek to tylko domysł - nie może wyprzeć prawdziwej ceny ani zabrać jej miejsca, a potem sam wypaść
    przez filtr kosztów); dalej decyduje wyższa cena."""
    alive = (orders["exclusion"] == "").astype(float) * 1e10
    offered = (orders["price_kind"] == "oferta").astype(float) * 1e9
    return alive + offered + orders["price_used_eur"].fillna(0.0)


def distance_used(orders: pd.DataFrame) -> pd.Series:
    """Dystans zlecenia do kosztów i filtra szacunku: z oferty, a gdy go nie ma (puste albo 0 km) - szacunek z położenia kodów."""
    return orders["distance_km"].where(orders["distance_km"] > 0).fillna(orders["distance_est_km"])


def classify_orders(orders: pd.DataFrame, price_rules, use_estimates: bool, fleet: FleetProfile,
                    dup_params: DupParams, short: ShortRule | None = None, min_offer_eur: float = 0.0) -> pd.DataFrame:
    """Ceny (z oferty / szacunkowe), kwalifikacja do naszego zestawu i duplikaty po kodach pocztowych.
    Zwraca tabelę z kolumnami ceny oraz `exclusion` (pusty = oferta wchodzi do wyszukiwania). ``short`` = osobne szacowanie krótkich tras
    (tu tylko dla ofert z dystansem; resztę dopełnia ``analyze_orders`` po ustaleniu położenia). ``min_offer_eur`` > 0: oferta z ceną poniżej
    tej kwoty jest wyceniana szacunkiem jak oferta bez ceny (patrz ``pricing.apply_price_rules``)."""
    orders = apply_price_rules(orders, price_rules, use_estimates, short, min_offer_eur)
    orders["load_type"] = ["FTL" if f else (t if isinstance(t, str) else "") for f, t in zip(is_ftl(orders), orders.get("load_type", [""] * len(orders)))]
    fleet_why = check_eligibility(orders, fleet)
    orders["exclusion"] = [w or ("bez ceny: " + note if kind == "brak" else "")
                           for w, kind, note in zip(fleet_why, orders["price_kind"], orders["price_note"])]
    return mark_duplicates(orders, find_duplicates(orders, dup_priority(orders), dup_params))


GEO_DUP_COLUMNS = ["id", "start_lat", "start_lon", "end_lat", "end_lon", "start_geo", "end_geo",
                   "weight_t", "ldm", "load_date", "load_from", "load_to"]


def geo_duplicates(located: pd.DataFrame, prio: pd.Series, dup_params: DupParams) -> dict:
    """Duplikaty wg położenia na mapie; tylko potrzebne kolumny (mały klucz dla pamięci podręcznej)."""
    return find_geo_duplicates(located[[c for c in GEO_DUP_COLUMNS if c in located.columns]], prio, dup_params)


def analyze_orders(orders: pd.DataFrame, price_rules, use_estimates: bool, fleet: FleetProfile, dup_params: DupParams, cost,
                   est_ratio: float, geocoder, progress=None, classify=None, geo_dups=None, short: ShortRule | None = None,
                   cargo: CargoRules | None = None, min_offer_eur: float = 0.0):
    """Cała kwalifikacja zleceń bez interfejsu (to samo, co robi krok 2 Symulatora w Streamlicie): ceny z oferty lub szacunkowe,
    dopasowanie do zestawu, duplikaty po kodach, położenie, limit szacunku (przychód <= ``est_ratio`` x koszt zlecenia), duplikaty
    po położeniu i zysk pojedynczych zleceń. ``progress(done, total)`` raportuje ustalanie położenia kodów.
    ``classify`` i ``geo_dups`` (domyślnie ``classify_orders`` i ``geo_duplicates``) pozwalają podstawić wersje z pamięcią podręczną:
    Symulator w Streamlicie buforuje te dwa kosztowne kroki, a wynik pozostaje ten sam.
    ``short`` (``pricing.ShortRule``): osobne szacowanie cen ładunków LTL na trasach do ``max_km`` km. Dla ofert bez dystansu odległość
    ustala się dopiero z położenia kodów, więc ich kody trafiają do ustalania położenia mimo braku ceny (drugi przebieg po odległości).
    ``cargo`` (``cargo.CargoRules``): reguły ładunku stosowane **przed** wyceną - LDM = max(LDM, tony / 1,75), zaznaczenie ciężkich ofert (kolumny
    ``heavy``, ``t_per_ldm``, ``ldm_orig``, ``swapped`` = waga i LDM zamienione miejscami, ``quality_note``; niczego nie wyklucza) i limity zestawu (status „Za duże dla naczepy”); bez niego tabela zostaje taka,
    jaka jest. ``min_offer_eur`` > 0: oferty z ceną poniżej tej kwoty wyceniamy szacunkiem (przy włączonych szacunkach).
    Zwraca ``(tabela, maska zleceń wchodzących do wyszukiwania, statystyki położenia)``."""
    classify = classify or classify_orders
    if cargo is not None:
        orders = apply_cargo_rules(orders, cargo)
        orders = flag_date_issues(orders)                   # rozładunek przed załadunkiem: oferta zostaje, tylko zaznaczona (data pomijana w oknach czasowych)
    extra = (short, min_offer_eur) if min_offer_eur else ((short,) if short is not None else ())
    orders = classify(orders, price_rules, use_estimates, fleet, dup_params, *extra)
    cand = short_rule_candidates(orders, use_estimates, short, min_offer_eur)          # oferty, którym krótka trasa może dać cenę po ustaleniu odległości
    use = orders["exclusion"] == ""
    subset = orders[use | cand]
    pairs = [(c, p, t) for c, p, t in zip(subset["start_country"], subset["start_postal"], subset["start_city"])] + \
            [(c, p, t) for c, p, t in zip(subset["end_country"], subset["end_postal"], subset["end_city"])]
    if pairs:
        geo_stats = geocoder.prefetch(pairs, progress=progress)
        located = add_coordinates(subset, geocoder)
    else:
        geo_stats, located = {"missing": 0}, subset.assign(start_lat=0.0, start_lon=0.0, end_lat=0.0, end_lon=0.0,
                                                         start_geo="", end_geo="", geo_precise=True)
    for col in ("start_lat", "start_lon", "end_lat", "end_lon", "start_geo", "end_geo", "geo_precise"):
        orders[col] = located[col].reindex(orders.index)
    orders["geo_precise"] = orders["geo_precise"].fillna(True).astype(bool)
    est = haversine_km(orders.start_lat, orders.start_lon, orders.end_lat, orders.end_lon) * ROAD_FACTOR
    orders["distance_est_km"] = est.round(0)
    if cand.any():
        orders = apply_short_rule_by_distance(orders, cand, short, min_offer_eur)
    dist_used = distance_used(orders)
    orders = limit_estimates_by_cost(orders, dist_used, cost, est_ratio)
    prio = dup_priority(orders)
    use = orders["exclusion"] == ""
    geo_dup = (geo_dups or geo_duplicates)(orders[use], prio[use], dup_params)
    if geo_dup:
        orders = mark_duplicates(orders, geo_dup)
        use = orders["exclusion"] == ""
    orders["profit_single_eur"] = [round(profit(p, d, 2, cost)["profit"], 0) if (pd.notna(p) and pd.notna(d)) else None
                                   for p, d in zip(orders["price_used_eur"], dist_used)]
    if cargo is not None:                                   # (tak samo jak ostrzeżenia o jakości danych: bez ``cargo`` tabela jest identyczna jak we wzorcu ``ref_analysis``)
        orders = add_dup_sources(orders)                    # „też na”: duplikaty z drugiej giełdy przy ofercie, która została
    return orders, use, geo_stats
