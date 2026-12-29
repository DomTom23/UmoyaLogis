"""Czas pracy kierowcy wg rozporządzenia 561/2006 i polskiej ustawy (``ltl/worktime.py``, ``costs.trip_time``, ``schedule.simulate``).

Przypadki pochodzą z opisu zasad (kierowca.asmo-solutions.pl/czas-pracy-kierowcy): jazda 9/10 h, przerwa 45 min po 4,5 h, doba 13/15 h, 56 h w tygodniu,
90 h w dwóch tygodniach, odpoczynek tygodniowy najpóźniej po 6 x 24 h. Dokument różnic z dawnym modelem: ``CZAS_PRACY.md``."""
import math

import pytest

from ltl import runtime, settings
from ltl.costs import CostParams, operating_cost, trip_time
from datetime import datetime, timedelta
import random

from ltl.schedule import ScheduleParams, StopSpec, simulate
from tests.ref_schedule_rules import simulate_rules_reference
from ltl.worktime import WorkRules, duty_days, duty_days_prorated, weeks_needed

R = WorkRules()


def test_driving_limits_9h_and_10h_twice_a_week_and_handling_is_not_driving():
    assert duty_days(9.0, 0.0, R) == 1 and duty_days(10.0, 0.0, R) == 1                  # 10 h jazdy: jedno z dwóch wydłużeń
    assert duty_days(10.0, 0.0, WorkRules(ext_per_week=0)) == 2                           # bez wydłużeń 10 h jazdy to dwie doby
    assert duty_days(10.5, 0.0, R) == 2                                                   # 11 h w jednej dobie nie wolno
    # trzy doby w jednym tygodniu: tylko dwa wydłużenia do 10 h (9 + 10 + 10 = 29 h), więc 29,5 h jazdy nie mieści się w trzech dobach
    assert duty_days(29.0, 0.0, R) == 3 and duty_days(29.5, 0.0, R) == 4
    # załadunek i rozładunek nie wlicza się do limitu jazdy: 430 km (6,6 h jazdy + 2 x 2 h obsługi = 10,6 h) to jedna doba, nie dwie
    assert duty_days(430 / 65, 4.0, R) == 1


def test_work_time_and_the_13_hour_day():
    # 9 h jazdy + 4 h obsługi = 13 h pracy: ponad 12 h w dobie (system równoważny), więc dwie doby
    assert duty_days(9.0, 4.0, R) == 2
    assert duty_days(9.0, 3.0, R) == 1                                                    # 12 h pracy mieści się; doba z przerwą 45 min = 12,75 h <= 13 h
    assert duty_days(9.0, 3.5, WorkRules(work_day_h=13.0)) == 2                           # 12,5 h pracy + 45 min przerwy = 13,25 h > okno 13 h
    assert duty_days(9.0, 3.5, WorkRules(work_day_h=13.0, short_per_week=3)) == 1         # skrócony odpoczynek (9 h) = doba do 15 h
    assert duty_days(0.0, 24.0, R) == 2 and duty_days(0.0, 0.0, R) == 1


def test_weekly_and_two_week_driving_limits_and_the_six_day_clock():
    assert weeks_needed(56.0, 56.0, 6, R) == 1 and weeks_needed(56.5, 56.5, 6, R) == 2
    assert weeks_needed(90.0, 90.0, 10, R) == 2 and weeks_needed(90.5, 90.5, 10, R) == 3          # 56 + 34 w dwóch tygodniach
    assert weeks_needed(146.0, 146.0, 17, R) == 3 and weeks_needed(146.5, 146.5, 17, R) == 4       # 56 + 34 + 56
    assert weeks_needed(10.0, 10.0, 7, R) == 2                                                     # siódma doba pracy wymaga odpoczynku tygodniowego (zegar 144 h)
    assert weeks_needed(10.0, 61.0, 6, R) == 2                                                     # 60 h pracy w tygodniu


