"""Optymalizator: trójki zleceń liczone naraz w numpy (`best_routes_triples`) dają DOKŁADNIE te same kolejności i dystanse co DFS z `_best_route` -
także z dojazdem ze startu, z limitami naczepy i z oknami czasowymi (``ok``) - a cały `find_best_combinations` ma identyczny wynik."""
import random

import numpy as np
import pandas as pd

from ltl import optimizer
from ltl.costs import CostParams
from ltl.optimizer import OptimizerParams, Stop, _best_route, best_routes_triples, find_best_combinations


def _instance(rng: random.Random, n: int):
    pts = [(rng.uniform(40, 55), rng.uniform(-3, 20)) for _ in range(2 * n)]
    D = np.array([[0.0 if a == b else float(np.hypot(pa[0] - pb[0], pa[1] - pb[1]) * 111) for b, pb in enumerate(pts)] for a, pa in enumerate(pts)])
    ldm = np.array([rng.choice([2.0, 4.0, 6.0, 8.0, 9.5]) for _ in range(n)])
    wt = np.array([rng.choice([3.0, 8.0, 12.0, 20.0]) for _ in range(n)])
    d0 = np.array([rng.uniform(0, 900) for _ in range(2 * n)])
    return D, ldm, wt, d0


def test_triples_batch_matches_the_dfs_exactly():
    rng = random.Random(11)
    checked = none = 0
    for _ in range(25):
        n = rng.randint(3, 9)
        D, ldm, wt, d0 = _instance(rng, n)
        batch = [sorted(rng.sample(range(n), 3)) for _ in range(25)]
        for max_ldm, max_wt in ((15.6, 26.0), (13.6, 24.0), (9.0, 15.0)):          # także ciasne limity: część układów odpada
            for use_d0 in (False, True):
                for ok in (None, lambda seq: (sum(seq) % 3) != 0, lambda seq: seq[0] % 2 == 0):    # „okna czasowe” jako dowolny warunek na kolejności
                    got = best_routes_triples(batch, D, ldm, wt, max_ldm, max_wt, d0=d0 if use_d0 else None, ok=ok)
                    for idx, g in zip(batch, got):
                        want = _best_route(idx, D.tolist(), ldm, wt, max_ldm, max_wt, d0=d0 if use_d0 else None, ok=ok)
                        assert (g is None) == (want is None), (idx, g, want)
                        if want is not None:
                            assert g[0] == want[0] and g[1] == want[1], (idx, g, want)           # bitowo ten sam dystans i ta sama kolejność
                        none += want is None
                        checked += 1
    assert checked > 8000 and none > 40                                                       # sprawdzono dużo i obie gałęzie (jest rozwiązanie / brak)


def _orders(rng: random.Random, n: int) -> pd.DataFrame:
    rows = []
    for i in range(n):
        sla, slo = rng.uniform(47, 51), rng.uniform(0, 8)
        rows.append({"id": f"T{i + 1}", "start_lat": sla, "start_lon": slo, "end_lat": rng.uniform(51, 54), "end_lon": rng.uniform(-3, 1),
                     "ldm": rng.choice([2.0, 3.0, 4.5, 6.0]), "weight_t": rng.choice([2.0, 4.0, 8.0]), "price_eur": rng.choice([600.0, 900.0, 1200.0, 1500.0]),
                     "load_date": None, "start_country": "XX", "end_country": "XX", "start_postal": "", "end_postal": "", "start_city": "", "end_city": ""})
    return pd.DataFrame(rows)


def _key(variants):
    return [(tuple(v.order_ids), tuple((s.kind, s.order_id) for s in v.stops), v.profit, v.total_km, v.days) for v in variants]


def test_whole_search_is_identical_with_the_batch_and_with_the_scalar_dfs(monkeypatch):
    rng = random.Random(5)
    start = Stop(order_id="START", kind="S", country="PL", postal="62-800", city="", lat=51.9, lon=17.6)
    wp = (Stop(order_id="W1", kind="W", country="DE", postal="60311", city="", lat=50.1, lon=8.7),)

    def scalar(batch, D, ldm, wt, max_ldm, max_wt, d0=None, ok=None, longest=None):                          # wzorzec: ten sam kod z DFS dla każdej trójki osobno
        Dl = D.tolist()
        return [_best_route(idx, Dl, ldm, wt, max_ldm, max_wt, d0=d0, ok=ok) for idx in batch]
    for case in range(6):
        df = _orders(rng, 40 + case * 12)
        kwargs = dict(origin=start if case % 2 else None, waypoints=wp if case % 3 == 0 else ())
        opt = OptimizerParams(max_detour_km=500 + 100 * case, top_n=12)
        new, st_new = find_best_combinations(df, CostParams(), opt, **kwargs)
        with monkeypatch.context() as m:
            m.setattr(optimizer, "best_routes_triples", scalar)
            old, st_old = find_best_combinations(df, CostParams(), opt, **kwargs)
        assert new and _key(new) == _key(old), case
        assert st_new == st_old


