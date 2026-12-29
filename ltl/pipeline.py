"""Etapy przetwarzania tabeli zleceń, które nie zależą od interfejsu - dzięki temu można je buforować (patrz app.py).

Każde przeładowanie strony (kliknięcie, zmiana zakładki) przechodzi cały skrypt; bez buforowania te same ceny,
kwalifikacja i duplikaty byłyby liczone od nowa mimo niezmienionych danych.
"""
from __future__ import annotations

import re

import pandas as pd

from .cargo import CargoRules, apply_cargo_rules
from .duplicates import DupParams, find_duplicates, find_geo_duplicates, find_twin_cargo
from .eligibility import FleetProfile, check_eligibility, is_ftl
from .costs import profit
from .geo import ROAD_FACTOR, add_coordinates, haversine_km
from .pricing import ShortRule, apply_price_rules, apply_short_rule_by_distance, limit_estimates_by_cost, short_rule_candidates, split_reasons
from .quality import KM_BELOW_LINE, flag_cargo_checks, flag_date_issues, flag_expired, flag_oversize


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


def add_dup_needs(orders: pd.DataFrame) -> pd.DataFrame:
    """Kolumna ``needs_dup``: wymaganie, które podaje tylko **duplikat** oferty, która została (np. druga giełda mówi „ADR” albo „winda” przy tej samej
    wadze, a ta milczy). Dotyczy ADR i zleceń „Sprawdzone” / „Fix” - w pozostałych przypadkach oferta odpada razem z takim duplikatem (``drop_duplicate_groups``). Niczego nie wyklucza."""
    row = {r["id"]: r for r in orders[["id", "exclusion", "weight_t"]].to_dict("records")}
    excl = {i: r["exclusion"] for i, r in row.items()}
    hints: dict[str, list[str]] = {}
    for oid, r in row.items():
        reasons = split_reasons(r["exclusion"])
        why = [x.split(" (")[0] for x in reasons if x == "ADR" or x.startswith(("wymaga", "żąda wpłaty"))]
        if not why or not any(x.startswith("duplikat") for x in reasons):
            continue
        root = row.get(_dup_root(excl, oid))
        if root is None or root["exclusion"] or not (r["weight_t"] > 0) or abs(r["weight_t"] - root["weight_t"]) > 0.1 * max(r["weight_t"], root["weight_t"]):
            continue                                    # inna waga = inny ładunek na tej samej trasie, jego wymagania nic nie mówią
        hints.setdefault(root["id"], []).append(f"w duplikacie {oid}: {', '.join(why)}")
    out = orders.copy()
    out["needs_dup"] = ["; ".join(hints.get(i, [])) for i in out["id"]]
    return out


def is_timocom(orders: pd.DataFrame) -> pd.Series:
    src = orders["source"] if "source" in orders.columns else pd.Series("", index=orders.index)
    return src.fillna("").astype(str).str.lower().str.startswith("timocom")


def dup_priority(orders: pd.DataFrame) -> pd.Series:
    """Która z zduplikowanych ofert zostaje (im wyżej, tym lepsza): oferta niewykluczona > wykluczona; wśród nich **zlecenie ze statusem „Sprawdzone” albo „Fix” (kolumna ``prefer``)**, potem **oferta z Timocom wygrywa z Trans.eu**
    (Timocom podaje zleceniodawcę, a w tabelach ma zostać tylko ono; cenę z duplikatu przejmuje ``adopt_duplicate_prices``); dalej **oferta z ceną z giełdy
    wygrywa z ceną szacunkową** (szacunek to tylko domysł - nie może wyprzeć prawdziwej ceny ani zabrać jej miejsca, a potem sam wypaść
    przez filtr kosztów); na końcu decyduje wyższa cena."""
    alive = (orders["exclusion"] == "").astype(float) * 1e10
    timocom = is_timocom(orders).astype(float) * 5e9
    offered = (orders["price_kind"] == "oferta").astype(float) * 1e9
    prefer = orders["prefer"].fillna(False).astype(bool).astype(float) * 7e9 if "prefer" in orders.columns else 0.0       # status „Sprawdzone” / „Fix”: wygrywa z Timocom, ale nie z żywą ofertą
    return alive + prefer + timocom + offered + orders["price_used_eur"].fillna(0.0)


