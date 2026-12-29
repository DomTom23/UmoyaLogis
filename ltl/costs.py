"""Moduł 2: koszty operacyjne i marża."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping, Optional

from .worktime import WorkRules, duty_days, duty_days_prorated, weeks_needed


@dataclass(frozen=True)
class CostParams:
    day_cost_eur: float = 300.0        # auto + kierowca za dzień pracy
    avg_speed_kmh: float = 65.0
    fuel_l_per_100km: float = 27.0
    fuel_price_eur: float = 1.70
    toll_eur_per_km: float = 0.20
    max_drive_h_day: float = 9.0       # limit jazdy na dobę
    max_drive_h_week: float = 56.0     # limit jazdy na tydzień
    handling_h_per_stop: float = 2.0   # każdy załadunek / rozładunek
    weekly_rest_days: float = 2.0      # ~45 h odpoczynku po wyczerpaniu 56 h
    channel_crossing_eur: float = 0.0  # opłata za Eurotunel / prom przez La Manche (za jedną przeprawę)
    alpine_tunnel_eur: float = 0.0     # opłata za płatny tunel alpejski (za jeden tunel)
    waypoint_stop_h: float = 0.0       # postój w każdym obowiązkowym punkcie dodatkowym
    # stawki wg kraju (kod ISO -> wartość); kraj bez wpisu dostaje stawkę ogólną powyżej. Działają tam, gdzie znamy kilometry w krajach (trasa po drogach).
    toll_by_country: Mapping[str, float] = field(default_factory=dict, hash=False)     # myto EUR/km
    fuel_by_country: Mapping[str, float] = field(default_factory=dict, hash=False)     # cena paliwa EUR/l (tam, gdzie się jedzie)
    rules: Optional[WorkRules] = None  # zasady czasu pracy (rozp. 561/2006, ``worktime``); None = dawny model: doba = 9 h jazdy i obsługi razem


def weekly_rest_days(weekly_rest_h: float) -> float:
    """Tygodniowy odpoczynek w pełnych dobach (45 h = 2 doby): jeden model czasu dla kosztów i harmonogramu."""
    return float(max(0, math.ceil(weekly_rest_h / 24.0 - 1e-9)))


def trip_time(distance_km: float, n_stops: int, p: CostParams, extra_h: float = 0.0, round_days: bool = True) -> dict:
    """Czas jazdy i liczba dni pracy z uwzględnieniem pauz.

    Z ``p.rules`` (zasady czasu pracy): doby liczy ``worktime.duty_days`` - jazda najwyżej 9 h (10 h dwa razy w tygodniu), jazda i obsługa razem do
    ``work_day_h``, doba z przerwami 45 min po 4,5 h jazdy najwyżej 13 h; obsługa (załadunki) NIE wlicza się do limitu jazdy. Odpoczynki tygodniowe
    (``worktime.weeks_needed``: 56 h jazdy w tygodniu, 90 h w dwóch tygodniach, 60 h pracy, 6 dób) dodają ``weekly_rest_days`` każdy.

    Bez ``p.rules`` (dawny model): dzień pracy = max_drive_h_day godzin (jazda + załadunki razem). Po każdych 56 h jazdy
    doliczany jest tygodniowy odpoczynek (płatny jak dzień pracy: auto stoi, kierowca jest w kosztach).

    ``round_days=False`` liczy dni proporcjonalnie do godzin pracy (minimum jeden dzień) zamiast zaokrąglać w górę do pełnych dni: tak
    wygląda udział zlecenia w kosztach wspólnej trasy (pełny, zaokrąglony dzień dostaje dopiero cała trasa), używa tego limit cen szacunkowych.
    """
    drive_h = distance_km / p.avg_speed_kmh
    other_h = n_stops * p.handling_h_per_stop + extra_h
    work_h = drive_h + other_h
    r = p.rules
    if r is not None:
        d = duty_days(drive_h, other_h, r) if round_days else duty_days_prorated(drive_h, other_h, r)
        weeks = weeks_needed(drive_h, work_h, int(math.ceil(d - 1e-9)), r)
        return {"drive_h": drive_h, "work_h": work_h, "days": d + (weeks - 1) * p.weekly_rest_days}
    work_days = max(1, math.ceil(work_h / p.max_drive_h_day - 1e-9)) if round_days else max(1.0, work_h / p.max_drive_h_day)
    weekly_rests = max(0, math.ceil(drive_h / p.max_drive_h_week - 1e-9) - 1)
    days = work_days + weekly_rests * p.weekly_rest_days
    return {"drive_h": drive_h, "work_h": work_h, "days": days}


def country_costs(distance_km: float, km_by_country: Mapping[str, float], p: CostParams) -> list[dict]:
    """Rozbicie na kraje: [{cc, km, toll, fuel}] - kilometry skalowane do ``distance_km``, stawki kraju albo ogólne."""
    total = float(sum(km_by_country.values()))
    scale = distance_km / total if total > 0 else 0.0
    cons = p.fuel_l_per_100km / 100.0
    rows = []
    for cc, km in km_by_country.items():
        km = float(km) * scale
        rows.append({"cc": cc, "km": km, "toll": km * p.toll_by_country.get(cc, p.toll_eur_per_km),
                     "fuel": km * cons * p.fuel_by_country.get(cc, p.fuel_price_eur)})
    return rows


def operating_cost(distance_km: float, n_stops: int, p: CostParams, extra_h: float = 0.0,
                   km_by_country: Mapping[str, float] | None = None, round_days: bool = True) -> dict:
    """Koszty trasy. Z ``km_by_country`` (kilometry w krajach) i stawkami krajów myto i paliwo liczą się wg kraju; bez nich - stawką ogólną
    od całego dystansu (jak dotąd). ``by_country`` w wyniku to rozbicie na kraje (gdy znamy kilometry)."""
    t = trip_time(distance_km, n_stops, p, extra_h, round_days)
    labor = t["days"] * p.day_cost_eur
    rows = country_costs(distance_km, km_by_country, p) if km_by_country else None
    if rows and (p.toll_by_country or p.fuel_by_country):
        fuel, tolls = sum(r["fuel"] for r in rows), sum(r["toll"] for r in rows)
    else:
        fuel = distance_km * (p.fuel_l_per_100km / 100.0) * p.fuel_price_eur
        tolls = distance_km * p.toll_eur_per_km
    out = {**t, "labor": labor, "fuel": fuel, "tolls": tolls, "total": labor + fuel + tolls}
    if rows:
        out["by_country"] = rows
    return out


def profit(revenue_eur: float, distance_km: float, n_stops: int, p: CostParams, extra_h: float = 0.0,
           km_by_country: Mapping[str, float] | None = None) -> dict:
    c = operating_cost(distance_km, n_stops, p, extra_h, km_by_country)
    c["revenue"] = revenue_eur
    c["profit"] = revenue_eur - c["total"]
    return c