def test_search_with_time_windows_is_identical_with_the_batch_and_with_the_scalar_dfs(monkeypatch):
    """Okna czasowe: kolejność musi się zmieścić w terminach (``ok``), więc trójki wybierają pierwszą DOPUSZCZONĄ kolejność o najmniejszym dystansie - tak jak DFS."""
    from datetime import date, timedelta

    from ltl.schedule import ScheduleParams, order_windows
    from ltl.optimizer import TimeCtx
    rng = random.Random(9)

    def scalar(batch, D, ldm, wt, max_ldm, max_wt, d0=None, ok=None, longest=None):
        Dl = D.tolist()
        return [_best_route(idx, Dl, ldm, wt, max_ldm, max_wt, d0=d0, ok=ok) for idx in batch]
    start = Stop(order_id="START", kind="S", country="PL", postal="62-800", city="", lat=51.9, lon=17.6)
    for case in range(3):
        df = _orders(rng, 45)
        base = date(2026, 12, 14)
        df["load_date"] = [base + timedelta(days=rng.randint(0, 2)) for _ in range(len(df))]
        df["unload_date"] = [d + timedelta(days=rng.randint(1, 4)) for d in df["load_date"]]
        p = ScheduleParams(enabled=True)
        ctx = TimeCtx(p, order_windows(df, p))
        opt = OptimizerParams(max_detour_km=600, top_n=12)
        new, st_new = find_best_combinations(df, CostParams(), opt, origin=start if case else None, time_ctx=ctx)
        with monkeypatch.context() as m:
            m.setattr(optimizer, "best_routes_triples", scalar)
            old, st_old = find_best_combinations(df, CostParams(), opt, origin=start if case else None, time_ctx=ctx)
        assert new and _key(new) == _key(old), case
        assert st_new == st_old


def test_quick_lateness_check_never_rejects_what_the_full_schedule_accepts():
    """`_Planner.surely_late` to tylko skrót przed `schedule.simulate`: gdy mówi „na pewno spóźnimy się”, pełny harmonogram też musi odrzucić trasę.
    Losowe trasy i okna w obu modelach czasu pracy, ze startem automatycznym i podanym, z tolerancją, punktem dodatkowym i powrotem."""
    from datetime import datetime

    from ltl.optimizer import END, TimeCtx, _Planner
    from ltl.schedule import ScheduleParams, StopSpec, simulate, to_h
    from ltl.worktime import WorkRules
    rng = random.Random(21)
    start = Stop(order_id="START", kind="S", country="PL", postal="62-800", city="", lat=51.9, lon=17.6)
    wp = (Stop(order_id="W1", kind="W", country="DE", postal="60311", city="", lat=50.1, lon=8.7),)
    back = Stop(order_id="RETURN", kind="R", country="PL", postal="46-200", city="", lat=50.97, lon=18.2)
    begin = datetime(2026, 12, 14, 7, 0)
    checked = quick = passed_full = 0
    for case in range(120):
        n = rng.randint(2, 4)
        lats, lons = np.array([rng.uniform(44, 55) for _ in range(2 * n)]), np.array([rng.uniform(-2, 20) for _ in range(2 * n)])
        D = optimizer.road_distance_matrix(lats, lons)
        d0 = np.array([rng.uniform(0, 900) for _ in range(2 * n)])
        rules = None if case % 2 else WorkRules(short_per_week=rng.choice([0, 2]))
        p = ScheduleParams(rules=rules, start_at=None if case % 3 == 0 else begin, tolerance_h=rng.choice([0.0, 3.0]),
                           weekly_rest_h=rng.choice([24.0, 45.0]))
        pspec = []
        for i in range(2 * n):
            opens = to_h(begin) + rng.uniform(0, 96) + (24 if i % 2 else 0)
            window = None if rng.random() < 0.3 else (opens, opens + rng.uniform(4, 160))
            pspec.append(StopSpec("U" if i % 2 else "L", f"T{i // 2}", window, p.handling_h))
        plan = _Planner(D, lats, lons, d0, start, wp, TimeCtx(p, {}), pspec, back)
        for _ in range(60):
            order = list(range(2 * n))
            rng.shuffle(order)
            nodes = [-1, *order]
            if rng.random() < 0.5:
                nodes.insert(rng.randint(1, len(nodes) - 1), -2)
            if rng.random() < 0.5:
                nodes.append(END)
            legs = [plan.dist(a, b) / p.speed_kmh for a, b in zip(nodes, nodes[1:])]
            full = simulate(legs, [plan.spec(x, p) for x in nodes], p, fast=True).feasible
            late = plan.surely_late(nodes)
            assert not (late and full), (case, nodes)
            assert plan.feasible(nodes) == full
            checked += 1
            quick += late
            passed_full += full
    assert checked > 7000 and quick > checked // 4 and passed_full > checked // 50, (checked, quick, passed_full)      # obie gałęzie naprawdę sprawdzone


