"""Harmonogram wariantu: okna czasowe ofert, limity jazdy i odpoczynki.

Czas liczymy w godzinach od 2000-01-01 (zwykłe liczby, żeby symulacja była szybka - optimizer wywołuje ją tysiące razy).

Model (uproszczony, ale zgodny z tym, co liczą koszty):
* dzień pracy to maks. `max_work_h_day` godzin jazdy i obsługi (załadunek/rozładunek), potem odpoczynek dobowy,
* w tygodniu maks. `max_drive_h_week` godzin jazdy, potem odpoczynek tygodniowy,
* przyjazd przed otwarciem okna = czekanie (jeśli trwa co najmniej tyle, co odpoczynek dobowy, liczy się jako odpoczynek),
* przyjazd po zamknięciu okna (z tolerancją) = wariant nie mieści się w terminach,
* oferta bez godzin (sama data) ma okno od `open_h` do `close_h` tego dnia,
* start: podana data i godzina albo „automatycznie” - pojazd rusza dokładnie tak, by zdążyć na początek pierwszego okna.

Z ``ScheduleParams.rules`` (``worktime.WorkRules``) działa pełniejszy model zgodny z rozporządzeniem 561/2006 (``_simulate_rules``): jazda 9/10 h na dobę,
przerwa 45 min po 4,5 h jazdy, doba pracy najwyżej 13 h (15 h ze skróconym odpoczynkiem), czas pracy w dobie i tygodniu, odpoczynek tygodniowy
po 56 h jazdy, 90 h w dwóch tygodniach albo po 144 h. Załadunki i rozładunki nie liczą się do limitu jazdy, ale do czasu pracy i doby.
Bez ``rules`` obowiązuje dawny, uproszczony model (doba = 9 h jazdy i obsługi razem).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

import pandas as pd

from .worktime import EPS as _EPS
from .worktime import WorkRules

EPOCH = datetime(2000, 1, 1)


def to_h(dt) -> float:
    if type(dt) is datetime and dt.tzinfo is None:          # najczęstszy przypadek (data wyjazdu w pętli optymalizatora): bez kosztownego pd.Timestamp
        return (dt - EPOCH).total_seconds() / 3600.0
    return (pd.Timestamp(dt).to_pydatetime().replace(tzinfo=None) - EPOCH).total_seconds() / 3600.0


def from_h(h: float) -> datetime:
    return EPOCH + timedelta(hours=h)


@dataclass(frozen=True)
class ScheduleParams:
    enabled: bool = True              # odrzucaj warianty niemieszczące się w oknach
    speed_kmh: float = 65.0
    max_work_h_day: float = 9.0
    max_drive_h_week: float = 56.0
    daily_rest_h: float = 11.0
    weekly_rest_h: float = 45.0
    handling_h: float = 2.0
    waypoint_h: float = 0.0
    open_h: float = 6.0               # godziny przeładunków, gdy oferta podaje tylko datę
    close_h: float = 18.0
    tolerance_h: float = 0.0          # o tyle godzin wolno się spóźnić na koniec okna
    charge_idle_days: bool = True     # doliczaj do kosztów dni kalendarzowe ponad dni pracy (czekanie na okna, odpoczynki)
    start_at: Optional[datetime] = None   # None = automatycznie
    rules: Optional[WorkRules] = None     # zasady czasu pracy (rozp. 561/2006); None = dawny, uproszczony model


@dataclass(frozen=True)
class StopSpec:
    kind: str                          # S start, W punkt dodatkowy, L załadunek, U rozładunek
    order_id: str
    window: Optional[tuple] = None     # (od_h, do_h) albo None
    service_h: float = 0.0


@dataclass
class StopTiming:
    kind: str
    order_id: str
    arrive_h: float
    start_h: float
    end_h: float
    wait_h: float
    rest_h: float                      # odpoczynki wpadające w drodze do tego punktu
    window: Optional[tuple]
    late_h: float


@dataclass
class ScheduleResult:
    stops: list = field(default_factory=list)
    feasible: bool = True
    max_late_h: float = 0.0
    start_h: float = 0.0
    end_h: float = 0.0
    wait_h: float = 0.0
    rest_h: float = 0.0

    @property
    def total_h(self) -> float:
        return self.end_h - self.start_h


# ----------------------------------------------------------------- okna z ofert
def _is_na(x) -> bool:
    return x is None or (isinstance(x, float) and x != x) or (x is pd.NaT) or (not isinstance(x, (str, bytes)) and pd.isna(x))


def resolve_window(w_from, w_to, day, p: ScheduleParams) -> Optional[tuple]:
    """Okno (od_h, do_h) z kolumn from/to oraz daty zapasowej. Pola z godziną 00:00:00 (od) i 23:59:59 (do) oznaczają
    „tylko data”: wtedy obowiązują godziny przeładunków z ustawień."""
    open_td, close_td = timedelta(hours=p.open_h), timedelta(hours=p.close_h)
    f = None if _is_na(w_from) else pd.Timestamp(w_from).to_pydatetime()
    t = None if _is_na(w_to) else pd.Timestamp(w_to).to_pydatetime()
    if f is None and not _is_na(day):
        d0 = datetime.combine(pd.Timestamp(day).date(), datetime.min.time())
        return to_h(d0 + open_td), to_h(d0 + close_td)
    if f is None:
        return None
    d0 = datetime.combine(f.date(), datetime.min.time())
    fe = d0 + open_td if f == d0 else f
    if t is None:
        te = d0 + close_td
    else:
        d1 = datetime.combine(t.date(), datetime.min.time())
        te = d1 + close_td if (t.hour, t.minute, t.second) == (23, 59, 59) else t
    te = max(te, fe)
    return to_h(fe), to_h(te)


def order_windows(df: pd.DataFrame, p: ScheduleParams) -> dict:
    """{numer zlecenia: {"L": okno | None, "U": okno | None}}."""
    out = {}
    cols = df.columns
    for r in df.to_dict("records"):
        lw = resolve_window(r.get("load_from") if "load_from" in cols else None,
                            r.get("load_to") if "load_to" in cols else None, r.get("load_date"), p)
        uw = resolve_window(r.get("unload_from") if "unload_from" in cols else None,
                            r.get("unload_to") if "unload_to" in cols else None, r.get("unload_date"), p)
        if lw is not None and uw is not None and uw[1] < lw[0]:
            uw = None            # rozładunek kończy się przed początkiem załadunku: błąd danych (np. data z Timocom) - taka data nie może blokować zlecenia
        out[r["id"]] = {"L": lw, "U": uw}
    return out


def sync_windows(df: pd.DataFrame) -> pd.DataFrame:
    """Po ręcznej zmianie daty w tabeli stare okno (z godzinami) przestaje pasować: wracamy do okna z samej daty.
    (Operacje na całych kolumnach; wcześniejsza pętla po wierszach była wolna przy kilkuset zleceniach.)"""
    df = df.copy()
    for side in ("load", "unload"):
        fcol, tcol, dcol = f"{side}_from", f"{side}_to", f"{side}_date"
        if fcol not in df.columns:
            continue
        f = pd.to_datetime(df[fcol], errors="coerce")
        has_f = f.notna()
        if not has_f.any():
            continue
        d = pd.to_datetime(df[dcol], errors="coerce")
        d_na = d.isna()
        fill = has_f & d_na                                   # brak daty, jest okno: data z okna
        clear = has_f & ~d_na & (f.dt.normalize() != d.dt.normalize())   # data zmieniona ręcznie: okno nieaktualne
        if fill.any():
            col = df[dcol].astype(object)
            col[fill] = f[fill].dt.date
            df[dcol] = col
        if clear.any():
            df.loc[clear, fcol] = pd.NaT
            df.loc[clear, tcol] = pd.NaT
    return df


# ----------------------------------------------------------------- symulacja
def simulate(leg_hours: list, specs: list, p: ScheduleParams, fast: bool = False) -> ScheduleResult:
    """Harmonogram dla ciągu przystanków `specs` i odcinków `leg_hours` (godziny jazdy, len = len(specs) - 1).

    fast=True: zatrzymuje się na pierwszym naruszeniu okna i nie buduje listy przystanków (do pętli optymalizatora)."""
    if p.rules is not None:
        return _simulate_rules(leg_hours, specs, p, fast)
    res = ScheduleResult()
    t = 0.0
    work = 0.0                 # godziny pracy od ostatniego odpoczynku dobowego
    drive_w = 0.0              # godziny jazdy od ostatniego odpoczynku tygodniowego
    shifted = p.start_at is not None
    if shifted:
        t = to_h(p.start_at)
    first_window_seen = False
    rest_total = wait_total = 0.0
    max_late = 0.0
    start_h = t
    tol = p.tolerance_h
    for i, sp in enumerate(specs):
        rest_here = 0.0
        if i > 0:
            h = leg_hours[i - 1]
            while h > 1e-9:
                if drive_w >= p.max_drive_h_week - 1e-9:
                    t += p.weekly_rest_h; rest_here += p.weekly_rest_h; drive_w = 0.0; work = 0.0
                    continue
                can = min(h, p.max_work_h_day - work, p.max_drive_h_week - drive_w)
                if can <= 1e-9:
                    t += p.daily_rest_h; rest_here += p.daily_rest_h; work = 0.0
                    continue
                t += can; work += can; drive_w += can; h -= can
        arrive = t
        wait = 0.0
        late = 0.0
        w = sp.window
        if w is not None:
            if not shifted and not first_window_seen:
                # start automatyczny: cofamy cały dotychczasowy przebieg tak, żeby przyjazd = początek pierwszego okna
                shift = w[0] - t
                t += shift; arrive += shift; start_h += shift
                first_window_seen = True
            if t < w[0]:
                wait = w[0] - t
                if wait >= p.weekly_rest_h:
                    drive_w = 0.0
                if wait >= p.daily_rest_h:
                    work = 0.0
                t = w[0]
            late = max(0.0, t - w[1])
            if late > tol + 1e-9:
                res.feasible = False
                if fast:
                    res.max_late_h = late
                    return res
            max_late = max(max_late, late)
        srv = sp.service_h
        start_service = t
        while srv > 1e-9:
            can = min(srv, p.max_work_h_day - work)
            if can <= 1e-9:
                t += p.daily_rest_h; rest_here += p.daily_rest_h; work = 0.0
                continue
            t += can; work += can; srv -= can
        rest_total += rest_here
        wait_total += wait
        if not fast:
            res.stops.append(StopTiming(sp.kind, sp.order_id, arrive, start_service, t, wait, rest_here, w, late))
    res.max_late_h = max_late
    res.start_h, res.end_h, res.wait_h, res.rest_h = start_h, t, wait_total, rest_total
    return res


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


def _simulate_rules(leg_hours: list, specs: list, p: ScheduleParams, fast: bool = False) -> ScheduleResult:
    """Harmonogram wg zasad czasu pracy (``p.rules``): ta sama struktura wyniku co dawny model, ale jazda, przerwy, doba i odpoczynki liczone osobno.

    Licznik kierowcy (doba: jazda, praca, rozpiętość, jazda od przerwy; tydzień: jazda, jazda w poprzednim tygodniu, praca, czas od odpoczynku tygodniowego)
    trzymamy w zmiennych lokalnych - optymalizator wywołuje tę funkcję setki tysięcy razy, więc bez obiektów i metod (ok. 5 razy szybciej niż wersja obiektowa)."""
    r = p.rules
    EPS = _EPS
    DD, DE, EXT, DW, D2, BA, BH, RH, SRH, SHN, WRH, WD, WW, WC, SPAN, SPAN_S = r.consts
    res = ScheduleResult()
    shifted = p.start_at is not None
    t = to_h(p.start_at) if shifted else 0.0
    drive_d = work_d = span_d = drive_b = 0.0         # doba: jazda, praca (jazda + obsługa), rozpiętość od końca odpoczynku, jazda od ostatniej przerwy
    day_ext = False                                    # ta doba ma już jazdę wydłużoną do 10 h
    ext_w = short_w = 0                                # wydłużenia jazdy i skrócone odpoczynki od odpoczynku tygodniowego
    drive_w = drive_prev = work_w = since_w = 0.0      # tydzień: jazda, jazda w poprzednim tygodniu, praca, czas od końca odpoczynku tygodniowego
    rest_total = 0.0                                   # przerwy i odpoczynki w tym przebiegu
    first_window_seen = False
    wait_total = 0.0
    max_late = 0.0
    start_h = t
    tol = p.tolerance_h

    def rest() -> None:
        """Odpoczynek: tygodniowy (limit tygodnia wyczerpany albo minął zegar 144 h), skrócony dobowy (doba dłuższa niż 13 h) albo regularny dobowy."""
        nonlocal t, drive_d, work_d, span_d, drive_b, day_ext, ext_w, short_w, drive_w, drive_prev, work_w, since_w, rest_total
        if drive_w >= DW - EPS or drive_prev + drive_w >= D2 - EPS or work_w >= WW - EPS or since_w + RH > WC + EPS:
            dur = WRH
            t += dur
            drive_prev, drive_w, work_w, since_w = drive_w, 0.0, 0.0, 0.0
            ext_w = short_w = 0
        else:
            if span_d > SPAN + EPS:
                dur = SRH
                short_w += 1
            else:
                dur = RH
            t += dur
            since_w += dur
        drive_d = work_d = span_d = drive_b = 0.0
        day_ext = False
        rest_total += dur

    for i, sp in enumerate(specs):
        rest_before = rest_total
        if i > 0:
            h = leg_hours[i - 1]
            guard = 0
            while h > EPS:
                guard += 1
                if guard > 5000:                      # skrajne ustawienia (doba bez miejsca na pracę): kończymy jazdę bez dalszych odpoczynków
                    t += h; span_d += h; since_w += h; h = 0.0
                    break
                cap = DE if (day_ext or ext_w < EXT) else DD
                room = (SPAN_S if short_w < SHN else SPAN) - span_d
                # najbliższy limit (porównania zamiast min() z wieloma argumentami: to najgorętsza pętla optymalizatora)
                wslack = WD - work_d
                x = WW - work_w
                if x < wslack: wslack = x
                if room < wslack: wslack = room
                x = WC - since_w
                if x < wslack: wslack = x
                slack = cap - drive_d
                x = DW - drive_w
                if x < slack: slack = x
                x = D2 - drive_prev - drive_w
                if x < slack: slack = x
                if wslack < slack: slack = wslack
                x = BA - drive_b
                brk = x                                            # ile jazdy zostało do przerwy
                if x < slack: slack = x
                can = h if h < slack else slack
                if can > EPS:
                    t += can; span_d += can; since_w += can; work_d += can; work_w += can
                    drive_d += can; drive_b += can; drive_w += can
                    if not day_ext and drive_d > DD + EPS:         # jazda ponad 9 h zużywa jedno z wydłużeń w tygodniu
                        day_ext = True
                        ext_w += 1
                    h -= can
                    continue
                # tylko przerwa po 4,5 h jazdy: reszta limitów ma zapas, a sama przerwa mieści się w dobie
                if (brk <= EPS and room >= BH - EPS and WC - since_w >= BH - EPS and wslack > EPS and cap - drive_d > EPS
                        and DW - drive_w > EPS and D2 - drive_prev - drive_w > EPS):
                    t += BH; span_d += BH; since_w += BH; drive_b = 0.0; rest_total += BH
                    continue
                rest()
        arrive = t
        wait = 0.0
        late = 0.0
        w = sp.window
        if w is not None:
            if not shifted and not first_window_seen:
                # start automatyczny: cofamy cały dotychczasowy przebieg tak, żeby przyjazd = początek pierwszego okna
                shift = w[0] - t
                t += shift; arrive += shift; start_h += shift
                first_window_seen = True
            if t < w[0]:
                wait = w[0] - t
                t += wait; span_d += wait; since_w += wait
                if wait >= WRH - EPS:                         # czekanie dość długie na odpoczynek tygodniowy
                    drive_prev, drive_w, work_w, since_w = drive_w, 0.0, 0.0, 0.0
                    ext_w = short_w = 0
                    drive_d = work_d = span_d = drive_b = 0.0
                    day_ext = False
                elif wait >= RH - EPS:                        # ... dobowy
                    drive_d = work_d = span_d = drive_b = 0.0
                    day_ext = False
                elif wait >= BH - EPS:                        # ... przerwę w jeździe
                    drive_b = 0.0
            late = max(0.0, t - w[1])
            if late > tol + 1e-9:
                res.feasible = False
                if fast:
                    res.max_late_h = late
                    return res
            max_late = max(max_late, late)
        start_service = t
        srv = sp.service_h
        guard = 0
        while srv > EPS:
            guard += 1
            if guard > 5000:
                t += srv; span_d += srv; since_w += srv
                break
            wslack = min(WD - work_d, WW - work_w, (SPAN_S if short_w < SHN else SPAN) - span_d, WC - since_w)
            can = srv if srv < wslack else wslack
            if can > EPS:
                t += can; span_d += can; since_w += can; work_d += can; work_w += can
                srv -= can
            else:
                rest()
        wait_total += wait
        if not fast:
            res.stops.append(StopTiming(sp.kind, sp.order_id, arrive, start_service, t, wait, rest_total - rest_before, w, late))
    res.max_late_h = max_late
    res.start_h, res.end_h, res.wait_h, res.rest_h = start_h, t, wait_total, rest_total
    return res


def specs_for_stops(stops, windows: dict, p: ScheduleParams) -> list:
    """StopSpec dla przystanków wariantu (Stop z ltl.optimizer) i okien z order_windows."""
    out = []
    for s in stops:
        if s.kind == "S":
            out.append(StopSpec("S", s.order_id))
        elif s.kind == "W":
            out.append(StopSpec("W", s.order_id, None, p.waypoint_h))
        elif s.kind == "R":                                   # powrót (po ostatnim rozładunku): sam przejazd, bez obsługi
            out.append(StopSpec("W", s.order_id, None, 0.0))
        else:
            out.append(StopSpec(s.kind, s.order_id, (windows.get(s.order_id) or {}).get(s.kind), p.handling_h))
    return out
