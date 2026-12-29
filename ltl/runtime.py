"""Parametry obliczeń (koszty, harmonogram, silnik tras) budowane z ustawień zapisanych w formacie.

Używa ich strona Kalkulatora, która nie ma własnego panelu ustawień: koszty i silnik tras bierze z wybranego formatu
ustawień (te same wartości, które Symulator zapisuje na bieżąco, gdy użytkownik je zmienia)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

from .cargo import MIN_T_PER_LDM, CargoRules, STD_LDM, STD_T
from .costs import CostParams, weekly_rest_days
from .pricing import ShortRule
from .routing import VALHALLA_URL, RouteOptions, TruckProfile
from .schedule import ScheduleParams
from .settings import PROVIDERS, global_part, sanitize
from .worktime import WorkRules


def format_values(data: dict | None, glob: dict | None = None) -> dict:
    """Ustawienia z bazy uzupełnione domyślnymi (brakujące lub błędne wartości = domyślne); koszty, kursy walut i reguły cen
    są wspólne dla wszystkich formatów (``glob`` z ``settings.load_global``) i zastępują wartości zapisane w formacie."""
    out = sanitize(data)
    if glob is not None:
        out.update(global_part(sanitize(glob)))
    return out


def country_rates(rows) -> tuple[dict, dict]:
    """Tabela krajów z ustawień ({cc, toll, fuel}) -> ({kraj: myto EUR/km}, {kraj: paliwo EUR/l}); wiersze bez stawki pomijamy (kraj dostaje stawkę ogólną)."""
    toll, fuel = {}, {}
    for r in rows or []:
        if r.get("toll") is not None:
            toll[r["cc"]] = float(r["toll"])
        if r.get("fuel") is not None:
            fuel[r["cc"]] = float(r["fuel"])
    return toll, fuel


def work_rules(s: Mapping) -> WorkRules | None:
    """Zasady czasu pracy kierowcy z ustawień (rozp. 561/2006); ``s_wk_on`` wyłączone = dawny, uproszczony model (doba = 9 h jazdy i obsługi razem).
    Odpoczynki dobowy i tygodniowy to te same ustawienia, które dotąd sterowały harmonogramem (``s_drest``, ``s_wrest``)."""
    if not s.get("s_wk_on", True):
        return None
    rest = min(float(s.get("s_drest", 11.0)), 18.0)                      # doba krótsza niż 6 h nie ma sensu: odpoczynek dobowy najwyżej 18 h
    return WorkRules(drive_day_h=float(s.get("s_wk_drive", 9.0)), ext_per_week=int(s.get("s_wk_ext", 2)), rest_h=rest,
                     short_rest_h=min(9.0, rest), short_per_week=int(s.get("s_wk_short", 0)), weekly_rest_h=float(s.get("s_wrest", 45.0)),
                     work_day_h=float(s.get("s_wk_work", 12.0)))


def cost_params(s: Mapping) -> CostParams:
    toll_cc, fuel_cc = country_rates(s.get("s_countries"))
    return CostParams(toll_by_country=toll_cc, fuel_by_country=fuel_cc, day_cost_eur=s["s_day"], avg_speed_kmh=s["s_speed"], fuel_l_per_100km=s["s_cons"],
                      fuel_price_eur=s["s_fuel"], toll_eur_per_km=s["s_toll"], channel_crossing_eur=s["s_chan"],
                      alpine_tunnel_eur=s["s_tun"], handling_h_per_stop=s["s_hand"], waypoint_stop_h=s["s_wph"],
                      weekly_rest_days=weekly_rest_days(s["s_wrest"]), rules=work_rules(s))


def short_rule(s: Mapping) -> ShortRule:
    """Reguła osobnego szacowania cen krótkich tras z ustawień; progi LDM są uporządkowane (od <= próg <= do), żeby błędne wartości nie dały dziur w przedziałach."""
    lo = float(s["s_sh_from"])
    hi = max(float(s["s_sh_to"]), lo)
    split = min(max(float(s["s_sh_split"]), lo), hi)
    return ShortRule(enabled=bool(s["s_sh_on"]), max_km=float(s["s_sh_km"]), ldm_from=lo, ldm_split=split, ldm_to=hi,
                     price_low=float(s["s_sh_p1"]), price_high=float(s["s_sh_p2"]))


def cargo_rules(s: Mapping) -> CargoRules:
    """Przelicznik t/LDM, próg zaznaczania ciężkich ofert i limity zestawu z ustawień (wspólnych dla wszystkich formatów)."""
    tpl = float(s["s_tpl"])
    return CargoRules(t_per_ldm=tpl if tpl >= MIN_T_PER_LDM else 0.0, warn_t_per_ldm=float(s["s_tplwarn"]),
                      max_ldm=float(s["s_maxldm"]), max_weight_t=float(s["s_maxt"]), fix_swapped=bool(s.get("s_swapfix", True)),
                      std_ldm=float(s.get("s_stdldm", STD_LDM)), std_weight_t=float(s.get("s_stdt", STD_T)))


def schedule_params(s: Mapping, cost: CostParams, start_at=None) -> ScheduleParams:
    return ScheduleParams(
        enabled=s["s_win"], speed_kmh=cost.avg_speed_kmh, max_work_h_day=cost.max_drive_h_day,
        max_drive_h_week=cost.max_drive_h_week, daily_rest_h=s["s_drest"], weekly_rest_h=s["s_wrest"],
        handling_h=cost.handling_h_per_stop, waypoint_h=cost.waypoint_stop_h, open_h=float(s["s_open"]),
        close_h=float(s["s_close"]), tolerance_h=s["s_tol"], charge_idle_days=s["s_idle"], start_at=start_at, rules=cost.rules)


def truck_profile(s: Mapping) -> TruckProfile:
    return TruckProfile(gross_weight_t=s["s_gvw"], axle_load_t=s["s_axle"], height_m=s["s_h"], width_m=s["s_w"],
                        length_m=s["s_len"], hazmat=s["s_hz"])


@dataclass(frozen=True)
class RouteConfig:
    provider: str                 # "valhalla" | "ors" | "none"
    valhalla_url: str
    ors_key: str
    truck: TruckProfile
    opts: RouteOptions
    speed_kmh: float


def route_config(s: Mapping, valhalla_url: str | None = None) -> RouteConfig:
    label = s.get("s_provider", PROVIDERS[0])
    provider = {"V": "valhalla", "O": "ors"}.get(str(label)[:1], "none")
    url = (valhalla_url or os.environ.get("VALHALLA_URL", VALHALLA_URL)) if provider == "valhalla" else VALHALLA_URL
    key = os.environ.get("ORS_API_KEY", "") if provider == "ors" else ""
    return RouteConfig(provider, url, key, truck_profile(s), RouteOptions(avoid_switzerland=s["s_avoidch"]), s["s_speed"])
