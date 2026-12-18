"""Czas pracy kierowcy: jazda, przerwy, odpoczynki i czas pracy wg rozporządzenia (WE) 561/2006 i polskiej ustawy o czasie pracy kierowców.

Jeden zestaw zasad (``WorkRules``) zasila koszty (``costs.trip_time``: liczba dób pracy i odpoczynków tygodniowych dla samej długości trasy i liczby
przystanków) oraz harmonogram (``schedule.simulate``: kolejność godzin na prawdziwych odcinkach trasy z oknami czasowymi). Dokument źródłowy
i lista różnic z dawnym modelem: ``CZAS_PRACY.md``.

Zasady, które model odwzorowuje (wartości domyślne):

* **Jazda** (tylko prowadzenie pojazdu, bez załadunków i rozładunków): 9 h na dobę, 10 h najwyżej 2 razy w tygodniu; 56 h w tygodniu; 90 h w dwóch
  kolejnych tygodniach (wzór 56 + 34 + 56 + 34...).
* **Przerwa**: 45 min po 4,5 h jazdy (czas postoju na załadunku nie zeruje licznika jazdy); po drugim odcinku 4,5 h zaczyna się odpoczynek dobowy,
  więc dodatkowa przerwa nie jest potrzebna.
* **Doba pracy**: odpoczynek dobowy musi się zmieścić w 24 h od końca poprzedniego odpoczynku, więc doba (jazda + inna praca + przerwy + czekanie)
  trwa najwyżej 24 - 11 = 13 h, a po skróceniu odpoczynku do 9 h (najwyżej 3 razy między odpoczynkami tygodniowymi) 15 h.
* **Czas pracy** (jazda + załadunek, rozładunek i inne czynności): w dobie do ``work_day_h`` (norma 8 h, w systemie równoważnym do 12 h), w tygodniu do 60 h.
* **Odpoczynek tygodniowy**: 45 h, najpóźniej po 6 okresach po 24 h (144 h) od końca poprzedniego; po 56 h jazdy (albo po 90 h w dwóch tygodniach) także.

Nie odwzorowujemy (patrz ``CZAS_PRACY.md``): podziału odpoczynku 3 + 9 h i przerwy 15 + 30 min, skróconego odpoczynku tygodniowego (24 h) z rekompensatą,
pracy w porze nocnej (10 h), średniej 48 h w okresie rozliczeniowym, załogi dwuosobowej, wyjątków (prom, nadzwyczajne okoliczności) i tygodnia
kalendarzowego (poniedziałek - niedziela): tydzień liczymy od ostatniego odpoczynku tygodniowego.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cached_property

EPS = 1e-9
DAY_H = 24.0


@dataclass(frozen=True)
class WorkRules:
    drive_day_h: float = 9.0          # dzienny czas jazdy
    ext_per_week: int = 2             # ile razy w tygodniu jazda może być wydłużona do ``drive_ext_h`` (0 = nigdy)
    drive_ext_h: float = 10.0
    drive_week_h: float = 56.0        # tygodniowy czas jazdy
    drive_2week_h: float = 90.0       # czas jazdy w dwóch kolejnych tygodniach
    break_after_h: float = 4.5        # jazda bez przerwy
    break_h: float = 0.75             # przerwa (45 min; podział 15 + 30 min nie zmienia sumy)
    rest_h: float = 11.0              # regularny odpoczynek dobowy
    short_rest_h: float = 9.0         # skrócony odpoczynek dobowy
    short_per_week: int = 0           # ile razy między odpoczynkami tygodniowymi wolno skrócić odpoczynek dobowy (0-3)
    weekly_rest_h: float = 45.0       # regularny odpoczynek tygodniowy
    work_day_h: float = 12.0          # czas pracy w dobie: jazda + inna praca (Polska: norma 8 h, system równoważny do 12 h)
    work_week_h: float = 60.0         # czas pracy w jednym tygodniu
    week_cycle_h: float = 144.0       # odpoczynek tygodniowy najpóźniej po 6 x 24 h od poprzedniego

    @cached_property
    def consts(self) -> tuple:
        """Stałe do pętli harmonogramu (``schedule._simulate_rules``), policzone raz na zestaw zasad: nie rozpakowujemy 15 pól przy każdym z setek tysięcy wywołań."""
        rest = min(self.short_rest_h, self.rest_h)
        return (self.drive_day_h, self.drive_ext_h, self.ext_per_week, self.drive_week_h, self.drive_2week_h, self.break_after_h, self.break_h,
                self.rest_h, rest, self.short_per_week, self.weekly_rest_h, self.work_day_h, self.work_week_h, self.week_cycle_h,
                DAY_H - self.rest_h, DAY_H - rest)

    @property
    def span_h(self) -> float:
        """Najdłuższa doba (od końca odpoczynku do początku następnego) przy regularnym odpoczynku."""
        return DAY_H - self.rest_h

    @property
    def span_short_h(self) -> float:
        """Najdłuższa doba przy skróconym odpoczynku dobowym."""
        return DAY_H - min(self.short_rest_h, self.rest_h)


def _ceil(x: float) -> int:
    return int(math.ceil(x - EPS))


def breaks_needed(drive_h: float, duty_days: int, r: WorkRules) -> int:
    """Ile 45-minutowych przerw wymaga jazda ``drive_h`` rozłożona na ``duty_days`` dób: każda doba kończy ostatni odcinek odpoczynkiem, więc
    przerw jest o jedną na dobę mniej niż odcinków po 4,5 h."""
    return max(0, _ceil(drive_h / r.break_after_h) - duty_days)


def _extended_days(d: int, r: WorkRules) -> int:
    """Doby z jazdą wydłużoną do 10 h: najwyżej ``ext_per_week`` w każdym tygodniu (doba pracy ma najwyżej 6 dób w tygodniu)."""
    return min(d, r.ext_per_week * _ceil(d / 6.0))


def _short_days(d: int, r: WorkRules) -> int:
    """Doby przedłużone do 15 h dzięki skróconemu odpoczynkowi: najwyżej ``short_per_week`` w tygodniu."""
    return min(d, r.short_per_week * _ceil(d / 6.0))


def duty_days(drive_h: float, other_h: float, r: WorkRules) -> int:
    """Najmniejsza liczba dób pracy, w których mieści się jazda ``drive_h`` i inna praca ``other_h`` (załadunki, rozładunki, postoje).

    W każdej dobie: jazda najwyżej 9 h (10 h w ``ext_per_week`` dobach tygodnia), jazda + inna praca najwyżej ``work_day_h``, a cała doba z przerwami
    najwyżej 13 h (15 h w ``short_per_week`` dobach)."""
    drive_h, other_h = max(0.0, drive_h), max(0.0, other_h)
    if drive_h + other_h <= EPS:
        return 1
    work = drive_h + other_h
    best_drive = max(r.drive_day_h, r.drive_ext_h if r.ext_per_week > 0 else r.drive_day_h)
    d = max(1, _ceil(drive_h / best_drive) if best_drive > 0 else 1, _ceil(work / r.work_day_h) if r.work_day_h > 0 else 1)
    for d in range(d, d + 2000):
        if drive_h > d * r.drive_day_h + _extended_days(d, r) * (r.drive_ext_h - r.drive_day_h) + EPS:
            continue
        if work > d * r.work_day_h + EPS:
            continue
        span = work + breaks_needed(drive_h, d, r) * r.break_h
        if span <= d * r.span_h + _short_days(d, r) * (r.span_short_h - r.span_h) + EPS:
            return d
    return d


def duty_days_prorated(drive_h: float, other_h: float, r: WorkRules) -> float:
    """Liczba dób proporcjonalnie do godzin (minimum jedna doba): udział zlecenia w kosztach wspólnej trasy, bez zaokrąglania do pełnych dób."""
    drive_h, other_h = max(0.0, drive_h), max(0.0, other_h)
    work = drive_h + other_h
    brk = max(0.0, drive_h / r.break_after_h - 1.0) * r.break_h
    cands = [1.0, drive_h / r.drive_day_h if r.drive_day_h > 0 else 0.0, work / r.work_day_h if r.work_day_h > 0 else 0.0,
             (work + brk) / r.span_h if r.span_h > 0 else 0.0]
    return max(cands)


def weeks_needed(drive_h: float, work_h: float, duty: int, r: WorkRules) -> int:
    """Ile tygodni (okresów między odpoczynkami tygodniowymi) potrzebuje taka trasa: limit jazdy 56 h w tygodniu i 90 h w dwóch tygodniach (56 + 34 + 56...),
    limit czasu pracy 60 h w tygodniu i najwyżej 6 dób pracy przed odpoczynkiem tygodniowym."""
    extra = max(0.0, r.drive_2week_h - r.drive_week_h)
    k = 1
    while k < 500:
        if (drive_h <= r.drive_week_h * _ceil(k / 2.0) + extra * (k // 2) + EPS and work_h <= r.work_week_h * k + EPS
                and duty <= _cycle_days(r) * k):
            return k
        k += 1
    return k


def _cycle_days(r: WorkRules) -> int:
    return max(1, int(r.week_cycle_h // DAY_H))
