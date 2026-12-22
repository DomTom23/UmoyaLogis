"""Punkty dodatkowe trasy: obowiązkowy przystanek, a opcjonalnie własny ładunek zbierany w tym punkcie.

Wiersz bez ładunku to zwykły przystanek (Stop typu "W"). Wiersz z ładunkiem (LDM i/lub waga) i miejscem zrzutu
staje się własnym zleceniem „P<n>” (odbiór w punkcie, zrzut w podanym miejscu), które musi być w każdym wariancie.
Cena jest opcjonalna (domyślnie 0 - własny towar, który tylko generuje koszt), data odbioru też: gdy jest, zlecenia
z giełdy muszą mieć załadunek w limicie dni od niej (jak między zleceniami).
"""
from __future__ import annotations

import json
from typing import Callable, Iterable, Optional

import pandas as pd

from .cargo import CargoRules, effective_ldm
from .geo import ROAD_FACTOR, haversine_km
from .optimizer import Stop


def _f(x) -> Optional[float]:
    try:
        v = float(str(x).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None
    return None if v != v or v <= 0 else v


def _invalid_notes(r: dict, tag: str, notes: list, numbers: tuple, dates: tuple) -> bool:
    """Uwagi o polach, których nie da się odczytać (ujemne, nie-liczby, złe daty) - bez nich wiersz po cichu dostawał np. całą naczepę. True = któreś z pól ładunku jest błędne."""
    bad_cargo = False
    for key, label in numbers:
        raw = _s(r.get(key))
        if raw and raw not in ("0", "0.0", "0,0") and _f(r.get(key)) is None:
            notes.append(f"{tag}: {label} „{raw}” to nie jest liczba dodatnia.")
            bad_cargo = bad_cargo or key in ("ldm", "weight")
    for key, label in dates:
        if _s(r.get(key)) and _date(r.get(key)) is None:
            notes.append(f"{tag}: {label} „{_s(r.get(key))}” nie została odczytana.")
    return bad_cargo


def _date(x):
    """Data odbioru z edytora; dwucyfrowy rok (wpisane „02.11.26” bywa odczytane jako rok 26) -> 20xx."""
    if x is None or (isinstance(x, float) and x != x):
        return None
    try:
        d = x if hasattr(x, "year") and hasattr(x, "month") else pd.Timestamp(x)
        if pd.isna(d):
            return None
        d = d.date() if hasattr(d, "hour") else d
        return d.replace(year=d.year + 2000) if d.year < 100 else d
    except (TypeError, ValueError, OverflowError):
        return None


def _s(x) -> str:
    return "" if x is None or (isinstance(x, float) and x != x) else str(x).strip()


def build_extra_points(rows: Iterable[dict], geocode: Callable[[str, str], tuple], rules: CargoRules | None = None
                       ) -> tuple[list[Stop], pd.DataFrame, list[str]]:
    """rows: country, postal, desc, ldm, weight, price, date, drop_country, drop_postal, drop_desc.
    geocode(country, postal) -> (lat, lon, źródło). ``rules`` = reguły ładunku (przelicznik t/LDM i limity zestawu; domyślne z ``cargo``).
    Zwraca (przystanki bez ładunku, własne zlecenia, uwagi)."""
    rules = rules or CargoRules()
    max_ldm, max_t, tpl = rules.max_ldm, rules.max_weight_t, rules.t_per_ldm or 0.0
    stops, own, notes, n = [], [], [], 0
    for r in rows:
        postal = _s(r.get("postal"))
        if not postal:
            continue
        n += 1
        tag = f"P{n}"
        country = (_s(r.get("country")) or "PL").upper()
        if len(country) != 2:
            notes.append(f"Punkt {tag}: podaj dwuliterowy kod kraju.")
            n -= 1
            continue
        lat, lon, src = geocode(country, postal)
        if src == "kraj":
            notes.append(f"Punkt {tag} ({country} {postal}): nie udało się zlokalizować kodu - użyto środka kraju.")
        desc = _s(r.get("desc"))
        bad_cargo = _invalid_notes(r, f"Punkt {tag}", notes, (("ldm", "LDM"), ("weight", "waga"), ("price", "cena")), (("date", "data odbioru"),))
        ldm, wt, price = _f(r.get("ldm")), _f(r.get("weight")), _f(r.get("price"))
        if bad_cargo:
            ldm = wt = None                                   # błędny ładunek: punkt zostaje zwykłym przystankiem (uwaga wyżej)
        has_cargo = ldm is not None or wt is not None
        drop_postal = _s(r.get("drop_postal"))
        if has_cargo and not drop_postal:
            notes.append(f"Punkt {tag}: ładunek wymaga miejsca zrzutu (kraj i kod) - bez niego ładunek pominięto, "
                         "punkt zostaje zwykłym przystankiem.")
            has_cargo = False
        if has_cargo:
            if tpl > 0:                                       # 1 LDM = tpl t: brakującą wartość uzupełnia przelicznik, a waga większa niż wynika z LDM podnosi LDM
                ldm = min(max_ldm, wt / tpl) if ldm is None else effective_ldm(ldm, wt, tpl)
                wt = wt if wt is not None else ldm * tpl
            else:
                ldm = ldm if ldm is not None else min(max_ldm, wt / max_t * max_ldm)
                wt = wt if wt is not None else ldm / max_ldm * max_t
            if ldm > max_ldm + 1e-9 or wt > max_t + 1e-9:
                notes.append(f"Punkt {tag}: ładunek ({ldm:g} LDM, {wt:g} t) nie mieści się na naczepie "
                             f"({max_ldm:g} LDM / {max_t:g} t) - pominięto, punkt zostaje zwykłym przystankiem.")
                has_cargo = False
        if not has_cargo:
            stops.append(Stop(order_id=tag, kind="W", country=country, postal=postal, city=desc,
                              lat=float(lat), lon=float(lon)))
            continue
        dc = (_s(r.get("drop_country")) or country).upper()
        if len(dc) != 2:
            notes.append(f"Punkt {tag}: zrzut - podaj dwuliterowy kod kraju; ładunek pominięto.")
            stops.append(Stop(order_id=tag, kind="W", country=country, postal=postal, city=desc,
                              lat=float(lat), lon=float(lon)))
            continue
        dlat, dlon, dsrc = geocode(dc, drop_postal)
        if dsrc == "kraj":
            notes.append(f"Punkt {tag}, zrzut ({dc} {drop_postal}): nie udało się zlokalizować kodu - użyto środka kraju.")
        km = float(haversine_km(lat, lon, dlat, dlon)) * ROAD_FACTOR
        own.append({
            "id": tag, "source": "Własny", "start_country": country, "start_postal": postal, "start_city": desc,
            "end_country": dc, "end_postal": drop_postal, "end_city": _s(r.get("drop_desc")),
            "load_date": _date(r.get("date")), "unload_date": None, "weight_t": round(wt, 2), "ldm": round(ldm, 2),
            "distance_km": None, "price_eur": price if price is not None else 0.0,
            "client": f"własny ładunek {tag}", "load_type": "LTL", "vehicles": "", "body": "",
            "extras": "", "description": desc, "status": "Własny ładunek",
            "defaults_used": "własne dane" + ("" if price is not None else ", bez ceny"),
            "start_lat": float(lat), "start_lon": float(lon), "end_lat": float(dlat), "end_lon": float(dlon),
            "distance_est_km": round(km), "price_used_eur": price if price is not None else 0.0,
            "price_kind": "własny", "price_note": "własne dane z punktu dodatkowego", "exclusion": "",
        })
    return stops, pd.DataFrame(own), notes


def build_owned_orders(rows: Iterable[dict], geocode: Callable[[str, str], tuple], rules: CargoRules | None = None) -> tuple[pd.DataFrame, list[str]]:
    """**Punkty posiadane**: zlecenia, które już mamy (przyjęte, załadowane albo umówione) - jadą w KAŻDYM wariancie jako obowiązkowe, a kolejne zlecenia z giełdy
    są dobierane wokół nich (limit naczepy liczy się razem z nimi). Wiersz: ``client``, ``country``/``postal``/``city`` (załadunek), ``drop_country``/``drop_postal``/
    ``drop_city`` (rozładunek), ``ldm`` i/lub ``weight`` (oba puste = cała naczepa: 13,6 LDM / 24 t), ``price`` (puste = 0), ``date`` (załadunek), ``unload_date``.
    Numery ``O1``, ``O2``…; to samo zlecenie własne co w punkcie dodatkowym z ładunkiem (ta sama obsługa w optymalizatorze: ``forced_ids``), ale z pełnym opisem.
    Zwraca (tabela zleceń, uwagi); wiersz bez kodu załadunku albo rozładunku jest pomijany z uwagą."""
    from .parsers import FULL_TRUCK_LDM, FULL_TRUCK_TONS
    rules = rules or CargoRules()
    max_ldm, max_t, tpl = rules.max_ldm, rules.max_weight_t, rules.t_per_ldm or 0.0
    own, notes, n = [], [], 0
    for r in rows:
        postal, drop_postal = _s(r.get("postal")), _s(r.get("drop_postal"))
        if not postal and not drop_postal and not _s(r.get("client")):
            continue                                                  # pusty wiersz edytora
        n += 1
        tag = f"O{n}"
        country = (_s(r.get("country")) or "PL").upper()
        dc = (_s(r.get("drop_country")) or country).upper()
        if not postal or not drop_postal:
            notes.append(f"Zlecenie posiadane {tag}: podaj kod pocztowy załadunku i rozładunku - wiersz pominięto.")
            n -= 1
            continue
        if len(country) != 2 or len(dc) != 2:
            notes.append(f"Zlecenie posiadane {tag}: podaj dwuliterowe kody krajów - wiersz pominięto.")
            n -= 1
            continue
        if _invalid_notes(r, f"Zlecenie posiadane {tag}", notes, (("ldm", "LDM"), ("weight", "waga"), ("price", "cena")),
                          (("date", "data załadunku"), ("unload_date", "data rozładunku"))):
            notes.append(f"Zlecenie posiadane {tag}: popraw LDM i wagę - wiersz pominięto.")
            n -= 1
            continue
        a, b = _date(r.get("date")), _date(r.get("unload_date"))
        if a and b and b < a:
            notes.append(f"Zlecenie posiadane {tag}: data rozładunku jest przed datą załadunku.")
        ldm, wt, price = _f(r.get("ldm")), _f(r.get("weight")), _f(r.get("price"))
        if ldm is None and wt is None:
            ldm, wt = FULL_TRUCK_LDM, FULL_TRUCK_TONS
        elif tpl > 0:
            ldm = min(max_ldm, wt / tpl) if ldm is None else effective_ldm(ldm, wt, tpl)
            wt = wt if wt is not None else ldm * tpl
        else:
            ldm = ldm if ldm is not None else min(max_ldm, wt / max_t * max_ldm)
            wt = wt if wt is not None else ldm / max_ldm * max_t
        if ldm > max_ldm + 1e-9 or wt > max_t + 1e-9:
            notes.append(f"Zlecenie posiadane {tag}: ładunek ({ldm:g} LDM, {wt:g} t) nie mieści się na naczepie ({max_ldm:g} LDM / {max_t:g} t) - pominięto.")
            n -= 1
            continue
        lat, lon, src = geocode(country, postal)
        dlat, dlon, dsrc = geocode(dc, drop_postal)
        for label, code_src, c, p in (("załadunek", src, country, postal), ("rozładunek", dsrc, dc, drop_postal)):
            if code_src == "kraj":
                notes.append(f"Zlecenie posiadane {tag}, {label} ({c} {p}): nie udało się zlokalizować kodu - użyto środka kraju.")
        client = _s(r.get("client")) or f"posiadane {tag}"
        km = float(haversine_km(lat, lon, dlat, dlon)) * ROAD_FACTOR
        own.append({
            "id": tag, "source": "Posiadane", "start_country": country, "start_postal": postal, "start_city": _s(r.get("city")),
            "end_country": dc, "end_postal": drop_postal, "end_city": _s(r.get("drop_city")),
            "load_date": _date(r.get("date")), "unload_date": _date(r.get("unload_date")), "weight_t": round(wt, 2), "ldm": round(ldm, 2),
            "distance_km": None, "price_eur": price if price is not None else 0.0,
            "client": client, "load_type": "LTL", "vehicles": "", "body": "",
            "extras": "", "description": "", "status": "Posiadane zlecenie",
            "defaults_used": "posiadane zlecenie" + ("" if price is not None else ", bez ceny"),
            "start_lat": float(lat), "start_lon": float(lon), "end_lat": float(dlat), "end_lon": float(dlon),
            "distance_est_km": round(km), "price_used_eur": price if price is not None else 0.0,
            "price_kind": "własny", "price_note": "posiadane zlecenie (wpisane ręcznie)", "exclusion": "",
        })
    return pd.DataFrame(own), notes


# ---- tabele edytorów punktów (Streamlit): stałe typy kolumn, pusta tabela albo odtworzona z zapisanych wierszy
POINT_COLS = {"Kraj": str, "Kod pocztowy": str, "Opis": str, "Ładunek LDM": float, "Ładunek (t)": float, "Cena (EUR)": float, "Data odbioru": "date",
           "Zrzut: kraj": str, "Zrzut: kod": str, "Zrzut: opis": str}
OWNED_ORDER_COLS = {"Zleceniodawca": str, "Kraj zał.": str, "Kod zał.": str, "Miejscowość zał.": str, "Kraj rozł.": str, "Kod rozł.": str, "Miejscowość rozł.": str,
              "LDM": float, "Waga (t)": float, "Cena (EUR)": float, "Data zał.": "date", "Data rozł.": "date"}


def editor_frame(cols: dict, records=None) -> pd.DataFrame:
    """Tabela edytora o stałych typach kolumn (pusta albo z zapisanych wierszy)."""
    df = pd.DataFrame(records or [], columns=list(cols))
    for c, t in cols.items():
        if t == "date":
            df[c] = pd.to_datetime(df[c], errors="coerce")
        elif t is float:
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
        else:
            df[c] = df[c].where(df[c].notna(), "").astype(str) if len(df) else pd.Series(dtype=str)
    return df


def editor_records(df) -> list:
    if df is None or len(df) == 0:
        return []
    return json.loads(df.to_json(orient="records", date_format="iso", force_ascii=False))