def adopt_duplicate_prices(orders: pd.DataFrame, dup_params: DupParams) -> pd.DataFrame:
    """Oferta z Timocom, która nie ma ceny, dostaje cenę z duplikatu z Trans.eu (ta sama trasa i daty - ten sam ładunek): w tabelach zostaje tylko zlecenie z Timocom,
    a prawdziwa cena z drugiej giełdy nie przepada (notatka w ``defaults_used``). Robione przed wyceną, więc cena wchodzi do reguł jak każda cena z oferty."""
    if not dup_params.enabled or orders.empty or "source" not in orders.columns or "price_eur" not in orders.columns:
        return orders
    tc = is_timocom(orders)
    if not tc.any() or tc.all():
        return orders
    prio = tc.astype(float)                                              # Timocom jest wzorcem grupy; reszta (Trans.eu) jego duplikatami
    dups = find_duplicates(orders, prio, dup_params)
    if not dups:
        return orders
    by_id = dict(zip(orders["id"], orders.index))
    price = pd.to_numeric(orders["price_eur"], errors="coerce")
    out, notes = orders.copy(), {}
    for idx, master_id in dups.items():
        m = by_id.get(master_id)
        if m is None or not tc.at[m] or tc.at[idx]:
            continue
        if (pd.isna(price.at[m]) or price.at[m] <= 0) and pd.notna(price.at[idx]) and price.at[idx] > 0:
            best = notes.get(m)
            if best is None or price.at[idx] > best[0]:
                notes[m] = (float(price.at[idx]), f"{orders.at[idx, 'source']} {orders.at[idx, 'id']}")
    for m, (value, who) in notes.items():
        out.at[m, "price_eur"] = value
        if "defaults_used" in out.columns:
            old = str(out.at[m, "defaults_used"] or "")
            out.at[m, "defaults_used"] = (old + ", " if old else "") + f"cena {value:g} EUR z duplikatu {who}"
        if "status" in out.columns and str(out.at[m, "status"]) == "Do negocjacji":
            out.at[m, "status"] = "OK"
    return out


def distance_used(orders: pd.DataFrame) -> pd.Series:
    """Dystans zlecenia do kosztów i filtra szacunku: z oferty, a gdy go nie ma (puste albo 0 km) albo jest niemożliwy (krótszy niż linia prosta
    między dokładnie znanymi kodami, ``quality.km_issue``) - szacunek z położenia kodów."""
    km, est = orders["distance_km"].where(orders["distance_km"] > 0), orders["distance_est_km"]
    exact = orders["geo_precise"].fillna(True).astype(bool) if "geo_precise" in orders.columns else pd.Series(True, index=orders.index)
    line = est / ROAD_FACTOR
    impossible = exact & (line >= 50) & (km < line * KM_BELOW_LINE)
    return km.where(~impossible).fillna(est)


def classify_orders(orders: pd.DataFrame, price_rules, use_estimates: bool, fleet: FleetProfile,
                    dup_params: DupParams, short: ShortRule | None = None, min_offer_eur: float = 0.0) -> pd.DataFrame:
    """Ceny (z oferty / szacunkowe), kwalifikacja do naszego zestawu i duplikaty po kodach pocztowych.
    Zwraca tabelę z kolumnami ceny oraz `exclusion` (pusty = oferta wchodzi do wyszukiwania). ``short`` = osobne szacowanie krótkich tras
    (tu tylko dla ofert z dystansem; resztę dopełnia ``analyze_orders`` po ustaleniu położenia). ``min_offer_eur`` > 0: oferta z ceną poniżej
    tej kwoty jest wyceniana szacunkiem jak oferta bez ceny (patrz ``pricing.apply_price_rules``)."""
    orders = apply_price_rules(orders, price_rules, use_estimates, short, min_offer_eur)
    orders["load_type"] = ["FTL" if f else (t if isinstance(t, str) else "") for f, t in zip(is_ftl(orders), orders.get("load_type", [""] * len(orders)))]
    fleet_why = check_eligibility(orders, fleet)
    if "expired" in orders.columns:                     # data załadunku minęła (``quality.flag_expired``)
        fleet_why = pd.Series([", ".join(x for x in (e, w) if x) for e, w in zip(orders["expired"], fleet_why)], index=orders.index)
    orders["exclusion"] = [w or ("bez ceny: " + note if kind == "brak" else "")
                           for w, kind, note in zip(fleet_why, orders["price_kind"], orders["price_note"])]
    return mark_duplicates(orders, find_duplicates(orders, dup_priority(orders), dup_params))


def _dup_root(exclusion: dict, oid: str) -> str:
    """Wzorzec, na którym kończy się łańcuch „duplikat Tn”."""
    seen = set()
    while oid not in seen:
        seen.add(oid)
        m = next((_DUP_ID_RE.match(x) for x in split_reasons(exclusion.get(oid)) if x.startswith("duplikat")), None)
        if not m:
            return oid
        oid = m.group(1)
    return oid


GROUP_OUT = "odrzucone razem z duplikatem"
_PRICE_REASONS = ("bez ceny", "szacunek")               # brak ceny / za drogi szacunek mówi o ogłoszeniu, nie o ładunku: oferta z prawdziwą ceną zostaje mimo kopii bez ceny
_COPY_ONLY_REASONS = ("ADR",)                           # odpada tylko kopia z tym powodem: gdy ADR ma część duplikatów, zostaje jedna z ofert bez ADR (decyzja użytkownika)


