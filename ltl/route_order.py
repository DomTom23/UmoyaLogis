"""Kolejność punktów jednej trasy (planu z Kalkulatora): układanie najkrótszej kolejności i najtańsze wstawienie nowego zlecenia.

Odległości w obu zadaniach to linia prosta × ``ROAD_FACTOR`` (szybkie przeszukiwanie); ostateczny wybór robi wywołujący, porównując
prawdziwe trasy po drogach (``ws_eval.evaluate_plan``). Ograniczenia: załadunek zlecenia przed jego rozładunkiem, naczepa nie może
przekroczyć LDM ani tonażu w żadnym momencie, a punkty dodatkowe (``W``, np. „odbiór kluczy”) zostają na swoich pozycjach.
"""
from __future__ import annotations

import heapq

from .geo import road_distance_matrix

BIG = 1e18


def _stop_xy(plan: dict, st: dict, omap: dict) -> tuple[float, float]:
    if st["kind"] == "W":
        return float(st["lat"]), float(st["lon"])
    o = omap[st["order_id"]]
    side = "start" if st["kind"] == "L" else "end"
    return float(o[f"{side}_lat"]), float(o[f"{side}_lon"])


def _load_deltas(plan: dict, omap: dict) -> tuple[list[float], list[float]]:
    """Zmiana zapełnienia naczepy (LDM, t) po każdym punkcie planu: załadunek +, rozładunek -, punkt dodatkowy 0."""
    dl, dw = [], []
    for st in plan["stops"]:
        if st["kind"] == "W":
            dl.append(0.0), dw.append(0.0)
            continue
        o = omap[st["order_id"]]
        sign = 1.0 if st["kind"] == "L" else -1.0
        dl.append(sign * float(o["ldm"] or 0.0)), dw.append(sign * float(o["weight_t"] or 0.0))
    return dl, dw


def sequence_length(plan: dict, order: list[int], start: tuple[float, float] | None) -> float:
    """Długość (km, wg macierzy) trasy, w której punkty planu odwiedzamy w kolejności ``order`` (lista indeksów ``plan["stops"]``)."""
    omap = {o["id"]: o for o in plan["orders"]}
    xy = [_stop_xy(plan, st, omap) for st in plan["stops"]]
    pts = ([start] if start else []) + [xy[i] for i in order]
    if len(pts) < 2:
        return 0.0
    D = road_distance_matrix([p[0] for p in pts], [p[1] for p in pts])
    return float(sum(D[i, i + 1] for i in range(len(pts) - 1)))


