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


def order_extra_points(order: dict) -> str:
    """``extra_points_reason`` dla zapisanego zlecenia (plan trasy, pula): odległość z jego współrzędnych; punkt ze środka kraju nie jest podstawą."""
    pts = []
    for side in ("start", "end"):
        lat, lon = order.get(f"{side}_lat"), order.get(f"{side}_lon")
        c = COUNTRY_CENTROIDS.get(str(order.get(f"{side}_country") or "").upper(), (50.0, 10.0))
        if lat is None or lon is None or pd.isna(lat) or pd.isna(lon) or (abs(lat - c[0]) < 1e-6 and abs(lon - c[1]) < 1e-6):
            return extra_points_reason(None, None, order.get("description"))
        pts.append((float(lat), float(lon)))
    est = float(haversine_km(pts[0][0], pts[0][1], pts[1][0], pts[1][1])) * ROAD_FACTOR
    return extra_points_reason(order.get("distance_km"), round(est), order.get("description"))


def flag_cargo_checks(orders: pd.DataFrame, rules: CargoRules) -> pd.DataFrame:
    """Kolumny ``over_std`` (ponad zwykłą naczepę) i ``extra_points`` (możliwe dodatkowe punkty). Tylko znaczniki dla spedytora;
    potrzebne po ustaleniu położenia (``distance_est_km``, ``geo_precise``)."""
    df = orders.copy()
    recs = df.to_dict("records")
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
    row["quality_note"] = " ".join(x for x in (SWAP_NOTE if swapped else "", date_issue_text(row.get("load_date"), row.get("unload_date"))) if x)
    return row
