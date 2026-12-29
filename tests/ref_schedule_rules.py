"""Wzorzec harmonogramu wg zasad czasu pracy: wersja obiektowa (``_Duty``), czytelna i wolna. Produkcyjny ``schedule._simulate_rules`` liczy to samo na zmiennych
lokalnych (kilka razy szybciej); ``tests/test_worktime.py`` porównuje oba na losowych przebiegach (jak ``ref_*`` przy optymalizacjach)."""
from __future__ import annotations

from ltl.schedule import ScheduleParams, ScheduleResult, StopTiming, to_h
from ltl.worktime import EPS as _EPS
from ltl.worktime import WorkRules


class _Duty:
    """Liczniki kierowcy w modelu zasad czasu pracy (``worktime.WorkRules``): bieżąca doba, tydzień i zegar do odpoczynku tygodniowego."""
    __slots__ = ("r", "t", "drive_d", "work_d", "span_d", "drive_b", "day_ext", "ext_w", "short_w", "drive_w", "drive_prev", "work_w", "since_w",
                 "rest_h", "breaks")

    def __init__(self, r: WorkRules, t: float):
        self.r, self.t = r, t
        self.drive_d = self.work_d = self.span_d = self.drive_b = 0.0     # doba: jazda, praca, rozpiętość i jazda od ostatniej przerwy
        self.day_ext = False                                               # ta doba ma już jazdę wydłużoną do 10 h
        self.ext_w = self.short_w = 0                                      # wydłużenia jazdy i skrócone odpoczynki od odpoczynku tygodniowego
        self.drive_w = self.drive_prev = self.work_w = self.since_w = 0.0  # tydzień: jazda, jazda w poprzednim tygodniu, praca, czas od odpoczynku tygodniowego
        self.rest_h = 0.0                                                  # odpoczynki i przerwy w tym przebiegu (do statystyk)
        self.breaks = 0

    def _drive_cap(self) -> float:
        r = self.r
        return r.drive_ext_h if (self.day_ext or self.ext_w < r.ext_per_week) else r.drive_day_h

    def _span_cap(self) -> float:
        r = self.r
        return r.span_short_h if self.short_w < r.short_per_week else r.span_h

    def _work_slack(self) -> float:
        r = self.r
        return min(r.work_day_h - self.work_d, r.work_week_h - self.work_w, self._span_cap() - self.span_d, r.week_cycle_h - self.since_w)

    def _drive_slack(self) -> float:
        r = self.r
        return min(self._drive_cap() - self.drive_d, r.break_after_h - self.drive_b, r.drive_week_h - self.drive_w,
                   r.drive_2week_h - self.drive_prev - self.drive_w, self._work_slack())

    def _advance(self, dt: float, drive: bool, work: bool) -> None:
        self.t += dt
        self.span_d += dt
        self.since_w += dt
        if work:
            self.work_d += dt
            self.work_w += dt
        if drive:
            self.drive_d += dt
            self.drive_b += dt
            self.drive_w += dt
            if self.drive_d > self.r.drive_day_h + _EPS and not self.day_ext:       # jazda ponad 9 h zużywa jedno z wydłużeń w tygodniu
                self.day_ext = True
                self.ext_w += 1

    def _new_day(self) -> None:
        self.drive_d = self.work_d = self.span_d = self.drive_b = 0.0
        self.day_ext = False

    def _new_week(self) -> None:
        self.drive_prev, self.drive_w, self.work_w, self.since_w = self.drive_w, 0.0, 0.0, 0.0
        self.ext_w = self.short_w = 0

    def weekly_due(self) -> bool:
        r = self.r
        return (self.drive_w >= r.drive_week_h - _EPS or self.drive_prev + self.drive_w >= r.drive_2week_h - _EPS
                or self.work_w >= r.work_week_h - _EPS or self.since_w + r.rest_h > r.week_cycle_h + _EPS)

    def rest(self) -> float:
        """Odpoczynek: tygodniowy (gdy limit tygodnia wyczerpany albo minął zegar 144 h), skrócony dobowy (gdy doba trwała dłużej niż 13 h) albo regularny dobowy."""
        r = self.r
        if self.weekly_due():
            dur = r.weekly_rest_h
            self.t += dur
            self._new_week()
        else:
            if self.span_d > r.span_h + _EPS:
                dur = min(r.short_rest_h, r.rest_h)
                self.short_w += 1
            else:
                dur = r.rest_h
            self.t += dur
            self.since_w += dur
        self._new_day()
        self.rest_h += dur
        return dur

    def idle(self, dt: float) -> None:
        """Czekanie (np. na otwarcie okna): liczy się do doby, ale nie do jazdy ani pracy. Co najmniej 45 min = przerwa, co najmniej odpoczynek dobowy / tygodniowy = odpoczynek."""
        r = self.r
        self._advance(dt, False, False)
        if dt >= r.weekly_rest_h - _EPS:
            self._new_day()
            self._new_week()
        elif dt >= r.rest_h - _EPS:
            self._new_day()
        elif dt >= r.break_h - _EPS:
            self.drive_b = 0.0

    def drive(self, h: float) -> float:
        """Jazda ``h`` godzin z przerwami i odpoczynkami; zwraca godziny odpoczynków i przerw dodane po drodze."""
        added = 0.0
        r = self.r
        guard = 0
        while h > _EPS:
            guard += 1
            if guard > 5000:                      # skrajne ustawienia (np. doba bez miejsca na pracę): kończymy jazdę bez dalszych odpoczynków
                self._advance(h, True, True)
                break
            can = min(h, self._drive_slack())
            if can > _EPS:
                self._advance(can, True, True)
                h -= can
                continue
            # tylko przerwa po 4,5 h jazdy: reszta limitów ma zapas, a sama przerwa mieści się w dobie
            if (self.drive_b >= r.break_after_h - _EPS and self._drive_slack_without_break() > _EPS
                    and self._span_cap() - self.span_d >= r.break_h - _EPS and r.week_cycle_h - self.since_w >= r.break_h - _EPS):
                self._advance(r.break_h, False, False)
                self.drive_b = 0.0
                self.breaks += 1
                self.rest_h += r.break_h
                added += r.break_h
                continue
            added += self.rest()
        return added

    def _drive_slack_without_break(self) -> float:
        r = self.r
        return min(self._drive_cap() - self.drive_d, r.drive_week_h - self.drive_w, r.drive_2week_h - self.drive_prev - self.drive_w, self._work_slack())

    def work(self, h: float) -> float:
        """Inna praca (załadunek, rozładunek, postój w punkcie): liczy się do czasu pracy i doby, nie do jazdy; zwraca dodane odpoczynki."""
        added = 0.0
        guard = 0
        while h > _EPS:
            guard += 1
            if guard > 5000:
                self._advance(h, False, True)
                break
            can = min(h, self._work_slack())
            if can > _EPS:
                self._advance(can, False, True)
                h -= can
            else:
                added += self.rest()
        return added


