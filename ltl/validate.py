"""Kontrola danych wpisywanych przez użytkownika (i przysyłanych do API): jedne reguły dla wszystkich miejsc, komunikaty po polsku.

Sprawdzamy tylko to, co ktoś właśnie wpisuje albo poprawia - dane zapisane dawniej nie blokują edycji innych pól. Błąd = ``ValueError`` (API oddaje 400 z komunikatem).
Wartości niemożliwe (ujemne, nieczytelne, rok spoza zakresu) są odrzucane; rzeczy podejrzane, ale możliwe (rozładunek przed załadunkiem w już zapisanym zleceniu),
są tylko pokazywane jako ostrzeżenie (``workspace.validate``)."""
from __future__ import annotations

import math
import re
from datetime import date, datetime

import pandas as pd

MAX_LDM = 100.0                  # wyżej to na pewno literówka (naczepa ma ok. 13,6 LDM); przekroczenie limitu auta pokazuje osobne ostrzeżenie
MAX_WEIGHT_T = 200.0
MAX_EUR = 1_000_000.0
MAX_DISTANCE_KM = 30_000.0
YEARS_BACK, YEARS_AHEAD = 5, 3   # dopuszczalny rok daty względem bieżącego („2206” zamiast „2026” dawało koszt trasy liczony w milionach)

_NUMBER = re.compile(r"^-?(\d+(\.\d*)?|\.\d+)$")
_DAY_PL = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
_DAY_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([T ].*)?$")
_POSTAL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-]{0,15}$")

NUMBERS = {                       # pole zlecenia -> (nazwa w komunikacie, największa dopuszczalna wartość)
    "ldm": ("LDM", MAX_LDM), "weight_t": ("Waga (t)", MAX_WEIGHT_T), "price_eur": ("Fracht (EUR)", MAX_EUR),
    "extra_pay_eur": ("Dodatkowe wynagrodzenie (EUR)", MAX_EUR), "distance_km": ("Dystans (km)", MAX_DISTANCE_KM),
}
DAYS = {"load_date": "Data załadunku", "unload_date": "Data rozładunku"}
STAMPS = {"load_from": "Załadunek od", "load_to": "Załadunek do", "unload_from": "Rozładunek od", "unload_to": "Rozładunek do"}
TEXTS = {"client": 200, "dispatcher": 100, "start_city": 120, "end_city": 120, "note": 2000, "description": 4000}


def blank(x) -> bool:
    return x is None or x is pd.NaT or (isinstance(x, float) and math.isnan(x)) or (isinstance(x, str) and not x.strip())


def number(value, label: str, max_value: float | None = None, min_value: float = 0.0) -> float | None:
    """Liczba z pola (puste = ``None``). Tekst może mieć przecinek i spacje tysięcy; reszta, ujemne i nieskończone są odrzucane."""
    if blank(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"{label}: podaj liczbę.")
    if isinstance(value, str):
        s = re.sub(r"[\s\u00a0\u202f']", "", value)
        if "," in s and "." in s:
            s = s.replace("." if s.rfind(",") > s.rfind(".") else ",", "")
        s = s.replace(",", ".")
        if not _NUMBER.match(s):
            raise ValueError(f"{label}: „{value}” to nie jest liczba.")
        value = s
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label}: podaj liczbę.")
    if not math.isfinite(out):
        raise ValueError(f"{label}: podaj liczbę.")
    if out < min_value:
        raise ValueError(f"{label} nie może być ujemne." if min_value == 0 else f"{label} musi być co najmniej {min_value:g}.")
    if max_value is not None and out > max_value:
        raise ValueError(f"{label}: {out:g} to za dużo (najwyżej {max_value:g}) - sprawdź, czy nie ma literówki.")
    return out


def _check_year(d: date, label: str) -> None:
    year = date.today().year
    if not (year - YEARS_BACK <= d.year <= year + YEARS_AHEAD):
        raise ValueError(f"{label}: rok {d.year} jest poza zakresem ({year - YEARS_BACK}-{year + YEARS_AHEAD}).")