def drop_duplicate_groups(orders: pd.DataFrame) -> pd.DataFrame:
    """Duplikaty to jeden ładunek, więc **gdy odpada jedna z ofert, odpada cała grupa** (decyzja użytkownika): jeśli którakolwiek kopia ma windę, złe nadwozie,
    minioną datę itd., oferta, która miała zostać, dostaje powód „odrzucone razem z duplikatem (T5: pojazd bez naczepy)”. Wyjątki: **ADR** (``_COPY_ONLY_REASONS``: zostaje najlepsza
    kopia bez ADR, a ``add_dup_needs`` pokazuje przy niej ADR z duplikatu o tej samej wadze), powody dotyczące samej ceny (``_PRICE_REASONS``) oraz zlecenia ze statusem „Sprawdzone” / „Fix” (``prefer``), które spedytor już potwierdził."""
    excl = dict(zip(orders["id"], orders["exclusion"]))
    why: dict[str, str] = {}
    for oid, e in excl.items():
        parts = split_reasons(e)
        own = [r for r in parts if not r.startswith(("duplikat", *_PRICE_REASONS))]
        blocking = [r for r in own if r not in _COPY_ONLY_REASONS]
        if blocking and len(parts) > len(own):
            root = _dup_root(excl, oid)
            if root != oid:
                why.setdefault(root, f"{GROUP_OUT} ({oid}: {blocking[0].split(' (')[0]})")
    if not why:
        return orders
    ours = orders["prefer"].fillna(False).astype(bool) if "prefer" in orders.columns else pd.Series(False, index=orders.index)
    out = orders.copy()
    out["exclusion"] = [e if mine or oid not in why or any(not r.startswith(_PRICE_REASONS) for r in split_reasons(e)) else ", ".join(x for x in (e, why[oid]) if x)
                        for oid, e, mine in zip(orders["id"], orders["exclusion"], ours)]
    return out


GEO_DUP_COLUMNS = ["id", "start_lat", "start_lon", "end_lat", "end_lon", "start_geo", "end_geo",
                   "weight_t", "ldm", "load_date", "load_from", "load_to", "start_country", "end_country", "price_eur"]


def geo_duplicates(located: pd.DataFrame, prio: pd.Series, dup_params: DupParams) -> dict:
    """Duplikaty wg położenia na mapie, a potem „identyczny ładunek” (``DupParams.twin_km``: ta sama waga, LDM, cena i daty, miejsca w większym promieniu) wśród ofert,
    które zostały; tylko potrzebne kolumny (mały klucz dla pamięci podręcznej)."""
    sub = located[[c for c in GEO_DUP_COLUMNS if c in located.columns]]
    dup = find_geo_duplicates(sub, prio, dup_params)
    if dup_params.twin_km > 0:
        rest = sub[~sub.index.isin(list(dup))]
        dup = {**dup, **find_twin_cargo(rest, prio.reindex(rest.index), dup_params)}
    return dup


def analyze_orders(orders: pd.DataFrame, price_rules, use_estimates: bool, fleet: FleetProfile, dup_params: DupParams, cost,
                   est_ratio: float, geocoder, progress=None, classify=None, geo_dups=None, short: ShortRule | None = None,
                   cargo: CargoRules | None = None, min_offer_eur: float = 0.0, today=None):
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
    ``today`` (data): oferty, których okno załadunku już minęło, odpadają (``quality.flag_expired``); None = bez sprawdzania.
    Zwraca ``(tabela, maska zleceń wchodzących do wyszukiwania, statystyki położenia)``."""
    classify = classify or classify_orders
    if cargo is not None:
        orders = apply_cargo_rules(orders, cargo)
        orders = flag_date_issues(orders)                   # rozładunek przed załadunkiem: oferta zostaje, tylko zaznaczona (data pomijana w oknach czasowych)
        if today is not None:
            orders = flag_expired(orders, today)
        orders = flag_oversize(orders)                      # ponadgabaryt: oferta zostaje (chyba że ustawienie ją wyklucza), tylko zaznaczona
        orders = adopt_duplicate_prices(orders, dup_params)  # duplikat Timocom / Trans.eu: zostaje Timocom, a cena z Trans.eu nie przepada
    extra = (short, min_offer_eur) if min_offer_eur else ((short,) if short is not None else ())
    orders = classify(orders, price_rules, use_estimates, fleet, dup_params, *extra)
    if cargo is not None:
        orders = drop_duplicate_groups(orders)              # odpada jedna z kopii ładunku = odpadają wszystkie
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
    if cargo is not None:
        orders = add_dup_needs(orders)
        orders = flag_cargo_checks(orders, cargo)           # ponad zwykłą naczepę / możliwe dodatkowe punkty: tylko znaczniki dla spedytora
        use = orders["exclusion"] == ""
    if cargo is not None:                                   # (tak samo jak ostrzeżenia o jakości danych: bez ``cargo`` tabela jest identyczna jak we wzorcu ``ref_analysis``)
        orders = add_dup_sources(orders)                    # „też na”: duplikaty z drugiej giełdy przy ofercie, która została
    return orders, use, geo_stats