def simulate_rules_reference(leg_hours: list, specs: list, p: ScheduleParams, fast: bool = False) -> ScheduleResult:
    """Harmonogram wg zasad czasu pracy (``p.rules``): ta sama struktura wyniku co dawny model, ale jazda, przerwy, doba i odpoczynki liczone osobno."""
    res = ScheduleResult()
    shifted = p.start_at is not None
    t0 = to_h(p.start_at) if shifted else 0.0
    d = _Duty(p.rules, t0)
    first_window_seen = False
    wait_total = 0.0
    max_late = 0.0
    start_h = t0
    tol = p.tolerance_h
    for i, sp in enumerate(specs):
        rest_before = d.rest_h
        if i > 0:
            d.drive(leg_hours[i - 1])
        arrive = d.t
        wait = 0.0
        late = 0.0
        w = sp.window
        if w is not None:
            if not shifted and not first_window_seen:
                # start automatyczny: cofamy cały dotychczasowy przebieg tak, żeby przyjazd = początek pierwszego okna
                shift = w[0] - d.t
                d.t += shift; arrive += shift; start_h += shift
                first_window_seen = True
            if d.t < w[0]:
                wait = w[0] - d.t
                d.idle(wait)
                d.t = w[0]
            late = max(0.0, d.t - w[1])
            if late > tol + 1e-9:
                res.feasible = False
                if fast:
                    res.max_late_h = late
                    return res
            max_late = max(max_late, late)
        start_service = d.t
        d.work(sp.service_h)
        wait_total += wait
        if not fast:
            res.stops.append(StopTiming(sp.kind, sp.order_id, arrive, start_service, d.t, wait, d.rest_h - rest_before, w, late))
    res.max_late_h = max_late
    res.start_h, res.end_h, res.wait_h, res.rest_h = start_h, d.t, wait_total, d.rest_h
    return res