def day(value, label: str = "Data") -> str | None:
    """Data jako ``rrrr-mm-dd``. Tekst: ``rrrr-mm-dd`` albo ``dd.mm.rrrr`` (nic innego - „01/02/2026” bywało czytane po amerykańsku)."""
    if blank(value):
        return None
    try:
        if isinstance(value, datetime):
            d = value.date()
        elif isinstance(value, date):
            d = value
        else:
            s = str(value).strip()
            m = _DAY_PL.match(s)
            if m:
                d = date(int(m[3]), int(m[2]), int(m[1]))
            elif _DAY_ISO.match(s):
                d = date.fromisoformat(s[:10])
            else:
                raise ValueError
    except ValueError:
        raise ValueError(f"{label}: nie rozumiem „{value}” - podaj datę jako dd.mm.rrrr albo rrrr-mm-dd.")
    _check_year(d, label)
    return d.isoformat()


def stamp(value, label: str = "Data i godzina") -> str | None:
    """Data z godziną w zapisie ISO (``rrrr-mm-ddThh:mm``)."""
    if blank(value):
        return None
    try:
        out = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).strip())
    except ValueError:
        raise ValueError(f"{label}: nie rozumiem „{value}” - podaj datę i godzinę.")
    _check_year(out.date(), label)
    return out.isoformat(timespec="minutes")


def country(value, label: str = "Kraj") -> str:
    s = "" if blank(value) else str(value).strip().upper()
    if s and not (len(s) == 2 and s.isascii() and s.isalpha()):
        raise ValueError(f"{label}: podaj dwuliterowy kod (np. PL, DE).")
    return s


def postal(value, label: str = "Kod pocztowy") -> str:
    s = "" if blank(value) else str(value).strip()
    if s and not _POSTAL.match(s):
        raise ValueError(f"{label}: „{s}” nie wygląda na kod pocztowy (litery, cyfry, spacje i myślnik).")
    return s


def order_values(fields: dict) -> dict:
    """Sprawdza i ujednolica te pola zlecenia, które są w ``fields`` (pozostałe klucze przechodzą bez zmian)."""
    from .workspace import PAY_STATUSES, PAY_TERMS
    out = dict(fields)
    for k, v in fields.items():
        if k in NUMBERS:
            out[k] = number(v, NUMBERS[k][0], NUMBERS[k][1])
        elif k in DAYS:
            out[k] = day(v, DAYS[k])
        elif k in STAMPS:
            out[k] = stamp(v, STAMPS[k])
        elif k in ("start_country", "end_country"):
            out[k] = country(v, "Kraj załadunku" if k.startswith("start") else "Kraj rozładunku")
        elif k in ("start_postal", "end_postal"):
            out[k] = postal(v, "Kod załadunku" if k.startswith("start") else "Kod rozładunku")
        elif k in TEXTS:
            out[k] = "" if blank(v) else str(v).strip()[:TEXTS[k]]
        elif k == "pay_term_days":
            n = number(v, "Termin płatności")
            if n is not None and n not in PAY_TERMS:
                raise ValueError(f"Termin płatności: wybierz z listy ({', '.join(map(str, PAY_TERMS))} dni).")
            out[k] = None if n is None else int(n)
        elif k == "pay_status":
            if not blank(v) and v not in PAY_STATUSES:
                raise ValueError(f"Status płatności: {', '.join(PAY_STATUSES)}.")
    return out


def dates_reversed(load, unload) -> bool:
    """Czy rozładunek wypada przed załadunkiem (daty ISO albo puste)."""
    return bool(load and unload and str(unload) < str(load))


def vehicle(data: dict) -> dict:
    """Dane pojazdu z okna „Pojazdy”."""
    out = dict(data)
    out["name"] = str(data.get("name") or "").strip()[:60]
    if not out["name"]:
        raise ValueError("Podaj nazwę pojazdu albo numer rejestracyjny.")
    for k, label, top in (("max_ldm", "Maks. LDM", 40.0), ("max_weight_t", "Ładowność (t)", 100.0)):
        value = number(data.get(k), label, top)
        if not value:
            raise ValueError(f"{label} musi być większe od zera.")
        out[k] = value
    out["start_country"] = country(data.get("start_country"), "Kraj startu")
    out["start_postal"] = postal(data.get("start_postal"), "Kod startu")
    return out