def best_orders(plan: dict, start: tuple[float, float] | None, max_ldm: float, max_weight_t: float, keep: int = 4,
                bound: float | None = None, budget: int = 300_000) -> list[tuple[float, list[int]]]:
    """Kilka najkrótszych kolejności punktów planu: [(dystans km, permutacja)], najkrótsza pierwsza; permutacja = lista dotychczasowych
    indeksów ``plan["stops"]`` w nowej kolejności (taka sama postać jak ``order`` w ``PUT /stops``). ``bound`` = zwracamy tylko kolejności krótsze
    od tego dystansu (zwykle dystans obecnej kolejności; None = bez ograniczenia). Do 6 zleceń przeszukiwanie jest pełne, dla większej liczby
    zleceń (albo po wyczerpaniu ``budget``) - lokalne poprawianie od obecnej kolejności."""
    stops = plan["stops"]
    n = len(stops)
    omap = {o["id"]: o for o in plan["orders"]}
    if n < 3 or any(st["kind"] != "W" and st["order_id"] not in omap for st in stops):
        return []
    xy = [_stop_xy(plan, st, omap) for st in stops]
    D = road_distance_matrix([p[0] for p in xy], [p[1] for p in xy]).tolist()
    d0 = [0.0] * n
    if start:
        d0 = road_distance_matrix([start[0]] + [p[0] for p in xy], [start[1]] + [p[1] for p in xy])[0, 1:].tolist()
    kind = [st["kind"] for st in stops]
    oid = [st.get("order_id") for st in stops]
    ldm = [float((omap[o]["ldm"] or 0.0)) if k != "W" else 0.0 for o, k in zip(oid, kind)]
    wt = [float((omap[o]["weight_t"] or 0.0)) if k != "W" else 0.0 for o, k in zip(oid, kind)]
    unload_of = {}                                   # indeks załadunku -> indeks rozładunku tego zlecenia
    load_of = {}
    for i, (k, o) in enumerate(zip(kind, oid)):
        if k == "L":
            load_of[o] = i
        elif k == "U":
            unload_of[o] = i
    if any(o not in unload_of for o in load_of) or any(o not in load_of for o in unload_of):
        return []                                    # plan niekompletny (brak załadunku albo rozładunku): nie ruszamy
    fixed = {i for i, k in enumerate(kind) if k == "W"}
    free = [i for i in range(n) if i not in fixed]
    eps_l, eps_w = max_ldm + 1e-9, max_weight_t + 1e-9
    limit = BIG if bound is None else bound - 1e-6

    def merge(free_seq: list[int]) -> list[int]:
        """Pełna kolejność: punkty dodatkowe na swoich pozycjach, pozostałe miejsca zajmują kolejno punkty ``free_seq``."""
        it = iter(free_seq)
        return [i if i in fixed else next(it) for i in range(n)]

    def length(seq: list[int]) -> float:
        return d0[seq[0]] + sum(D[a][b] for a, b in zip(seq, seq[1:]))

    def feasible(seq: list[int]) -> bool:
        cl = cw = 0.0
        seen = set()
        for i in seq:
            if kind[i] == "U" and load_of[oid[i]] not in seen:
                return False
            seen.add(i)
            cl += (ldm[i] if kind[i] == "L" else -ldm[i] if kind[i] == "U" else 0.0)
            cw += (wt[i] if kind[i] == "L" else -wt[i] if kind[i] == "U" else 0.0)
            if cl > eps_l or cw > eps_w:
                return False
        return True

    n_orders = len(load_of)
    results: list[tuple[float, list[int]]] = []          # kopiec (-dystans, permutacja): trzymamy `keep` najkrótszych

    def offer(dist: float, seq: list[int]) -> None:
        item = (-dist, seq)
        if len(results) < keep:
            heapq.heappush(results, item)
        elif -dist > results[0][0]:
            heapq.heapreplace(results, item)

    def kth() -> float:
        return -results[0][0] if len(results) >= keep else BIG

    exhausted = False
    if n_orders <= 6:
        used = [False] * n
        seq: list[int] = []
        visited = [0]

        def rec(t: int, prev: int | None, dist: float, cl: float, cw: float) -> None:
            nonlocal exhausted
            if exhausted:
                return
            if t == n:
                if dist < limit:
                    offer(dist, seq.copy())
                return
            visited[0] += 1
            if visited[0] > budget:
                exhausted = True
                return
            if t in fixed:
                cands = [t]
            else:
                cands = [i for i in free if not used[i]]
            for i in cands:
                k = kind[i]
                if k == "U" and not used[load_of[oid[i]]]:
                    continue
                nl = cl + (ldm[i] if k == "L" else -ldm[i] if k == "U" else 0.0)
                nw = cw + (wt[i] if k == "L" else -wt[i] if k == "U" else 0.0)
                if nl > eps_l or nw > eps_w:
                    continue
                step = d0[i] if prev is None else D[prev][i]
                nd = dist + step
                if nd >= min(limit, kth()):
                    continue
                used[i] = True
                seq.append(i)
                rec(t + 1, i, nd, nl, nw)
                seq.pop()
                used[i] = False

        rec(0, None, 0.0, 0.0, 0.0)
    if n_orders > 6 or exhausted:
        # lokalne poprawianie: przenosimy po jednym zleceniu (załadunek i rozładunek) w najlepsze miejsce, aż przestanie się opłacać
        free_seq = [i for i in range(n) if i not in fixed]
        cur = merge(free_seq)
        cur_len = length(cur)
        if not feasible(cur):
            return []
        improved = True
        while improved:
            improved = False
            for o, li in load_of.items():
                ui = unload_of[o]
                rest = [i for i in free_seq if i not in (li, ui)]
                best = (cur_len - 1e-6, None)
                for a in range(len(rest) + 1):
                    for b in range(a, len(rest) + 1):
                        cand = rest[:a] + [li] + rest[a:b] + [ui] + rest[b:]
                        full = merge(cand)
                        d = length(full)
                        if d < best[0] and feasible(full):
                            best = (d, cand)
                if best[1] is not None:
                    free_seq, cur_len, improved = best[1], best[0], True
        final = merge(free_seq)
        results = []
        if cur_len < limit and final != list(range(n)):
            offer(cur_len, final)
    out = sorted(((-d, s) for d, s in results), key=lambda x: x[0])
    return [(d, s) for d, s in out if s != list(range(n))]