def test_trip_time_with_rules_matches_the_complaint_about_430_km():
    """430 km z dwoma przystankami: jedna doba pracy (przerwa 45 min po 4,5 h, razem 11,4 h), nie dwie jak w dawnym modelu 9 h jazdy i obsługi razem."""
    legacy, new = CostParams(), CostParams(rules=R)
    assert trip_time(430, 2, legacy)["days"] == 2 and trip_time(430, 2, new)["days"] == 1
    assert operating_cost(430, 2, new)["labor"] == 300.0 and operating_cost(430, 2, legacy)["labor"] == 600.0
    assert trip_time(0, 12, new)["days"] == 2 and trip_time(0, 12, legacy)["days"] == 3
    # odpoczynek tygodniowy dodaje swoje doby (45 h = 2 doby w kosztach), a bez zasad wynik jest dawny
    long_new = trip_time(65 * 70, 2, CostParams(rules=R, weekly_rest_days=2.0))
    assert long_new["days"] == duty_days(70.0, 4.0, R) + 2.0                               # 70 h jazdy = 56 + 14 h: jeden odpoczynek tygodniowy (2 doby w kosztach)
    assert trip_time(585, 2, legacy)["days"] == 2                                          # bez ``rules`` nic się nie zmienia
    # proporcjonalnie (limit cen szacunkowych): minimum jedna doba, potem godziny pracy / 12 h albo doba z przerwami / 13 h
    assert duty_days_prorated(6.6, 4.0, R) == 1.0 and duty_days_prorated(9.0, 6.0, R) > 1.0


def test_one_driving_day_with_two_45_minute_breaks_like_in_the_example():
    """Przykład ze strony: 6:30-11:00 jazda 4,5 h, przerwa 45 min, jazda do 9 h, przerwa 45 min, ostatnia godzina - 10 h jazdy w 11,5 h."""
    p = ScheduleParams(enabled=False, rules=R)
    res = simulate([0.0, 10.0], [StopSpec("S", "S"), StopSpec("W", "W"), StopSpec("W", "X")], p)
    assert abs(res.total_h - 11.5) < 1e-9 and abs(res.rest_h - 1.5) < 1e-9
    # po 9 h jazdy kolejny odpoczynek zaczyna się od razu, bez dodatkowej przerwy: 9 h jazdy = jedna przerwa
    res9 = simulate([0.0, 9.0], [StopSpec("S", "S"), StopSpec("W", "W"), StopSpec("W", "X")], p)
    assert abs(res9.total_h - 9.75) < 1e-9
    # 11 h jazdy: po 10 h odpoczynek dobowy 11 h i ostatnia godzina następnego dnia
    res11 = simulate([0.0, 11.0], [StopSpec("S", "S"), StopSpec("W", "W"), StopSpec("W", "X")], p)
    assert abs(res11.total_h - (10 + 1.5 + 11 + 1)) < 1e-9
    # bez wydłużeń: 9 h, odpoczynek, 2 h
    res_no_ext = simulate([0.0, 11.0], [StopSpec("S", "S"), StopSpec("W", "W"), StopSpec("W", "X")], ScheduleParams(enabled=False, rules=WorkRules(ext_per_week=0)))
    assert abs(res_no_ext.total_h - (9 + 0.75 + 11 + 2 + 0.0)) < 1e-9


def test_loading_does_not_reset_driving_and_counts_to_the_day():
    """3 h jazdy, godzina załadunku, dalej do przerwy zostaje 1,5 h jazdy (załadunek nie zeruje licznika jazdy)."""
    p = ScheduleParams(enabled=False, rules=R)
    s4 = [StopSpec("S", "S"), StopSpec("L", "A", None, 0.0), StopSpec("U", "A", None, 1.0), StopSpec("W", "B", None, 0.0)]
    res = simulate([0.0, 3.0, 3.0], s4, p)                 # 3 h jazdy, 1 h rozładunku, 3 h jazdy: przerwa 45 min po pierwszych 1,5 h drugiego odcinka
    assert abs(res.total_h - (3 + 1 + 3 + 0.75)) < 1e-9
    assert abs(res.rest_h - 0.75) < 1e-9


