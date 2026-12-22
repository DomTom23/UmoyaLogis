"""Kontrola jakości danych ofert: zaznaczanie niemożliwych dat (rozładunek przed załadunkiem).

Giełdy (zwłaszcza kolumny Timocom) bywają odczytywane z datą rozładunku sprzed załadunku - w takim zleceniu okno rozładunku nie może się
zmieścić po oknie załadunku, więc przy włączonych oknach czasowych oferta nie wchodziłaby do żadnego wariantu. Oferta **nie jest wykluczana**:
data rozładunku jest pomijana w sprawdzaniu okien (``schedule.order_windows``), a oferta jest zaznaczona jasną czerwienią (kolumna
``date_issue``, opis w ``quality_note``). Moduł jest czysty (bez interfejsu)."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from .offer_text import oversize_reason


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


SWAP_NOTE = "Waga i LDM zostały zamienione miejscami przy wczytaniu (LDM z oferty był ponad limit zestawu, a waga mieściła się w limicie LDM). Sprawdź w ofercie."


def annotate_row(row: dict) -> dict:
    """Wiersz zlecenia z puli (słownik): ``date_issue`` liczone na bieżąco z dat (zmiana daty w tabeli zdejmuje ostrzeżenie), ``swapped`` z puli (zdejmuje je
    ręczna zmiana wagi albo LDM) i ``quality_note`` z opisem obu. Zmienia i zwraca ten sam słownik."""
    issue = date_issue(row.get("load_date"), row.get("unload_date"))
    swapped = bool(row.get("swapped"))
    row["date_issue"], row["swapped"] = issue, swapped
    row["oversize"] = oversize_reason(row.get("description"))
    row["quality_note"] = " ".join(x for x in (SWAP_NOTE if swapped else "", date_issue_text(row.get("load_date"), row.get("unload_date"))) if x)
    return row