def cheapest_insertion(plan: dict, row: dict, start: tuple[float, float] | None, max_ldm: float, max_weight_t: float
                       ) -> tuple[float, int, int] | None:
    """Najtańsze wstawienie nowego zlecenia ``row`` (z współrzędnymi ``start_lat``… i ``end_lat``…) do planu: (przyrost km wg macierzy,
    pozycja załadunku, pozycja rozładunku) - pozycje to indeksy w dotychczasowej liście ``plan["stops"]`` (wstawiamy PRZED punkt o tym
    indeksie; ``len(stops)`` = na końcu), załadunek przed rozładunkiem. None, gdy zlecenie nigdzie nie mieści się na naczepie."""
    stops = plan["stops"]
    n = len(stops)
    omap = {o["id"]: o for o in plan["orders"]}
    if any(st["kind"] != "W" and st["order_id"] not in omap for st in stops):
        return None
    xy = [_stop_xy(plan, st, omap) for st in stops]
    P = (float(row["start_lat"]), float(row["start_lon"]))
    Q = (float(row["end_lat"]), float(row["end_lon"]))
    seq_pts = ([start] if start else []) + xy
    off = 1 if start else 0
    pts = seq_pts + [P, Q]
    D = road_distance_matrix([p[0] for p in pts], [p[1] for p in pts]).tolist()
    ip, iq = len(seq_pts), len(seq_pts) + 1
    dl, dw = _load_deltas(plan, omap)
    la_l, la_w = [0.0], [0.0]
    for a, b in zip(dl, dw):
        la_l.append(la_l[-1] + a), la_w.append(la_w[-1] + b)
    ldm, wt = float(row.get("ldm") or 0.0), float(row.get("weight_t") or 0.0)
    eps_l, eps_w = max_ldm + 1e-9, max_weight_t + 1e-9

    def prev_idx(i: int) -> int | None:
        """Punkt tuż przed miejscem wstawienia ``i`` (start pojazdu albo poprzedni punkt planu; None = początek trasy bez startu)."""
        return i - 1 + off if i - 1 + off >= 0 else None

    def next_idx(i: int) -> int | None:
        return i + off if i < n else None

    def d(a: int | None, b: int | None) -> float:
        return 0.0 if a is None or b is None else D[a][b]

    best: tuple[float, int, int] | None = None
    for i in range(n + 1):
        run_l = run_w = -BIG
        a, nxt_i = prev_idx(i), next_idx(i)
        for k in range(i, n + 1):
            run_l, run_w = max(run_l, la_l[k]), max(run_w, la_w[k])        # zapełnienie między załadunkiem (przed i) a rozładunkiem (przed k)
            if run_l + ldm > eps_l or run_w + wt > eps_w:
                break
            if k == i:
                delta = d(a, ip) + D[ip][iq] + d(iq, nxt_i) - d(a, nxt_i)
            else:
                a_k, nxt_k = prev_idx(k), next_idx(k)
                delta = (d(a, ip) + d(ip, nxt_i) - d(a, nxt_i)) + (d(a_k, iq) + d(iq, nxt_k) - d(a_k, nxt_k))
            if best is None or delta < best[0]:
                best = (delta, i, k)
    return best