def test_the_day_window_counts_waiting_and_a_long_service_is_split_by_the_daily_rest():
    p = ScheduleParams(enabled=False, rules=R)
    # 9 h jazdy + 4 h obsługi: 11 h pracy w pierwszej dobie, godzina pracy zostaje, reszta po odpoczynku 11 h
    res = simulate([0.0, 9.0], [StopSpec("S", "S"), StopSpec("L", "A", None, 0.0), StopSpec("U", "A", None, 4.0)], p)
    assert abs(res.total_h - (9 + 0.75 + 3 + 11 + 1)) < 1e-9
    # czekanie na okno wlicza się do doby: przyjazd o 6:00, okno od 14:00 (8 h czekania), 6 h obsługi -> doba (13 h) kończy się po 5 h obsługi
    w = (to_h_day(14.0), to_h_day(20.0))
    res2 = simulate([0.0, 0.0], [StopSpec("S", "S"), StopSpec("L", "A", w, 6.0)], ScheduleParams(enabled=True, start_at=None, rules=R))
    assert abs(res2.wait_h) < 1e-9                              # start automatyczny: przyjazd dokładnie na otwarcie okna (bez czekania)
    # start ręczny o 6:00: czekanie 8 h, potem praca 5 h (doba 13 h), odpoczynek 11 h i godzina pracy
    from datetime import datetime
    pm = ScheduleParams(enabled=True, start_at=datetime(2000, 1, 1, 6, 0), rules=R)
    res3 = simulate([0.0, 0.0], [StopSpec("S", "S"), StopSpec("L", "A", w, 6.0)], pm)
    assert abs(res3.wait_h - 8.0) < 1e-9 and abs(res3.total_h - (8 + 5 + 11 + 1)) < 1e-9


def to_h_day(hour: float) -> float:
    return hour                                           # 1 stycznia 2000 od 0:00 = godzina 0


def _drive(h: float, p: ScheduleParams):
    return simulate([0.0, h], [StopSpec("S", "S"), StopSpec("W", "W"), StopSpec("W", "X")], p)


def test_weekly_rest_after_56_hours_of_driving_90_hours_in_two_weeks_and_six_days():
    p = ScheduleParams(enabled=False, rules=R)
    # 60 h jazdy: tydzień 1 = 2 doby po 10 h (wydłużenia) + 4 doby po 9 h = 56 h, odpoczynek tygodniowy 45 h, potem 4 h
    # czas = 60 h jazdy + 8 przerw 45 min + 5 odpoczynków dobowych 11 h + odpoczynek tygodniowy 45 h
    res = _drive(60.0, p)
    assert abs(res.total_h - (60 + 8 * 0.75 + 5 * 11 + 45)) < 1e-9 and abs(res.rest_h - (8 * 0.75 + 5 * 11 + 45)) < 1e-9
    # 100 h: tydzień 1 = 56 h, tydzień 2 tylko 34 h (limit 90 h w dwóch tygodniach: 56 + 34), tydzień 3 = 10 h; dwa odpoczynki tygodniowe, 8 odpoczynków dobowych
    # i 14 przerw po 45 min (6 + 6 + 2 w tygodniach 1, 2 i 3: doby po 10 h mają dwie przerwy, po 9 h jedną): 100 + 12 + 88 + 90 = 290 h
    res = _drive(100.0, p)
    assert abs(res.total_h - 290.0) < 1e-9 and abs(res.rest_h - 190.0) < 1e-9
    no_90 = simulate([0.0, 100.0], [StopSpec("S", "S"), StopSpec("W", "W"), StopSpec("W", "X")],
                     ScheduleParams(enabled=False, rules=WorkRules(drive_2week_h=1000.0)))
    assert no_90.rest_h < res.rest_h                                                     # bez limitu 90 h jest tylko jeden odpoczynek tygodniowy (po 56 h)
    # zegar 144 h: krótkie doby (1 h jazdy, potem długie czekanie na okno) i tak wymagają odpoczynku tygodniowego najpóźniej po 6 x 24 h
    windows = [None] + [(13.0 * i, 13.0 * i + 12.0) for i in range(1, 15)]
    specs = [StopSpec("S", "S")] + [StopSpec("W", f"X{i}", windows[i], 0.0) for i in range(1, 15)]
    legs = [0.0] + [1.0] * 14
    clock = simulate(legs, specs, ScheduleParams(enabled=True, start_at=datetime(2000, 1, 1), tolerance_h=1000.0, rules=R))
    no_clock = simulate(legs, specs, ScheduleParams(enabled=True, start_at=datetime(2000, 1, 1), tolerance_h=1000.0, rules=WorkRules(week_cycle_h=10000.0)))
    assert clock.rest_h == 45.0 and no_clock.rest_h == 0.0 and clock.end_h > no_clock.end_h        # po 6 dobach wstawiony odpoczynek tygodniowy


