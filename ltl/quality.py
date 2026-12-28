"""Kontrola jakości danych ofert: zaznaczanie niemożliwych dat (rozładunek przed załadunkiem).

Giełdy (zwłaszcza kolumny Timocom) bywają odczytywane z datą rozładunku sprzed załadunku - w takim zleceniu okno rozładunku nie może się
zmieścić po oknie załadunku, więc przy włączonych oknach czasowych oferta nie wchodziłaby do żadnego wariantu. Oferta **nie jest wykluczana**:
data rozładunku jest pomijana w sprawdzaniu okien (``schedule.order_windows``), a oferta jest zaznaczona jasną czerwienią (kolumna
``date_issue``, opis w ``quality_note``). Moduł jest czysty (bez interfejsu)."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from .cargo import CargoRules, over_std_reason
from .geo import COUNTRY_CENTROIDS, ROAD_FACTOR, haversine_km
from .needs import to_ask
from .offer_text import extra_stops_mention, oversize_reason

EXTRA_KM_RATIO = 1.3        # km z oferty tyle razy większe niż wynika z kodów (i co najmniej o EXTRA_KM_MIN) = możliwe dodatkowe punkty
EXTRA_KM_MIN = 100.0


def _day(x) -> date | None:
    if x is None:
        return None
    try:
        t = pd.Timestamp(x)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(t) else t.date()


def date_issue(load_date, unload_date) -> bool:
    """Data rozładunku jest wcześniejsza niż data załadunku (brak którejś z dat = brak problemu)."""
    ld, ud = _day(load_date), _day(unload_date)
    return ld is not None and ud is not None and ud < ld


def date_issue_text(load_date, unload_date) -> str:
    """Ostrzeżenie do podpowiedzi w tabelach (pusty, gdy daty są poprawne)."""
    if not date_issue(load_date, unload_date):
        return ""
    return (f"Data rozładunku ({_day(unload_date):%d.%m}) jest przed datą załadunku ({_day(load_date):%d.%m}) - prawdopodobnie błąd danych z giełdy. "
            "Oferta nie jest wykluczana, ale data rozładunku jest pomijana przy sprawdzaniu okien czasowych. Sprawdź daty w ofercie.")


def flag_date_issues(orders: pd.DataFrame) -> pd.DataFrame:
    """Dodaje kolumnę ``date_issue`` (bool) i dopisuje ostrzeżenie do ``quality_note``; niczego nie wyklucza i nie zmienia dat."""
    df = orders.copy()
    flags = [date_issue(a, b) for a, b in zip(df["load_date"], df["unload_date"])] if len(df) else []
    df["date_issue"] = pd.Series(flags, index=df.index, dtype=bool)
    notes = df["quality_note"].fillna("").astype(str).tolist() if "quality_note" in df.columns else [""] * len(df)
    for i, (flag, a, b) in enumerate(zip(flags, df["load_date"], df["unload_date"])):
        if flag:
            notes[i] = " ".join(x for x in (notes[i], date_issue_text(a, b)) if x)
    df["quality_note"] = notes
    return df


def flag_oversize(orders: pd.DataFrame) -> pd.DataFrame:
    """Kolumna ``oversize``: dlaczego ładunek nie wejdzie na zwykłą naczepę (z opisu oferty), pusty tekst = mieści się. Tylko znacznik."""
    df = orders.copy()
    desc = df["description"].fillna("") if "description" in df.columns else [""] * len(df)
    df["oversize"] = pd.Series([oversize_reason(d) for d in desc], index=df.index, dtype=object)
    return df


def extra_points_reason(offer_km, est_km, description="") -> str:
    """Dlaczego spedytor powinien zapytać o dodatkowe punkty załadunku / rozładunku (pusty tekst = nic na to nie wskazuje).
    ``est_km``: odległość z położenia kodów (tylko dokładna - dla punktu ze środka kraju podaj None)."""
    parts = []
    if offer_km is not None and est_km is not None and pd.notna(offer_km) and pd.notna(est_km) and est_km > 0 \
            and offer_km >= est_km * EXTRA_KM_RATIO and offer_km - est_km >= EXTRA_KM_MIN:
        parts.append(f"w ofercie {float(offer_km):.0f} km, z kodów ok. {float(est_km):.0f} km")
    mention = extra_stops_mention(description)
    if mention:
        parts.append(f"w opisie „{mention}”")
    return "; ".join(parts)


def _text(x) -> str:
    return x if isinstance(x, str) else ""


def order_needs(order: dict) -> str:
    """O co zapytać przed przyjęciem zlecenia (najazdy, HDS, wymiana palet, cło…) - z opisu i dodatków oferty."""
    text = to_ask(_text(order.get("description")), _text(order.get("extras")))
    dup = _text(order.get("needs_dup"))                 # wymaganie, o którym mówi tylko duplikat tej oferty na giełdzie (``pipeline.add_dup_needs``)
    return "; ".join(x for x in (f"w opisie: {text}" if text else "", dup) if x)


TINY = 0.05                 # t i LDM: tyle wpisuje się w pole wymagane przez giełdę, gdy prawdziwej wartości się nie podaje („0,01”)


def tiny_load(ldm, weight) -> str:
    """Opis podejrzanie małego ładunku (waga i LDM bliskie zera albo cała naczepa bez wagi); taka oferta jedzie w wariantach „za darmo”. Pusty tekst = w porządku."""
    if ldm is None or weight is None or pd.isna(ldm) or pd.isna(weight) or weight > TINY or (TINY < ldm < 2):
        return ""
    g = lambda x: f"{float(x):.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"w ofercie {g(ldm)} LDM i {g(weight)} t"


KM_BELOW_LINE = 0.95        # dystans z oferty krótszy niż 95% linii prostej między kodami jest niemożliwy (literówka w kodzie, km albo inne miejsce)


def km_issue(offer_km, est_km) -> str:
    """Opis niemożliwego dystansu z oferty (``est_km`` = linia prosta x ``ROAD_FACTOR``, tylko dla dokładnych położeń); pusty tekst = w porządku."""
    if offer_km is None or est_km is None or pd.isna(offer_km) or pd.isna(est_km) or offer_km <= 0:
        return ""
    line = float(est_km) / ROAD_FACTOR
    if line < 50 or float(offer_km) >= line * KM_BELOW_LINE:
        return ""
    return f"w ofercie {float(offer_km):.0f} km, a w linii prostej między kodami jest {line:.0f} km"


def expired_day(row) -> date | None:
    """Ostatni dzień, w którym można załadować (koniec okna załadunku albo data załadunku)."""
    days = [d for d in (_day(row.get("load_to")), _day(row.get("load_date"))) if d]
    return max(days) if days else None


def flag_expired(orders: pd.DataFrame, today: date) -> pd.DataFrame:
    """Kolumna ``expired``: powód „data załadunku minęła (18.12)” dla ofert, których już nie da się załadować.

    Zlecenia ze statusem „Sprawdzone” / „Fix” (``prefer``) są pomijane - to nasze ładunki, także te już jadące. Gdy minęła większość wczytanych ofert, jest to
    zestaw archiwalny (np. analiza historii ofert albo wczorajszej wklejki) i nic nie jest oznaczane - inaczej cała tabela byłaby pusta."""
    df = orders.copy()
    recs = df.to_dict("records")
    late = []
    for r in recs:
        d = expired_day(r)
        late.append(f"data załadunku minęła ({d:%d.%m})" if d and d < today and not (r.get("prefer") is True) else "")
    if sum(1 for x in late if x) * 2 > len(late):
        late = [""] * len(late)
    df["expired"] = pd.Series(late, index=df.index, dtype=object)
    return df


def order_est_km(order: dict) -> float | None:
    """Odległość drogowa szacowana ze współrzędnych zapisanego zlecenia; None, gdy ich brak albo punkt jest środkiem kraju (nieznany kod)."""
    pts = []
    for side in ("start", "end"):
        lat, lon = order.get(f"{side}_lat"), order.get(f"{side}_lon")
        c = COUNTRY_CENTROIDS.get(str(order.get(f"{side}_country") or "").upper(), (50.0, 10.0))
        if lat is None or lon is None or pd.isna(lat) or pd.isna(lon) or (abs(lat - c[0]) < 1e-6 and abs(lon - c[1]) < 1e-6):
            return None
        pts.append((float(lat), float(lon)))
    return round(float(haversine_km(pts[0][0], pts[0][1], pts[1][0], pts[1][1])) * ROAD_FACTOR)


def order_extra_points(order: dict) -> str:
    """``extra_points_reason`` dla zapisanego zlecenia (plan trasy, pula): odległość z jego współrzędnych; punkt ze środka kraju nie jest podstawą."""
    est = order_est_km(order)
    return extra_points_reason(order.get("distance_km") if est is not None else None, est, order.get("description"))


def flag_cargo_checks(orders: pd.DataFrame, rules: CargoRules) -> pd.DataFrame:
    """Kolumny ``over_std`` (ponad zwykłą naczepę) i ``extra_points`` (możliwe dodatkowe punkty). Tylko znaczniki dla spedytora;
    potrzebne po ustaleniu położenia (``distance_est_km``, ``geo_precise``)."""
    df = orders.copy()
    recs = df.to_dict("records")
    precise = [r.get("distance_est_km") if r.get("geo_precise", True) else None for r in recs]
    df["needs"] = pd.Series([order_needs(r) for r in recs], index=df.index, dtype=object)
    df["bad_km"] = pd.Series([km_issue(r.get("distance_km"), e) for r, e in zip(recs, precise)], index=df.index, dtype=object)
    df["tiny"] = pd.Series([tiny_load(r["ldm"], r["weight_t"]) for r in recs], index=df.index, dtype=object)
    df["over_std"] = pd.Series([over_std_reason(r.get("ldm"), r.get("weight_t"), rules) for r in recs], index=df.index, dtype=object)
    df["extra_points"] = pd.Series([extra_points_reason(r.get("distance_km"), r.get("distance_est_km") if r.get("geo_precise", True) else None,
                                                        r.get("description")) for r in recs], index=df.index, dtype=object)
    return df


SWAP_NOTE = "Waga i LDM zostały zamienione miejscami przy wczytaniu (LDM z oferty był ponad limit zestawu, a waga mieściła się w limicie LDM). Sprawdź w ofercie."


def annotate_row(row: dict, rules: CargoRules | None = None) -> dict:
    """Wiersz zlecenia z puli (słownik): ``date_issue`` liczone na bieżąco z dat (zmiana daty w tabeli zdejmuje ostrzeżenie), ``swapped`` z puli (zdejmuje je
    ręczna zmiana wagi albo LDM) i ``quality_note`` z opisem obu. Zmienia i zwraca ten sam słownik."""
    issue = date_issue(row.get("load_date"), row.get("unload_date"))
    swapped = bool(row.get("swapped"))
    row["date_issue"], row["swapped"] = issue, swapped
    row["oversize"] = oversize_reason(row.get("description"))
    row["over_std"] = over_std_reason(row.get("ldm"), row.get("weight_t"), rules)
    row["extra_points"] = order_extra_points(row)
    row["needs"] = order_needs(row)
    row["tiny"] = tiny_load(row.get("ldm"), row.get("weight_t"))
    row["bad_km"] = km_issue(row.get("distance_km"), order_est_km(row))
    row["quality_note"] = " ".join(x for x in (SWAP_NOTE if swapped else "", date_issue_text(row.get("load_date"), row.get("unload_date"))) if x)
    return row
