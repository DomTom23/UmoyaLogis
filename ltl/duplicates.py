"""Duplikaty ofert: to samo zlecenie wystawione kilka razy (przez różnych spedytorów, z różnymi nazwami miejscowości).

Dwie oferty to duplikat, gdy jednocześnie:
* daty załadunku się nie wykluczają (równe albo brak daty w którejś z ofert),
* odbiór i zrzut pasują do siebie: kod pocztowy (z krajem) odbioru jest taki sam jak w drugiej ofercie - nazwa
  miejscowości nie ma znaczenia - i kod zrzutu jest taki sam, ALBO jeden z końców jest taki sam, a drugi ma
  PODOBNY kod pocztowy (ten sam kraj i wspólny początek kodu).
Waga i LDM NIE mają znaczenia: te same punkty (odbiór i zrzut) to ten sam ładunek, nawet jeśli oferty podają różne
wagi lub LDM. Z grupy duplikatów zostaje oferta najlepsza: najpierw kwalifikująca się do naszego zestawu, potem z najwyższą ceną.

Dodatkowo (domyślnie włączone, ``DupParams``): ta sama miejscowość (nazwa z oferty, bez dzielnic i dopisków) to to samo miejsce
(``city_match``), daty to okna załadunku - zachodzące na siebie okna nie wykluczają się (``date_windows``), a duplikaty łączą się w grupy
przechodnio: A~B i B~C = jedna grupa, zostaje najlepsza oferta (``chain``). Ostatnia zapora działa w optymalizatorze: dwa zlecenia
o załadunkach i rozładunkach w promieniu ``var_radius_km`` (domyślnie 50 km) nigdy nie trafią do jednego wariantu.

Trzeci etap (``find_twin_cargo``, ``DupParams.twin_km``): **identyczny ładunek** - ta sama para krajów, ta sama waga, LDM i cena (co do grosza i setnej tony), zgodne daty,
a załadunki i rozładunki w promieniu ``twin_km`` (domyślnie 200 km) - to jedna oferta rozesłana z różnymi adresami (np. trzy zlecenia z południa Francji do północnych
Niemiec: 2,29 LDM, 4,01 t, 2000 EUR, ta sama data). Zlecenia FTL (powyżej 11,9 LDM) i bez ceny z oferty są pomijane, bo takie same liczby bywają tam normalne.

Drugi etap (po ustaleniu położenia kodów pocztowych, ``find_geo_duplicates``): oferty, których załadunek wypada w tym
samym punkcie na mapie (w promieniu ``geo_radius_km``, nawet gdy kody lub nazwy miejscowości są różne) i rozładunek też,
przy zgodnych datach (waga i LDM bez znaczenia). Punkty „na środku kraju” i przybliżone z podobnych kodów (kod, którego nie udało się zlokalizować) są
pomijane - inaczej wszystkie takie oferty wyglądałyby na jedno miejsce.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .geo import haversine_km


@dataclass(frozen=True)
class DupParams:
    enabled: bool = True
    prefix_len: int = 3             # „podobny kod” = ten sam kraj i tyle samo pierwszych znaków kodu
    geo_radius_km: float = 10.0     # tak samo punkt na mapie: odległość między miejscami załadunku (i rozładunku); 0 = wyłączone
    var_radius_km: float = 50.0     # zapora w wariancie: zlecenia o końcach w tym promieniu nie jadą razem (0 = wyłączona; używa optymalizator)
    city_match: bool = True         # ta sama miejscowość (z oferty) = to samo miejsce
    date_windows: bool = True       # daty jako okna załadunku: zachodzące na siebie okna są zgodne
    chain: bool = True              # duplikaty łączą się przechodnio (A~B, B~C = jedna grupa)
    twin_km: float = 0.0            # identyczny ładunek (kraje, waga, LDM, cena, daty): załadunki i rozładunki w tym promieniu to duplikat; 0 = wyłączone


def _norm(postal) -> str:
    return "".join(ch for ch in str(postal if postal == postal and postal is not None else "").upper() if ch.isalnum())


def norm_postal(country, postal) -> str:
    """Kod do porównań: tylko litery i cyfry; w GB sam „outward code” nie wystarcza do równości, więc zostaje pełny kod."""
    return _norm(postal)


def prefix(country, postal, n: int) -> str:
    """Początek kodu do szukania podobnych: w GB część przed spacją (np. WF5), gdzie indziej pierwsze n znaków."""
    if str(country).upper() == "GB":
        head = str(postal or "").strip().upper().split(" ")[0]
        return _norm(head)
    return _norm(postal)[:n]


def city_key(city) -> str:
    """Nazwa miejscowości do porównań: bez znaków diakrytycznych, wielkości liter i dopisków („Leeds (Garforth)", „Praga - Wola")."""
    if city is None or city != city:
        return ""
    s = unicodedata.normalize("NFKD", str(city)).encode("ascii", "ignore").decode().lower()
    s = re.split(r"\(|,|/| - ", s)[0]
    s = " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())
    return s if len(s) >= 3 else ""


def _same_city(a, b, side: str) -> bool:
    ca, cb = city_key(a.get(f"{side}_city")), city_key(b.get(f"{side}_city"))
    return bool(ca) and ca == cb and str(a[f"{side}_country"]).upper() == str(b[f"{side}_country"]).upper()


def same_place(c1, p1, c2, p2) -> bool:
    n1, n2 = norm_postal(c1, p1), norm_postal(c2, p2)
    return str(c1).upper() == str(c2).upper() and n1 != "" and n1 == n2


def similar_place(c1, p1, c2, p2, n: int) -> bool:
    """Ten sam kraj i wspólny początek kodu (kody krótsze niż n znaków muszą być identyczne)."""
    if str(c1).upper() != str(c2).upper():
        return False
    a, b = _norm(p1), _norm(p2)
    if not a or not b:
        return False
    if str(c1).upper() == "GB":
        return prefix(c1, p1, n) == prefix(c2, p2, n)
    if len(a) < n or len(b) < n:
        return a == b
    return a[:n] == b[:n]


def _dates_compatible(a, b) -> bool:
    if a is None or b is None or pd.isna(a) or pd.isna(b):
        return True
    return pd.Timestamp(a).date() == pd.Timestamp(b).date()


def _day(x):
    if x is None or x != x:
        return None
    try:
        return pd.Timestamp(x).date()
    except (ValueError, TypeError):
        return None


def date_range(rec):
    """Okno załadunku jako (od, do) w dniach: z ``load_from``/``load_to``, a bez nich z ``load_date``; None = brak daty."""
    lo, hi, d = _day(rec.get("load_from")), _day(rec.get("load_to")), _day(rec.get("load_date"))
    if lo is None and hi is None:
        return (d, d) if d is not None else None
    lo, hi = lo or hi, hi or lo
    if d is not None:
        lo, hi = min(lo, d), max(hi, d)
    return (min(lo, hi), max(lo, hi))


def window_gap_days(a, b) -> int:
    """Ile dni dzieli dwa okna załadunku (wyniki ``date_range``): 0, gdy na siebie zachodzą; brak daty po którejś stronie = 0."""
    if a is None or b is None:
        return 0
    return max(0, (b[0] - a[1]).days, (a[0] - b[1]).days)


def dates_ok(a, b, p: "DupParams" = DupParams()) -> bool:
    """Czy daty załadunku się nie wykluczają: równe dni albo - przy ``date_windows`` - zachodzące na siebie okna; brak daty = zgodne."""
    if not p.date_windows:
        return _dates_compatible(a.get("load_date"), b.get("load_date"))
    ra, rb = date_range(a), date_range(b)
    return ra is None or rb is None or (ra[0] <= rb[1] and rb[0] <= ra[1])


def is_duplicate(a, b, p: DupParams = DupParams()) -> bool:
    """a, b: wiersze (Series/dict) z kolumnami start_/end_ country i postal oraz load_date (waga i LDM nie są porównywane)."""
    if not dates_ok(a, b, p):
        return False
    s_same = same_place(a["start_country"], a["start_postal"], b["start_country"], b["start_postal"])
    e_same = same_place(a["end_country"], a["end_postal"], b["end_country"], b["end_postal"])
    if p.city_match:
        s_same = s_same or _same_city(a, b, "start")
        e_same = e_same or _same_city(a, b, "end")
    s_sim = s_same or similar_place(a["start_country"], a["start_postal"], b["start_country"], b["start_postal"], p.prefix_len)
    e_sim = e_same or similar_place(a["end_country"], a["end_postal"], b["end_country"], b["end_postal"], p.prefix_len)
    return (s_same and e_same) or (s_same and e_sim) or (s_sim and e_same)


class _DSU:
    """Zbiory rozłączne: grupy duplikatów łączące się przechodnio."""

    def __init__(self, items):
        self.p = {i: i for i in items}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def _bucket_keys(r: dict, p: DupParams) -> list:
    """Klucze koszyków, w których oferta może mieć duplikat: kraje + początki kodów, a przy ``city_match`` także miejscowości."""
    sc, ec = str(r["start_country"]).upper(), str(r["end_country"]).upper()
    sp, ep = prefix(r["start_country"], r["start_postal"], p.prefix_len), prefix(r["end_country"], r["end_postal"], p.prefix_len)
    keys = [("P", sc, ec, sp, ep)]
    if p.city_match:
        cs, ce = city_key(r.get("start_city")), city_key(r.get("end_city"))
        if cs and ce:
            keys.append(("CC", sc, ec, cs, ce))
        if cs:
            keys.append(("CP", sc, ec, cs, ep))
        if ce:
            keys.append(("PC", sc, ec, sp, ce))
    return keys


def find_duplicates(df: pd.DataFrame, priority: pd.Series, p: DupParams = DupParams()) -> dict:
    """Zwraca {indeks duplikatu: numer oferty, którą zastępuje}. `priority`: im wyżej, tym lepsza oferta do zachowania
    (przy remisie wygrywa wcześniejsza w tabeli). Porównania tylko w obrębie podobnych par kodów (szybko dla setek ofert).
    Wiersze są raz zamieniane na słowniki - odczyt `df.loc[i]` w pętli był głównym kosztem.

    Przy ``chain`` (domyślnie) duplikaty łączą się przechodnio w grupy (A~B i B~C = jedna grupa) i z każdej grupy zostaje najlepsza
    oferta. Z ``chain`` i ``city_match`` wyłączonymi działa dawna, parami porównująca wersja (porównywana w testach z ``ref_duplicates``)."""
    if not p.enabled or df.empty:
        return {}
    labels = list(df.index)
    recs = dict(zip(labels, df.to_dict("records")))
    order = {idx: n for n, idx in enumerate(labels)}
    prio = priority.to_dict()
    dup: dict = {}
    if not p.chain and not p.city_match:
        buckets: dict[tuple, list] = {}
        for idx in labels:
            buckets.setdefault(_bucket_keys(recs[idx], p)[0], []).append(idx)
        for members in buckets.values():
            if len(members) < 2:
                continue
            ranked = sorted(members, key=lambda i: (-float(prio.get(i, 0.0)), order[i]))
            kept: list = []
            for i in ranked:
                row = recs[i]
                hit = next((k for k in kept if is_duplicate(row, recs[k], p)), None)
                if hit is None:
                    kept.append(i)
                else:
                    dup[i] = recs[hit]["id"]
        return dup
    buckets = {}
    for idx in labels:
        for key in _bucket_keys(recs[idx], p):
            buckets.setdefault(key, []).append(idx)
    dsu, seen = _DSU(labels), set()
    for members in buckets.values():
        for a in range(len(members)):
            for b in range(a + 1, len(members)):
                i, j = members[a], members[b]
                if (i, j) in seen or dsu.find(i) == dsu.find(j):
                    continue
                seen.add((i, j))
                if is_duplicate(recs[i], recs[j], p):
                    dsu.union(i, j)
    groups: dict = {}
    for idx in labels:
        groups.setdefault(dsu.find(idx), []).append(idx)
    for members in groups.values():
        if len(members) < 2:
            continue
        ranked = sorted(members, key=lambda i: (-float(prio.get(i, 0.0)), order[i]))
        for i in ranked[1:]:
            dup[i] = recs[ranked[0]]["id"]
    return dup


def find_geo_duplicates(df: pd.DataFrame, priority: pd.Series, p: DupParams = DupParams()) -> dict:
    """Duplikaty wg położenia na mapie: załadunki w promieniu ``geo_radius_km`` i rozładunki też, podobna waga i LDM,
    zgodne daty. df musi mieć start_lat/lon, end_lat/lon (oraz start_geo/end_geo - pomijamy punkty ze środka kraju).
    Zwraca {indeks duplikatu: numer oferty, którą zastępuje}; zostaje oferta z najwyższym ``priority``."""
    if not p.enabled or p.geo_radius_km <= 0 or len(df) < 2:
        return {}
    ok = df[["start_lat", "start_lon", "end_lat", "end_lon"]].notna().all(axis=1)
    for side in ("start_geo", "end_geo"):
        if side in df.columns:
            ok &= ~df[side].astype(str).isin(["kraj", "prefiks"])
    sub = df[ok]
    if len(sub) < 2:
        return {}
    idx = list(sub.index)
    sl, so = sub["start_lat"].to_numpy(float), sub["start_lon"].to_numpy(float)
    el, eo = sub["end_lat"].to_numpy(float), sub["end_lon"].to_numpy(float)
    near_s = haversine_km(sl[:, None], so[:, None], sl[None, :], so[None, :]) <= p.geo_radius_km
    near_e = haversine_km(el[:, None], eo[:, None], el[None, :], eo[None, :]) <= p.geo_radius_km
    cand = np.argwhere(np.triu(near_s & near_e, k=1))
    if len(cand) == 0:
        return {}
    recs = sub.to_dict("records")
    ids = sub["id"].tolist()
    related: dict[int, set] = {}
    for a, b in cand.tolist():
        if dates_ok(recs[a], recs[b], p):
            related.setdefault(a, set()).add(b)
            related.setdefault(b, set()).add(a)
    if not related:
        return {}
    order = {i: n for n, i in enumerate(df.index)}
    prio = priority.to_dict()
    ranked = sorted(range(len(idx)), key=lambda k: (-float(prio.get(idx[k], 0.0)), order[idx[k]]))
    dup: dict = {}
    if not p.chain:
        kept: list[int] = []
        for k in ranked:
            hit = next((h for h in kept if h in related.get(k, ())), None)
            if hit is None:
                kept.append(k)
            else:
                dup[idx[k]] = ids[hit]
        return dup
    # przechodnio: grupy połączonych ofert; w grupie najlepsza oferta jest wzorcem, a dołączają do niej tylko oferty w promieniu
    # 3 x ``geo_radius_km`` od wzorca (łańcuch kolejnych sąsiadów nie może odpłynąć na drugi koniec miasta lub regionu)
    dsu = _DSU(range(len(idx)))
    for a, nb in related.items():
        for b in nb:
            dsu.union(a, b)
    comps: dict = {}
    for k in range(len(idx)):
        if k in related:
            comps.setdefault(dsu.find(k), []).append(k)
    cap = 3.0 * p.geo_radius_km
    rank_of = {k: n for n, k in enumerate(ranked)}
    for members in comps.values():
        rest = sorted(members, key=rank_of.get)
        while len(rest) > 1:
            rep = rest[0]
            joined = [k for k in rest[1:]
                      if haversine_km(sl[rep], so[rep], sl[k], so[k]) <= cap and haversine_km(el[rep], eo[rep], el[k], eo[k]) <= cap]
            for k in joined:
                dup[idx[k]] = ids[rep]
            rest = [k for k in rest[1:] if k not in set(joined)]
    return dup


TWIN_MAX_LDM = 11.9      # = eligibility.FTL_MIN_LDM: zlecenia FTL (cała naczepa) mają często te same liczby (13,6 LDM / 24 t), więc nie są porównywane


def find_twin_cargo(df: pd.DataFrame, priority: pd.Series, p: DupParams = DupParams()) -> dict:
    """Duplikaty typu „identyczny ładunek”: ta sama para krajów załadunku i rozładunku, **ta sama waga, LDM i cena z oferty**, zgodne daty załadunku,
    a załadunki i rozładunki w promieniu ``twin_km`` od oferty wzorcowej (najlepszej wg ``priority``). Wymaga położenia (start_lat/lon, end_lat/lon;
    punkty ze środka kraju i przybliżone są pomijane) oraz kolumn ``start_country``, ``end_country``, ``weight_t``, ``ldm``, ``price_eur``.
    Zwraca ``{indeks duplikatu: "Tn (identyczny ładunek: ...)"}``; zostaje oferta z najwyższym ``priority`` (przy remisie wcześniejsza w tabeli)."""
    if not p.enabled or p.twin_km <= 0 or len(df) < 2:
        return {}
    need = ("start_lat", "start_lon", "end_lat", "end_lon", "start_country", "end_country", "weight_t", "ldm", "price_eur", "id")
    if any(c not in df.columns for c in need):
        return {}
    ok = df[["start_lat", "start_lon", "end_lat", "end_lon"]].notna().all(axis=1)
    for side in ("start_geo", "end_geo"):
        if side in df.columns:
            ok &= ~df[side].astype(str).isin(["kraj", "prefiks"])
    w, ldm, pr = (pd.to_numeric(df[c], errors="coerce") for c in ("weight_t", "ldm", "price_eur"))
    ok &= (w > 0) & (ldm > 0) & (pr > 0) & (ldm < TWIN_MAX_LDM)
    sub = df[ok]
    if len(sub) < 2:
        return {}
    groups: dict[tuple, list] = {}
    for idx, key in zip(sub.index, zip(sub["start_country"].astype(str).str.upper(), sub["end_country"].astype(str).str.upper(),
                                       w[ok].round(2), ldm[ok].round(2), pr[ok].round(0))):
        groups.setdefault(key, []).append(idx)
    order = {i: n for n, i in enumerate(df.index)}
    prio = priority.to_dict()
    recs = {i: r for i, r in zip(sub.index, sub.to_dict("records"))}
    dup: dict = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        rest = sorted(members, key=lambda i: (-float(prio.get(i, 0.0)), order[i]))
        while len(rest) > 1:
            rep = rest[0]
            r0 = recs[rep]
            joined = []
            for k in rest[1:]:
                rk = recs[k]
                if (float(haversine_km(r0["start_lat"], r0["start_lon"], rk["start_lat"], rk["start_lon"])) <= p.twin_km
                        and float(haversine_km(r0["end_lat"], r0["end_lon"], rk["end_lat"], rk["end_lon"])) <= p.twin_km and dates_ok(r0, rk, p)):
                    joined.append(k)
            for k in joined:
                dup[k] = f"{r0['id']} (identyczny ładunek: ta sama waga, LDM, cena i data, miejsca do {p.twin_km:g} km)"
            rest = [k for k in rest[1:] if k not in set(joined)]
    return dup