def test_runtime_builds_rules_from_settings_and_can_turn_them_off():
    v = settings.sanitize({})
    assert runtime.work_rules(v) == R and runtime.cost_params(v).rules == R and runtime.schedule_params(v, runtime.cost_params(v)).rules == R
    off = settings.sanitize({"s_wk_on": False})
    assert runtime.work_rules(off) is None and runtime.cost_params(off).rules is None
    custom = settings.sanitize({"s_wk_work": 8, "s_wk_ext": 0, "s_wk_short": 3, "s_wk_drive": 8, "s_drest": 12, "s_wrest": 48})
    r = runtime.work_rules(custom)
    assert (r.work_day_h, r.ext_per_week, r.short_per_week, r.drive_day_h, r.rest_h, r.weekly_rest_h) == (8.0, 0, 3, 8.0, 12.0, 48.0)
    assert settings.sanitize({"s_wk_work": 40})["s_wk_work"] == 13.0 and settings.sanitize({"s_wk_ext": 5})["s_wk_ext"] == 2
    assert runtime.work_rules(settings.sanitize({"s_drest": 24})).rest_h == 18.0           # doba krótsza niż 6 h nie ma sensu


def test_schedule_never_takes_more_days_than_the_costs_pay_for():
    """Spójność: liczba dób z harmonogramu (``simulate``) nie przekracza dób z kosztów (``trip_time``) dla tras ze załadunkami na początku i rozładunkami na końcu."""
    p = ScheduleParams(enabled=False, rules=R)
    cp = CostParams(rules=R)
    for km in range(0, 4001, 100):
        for n_orders in (1, 2, 3):
            kinds = ["L"] * n_orders + ["U"] * n_orders
            legs = [0.0, 0.0] + [km / 65.0 / (len(kinds) - 1)] * (len(kinds) - 1)
            specs = [StopSpec("S", "S")] + [StopSpec(k, f"O{i}", None, 2.0) for i, k in enumerate(kinds)]
            cal = math.ceil(simulate(legs, specs, p).total_h / 24.0 - 1e-9)
            assert cal <= trip_time(km, 2 * n_orders, cp)["days"], (km, n_orders)


def test_without_rules_the_schedule_is_the_old_model():
    """Bez ``rules`` harmonogram jest dawny (9 h jazdy i obsługi w dobie) - ten sam wynik co przed wdrożeniem zasad."""
    legacy = ScheduleParams(enabled=False)
    res = simulate([0.0, 9.0], [StopSpec("S", "S"), StopSpec("L", "A", None, 2.0), StopSpec("U", "A", None, 0.0)], legacy)
    assert abs(res.total_h - 22.0) < 1e-9                                                  # 9 h jazdy, odpoczynek 11 h, 2 h załadunku
    new = simulate([0.0, 9.0], [StopSpec("S", "S"), StopSpec("L", "A", None, 2.0), StopSpec("U", "A", None, 0.0)], ScheduleParams(enabled=False, rules=R))
    assert abs(new.total_h - 11.75) < 1e-9                                                 # z zasadami: przerwa 45 min i załadunek w tej samej dobie (11 h pracy)


def test_settings_panel_exposes_the_work_time_rules_and_the_twin_cargo_radius():
    fields = {f["key"]: f for g in settings.settings_ui() for f in g["fields"]}
    for key in ("s_wk_on", "s_wk_drive", "s_wk_ext", "s_wk_work", "s_wk_short", "s_drest", "s_wrest", "s_dtwin"):
        assert key in fields, key
    assert fields["s_wk_work"]["when"] == {"key": "s_wk_on", "truthy": True} and fields["s_drest"].get("when") is None       # odpoczynek dobowy liczy się też bez okien czasowych
    assert fields["s_dtwin"]["unit"] == "km" and settings.sanitize({"s_dtwin": 900})["s_dtwin"] == 500.0
    assert settings.sanitize({})["s_dtwin"] == 200.0 and settings.sanitize({})["s_wk_on"] is True
    assert "s_wk_work" in settings.FORMAT_KEYS and "s_wk_work" not in settings.GLOBAL_KEYS            # czas pracy jest ustawieniem osobistym (format), jak prędkość i obsługa