def test_search_with_time_windows_is_identical_without_the_quick_lateness_check(monkeypatch):
    from datetime import date, datetime, timedelta

    from ltl.optimizer import TimeCtx
    from ltl.schedule import ScheduleParams, order_windows
    from ltl.worktime import WorkRules
    rng = random.Random(13)
    start = Stop(order_id="START", kind="S", country="PL", postal="62-800", city="", lat=51.9, lon=17.6)
    wp = (Stop(order_id="W1", kind="W", country="DE", postal="60311", city="", lat=50.1, lon=8.7),)
    for case in range(4):
        df = _orders(rng, 45)
        base = date(2026, 12, 14)
        df["load_date"] = [base + timedelta(days=rng.randint(0, 2)) for _ in range(len(df))]
        df["unload_date"] = [d + timedelta(days=rng.randint(1, 4)) for d in df["load_date"]]
        p = ScheduleParams(rules=WorkRules() if case % 2 else None, start_at=datetime(2026, 12, 14, 6, 0) if case > 1 else None)
        ctx = TimeCtx(p, order_windows(df, p))
        opt = OptimizerParams(max_detour_km=600, top_n=12)
        kwargs = dict(origin=start, waypoints=wp if case == 2 else (), time_ctx=ctx)
        new, st_new = find_best_combinations(df, CostParams(), opt, **kwargs)
        with monkeypatch.context() as m:
            m.setattr(optimizer._Planner, "surely_late", lambda self, nodes: False)
            old, st_old = find_best_combinations(df, CostParams(), opt, **kwargs)
        assert new and _key(new) == _key(old), case
        assert st_new == st_old


def test_search_with_time_windows_is_identical_without_the_shortcuts(monkeypatch):
    """Pomijanie kolejności, które i tak odpadną (za długi objazd, znana już krótsza trasa), i pamięć harmonogramów nie zmieniają wyniku - tylko czas."""
    from datetime import date, datetime, timedelta

    from ltl.optimizer import TimeCtx
    from ltl.schedule import ScheduleParams, order_windows, simulate
    from ltl.worktime import WorkRules
    rng = random.Random(29)
    start = Stop(order_id="START", kind="S", country="PL", postal="62-800", city="", lat=51.9, lon=17.6)
    back = Stop(order_id="RETURN", kind="R", country="PL", postal="46-200", city="", lat=50.97, lon=18.22)
    wp = (Stop(order_id="W1", kind="W", country="DE", postal="60311", city="", lat=50.1, lon=8.7),)
    insert, triples, pair = optimizer._insert, optimizer.best_routes_triples, optimizer._best_route_pair

    def timing(self, nodes):
        r = simulate(*self.legs_and_specs(nodes), self.tctx.params, fast=True)
        return r.feasible, r.total_h
    for case in range(6):
        df = _orders(rng, 45)
        base = date(2026, 12, 14)
        df["load_date"] = [base + timedelta(days=rng.randint(0, 2)) for _ in range(len(df))]
        df["unload_date"] = [d + timedelta(days=rng.randint(1, 4)) for d in df["load_date"]]
        p = ScheduleParams(rules=WorkRules() if case % 2 else None, start_at=datetime(2026, 12, 14, 6, 0) if case in (2, 3) else None)
        kwargs = dict(origin=None if case == 1 else start, waypoints=wp if case in (2, 5) else (), time_ctx=TimeCtx(p, order_windows(df, p)), end=back if case in (3, 5) else None)
        opt = OptimizerParams(max_detour_km=(300, 700)[case % 2], top_n=12)
        new, st_new = find_best_combinations(df, CostParams(), opt, **kwargs)
        with monkeypatch.context() as m:
            m.setattr(optimizer, "_insert", lambda *a: insert(*a[:9]))
            m.setattr(optimizer, "best_routes_triples", lambda *a, **k: triples(*a, **{**k, "longest": None}))
            m.setattr(optimizer, "_best_route_pair", lambda *a: pair(*a[:8]))
            m.setattr(optimizer._Planner, "timing", timing)
            old, st_old = find_best_combinations(df, CostParams(), opt, **kwargs)
        assert new and _key(new) == _key(old), case
        assert st_new == st_old