def test_fast_schedule_equals_the_readable_reference_on_random_runs():
    """``schedule._simulate_rules`` (zmienne lokalne, szybki) liczy dokładnie to samo co wzorzec obiektowy ``tests/ref_schedule_rules.py``: ten sam start, koniec,
    odpoczynki, czekanie, spóźnienia i czasy każdego przystanku - także w trybie ``fast`` optymalizatora."""
    rnd = random.Random(11)
    for _ in range(600):
        r = WorkRules(drive_day_h=rnd.choice([8, 9, 9, 10]), ext_per_week=rnd.choice([0, 1, 2]), short_per_week=rnd.choice([0, 0, 2, 3]),
                      work_day_h=rnd.choice([8, 10, 12, 13]), rest_h=rnd.choice([9, 11, 11, 12]), weekly_rest_h=rnd.choice([24, 45, 45]))
        k = rnd.randint(2, 9)
        kinds = ["S"] + [rnd.choice("LUW") for _ in range(k - 1)]
        base, windows = 0.0, []
        for i in range(k):
            if i > 0 and rnd.random() < 0.5:
                lo = base + rnd.uniform(0, 40)
                windows.append((lo, lo + rnd.uniform(2, 24)))
                base = lo
            else:
                windows.append(None)
        start = rnd.choice([None, None, datetime(2000, 1, 1) + timedelta(hours=rnd.choice([6, 30]))])
        legs = [0.0] + [rnd.choice([0.0, 0.5, 2.0, 4.0, 5.0, 9.0, 12.0, 20.0, 35.0]) for _ in range(k - 1)]
        service = [rnd.choice([0.0, 0.5, 2.0, 2.0, 5.0, 14.0]) for _ in range(k)]
        specs = [StopSpec(kinds[i], f"O{i}", windows[i], service[i]) for i in range(k)]
        p = ScheduleParams(enabled=True, rules=r, start_at=start, tolerance_h=rnd.choice([0.0, 2.0]))
        for fast in (False, True):
            a, b = simulate(legs, specs, p, fast=fast), simulate_rules_reference(legs, specs, p, fast=fast)
            assert a.feasible == b.feasible and abs(a.max_late_h - b.max_late_h) < 1e-9
            if fast and not a.feasible:
                continue
            assert all(abs(x - y) < 1e-9 for x, y in ((a.start_h, b.start_h), (a.end_h, b.end_h), (a.rest_h, b.rest_h), (a.wait_h, b.wait_h)))
            assert len(a.stops) == len(b.stops)
            for x, y in zip(a.stops, b.stops):
                assert (x.kind, x.order_id) == (y.kind, y.order_id) and all(abs(u - v) < 1e-9 for u, v in (
                    (x.arrive_h, y.arrive_h), (x.start_h, y.start_h), (x.end_h, y.end_h), (x.wait_h, y.wait_h), (x.rest_h, y.rest_h), (x.late_h, y.late_h)))


def test_exclusion_reasons_are_split_only_outside_parentheses():
    """Podsumowanie powodów wykluczenia dzieliło tekst po „, ” także w nawiasach: z jednego powodu robiły się „430 km)”, „LDM”, „cena i data”, „miejsca do 200 km)”."""
    from ltl.pricing import split_reasons
    text = ("bez ceny: szacunek 1714 EUR to ponad 2 x koszt zlecenia (883 EUR = paliwo 197 + praca 600 + myto 86, 430 km), "
            "duplikat T1 (identyczny ładunek: ta sama waga, LDM, cena i data, miejsca do 200 km), wymaga windy")
    assert split_reasons(text) == ["bez ceny: szacunek 1714 EUR to ponad 2 x koszt zlecenia (883 EUR = paliwo 197 + praca 600 + myto 86, 430 km)",
                                   "duplikat T1 (identyczny ładunek: ta sama waga, LDM, cena i data, miejsca do 200 km)", "wymaga windy"]
    assert split_reasons("") == [] and split_reasons(None) == [] and split_reasons("FTL") == ["FTL"] and split_reasons("a, b") == ["a", "b"]
